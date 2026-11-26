"""API de datos de Veld (sección 7, v1.1 del contrato) · puesto 5.

Funciones puras sobre una carpeta de salidas: el servidor (`web/servidor.py`) solo traduce HTTP ↔ estas funciones.
Reutiliza lo que ya usan el grafo y el panel de Streamlit, para que las tres vistas den lo mismo:
- `src/informe/revision.py` (clave, decisiones, aplicar);
- `src/informe` (`donde`, `clausula_principal`, `elegir` para el CSV, `escribir_entrega`, `validar_csv`, `a_html`);
- el emparejado del semáforo de `app.semaforos` (copiado: `app.py` importa Streamlit al cargarse).

Errores: `ValueError` → 400, `LookupError` → 409 (aviso que ya no está: «recarga la página»), `FileNotFoundError` → 404
(sin `informe.json`), `PermissionError` → 409 (un CSV abierto en otro programa). Los mensajes son para personas.

`entregar` escribe `respuestas_revisado.csv` y `respuestas_entrega_revisado.csv`; nunca toca `respuestas.csv` ni
`respuestas_entrega.csv`, que son la salida del grafo.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import NamedTuple, get_args

from pydantic import ValidationError

from src.esquemas import (Documento, EstadoRevision, EstadoSalud, Hallazgo, InformeAuditoria, Origen, SaludDocumento,
                          TipoHallazgo, Veredicto)
from src.informe import (SIN_FAMILIA, a_html, clausula_principal, donde, elegir, escribir_csv, escribir_entrega,
                         familias, indexar, leer_documentos, lote, validar_csv)
from src.informe.revision import Correccion, Decision, aplicar, clave, leer

REVISADO = "respuestas_revisado.csv"
ENTREGA_REVISADO = "respuestas_entrega_revisado.csv"
ALCANCES = ("todo", "aprobados")
SIN_CLAUSULA = "—"

TIPOS = tuple(t.value for t in TipoHallazgo)
VEREDICTOS = tuple(v.value for v in Veredicto)
ORIGENES = get_args(Origen)
SALUDES = get_args(EstadoSalud)
ESTADOS_REVISION = get_args(EstadoRevision)
CERRADOS = {"tipo": TIPOS, "veredicto": VEREDICTOS, "origen": ORIGENES, "salud": SALUDES,
            "estado_revision": ESTADOS_REVISION}
ABIERTOS = ("familia", "documento", "clausula")
LIMITE_MAX = 1000

ESCRIBIENDO = Lock()  # revisión y entrega comparten cerrojo: no se mezclan una decisión y una entrega a la vez


class Contexto(NamedTuple):
    """Lo que no cambia mientras no cambie `informe.json` / `documentos_info.json` (se cachea por fecha y tamaño)."""

    informe: InformeAuditoria
    indice: dict
    claves: list[str]
    documentos: list[Documento]
    familias: dict[str, str]
    salud: dict[str, SaludDocumento]


_CACHE: dict[str, tuple[tuple, Contexto]] = {}
_CACHE_LOCK = Lock()


def semaforos(salud: list[SaludDocumento], documentos: list[Documento]) -> dict[str, SaludDocumento]:
    """Semáforo de cada código (igual que `app.semaforos`): por código y, si falta, por el nombre del PDF."""
    por_archivo = {Path(d.ruta).name.lower(): d.codigo for d in documentos if d.ruta}
    de: dict[str, SaludDocumento] = {}
    for s in salud:
        de.setdefault(s.codigo or por_archivo.get(Path(s.archivo).name.lower()) or Path(s.archivo).stem, s)
    return de


def _sello(carpeta: Path) -> tuple:
    def uno(nombre: str):
        try:
            s = (carpeta / nombre).stat()
            return s.st_mtime_ns, s.st_size
        except OSError:
            return None
    return uno("informe.json"), uno("documentos_info.json")


def contexto(carpeta) -> Contexto:
    """Informe, índice, claves, fichas y semáforos. FileNotFoundError sin informe; ValueError si no es válido."""
    carpeta = Path(carpeta)
    ruta = carpeta / "informe.json"
    if not ruta.is_file():
        raise FileNotFoundError("No hay informe: ejecuta el grafo primero")
    sello = _sello(carpeta)
    with _CACHE_LOCK:
        if (guardado := _CACHE.get(str(carpeta))) and guardado[0] == sello:
            return guardado[1]
    try:
        informe = InformeAuditoria.model_validate_json(ruta.read_bytes())
    except ValidationError as e:
        raise ValueError("informe.json no es válido: vuelve a ejecutar el grafo") from e
    indice = indexar(informe.requisitos)
    try:
        documentos = leer_documentos(carpeta)
    except (ValueError, OSError):  # sin fichas se puede revisar igual
        documentos = []
    ctx = Contexto(informe, indice, [clave(h, indice) for h in informe.hallazgos], documentos, familias(documentos),
                   semaforos(informe.salud, documentos))
    with _CACHE_LOCK:
        _CACHE[str(carpeta)] = (sello, ctx)
    return ctx


def decisiones(carpeta) -> tuple[dict[str, Decision], str | None]:
    """Decisiones guardadas y, si `revision.json` está dañado, el aviso (las lecturas siguen sin decisiones)."""
    try:
        return leer(carpeta), None
    except ValueError as e:
        return {}, str(e)


def aplicados(ctx: Contexto, dec: dict[str, Decision]) -> list[Hallazgo]:
    return [aplicar(h, dec.get(k)) for h, k in zip(ctx.informe.hallazgos, ctx.claves)]


def _salud(ctx: Contexto, codigo: str | None) -> dict | None:
    s = ctx.salud.get(codigo or "")
    return None if s is None else {"estado": s.estado, "motivos": s.motivos, "confianza_ocr": s.confianza_ocr}


def _plano(texto: str | None) -> str:
    """Para buscar sin distinguir mayúsculas ni tildes."""
    t = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in t if not unicodedata.combining(c)).casefold()


def _resumen_hallazgo(ctx: Contexto, h: Hallazgo, k: str, en_csv: bool) -> dict:
    documento, ubicacion, _ = donde(h, ctx.indice)
    salud = ctx.salud.get(documento or "")
    return {"id": h.id, "clave": k, "documento": documento, "familia": ctx.familias.get(documento, SIN_FAMILIA),
            "ubicacion": ubicacion, "tipo": h.tipo.value, "veredicto": h.veredicto.value,
            "clausula": clausula_principal(h), "origen": h.origen, "confianza": h.confianza,
            "justificacion": h.justificacion,
            "salud": salud.estado if salud else None, "estado_revision": h.revision_humana, "en_csv": en_csv}


# ---------------------------------------------------------------- Lectura


def resumen(carpeta) -> dict:
    ctx = contexto(carpeta)
    dec, aviso = decisiones(carpeta)
    hs = aplicados(ctx, dec)
    codigos, sin_auditar = lote(ctx.informe, ctx.documentos)
    salud = Counter(s.estado for s in ctx.salud.values())
    por_revisar = [h for h, o in zip(hs, ctx.informe.hallazgos) if o.veredicto != Veredicto.CUMPLE]
    r = {"ejecucion": ctx.informe.sha256_documento, "hallazgos": len(hs),
         "por_veredicto": dict(Counter(h.veredicto.value for h in hs)),
         "por_tipo": dict(Counter(h.tipo.value for h in hs if h.veredicto != Veredicto.CUMPLE)),
         "por_familia": dict(Counter(ctx.familias.get(donde(h, ctx.indice)[0], SIN_FAMILIA) for h in hs
                                     if h.veredicto != Veredicto.CUMPLE)),
         "por_origen": dict(Counter(h.origen for h in hs if h.veredicto != Veredicto.CUMPLE)),
         "revision": {e: sum(h.revision_humana == e for h in por_revisar) for e in ESTADOS_REVISION},
         "documentos": len(codigos), "sin_auditar": sin_auditar,
         "salud": {e: salud.get(e, 0) for e in SALUDES} if ctx.salud else None,
         "clausulas_sin_cubrir": ctx.informe.clausulas_sin_cubrir,
         "filas_csv": {"todo": len(elegir(hs, ctx.informe.requisitos)),
                       "aprobados": len(elegir(hs, ctx.informe.requisitos, solo_aprobado=True))}}
    if aviso:
        r["aviso"] = aviso
    return r


def _filtros(params: dict[str, list[str]]) -> tuple[dict[str, set[str]], str, int, int | None]:
    """Valida los parámetros de `GET /api/hallazgos`. ValueError (400) con el primero que no vale."""
    conocidos = {*CERRADOS, *ABIERTOS, "texto", "limite", "desde"}
    if desconocidos := sorted(set(params) - conocidos):
        raise ValueError(f"Filtro desconocido: {desconocidos[0]}")
    filtros: dict[str, set[str]] = {}
    for campo in (*CERRADOS, *ABIERTOS):
        valores = {v for v in params.get(campo, []) if v != ""}
        if campo in CERRADOS and (malos := sorted(valores - set(CERRADOS[campo]))):
            raise ValueError(f"«{malos[0]}» no es un valor de {campo}: {', '.join(CERRADOS[campo])}")
        if valores:
            filtros[campo] = valores
    texto = _plano(" ".join(params.get("texto", [])).strip())

    def entero(nombre: str, minimo: int, maximo: int | None) -> int | None:
        v = (params.get(nombre) or [None])[-1]
        if v in (None, ""):
            return None
        if not v.isdigit() or int(v) < minimo or (maximo is not None and int(v) > maximo):
            raise ValueError(f"«{nombre}» tiene que ser un número entre {minimo} y {maximo or 'el total'}")
        return int(v)

    return filtros, texto, entero("desde", 0, None) or 0, entero("limite", 1, LIMITE_MAX)


def hallazgos(carpeta, params: dict[str, list[str]]) -> dict:
    filtros, texto, desde, limite = _filtros(params)
    ctx = contexto(carpeta)
    dec, aviso = decisiones(carpeta)
    hs = aplicados(ctx, dec)
    en_csv = elegir(hs, ctx.informe.requisitos)
    lista = []
    for n, (h, k) in enumerate(zip(hs, ctx.claves)):
        f = _resumen_hallazgo(ctx, h, k, n in en_csv)
        if "veredicto" not in filtros and f["veredicto"] == Veredicto.CUMPLE.value:
            continue  # como la página: «Cumple» no es un aviso salvo que se pida
        if any(f[campo] not in elegidos for campo, elegidos in filtros.items()):
            continue
        if texto and texto not in _plano(" ".join(str(x or "") for x in
                                                  (f["documento"], f["ubicacion"], f["justificacion"], h.texto_resaltado))):
            continue
        lista.append(f)
    pagina = lista[desde:] if limite is None else lista[desde:desde + limite]
    r = {"total": len(lista), "desde": desde, "limite": limite, "hallazgos": pagina}
    if aviso:
        r["aviso"] = aviso
    return r


def _buscar(ctx: Contexto, id_: str, documento: str | None) -> int:
    """Posición del hallazgo. 400 sin documento; 409 si el id no existe o es de otro documento («recarga»)."""
    if not documento:
        raise ValueError("Falta el documento del aviso (?documento=)")
    for n, h in enumerate(ctx.informe.hallazgos):
        if h.id == id_:
            if h.documento and h.documento != documento:
                break
            return n
    raise LookupError("Ese aviso ya no está en informe.json: recarga la página")


def detalle(carpeta, id_: str, documento: str | None) -> dict:
    ctx = contexto(carpeta)
    n = _buscar(ctx, id_, documento)
    dec, aviso = decisiones(carpeta)
    k = ctx.claves[n]
    h = aplicar(ctx.informe.hallazgos[n], dec.get(k))
    hs = aplicados(ctx, dec)
    doc, _, r = donde(h, ctx.indice)
    cruce = [q for q in ctx.informe.requisitos if q.documento in set(h.documentos) and q.id in set(h.requisito_ids)]
    d = dec.get(k)
    campos = h.model_dump(mode="json")
    estado_revision = campos.pop("revision_humana")  # en la API se llama como en la lista (estado_revision)
    out = {**campos, "clave": k, "documento": doc, "ubicacion": donde(h, ctx.indice)[1],
           "clausula": clausula_principal(h), "familia": ctx.familias.get(doc, SIN_FAMILIA),
           "estado_revision": estado_revision,
           "requisito": None if r is None else {"id": r.id, "texto": r.texto, "ubicacion": r.ubicacion,
                                                "pagina": r.pagina, "clausula_declarada": r.clausula_declarada},
           "requisitos_cruce": [{"id": q.id, "documento": q.documento, "texto": q.texto} for q in cruce],
           "salud": _salud(ctx, doc),
           "revision": None if d is None else d.model_dump(mode="json", exclude_none=True),
           "en_csv": n in elegir(hs, ctx.informe.requisitos)}
    if aviso:
        out["aviso"] = aviso
    return out


def documentos(carpeta, params: dict[str, list[str]]) -> dict:
    if desconocidos := sorted(set(params) - {"familia", "salud"}):
        raise ValueError(f"Filtro desconocido: {desconocidos[0]}")
    if malos := sorted({v for v in params.get("salud", []) if v} - set(SALUDES)):
        raise ValueError(f"«{malos[0]}» no es un valor de salud: {', '.join(SALUDES)}")
    ctx = contexto(carpeta)
    codigos, sin_auditar = lote(ctx.informe, ctx.documentos)
    fichas = {d.codigo: d for d in ctx.documentos}
    reqs = Counter(q.documento for q in ctx.informe.requisitos)
    hs = Counter(donde(h, ctx.indice)[0] for h in ctx.informe.hallazgos if h.veredicto != Veredicto.CUMPLE)
    nc = Counter(donde(h, ctx.indice)[0] for h in ctx.informe.hallazgos if h.veredicto == Veredicto.NO_CUMPLE)
    lista = []
    for c in sorted(set(codigos) | set(fichas)):
        f = fichas.get(c)
        salud = _salud(ctx, c)
        fila = {"codigo": c, "titulo": f.titulo if f else None, "version": f.version if f else None,
                "familia": ctx.familias.get(c, SIN_FAMILIA), "escaneado": f.escaneado if f else None,
                "requisitos": reqs.get(c, 0), "hallazgos": hs.get(c, 0), "no_cumple": nc.get(c, 0),
                "auditado": c not in sin_auditar, "salud": salud}
        if (fam := params.get("familia")) and fila["familia"] not in fam:
            continue
        if (sal := [v for v in params.get("salud", []) if v]) and (salud or {}).get("estado") not in sal:
            continue
        lista.append(fila)
    return {"documentos": lista}


def informe_html(carpeta) -> str:
    """El informe HTML regenerado ahora con las decisiones aplicadas (no el `informe.html` del grafo)."""
    ctx = contexto(carpeta)
    dec, _ = decisiones(carpeta)
    return a_html(ctx.informe.model_copy(update={"hallazgos": aplicados(ctx, dec)}))


# ---------------------------------------------------------------- Escritura


def correccion(cuerpo: dict) -> dict[str, str] | None:
    """`correccion` de `POST /api/revision` validada con `Correccion`. Solo con estado «corregido»."""
    c = cuerpo.get("correccion")
    estado = cuerpo.get("estado")
    if c in (None, {}):
        if estado == "corregido":
            raise ValueError("Con «corregido» hay que mandar la corrección")
        return None
    if estado != "corregido":
        raise ValueError("La corrección solo vale con el estado «corregido»")
    if not isinstance(c, dict):
        raise ValueError("La corrección tiene que ser un objeto")
    try:
        valida = Correccion.model_validate(c)
    except ValidationError as e:
        campo = ".".join(str(x) for x in e.errors()[0]["loc"]) or "corrección"
        raise ValueError(f"La corrección no es válida en «{campo}»: tipo, veredicto o cláusula IS.I.OR.2xx / —") from e
    return {k: (v.value if hasattr(v, "value") else v) for k, v in valida if v is not None}


def entregar(carpeta, cuerpo: dict) -> dict:
    """`respuestas_revisado.csv` + `respuestas_entrega_revisado.csv` con las decisiones actuales.

    Nunca toca `respuestas.csv` ni `respuestas_entrega.csv` (salida del grafo). Escribe en una carpeta temporal dentro
    de la de salidas y sustituye los dos de una vez (`os.replace`). 409 si alguno está abierto en otro programa.
    """
    alcance = cuerpo.get("alcance")
    if alcance not in ALCANCES:
        raise ValueError("Alcance no válido: todo o aprobados")
    carpeta = Path(carpeta)
    ctx = contexto(carpeta)
    dec = leer(carpeta)  # dañado → ValueError (400): no se entrega con decisiones perdidas
    hs = aplicados(ctx, dec)
    filas = list(elegir(hs, ctx.informe.requisitos, solo_aprobado=alcance == "aprobados").values())
    tmp = Path(tempfile.mkdtemp(prefix=".veld-entrega-", dir=carpeta))
    try:
        escribir_csv(filas, tmp / REVISADO)  # aquí deja también tmp/respuestas_entrega.csv: lo sustituye el de abajo
        escribir_entrega(filas, tmp / ENTREGA_REVISADO)
        problemas = [f"{REVISADO}: {p}" for p in validar_csv(tmp / REVISADO)]
        problemas += [f"{ENTREGA_REVISADO}: {p}" for p in validar_csv(tmp / ENTREGA_REVISADO)]
        for nombre in (REVISADO, ENTREGA_REVISADO):
            try:
                os.replace(tmp / nombre, carpeta / nombre)
            except PermissionError as e:
                raise PermissionError(f"{nombre} está abierto en otro programa: ciérralo y repite") from e
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"alcance": alcance, "filas": len(filas), "problemas": problemas, "ficheros": [REVISADO, ENTREGA_REVISADO],
            "fecha": datetime.now().astimezone().isoformat(timespec="seconds")}
