"""Informe de auditoría · puesto 5: JSON para el panel y la evaluación, HTML para exportar."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from html import escape

from src.agentes.comun import punto_norma
from src.config import FIXTURES, SALIDAS
from src.esquemas import FilaSalida, Hallazgo, InformeAuditoria, Requisito, TipoClausula, Veredicto


def sha256(ruta) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 16), b""):
            h.update(bloque)
    return h.hexdigest()


COLUMNAS = ["documento", "ubicacion", "tipo", "clausula", "justificacion"]  # obligatorias y en este orden
EXTRA = ["confianza", "pagina", "evidencia"]  # opcionales, al final (la guía lo permite)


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


def a_filas(hallazgos: list[Hallazgo], requisitos: list[Requisito]) -> list[FilaSalida]:
    """CSV de entrega: una fila por defecto (solo veredicto No cumple y no rechazado por el revisor).

    - documento y ubicación salen del hallazgo o, si faltan, de su primer requisito.
    - Se quita lo repetido (mismo documento, ubicación y tipo), quedándose con el de más confianza:
      puntuar.py empareja cada defecto una sola vez y lo que sobra cuenta como falso positivo.
    """
    indice = indexar(requisitos)
    mejores: dict[tuple, tuple[float, FilaSalida]] = {}
    for h in hallazgos:
        if h.veredicto != Veredicto.NO_CUMPLE or h.revision_humana == "rechazado":
            continue
        r = indice.get((h.documento, h.requisito_ids[0]))
        documento = h.documento or (r.documento if r else None) or ""
        ubicacion = h.ubicacion or (r.ubicacion or r.id if r else h.requisito_ids[0])
        fila = FilaSalida(documento=documento, ubicacion=ubicacion, tipo=h.tipo,
                          clausula=clausula_principal(h), justificacion=h.justificacion,
                          confianza=round(h.confianza, 2), pagina=r.pagina if r else None,
                          evidencia=h.citas[0].texto_literal if h.citas else None)
        k = (documento, ubicacion, h.tipo)
        if k not in mejores or h.confianza > mejores[k][0]:
            mejores[k] = (h.confianza, fila)
    return [f for _, f in mejores.values()]


def escribir_csv(filas: list[FilaSalida], ruta) -> None:
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS + EXTRA)
        w.writeheader()
        for fila in filas:
            w.writerow(fila.model_dump(mode="json"))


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


def generar(estado: dict) -> dict:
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
    SALIDAS.mkdir(exist_ok=True)
    (SALIDAS / "informe.json").write_text(inf.model_dump_json(indent=2), encoding="utf-8")
    (SALIDAS / "hallazgos.json").write_text(
        json.dumps([h.model_dump(mode="json") for h in inf.hallazgos], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    filas = a_filas(inf.hallazgos, inf.requisitos)
    escribir_csv(filas, SALIDAS / "respuestas.csv")
    ruta_html = SALIDAS / "informe.html"
    ruta_html.write_text(a_html(inf), encoding="utf-8")
    resumen = dict(Counter(h.veredicto.value for h in inf.hallazgos))
    return {"json": str(SALIDAS / "informe.json"), "html": str(ruta_html), "entrega": str(SALIDAS / "respuestas.csv"),
            "resumen": resumen}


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
