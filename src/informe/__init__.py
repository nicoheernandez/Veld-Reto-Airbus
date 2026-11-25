"""Informe de auditoría · puesto 5: JSON para el panel y la evaluación, HTML para exportar."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path

from pydantic import TypeAdapter

from src.agentes.comun import punto_norma
from src.config import FIXTURES, SALIDAS
from src.esquemas import Documento, FilaSalida, Hallazgo, InformeAuditoria, Requisito, TipoClausula, Veredicto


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
    """CSV de entrega: una fila por defecto (solo veredicto No cumple y no rechazado por el revisor).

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
    for h in hallazgos:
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
        candidatas.append(((aprobado, h.confianza), fila, identidad(documento, ubicacion, unico, codigos)))
    elegidas, ocupado = [], {}  # ocupado: lo que ya tiene fila en cada documento
    for n, (_, fila, senala) in sorted(enumerate(candidatas), key=lambda x: x[1][0], reverse=True):
        vistos = ocupado.setdefault(fila.documento, set())
        if vistos.isdisjoint(senala):
            vistos |= senala
            elegidas.append((n, fila))
    return [fila for _, fila in sorted(elegidas, key=lambda x: x[0])]


def escribir_csv(filas: list[FilaSalida], ruta) -> Path:
    """Escribe el CSV y devuelve dónde: si está abierto en Excel, Windows no deja sobrescribirlo y va a otro nombre."""
    ruta = Path(ruta)
    try:
        f = open(ruta, "w", encoding="utf-8", errors="replace", newline="")
    except PermissionError:
        ruta = ruta.with_name(f"{ruta.stem}_{datetime.now():%H%M%S}{ruta.suffix}")
        f = open(ruta, "w", encoding="utf-8", errors="replace", newline="")
    with f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS + EXTRA)
        w.writeheader()
        for fila in filas:
            w.writerow(fila.model_dump(mode="json"))
    return ruta


def validar_csv(ruta) -> list[str]:
    """Comprobador de formato antes de entregar (guía §11). Devuelve la lista de problemas; vacía = OK."""
    from src.esquemas import RE_CLAUSULA, TipoHallazgo

    problemas, vistos = [], set()
    try:
        filas = list(csv.DictReader(open(ruta, encoding="utf-8-sig")))
        cabecera = next(csv.reader(open(ruta, encoding="utf-8-sig")))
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


def entregar(estado: dict) -> dict:
    """El CSV de entrega con lo que haya en el estado. No depende del resto del informe."""
    carpeta = carpeta_salida(estado)
    carpeta.mkdir(parents=True, exist_ok=True)
    hallazgos, errores = estado.get("hallazgos", []), []
    filas = a_filas(hallazgos, estado.get("requisitos", []), errores)
    ruta = escribir_csv(filas, carpeta / "respuestas.csv")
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


def generar(estado: dict) -> dict:
    salida = entregar(estado)  # primero el CSV: si el resto falla, la entrega ya está
    carpeta = carpeta_salida(estado)
    rutas = estado.get("documentos") or ([estado["documento"]] if estado.get("documento") else [])
    if not rutas and estado.get("demo"):
        rutas = [str(FIXTURES / "requisitos_ejemplo.json")]
    documentos = sorted({r.documento for r in estado["requisitos"] if r.documento})
    huellas = [sha256(r) for r in rutas]
    inf = InformeAuditoria(
        documento=" · ".join(rutas),
        sha256_documento="".join(huellas) if len(huellas) < 2 else hashlib.sha256("".join(huellas).encode()).hexdigest(),
        documentos=documentos,
        normativa=(estado.get("clausulas") or [None])[0].fuente if estado.get("clausulas") else "desconocida",
        requisitos=estado["requisitos"],
        hallazgos=estado["hallazgos"],
        clausulas_sin_cubrir=estado.get("clausulas_sin_cubrir", []),
    )
    ruta_json, ruta_html = carpeta / "informe.json", carpeta / "informe.html"
    ruta_json.write_text(inf.model_dump_json(indent=2), encoding="utf-8")
    (carpeta / "hallazgos.json").write_text(
        json.dumps([h.model_dump(mode="json") for h in inf.hallazgos], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (carpeta / DOCUMENTOS).write_bytes(_LISTA_DOCUMENTOS.dump_json(estado.get("documentos_info") or [], indent=2))
    ruta_html.write_text(a_html(inf), encoding="utf-8")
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


def a_html(inf: InformeAuditoria) -> str:
    """Informe exportable. Versión mínima: el puesto 5 la mejora en el hackathon."""
    indice = indexar(inf.requisitos)
    filas = []
    for h in inf.hallazgos:
        req = " · ".join([h.documento] * bool(h.documento) + h.requisito_ids)
        texto = escape(" / ".join(r.texto for r in requisitos_de(h, indice)))
        if h.texto_resaltado:
            marca = escape(h.texto_resaltado)
            texto = texto.replace(marca, f"<mark>{marca}</mark>")
        citas = "<br>".join(
            f"<b>{escape(c.clausula_id)}</b> ({c.tipo.value}{', verificada' if c.verificada else ''}): «{escape(c.texto_literal)}»"
            for c in h.citas
        ) or "—"
        filas.append(
            f"<tr><td>{escape(h.id)}</td><td>{escape(req)}</td><td>{escape(h.tipo.value)}</td>"
            f"<td class='v {h.veredicto.name}'>{escape(h.veredicto.value)}</td><td>{texto}</td>"
            f"<td>{escape(h.justificacion)}</td><td>{citas}</td><td>{h.confianza:.2f}</td>"
            f"<td>{escape(h.revision_humana)}</td></tr>"
        )
    cuenta = Counter(h.veredicto.value for h in inf.hallazgos)
    return f"""<!doctype html><html lang="es"><meta charset="utf-8"><title>Informe de auditoría</title>
<style>body{{font-family:system-ui;margin:2rem}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ccc;padding:.4rem;vertical-align:top}}
.CUMPLE{{background:#e6f4ea}}.NO_CUMPLE{{background:#fde8e8}}.REVISAR{{background:#fff4e0}}mark{{background:#ffe08a}}</style>
<h1>Informe de auditoría de cumplimiento</h1>
<p>Documento: {escape(inf.documento)} (SHA-256 {inf.sha256_documento[:16]}…) · Normativa: {escape(inf.normativa)}</p>
<p>Cumple: {cuenta.get('Cumple', 0)} · No cumple: {cuenta.get('No cumple', 0)} · Requiere revisión: {cuenta.get('Requiere revisión', 0)}</p>
<p>Cláusulas sin cubrir: {escape(', '.join(inf.clausulas_sin_cubrir) or 'ninguna')}</p>
<table><tr><th>ID</th><th>Documento y requisitos</th><th>Tipo</th><th>Veredicto</th><th>Texto</th><th>Justificación</th><th>Citas</th><th>Confianza</th><th>Revisión</th></tr>
{''.join(filas)}</table></html>"""
