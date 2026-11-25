# Puesto 3 · Trazabilidad y crítico

Eres el puesto 3. Lo tuyo es que ninguna cita sea inventada y que los veredictos dudosos se revisen.

## Tus archivos
`src/agentes/trazabilidad.py`, `src/agentes/critico.py`, `fixtures/hallazgos_ejemplo.json`, `tests/test_trazabilidad.py`, tests nuevos en `tests/test_critico.py`.

## Entradas y salidas
- Recibes los `Hallazgo` del auditor (puesto 2) y las `Clausula` (puesto 1).
- Trazabilidad: verifica en código que la cláusula existe y que la cita está literalmente en su texto (`Cita.verificada`), y calcula la cobertura.
- Crítico: reflexión sobre veredictos de baja confianza (devuelve al auditor, máximo `MAX_RONDAS`) y consistencia (contradicción, ambigüedad, detalle desigual).

## Cómo se comprueba
- `python -m pytest -q tests/test_trazabilidad.py` y `/evaluar` (enlazado correcto ≥ 97 %).

## No es tuyo
La búsqueda y el prompt del auditor (puesto 2), `src/esquemas.py` (puesto 5).
