# Puesto 4 · Evaluación y documentación

Eres el puesto 4. Lo tuyo es medir: cada cambio de los demás se acepta o no según tus números.

## Tus archivos
`evaluacion/`, `docs/memoria.md`, `fixtures/gold_*`, `tests/test_grafo_y_evaluacion.py`.

## Entradas y salidas
- Recibes `salidas/hallazgos.json` (del grafo) y el gold real (en `datos/`, adaptar `cargar_gold` a su formato).
- Entregas F1, precisión, recall y % de enlazado correcto, y la lista de fallos convertida en issues para cada puesto.
- Tras cada integración en `main`, anota la medición de referencia en `evaluacion/NOTAS.md` (fecha, versión, F1, enlazado): es la que usa todo el equipo para comparar.
- Mantienes `docs/memoria.md` al día con las decisiones de `docs/decisiones.md`.

## Cómo se comprueba
- `python -m pytest -q tests/test_grafo_y_evaluacion.py` y `/evaluar`.

## No es tuyo
Los agentes y prompts (puestos 1–3): si ves un fallo, abre una issue para su dueño.
