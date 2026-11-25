"""Panel de auditoría · puesto 5.

Muestra el informe de salidas/informe.json: totales, filtros por estado, tipo y
regla, texto resaltado, citas, revisión humana y exportación a HTML.
Ejecutar: streamlit run app.py   (antes: python -m src.grafo --demo)
"""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from src.config import SALIDAS
from src.esquemas import InformeAuditoria
from src.informe import a_html, indexar, requisitos_de

st.set_page_config(page_title="Auditoría de cumplimiento · Part-IS", layout="wide")
st.title("Auditoría de cumplimiento normativo")

ruta = SALIDAS / "informe.json"
if not ruta.exists():
    st.info("No hay informe todavía. Ejecuta `python -m src.grafo --demo` y recarga.")
    st.stop()

informe = InformeAuditoria.model_validate_json(ruta.read_text(encoding="utf-8"))
indice = indexar(informe.requisitos)  # por (documento, id): los IDs se repiten entre documentos
st.caption(f"Documento: {informe.documento} · SHA-256 {informe.sha256_documento[:16]}… · Normativa: {informe.normativa}")

# Totales
cuenta = pd.Series([h.veredicto.value for h in informe.hallazgos]).value_counts()
c1, c2, c3, c4 = st.columns(4)
c1.metric("Cumple", int(cuenta.get("Cumple", 0)))
c2.metric("No cumple", int(cuenta.get("No cumple", 0)))
c3.metric("Requiere revisión", int(cuenta.get("Requiere revisión", 0)))
c4.metric("Cláusulas sin cubrir", len(informe.clausulas_sin_cubrir))

# Filtros
reglas = sorted({c.clausula_id for h in informe.hallazgos for c in h.citas})
f1, f2, f3 = st.columns(3)
estados = f1.multiselect("Veredicto", ["Cumple", "No cumple", "Requiere revisión"], default=["No cumple", "Requiere revisión"])
tipos = f2.multiselect("Tipo", sorted({h.tipo.value for h in informe.hallazgos}))
regla = f3.selectbox("Regla", ["Todas"] + reglas)

visibles = [
    h for h in informe.hallazgos
    if h.veredicto.value in estados
    and (not tipos or h.tipo.value in tipos)
    and (regla == "Todas" or regla in {c.clausula_id for c in h.citas})
]

st.dataframe(
    pd.DataFrame([{
        "ID": h.id, "Documento": h.documento or "", "Ubicación": h.ubicacion or ", ".join(h.requisito_ids),
        "Tipo": h.tipo.value, "Origen": h.origen,
        "Veredicto": h.veredicto.value, "Regla": ", ".join(c.clausula_id for c in h.citas) or "—",
        "Justificación": h.justificacion, "Confianza": round(h.confianza, 2), "Revisión": h.revision_humana,
    } for h in visibles]),
    width="stretch", hide_index=True,
)

# Detalle y revisión humana
st.subheader("Detalle y revisión")
decisiones = {}
for h in visibles:
    with st.expander(f"{h.id} · {', '.join(h.requisito_ids)} · {h.veredicto.value}"):
        texto = " / ".join(r.texto for r in requisitos_de(h, indice))
        if h.texto_resaltado and h.texto_resaltado in texto:
            texto = texto.replace(h.texto_resaltado, f":orange-background[{h.texto_resaltado}]")
        st.markdown(f"**Requisito:** {texto}")
        st.markdown(f"**Justificación:** {h.justificacion}")
        for c in h.citas:
            marca = "verificada" if c.verificada else "SIN VERIFICAR"
            st.markdown(f"**{c.clausula_id}** ({c.tipo.value}, {marca}): «{c.texto_literal}»")
        if h.recomendacion:
            st.markdown(f"**Recomendación:** {h.recomendacion}")
        if h.traza:
            st.caption(" → ".join(h.traza))
        decisiones[h.id] = st.radio(
            "Decisión del revisor", ["aprobado", "rechazado", "corregido", "pendiente"],
            index=["aprobado", "rechazado", "corregido", "pendiente"].index(h.revision_humana),
            key=f"rev-{h.id}", horizontal=True,
        )

if st.button("Guardar revisión"):
    (SALIDAS / "revision.json").write_text(json.dumps(decisiones, indent=2), encoding="utf-8")
    st.success("Revisión guardada en salidas/revision.json")

st.download_button("Exportar informe (HTML)", a_html(informe), file_name="informe_auditoria.html", mime="text/html")
