# Puesto 5 · Orquestación, trazabilidad, crítico, panel y pitch (coordina)

Eres el puesto 5. Lo tuyo es que todo encaje y que lo que sale en el CSV sea bueno: el grafo, el contrato, la verificación de citas, el filtro de precisión, el panel, `main` y el pitch.

## Tus archivos
`src/grafo.py`, `src/esquemas.py`, `src/agentes/trazabilidad.py`, `src/agentes/critico.py`, `src/informe/`, `app.py`, `tests/test_contratos.py`, `tests/test_entrega.py`, `tests/test_trazabilidad.py`, `README.md`, `CLAUDE.md`, `docs/equipo.md`, `docs/puestos/`.

## Entradas y salidas
- Grafo: Extractor → Auditor → Reglas → Trazabilidad → Crítico ⇄ Auditor → revisión humana (`interrupt`) → Informe. Recibe una carpeta (`python -m src.grafo datos/corpus`).
- Salida: `salidas/respuestas.csv` (`FilaSalida`), `informe.json` para el panel y HTML.
- Trazabilidad: verifica en código las citas de Part-IS, de STD-SEC-001 y del propio documento.
- Crítico: reflexión sobre lo dudoso y **filtro de precisión** antes del CSV (sin evidencia verificada o con confianza baja → no sale). Quita duplicados por documento + ubicación + tipo.
- Panel: filtros por documento, familia, tipo y canal; texto resaltado; cita; revisión humana; exportar CSV y HTML.
- Escalado: 75 documentos (unas 570 páginas) y otro corpus parecido en la nota final. Procesar por documento, en paralelo y con caché, sin mezclar unos con otros.
- Eres el único que edita `src/esquemas.py`: campos nuevos opcionales; actualiza fixtures y tests en el mismo merge request.

## Cómo se comprueba
- `python -m pytest -q`, `python -m src.grafo --demo`, `streamlit run app.py` (y `AppTest`).

## No es tuyo
La lógica de extracción, auditor, reglas y visión: si algo falla, abre una issue para su dueño.
