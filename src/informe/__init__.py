"""Entrega e informe · puesto 5: CSV oficial, JSON para el panel y HTML para exportar (html.py)."""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import re
import threading
import time
import unicodedata
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from pydantic import TypeAdapter

from src.agentes.comun import punto_norma
from src.config import FIXTURES, SALIDAS
from src.esquemas import Documento, FilaSalida, Hallazgo, InformeAuditoria, Requisito, TipoClausula, Veredicto
from src.rutas import ruta_publica
from src.seguridad.csv_seguro import COLUMNAS_TEXTO, sanear_celda, sanear_fila


def sha256(ruta) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 16), b""):
            h.update(bloque)
    return h.hexdigest()


COLUMNAS = ["documento", "ubicacion", "tipo", "clausula", "justificacion"]  # obligatorias y en este orden
EXTRA = ["confianza", "pagina", "evidencia"]  # opcionales, al final (la guía lo permite)
APROBADOS = ("aprobado", "corregido")  # lo que un humano ha dado por bueno
SIN_FAMILIA = "Sin familia"


def indexar(requisitos: list[Requisito]) -> dict[tuple[str | None, str], Requisito]:
    """Requisitos por (documento, id): con 75 PDF los IDs se repiten entre documentos («§3», «R-01», «Tabla 1»).

    La clave (None, id) solo existe si el ID es de un único documento: sirve a los hallazgos que no dicen el suyo.
    """
    indice, documentos = {}, {}
    for r in requisitos:
        indice.setdefault((r.documento, r.id), r)
        documentos.setdefault(r.id, set()).add(r.documento)
    for r in requisitos:
        if len(documentos[r.id]) == 1:
            indice.setdefault((None, r.id), r)
    return indice


def requisitos_de(h: Hallazgo, indice: dict[tuple[str | None, str], Requisito]) -> list[Requisito]:
    """Requisitos del hallazgo: los de su documento y, en los cruces, los de los demás documentos implicados."""
    documentos = (h.documento, *h.documentos)
    encontrados = (next((indice[d, i] for d in documentos if (d, i) in indice), None) for i in h.requisito_ids)
    return [r for r in encontrados if r]


def donde(h: Hallazgo, indice: dict[tuple[str | None, str], Requisito]) -> tuple[str, str, Requisito | None]:
    """Documento y ubicación del CSV, y el primer requisito: de él sale lo que el hallazgo no dice."""
    r = indice.get((h.documento, h.requisito_ids[0]))
    documento = h.documento or (r.documento if r else None) or ""
    ubicacion = h.ubicacion or (r.ubicacion or r.id if r else h.requisito_ids[0])
    return documento.strip(), ubicacion.strip(), r


def clausula_principal(h: Hallazgo) -> str:
    """Cláusula del CSV: la que fija el hallazgo; si no, el punto IS.I.OR de la 1.ª cita de norma verificada; si no, '—'."""
    if h.clausula:
        return h.clausula
    normas = [c for c in h.citas if c.tipo in (TipoClausula.NORMA, TipoClausula.AMC, TipoClausula.GM)]
    for grupo in ([c for c in normas if c.verificada], normas):
        for c in grupo:
            if punto := punto_norma(c.clausula_id):
                return punto
    return "—"


# Identificadores que puede llevar una ubicación, sobre texto ya normalizado (mayúsculas)
RE_ID_GENERICO = re.compile(
    r"\bIS\.I\.OR\.\d{3}(?:\([A-Z0-9]+\))*"  # fila de una matriz de cumplimiento
    r"|\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d+[A-Z]?\b"  # C2L-SEC-025, VUL-2026-071, H-01-07, R-17
    r"|\b[A-Z]{1,4}\d{2,}\b"  # cuentas: u1005
)


