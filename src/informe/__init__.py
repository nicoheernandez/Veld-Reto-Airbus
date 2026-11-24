"""Informe de auditoría · puesto 5: JSON para el panel y la evaluación, HTML para exportar."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from html import escape

from src.config import FIXTURES, SALIDAS
from src.esquemas import InformeAuditoria


def sha256(ruta) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 16), b""):
            h.update(bloque)
    return h.hexdigest()


def generar(estado: dict) -> dict:
    documento = estado.get("documento") or str(FIXTURES / "requisitos_ejemplo.json")
    inf = InformeAuditoria(
        documento=documento,
        sha256_documento=sha256(documento),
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
    ruta_html = SALIDAS / "informe.html"
    ruta_html.write_text(a_html(inf), encoding="utf-8")
    resumen = dict(Counter(h.veredicto.value for h in inf.hallazgos))
    return {"json": str(SALIDAS / "informe.json"), "html": str(ruta_html), "resumen": resumen}


def a_html(inf: InformeAuditoria) -> str:
    """Informe exportable. Versión mínima: el puesto 5 la mejora en el hackathon."""
    textos = {r.id: r.texto for r in inf.requisitos}
    filas = []
    for h in inf.hallazgos:
        req = " · ".join(h.requisito_ids)
        texto = escape(" / ".join(textos.get(r, "") for r in h.requisito_ids))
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
<p>Cumple: {cuenta.get('Cumple', 0)} · No cumple: {cuenta.get('No cumple', 0)} · Revisar: {cuenta.get('Revisar', 0)}</p>
<p>Cláusulas sin cubrir: {escape(', '.join(inf.clausulas_sin_cubrir) or 'ninguna')}</p>
<table><tr><th>ID</th><th>Requisitos</th><th>Tipo</th><th>Veredicto</th><th>Texto</th><th>Justificación</th><th>Citas</th><th>Confianza</th><th>Revisión</th></tr>
{''.join(filas)}</table></html>"""
