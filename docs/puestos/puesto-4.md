# Puesto 4 · Evaluación, gold de práctica y documentación

Eres el puesto 4. Lo tuyo es medir: cada cambio de los demás se acepta o no según tus números.

## Regla de juego limpio
El `GOLD_SET` del jurado llegó por error a los equipos. **No se abre, no se copia y no se sube** (el `.gitignore` lo bloquea). Nuestro gold es el de práctica, hecho leyendo los documentos.

## Tus archivos
`evaluacion/` (incluido `gold_practica.json`), `docs/memoria.md`, `fixtures/gold_*`, `tests/test_grafo_y_evaluacion.py`.

## Entradas y salidas
- Recibes `salidas/entrega.json` (formato oficial, del grafo).
- `evaluar.py` ya puntúa como el jurado: por `requisito_id`, acierto solo con veredicto No cumple **y** el punto IS.I.OR correcto; F1 oficial + F1 de detección (sin cláusula) para separar fallos de detección de fallos de enlace.
- **Gold de práctica** (`evaluacion/gold_practica.json`): hay una semilla de 23 defectos + 9 Cumple. Tu tarea: revisarla y completarla hasta cubrir los 5 documentos (el README dice 17 / 13 / 4 / 4 / 3 defectos), sobre todo **tablas y figuras** (abre los png) y casos **entre documentos**. Cada fila: `requisito_id`, `documento`, `veredicto`, `clausula`, `justificacion`, `origen`, `entre_documentos`. Añade también filas Cumple para medir falsos positivos.
- Script para el puesto 1: % de `requisito_id` del gold que aparecen en la extracción.
- Tras cada integración en `main`, anota la medición de referencia en `evaluacion/NOTAS.md` (fecha, versión, F1, F1 detección, enlazado).
- Mantienes `docs/memoria.md` al día con `docs/decisiones.md`.

## Cómo se comprueba
- `python -m pytest -q tests/test_grafo_y_evaluacion.py` y `/evaluar`.

## No es tuyo
Los agentes y prompts (puestos 1–3): si ves un fallo, abre una issue para su dueño.