def normalizar(texto: str) -> str:
    """Para comparar ubicaciones sin depender de guiones raros, espacios, mayúsculas ni puntuación final."""
    texto = re.sub(r"[‐-―−]", "-", unicodedata.normalize("NFKC", texto))
    return re.sub(r"\s+", " ", re.sub(r"§\s+", "§", texto)).strip(" .,;:").upper()


def identidad(documento: str, ubicacion: str, r: Requisito | None, codigos: set[str]) -> set[str]:
    """Qué señala un hallazgo dentro de su documento: dos que comparten algo son el mismo defecto.

    Manda el requisito si la ubicación habla de él; si no, los identificadores de la ubicación; si no tiene,
    la figura o la ubicación entera. `r` solo llega si su ID es único en el documento. Los códigos de documento
    («véase REG-FOR-2026») no identifican una fila si hay otra cosa.
    """
    ub = normalizar(ubicacion)
    ids = set(RE_ID_GENERICO.findall(ub))
    ids = (ids - codigos) or (ids - {normalizar(documento)})
    propio = normalizar(r.id) if r else ""
    if ids:
        return {propio} if propio in ids else ids
    if propio and (ub == normalizar(r.ubicacion or r.id) or re.search(rf"(?<!\w){re.escape(propio)}(?!\w|\.\d)", ub)):
        return {propio}
    return set(re.findall(r"\bFIGURA \d+", ub)) or {ub}


def a_filas(hallazgos: list[Hallazgo], requisitos: list[Requisito], errores: list[str] | None = None,
            solo_aprobado: bool = False) -> list[FilaSalida]:
    """CSV de entrega: una fila por defecto (ver `elegir`)."""
    return list(elegir(hallazgos, requisitos, errores, solo_aprobado).values())


def elegir(hallazgos: list[Hallazgo], requisitos: list[Requisito], errores: list[str] | None = None,
           solo_aprobado: bool = False) -> dict[int, FilaSalida]:
    """Hallazgos que salen en el CSV (su posición en la lista) y su fila: solo No cumple y no rechazados por el revisor.

    - documento y ubicación salen del hallazgo o, si faltan, de su primer requisito. Sin documento no sale: se
      apunta en `errores`.
    - De los que señalan lo mismo (ver `identidad`), aunque el tipo sea distinto, se queda el que ha aprobado el
      revisor y, si no, el de más confianza: el puntuador empareja cada defecto una sola vez y lo que sobra cuenta
      como falso positivo.
    - `solo_aprobado`: solo lo que un humano ha aprobado o corregido.
    """
    indice = indexar(requisitos)
    veces = Counter((r.documento, r.id) for r in requisitos)
    codigos = {normalizar(d) for d in {r.documento for r in requisitos} | {h.documento for h in hallazgos} if d}
    candidatas = []
    for n, h in enumerate(hallazgos):
        if h.veredicto != Veredicto.NO_CUMPLE or h.revision_humana == "rechazado":
            continue
        aprobado = h.revision_humana in APROBADOS
        if solo_aprobado and not aprobado:
            continue
        documento, ubicacion, r = donde(h, indice)
        if not documento or not ubicacion:
            if errores is not None:
                errores.append(f"{h.id} no sale en el CSV: le falta {'la ubicación' if documento else 'el documento'}")
            continue
        fila = FilaSalida(documento=documento, ubicacion=ubicacion, tipo=h.tipo,
                          clausula=clausula_principal(h), justificacion=h.justificacion,
                          confianza=round(h.confianza, 2), pagina=r.pagina if r else None,
                          evidencia=h.citas[0].texto_literal if h.citas else None)
        unico = r if r and veces[r.documento, r.id] == 1 else None
        candidatas.append(((aprobado, h.confianza), n, fila, identidad(documento, ubicacion, unico, codigos)))
    elegidas, ocupado = {}, {}  # ocupado: lo que ya tiene fila en cada documento
    for _, n, fila, senala in sorted(candidatas, key=lambda c: c[0], reverse=True):
        vistos = ocupado.setdefault(fila.documento, set())
        if vistos.isdisjoint(senala):
            vistos |= senala
            elegidas[n] = fila
    return dict(sorted(elegidas.items()))


