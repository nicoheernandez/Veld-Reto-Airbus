---
paths:
  - "app.py"
  - "src/informe/**"
---
- El panel solo lee `salidas/informe.json`; no llama a los agentes ni a Azure directamente.
- También lee `documentos_info.json` (familias y documentos sin auditar) y `revision.json` (decisiones del revisor, que escribe él), y regenera `respuestas.csv`.
- Lo que pide Airbus y no puede faltar: totales por veredicto, filtros por estado y por regla, texto que incumple resaltado, enlace o texto de la cláusula citada, revisión humana y exportación a HTML.
- Comprueba cambios con `streamlit.testing.v1.AppTest` (sin abrir navegador) además de mirarlo.
