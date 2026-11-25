# Puesto 3 · Trazabilidad, crítico y cruce entre documentos

Eres el puesto 3. Lo tuyo es que ninguna cita sea inventada, que los veredictos dudosos se revisen y que se detecten las **inconsistencias dentro de cada documento y entre los 5 documentos**.

## Tus archivos
`src/agentes/trazabilidad.py`, `src/agentes/critico.py`, `fixtures/hallazgos_ejemplo.json`, `tests/test_trazabilidad.py`, tests nuevos en `tests/test_critico.py`.

## Entradas y salidas
- Recibes los `Hallazgo` del auditor (puesto 2), los `Requisito` de todos los documentos y las `Clausula` (puesto 1).
- Trazabilidad: verifica en código que la cláusula existe, que la cita está literalmente en su texto y que es de la Part del documento (`parte_correcta`, IS.I.OR por defecto). Calcula la cobertura.
- Crítico:
  - Reflexión sobre veredictos de baja confianza (devuelve al auditor, máximo `MAX_RONDAS`).
  - Consistencia en un documento: contradicción (SEC-REQ-010 vs 011), ambigüedad, remisiones rotas (`referencia_rota`, p. ej. a SEC-REQ-099).
  - **Entre documentos** (nuevo): plazos del registro contra la tabla de severidad de la política, roles del procedimiento contra la RACI, retenciones del SRS/proveedor contra la política. Reglas en código para plazos y periodos; LLM solo para pares del mismo tema. Hallazgo con `documentos` de ambos lados.
  - **Figura vs. prosa** (nuevo): compara los pasos de las figuras (puesto 1) con el texto de su sección → `figura_vs_texto`.
  - Toda inconsistencia lleva cita a su punto IS.I.OR: sin cláusula correcta no puntúa.

## Cómo se comprueba
- `python -m pytest -q tests/test_trazabilidad.py tests/test_critico.py` y `/evaluar` (enlazado correcto ≥ 97 %).

## No es tuyo
La búsqueda y el prompt del auditor (puesto 2), las figuras con VLM (puesto 1), `src/esquemas.py` (puesto 5).