ESPERAS_BLOQUEO = (0.1, 0.3)  # segundos: otro programa puede tener el CSV abierto un instante (antivirus, el panel)


def escribir_csv(filas: list[FilaSalida], ruta, parcial: bool = False) -> Path:
    """Escribe el CSV y devuelve dónde.

    Se escribe entero en un temporal que después sustituye al anterior (`os.replace`): si la ejecución muere a mitad,
    queda el anterior completo, nunca uno a medias. Si está abierto en Excel, Windows no deja sustituirlo y va a otro
    nombre. Con `parcial` (el CSV de progreso tras cada etapa) solo sustituye al anterior si pasa `validar_csv`, y si
    está abierto no va a otro nombre (sería uno por etapa): lanza la excepción y se queda el que había.
    """
    ruta = Path(ruta)
    tmp = ruta.with_name(f".{ruta.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", errors="replace", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNAS + EXTRA)
            w.writeheader()
            for fila in filas:  # solo el texto libre se sanea (fórmulas, controles); la clave del puntuador, nunca
                w.writerow(sanear_fila(fila.model_dump(mode="json")))
        if parcial and (problemas := validar_csv(tmp)):
            raise ValueError(f"no es válido ({problemas[0]})")
        escrito = None
        for espera in (*ESPERAS_BLOQUEO, None):
            try:
                os.replace(tmp, ruta)
                escrito = ruta
                break
            except PermissionError:
                if espera is not None:
                    time.sleep(espera)
                elif parcial:
                    raise
        if escrito is None:
            escrito = ruta.with_name(f"{ruta.stem}_{datetime.now():%H%M%S}{ruta.suffix}")
            os.replace(tmp, escrito)
        try:  # el fichero limpio nunca puede romper respuestas.csv ni la ejecución
            escribir_entrega(filas, ruta.parent / ENTREGA)
        except Exception as e:  # noqa: BLE001
            logging.getLogger("auditoria").error("respuestas_entrega: %s: %s", type(e).__name__, e)
        return escrito
    finally:
        tmp.unlink(missing_ok=True)


ENTREGA = "respuestas_entrega.csv"  # el fichero que se entrega: solo las 5 columnas, una línea por fila


def limpiar(valor) -> str:
    """Una celda en una sola línea: saltos de línea, tabuladores y espacios seguidos → un espacio."""
    return re.sub(r"\s+", " ", "" if valor is None else str(valor)).strip()


