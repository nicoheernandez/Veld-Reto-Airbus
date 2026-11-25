# Puesto 4 · Evaluación y multimodal (nivel 4)

Eres el puesto 4. Lo tuyo es medir (cada cambio se acepta o no según tus números) y la visión: figuras y escaneados.

## Tus archivos
`evaluacion/`, `src/agentes/figuras.py`, `docs/memoria.md`, `fixtures/clave_ejemplo.json`, `tests/test_grafo_y_evaluacion.py`, tests nuevos en `tests/test_figuras.py`.

## Evaluación
- Copia el kit a `datos/kit/` (`puntuar.py`, `clave_desarrollo.csv`). `python -m evaluacion.evaluar --sin-nucleo` da P, R, F1, % de cláusula correcta, recall por canal/dificultad/familia y la lista de fallos.
- Script para el puesto 1: % de ubicaciones de la clave que aparecen en la extracción.
- Tras cada integración en `main`, anota la referencia en `evaluacion/NOTAS.md` (fecha, versión, F1, cláusula correcta) con y sin núcleo. Convierte los fallos en issues para su dueño.
- Vigila el sobreajuste: mide también sobre familias sin clave (los 56 documentos restantes) mirando cuántos hallazgos salen y si tienen sentido.

## Multimodal
- `figuras.py` (plan en el docstring): diagramas → pasos y conexiones → comparación con la prosa o el requisito. Patrones de la clave: conexión directa sin DMZ/cortafuegos, paso omitido (aprobación, recuperación, autenticación mutua), flujo sin protección.
- Escaneados (declaraciones, auditorías, actas): coordina con el puesto 1 el OCR.

## No es tuyo
Los agentes y reglas (1–3): si ves un fallo, abre una issue para su dueño.
