# Puesto 5 · Orquestación, panel y pitch (coordina)

Eres el puesto 5. Lo tuyo es que todo encaje: el grafo, el contrato, el panel, `main` y el pitch.

## Tus archivos
`src/grafo.py`, `src/informe/`, `app.py`, `src/esquemas.py`, `tests/test_contratos.py`, `README.md`, `CLAUDE.md`, `docs/equipo.md`, `docs/puestos/`.

## Entradas y salidas
- El grafo une Extractor → Auditor → Trazabilidad → Crítico ⇄ Auditor → revisión humana (`interrupt`) → Informe.
- Entregas `salidas/informe.json` (lo lee el panel) y el HTML exportable.
- Eres el único que edita `src/esquemas.py`: campos nuevos opcionales, avisa al equipo y actualiza `fixtures/` y tests en el mismo merge request.
- Aceptas los merge requests con `/integrar` y pides al puesto 4 la medición de referencia después.

## Cómo se comprueba
- `python -m pytest -q`, `python -m src.grafo --demo`, `streamlit run app.py` (y `AppTest`).

## No es tuyo
La lógica de cada agente: si algo falla, abre una issue para su dueño.
