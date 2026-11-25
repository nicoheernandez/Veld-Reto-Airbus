# Puesto 5 · Orquestación, panel y pitch (coordina)

Eres el puesto 5. Lo tuyo es que todo encaje: el grafo, el contrato, el panel, `main` y el pitch.

## Tus archivos
`src/grafo.py`, `src/informe/`, `app.py`, `src/esquemas.py`, `tests/test_contratos.py`, `tests/test_entrega.py`, `README.md`, `CLAUDE.md`, `docs/equipo.md`, `docs/puestos/`.

## Entradas y salidas
- El grafo une Extractor → Auditor → Trazabilidad → Crítico ⇄ Auditor → revisión humana (`interrupt`) → Informe, y recibe **los 5 documentos a la vez** (`documentos`) con `parte` = IS.I.OR por defecto.
- Entregas `salidas/informe.json` (lo lee el panel), el HTML exportable y **`salidas/entrega.json`** en el formato oficial (`FilaSalida`: requisito_id | veredicto | clausula | justificacion). `informe.a_filas` ya lo genera.
- Panel: añadir filtro por documento, vista de hallazgos entre documentos y figuras/tablas de origen.
- Eres el único que edita `src/esquemas.py`: campos nuevos opcionales, avisa al equipo y actualiza `fixtures/` y tests en el mismo merge request.
- Aceptas los merge requests con `/integrar` y pides al puesto 4 la medición de referencia después.
- Pitch: enseñar la curva de F1 del `registro.jsonl` y un ejemplo de tabla, figura y cruce entre documentos.

## Cómo se comprueba
- `python -m pytest -q`, `python -m src.grafo --demo`, `streamlit run app.py` (y `AppTest`).

## No es tuyo
La lógica de cada agente: si algo falla, abre una issue para su dueño.
