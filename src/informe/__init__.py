"""Informe de auditoría · puesto 5: JSON para el panel y la evaluación, HTML para exportar."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from html import escape

from src.agentes.comun import punto_norma
from src.config import FIXTURES, SALIDAS
from src.esquemas import FilaSalida, Hallazgo, InformeAuditoria, Requisito, TipoClausula, Veredicto

_GRAVEDAD = {Veredicto.NO_CUMPLE: 0, Veredicto.REVISAR: 1, Veredicto.CUMPLE: 2}


def sha256(ruta) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 16), b""):
            h.update(bloque)
    return h.hexdigest()


def clausula_principal(h: Hallazgo) -> str | None:
    """Punto IS.I.OR que fundamenta el hallazgo: la 1.ª cita de norma verificada; si no, la 1.ª de norma; si no, el padre del AMC/GM."""
    normas = [c for c in h.citas if c.tipo == TipoClausula.NORMA]
    for grupo in ([c for c in normas if c.verificada], normas, h.citas):
        for c in grupo:
            if punto := punto_norma(c.clausula_id):
                return punto
    return None


def a_filas(hallazgos: list[Hallazgo], requisitos: list[Requisito]) -> list[FilaSalida]:
    """Formato de entrega oficial: una fila por requisito (y por cláusula incumplida si hay varias).

    - Un hallazgo con varios requisitos (contradicción) da una fila a cada uno.
    - Por requisito manda el veredicto más grave (No cumple > Requiere revisión > Cumple).
    - Un requisito que nadie auditó sale como Requiere revisión (nunca se omite).
    """
    doc = {r.id: r.documento for r in requisitos}
    por_req: dict[str, list[Hallazgo]] = {}
    for h in hallazgos:
        for rid in h.requisito_ids:
            por_req.setdefault(rid, []).append(h)
    filas = []
    for rid in list(dict.fromkeys([r.id for r in requisitos] + list(por_req))):
        hs = sorted(por_req.get(rid, []), key=lambda h: (_GRAVEDAD[h.veredicto], -h.confianza))
        if not hs:
            filas.append(FilaSalida(requisito_id=rid, veredicto=Veredicto.REVISAR, clausula=None,
                                    justificacion="Sin auditar", documento=doc.get(rid)))
            continue
        peor = hs[0].veredicto
        vistos = set()
        for h in (x for x in hs if x.veredicto == peor):
            clausula = clausula_principal(h)
            if clausula in vistos:
                continue
            vistos.add(clausula)
            filas.append(FilaSalida(requisito_id=rid, veredicto=peor, clausula=clausula,
                                    justificacion=h.justificacion, documento=doc.get(rid)))
            if peor != Veredicto.NO_CUMPLE:
                break
    return filas


def generar(estado: dict) -> dict:
    rutas = estado.get("documentos") or ([estado["documento"]] if estado.get("documento") else [])
    rutas = rutas or [str(FIXTURES / "requisitos_ejemplo.json")]
    documentos = sorted({r.documento for r in estado["requisitos"] if r.documento})
    inf = InformeAuditoria(
        documento=" · ".join(rutas),
        sha256_documento=sha256(rutas[0]) if len(rutas) == 1 else hashlib.sha256(
            "".join(sha256(r) for r in rutas).encode()).hexdigest(),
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
    (SALIDAS / "entrega.json").write_text(
        json.dumps([f.model_dump(mode="json") for f in filas], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    ruta_html = SALIDAS / "informe.html"
    ruta_html.write_text(a_html(inf), encoding="utf-8")
    resumen = dict(Counter(h.veredicto.value for h in inf.hallazgos))
    return {"json": str(SALIDAS / "informe.json"), "html": str(ruta_html), "entrega": str(SALIDAS / "entrega.json"),
            "resumen": resumen}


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
<p>Cumple: {cuenta.get('Cumple', 0)} · No cumple: {cuenta.get('No cumple', 0)} · Requiere revisión: {cuenta.get('Requiere revisión', 0)}</p>
<p>Cláusulas sin cubrir: {escape(', '.join(inf.clausulas_sin_cubrir) or 'ninguna')}</p>
<table><tr><th>ID</th><th>Requisitos</th><th>Tipo</th><th>Veredicto</th><th>Texto</th><th>Justificación</th><th>Citas</th><th>Confianza</th><th>Revisión</th></tr>
{''.join(filas)}</table></html>"""