def escribir_entrega(filas: list[FilaSalida], ruta) -> Path:
    """`respuestas_entrega.csv`: las 5 columnas oficiales, cada fila en una línea, UTF-8 sin BOM y fin de línea «\\n».

    Igual de atómico que `escribir_csv` (temporal + `os.replace`). Si está abierto en otro programa, va a otro nombre
    con la hora (`entrega_limpia` da el más reciente). `respuestas.csv`, que es lo que mide `evaluar`, no cambia.
    """
    ruta = Path(ruta)
    tmp = ruta.with_name(f".{ruta.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", errors="replace", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(COLUMNAS)
            for fila in filas:
                datos = fila.model_dump(mode="json")
                w.writerow([sanear_celda(limpiar(datos.get(c))) if c in COLUMNAS_TEXTO else limpiar(datos.get(c))
                            for c in COLUMNAS])  # solo justificacion se sanea; la clave del puntuador, nunca
        for espera in (*ESPERAS_BLOQUEO, None):
            try:
                os.replace(tmp, ruta)
                return ruta
            except PermissionError:
                if espera is not None:
                    time.sleep(espera)
        ruta = ruta.with_name(f"{ruta.stem}_{datetime.now():%H%M%S}{ruta.suffix}")
        os.replace(tmp, ruta)
        return ruta
    finally:
        tmp.unlink(missing_ok=True)


def entrega_limpia(ruta_csv) -> Path | None:
    """El `respuestas_entrega*.csv` más reciente junto a `ruta_csv` (el que escribió esta ejecución), o None."""
    candidatos = list(Path(ruta_csv).parent.glob(f"{Path(ENTREGA).stem}*.csv"))
    return max(candidatos, key=lambda p: p.stat().st_mtime) if candidatos else None


def validar_csv(ruta) -> list[str]:
    """Comprobador de formato antes de entregar (guía §11). Devuelve la lista de problemas; vacía = OK."""
    from src.esquemas import RE_CLAUSULA, TipoHallazgo

    problemas, vistos = [], set()
    try:
        with open(ruta, encoding="utf-8-sig", newline="") as f:  # cerrado al salir: en Windows, abierto no se sustituye
            filas = list(csv.DictReader(f))
            f.seek(0)
            cabecera = next(csv.reader(f))
    except Exception as e:  # noqa: BLE001 - cualquier fallo de lectura = CSV inválido
        return [f"No se puede leer: {e}"]
    if cabecera[:5] != COLUMNAS:
        problemas.append(f"Cabecera {cabecera[:5]} ≠ {COLUMNAS}")
    tipos = {t.value for t in TipoHallazgo}
    for i, f in enumerate(filas, start=2):
        if not f.get("documento") or not f.get("ubicacion"):
            problemas.append(f"Línea {i}: documento o ubicación vacíos")
        if f.get("tipo") not in tipos:
            problemas.append(f"Línea {i}: tipo «{f.get('tipo')}» no es uno de los cinco")
        c = f.get("clausula", "")
        if c != "—" and not RE_CLAUSULA.fullmatch(c):
            problemas.append(f"Línea {i}: cláusula «{c}» no tiene el formato IS.I.OR.2xx")
        k = (f.get("documento"), f.get("ubicacion"))
        if k in vistos:
            problemas.append(f"Línea {i}: fila repetida {k}")
        vistos.add(k)
    return problemas


def carpeta_salida(estado: dict) -> Path:
    return Path(estado.get("salida") or SALIDAS)


def entregar(estado: dict, parcial: bool = False) -> dict:
    """El CSV de entrega con lo que haya en el estado. No depende del resto del informe.

    `parcial`: el CSV de progreso tras una etapa (ver `escribir_csv`).
    """
    carpeta = carpeta_salida(estado)
    carpeta.mkdir(parents=True, exist_ok=True)
    hallazgos, errores = estado.get("hallazgos", []), []
    filas = a_filas(hallazgos, estado.get("requisitos", []), errores)
    ruta = escribir_csv(filas, carpeta / "respuestas.csv", parcial=parcial)
    if ruta.name != "respuestas.csv":
        errores.append(f"respuestas.csv está abierto en otro programa: la entrega de esta ejecución es {ruta.name}")
    return {"entrega": str(ruta), "filas": len(filas), "errores": errores,
            "resumen": dict(Counter(h.veredicto.value for h in hallazgos))}


def rescatar(estado: dict) -> dict:
    """Última red: el CSV sale aunque el informe falle y, si no se pueden formar las filas, sale vacío."""
    try:
        return entregar(estado)
    except Exception as e:  # noqa: BLE001 - lo que sea, antes que quedarse sin CSV
        vacia = entregar({"salida": estado.get("salida")})
        return {**vacia, "errores": [f"el CSV sale vacío: {type(e).__name__}: {e}", *vacia["errores"]]}


def _publica(ruta: str) -> str:
    """Una ruta para informe.json y documentos_info.json (los sirve Veld): la relativa de la carpeta de trabajo se queda
    como viene; una absoluta o que sale de ella ('../…'), sin nada de la máquina (`ruta_publica`)."""
    return ruta if not os.path.isabs(ruta) and not Path(ruta).as_posix().startswith("..") else ruta_publica(ruta)


def generar(estado: dict) -> dict:
    salida = entregar(estado)  # primero el CSV: si el resto falla, la entrega ya está
    carpeta = carpeta_salida(estado)
    rutas = estado.get("documentos") or ([estado["documento"]] if estado.get("documento") else [])
    if not rutas and estado.get("demo"):
        rutas = [str(FIXTURES / "requisitos_ejemplo.json")]
    documentos = sorted({r.documento for r in estado["requisitos"] if r.documento})
    huellas = [sha256(r) for r in rutas]
    inf = InformeAuditoria(
        documento=" · ".join(_publica(r) for r in rutas),
        sha256_documento="".join(huellas) if len(huellas) < 2 else hashlib.sha256("".join(huellas).encode()).hexdigest(),
        documentos=documentos,
        normativa=(estado.get("clausulas") or [None])[0].fuente if estado.get("clausulas") else "desconocida",
        requisitos=estado["requisitos"],
        hallazgos=estado["hallazgos"],
        clausulas_sin_cubrir=estado.get("clausulas_sin_cubrir", []),
        salud=estado.get("salud") or [],
        descartados=estado.get("descartados") or [],
        avisos_criba=list(dict.fromkeys(a for a in estado.get("avisos") or [] if a.startswith("criba: "))),
    )
    ruta_json, ruta_html = carpeta / "informe.json", carpeta / "informe.html"
    ruta_json.write_text(inf.model_dump_json(indent=2), encoding="utf-8")
    (carpeta / "hallazgos.json").write_text(
        json.dumps([h.model_dump(mode="json") for h in inf.hallazgos], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    # De un PDF dañado solo se sabe el nombre del archivo: con él sale «sin auditar»
    fichas = [*(estado.get("documentos_info") or []),
              *(Documento(codigo=Path(r).stem, ruta=r) for r in estado.get("ilegibles", []))]
    fichas = [d.model_copy(update={"ruta": _publica(d.ruta)}) if d.ruta else d for d in fichas]
    (carpeta / DOCUMENTOS).write_bytes(_LISTA_DOCUMENTOS.dump_json(fichas, indent=2))
    ruta_html.write_text(a_html(inf, fichas), encoding="utf-8", errors="replace")
    return {**salida, "json": str(ruta_json), "html": str(ruta_html)}


DOCUMENTOS = "documentos_info.json"  # cabeceras de los documentos: aparte, para no tocar el contrato del informe
_LISTA_DOCUMENTOS = TypeAdapter(list[Documento])


def leer_documentos(carpeta) -> list[Documento]:
    """Cabeceras que dejó la ejecución (código, familia, versión…); vacío si no las hay."""
    ruta = Path(carpeta) / DOCUMENTOS
    return _LISTA_DOCUMENTOS.validate_json(ruta.read_bytes()) if ruta.exists() else []


def familias(documentos: list[Documento]) -> dict[str, str]:
    """Familia de cada código: la que dice el extractor o, si no la dice, la carpeta de su PDF."""
    return {d.codigo: d.familia or (Path(d.ruta).parent.name if d.ruta else "") or SIN_FAMILIA
            for d in reversed(documentos)}  # código repetido: vale el primero


def lote(inf: InformeAuditoria, documentos: Sequence[Documento]) -> tuple[list[str], list[str]]:
    """Códigos de todos los documentos y, de ellos, los que no se han podido auditar.

    Un documento sin requisitos (un escaneado sin OCR) no tiene hallazgos, pero eso no quiere decir que cumpla.
    """
    con_algo = {x.documento for x in (*inf.requisitos, *inf.hallazgos) if x.documento}
    codigos = {d.codigo for d in documentos} | set(inf.documentos) | con_algo
    return sorted(codigos), sorted(codigos - con_algo)


from src.informe.html import a_html  # noqa: E402 - al final: html.py usa lo de arriba
