# Puesto 2 · Auditor y RAG

Eres el puesto 2. Lo tuyo es el juicio que necesita lenguaje: si un requisito o apartado incumple Part-IS o STD-SEC-001, si le falta cobertura, si su cláusula declarada no le corresponde o si es no verificable.

## Tus archivos
`src/normativa/indexar.py`, `src/agentes/auditor.py`, `fixtures/clausulas_ejemplo.json`, `fixtures/hallazgos_ejemplo.json`, tests nuevos en `tests/test_auditor.py` y `tests/test_indexar.py`.

## Entradas y salidas
- Recibes `datos/normativa.json` y lo de STD-SEC-001 (`Clausula` estandar + `Parametro`, del puesto 1) y los `Requisito`.
- `indexar.py`: índice con Part-IS (filtro IS.I.OR por defecto, `config.filtro_busqueda()`) y STD-SEC-001.
- Entregas `Hallazgo` con veredicto, `tipo` (los 5 del enunciado), `ubicacion`, `clausula` (punto IS.I.OR; '—' si no aplica), justificación en una frase con la evidencia y citas literales.
- Tipos que más te tocan en la clave: No cumple (prosa), Cobertura faltante (falta recuperación, notificación externa, tratamiento…), Trazabilidad incorrecta (cláusula declarada que no corresponde) y No verificable.
- Un documento más exigente que el estándar **no** incumple. Lo numérico (plazos, fechas) no lo decides tú: lo calcula el puesto 3.

## Cómo se comprueba
- Tests en modo demo y `/evaluar --sin-nucleo` tras cada cambio de prompt o búsqueda: si baja el F1, no entra. Nada ajustado a un documento concreto: la nota es sobre otro corpus.

## No es tuyo
Extracción (1), reglas en código (3), figuras (4), verificación de citas y crítico (5), `src/esquemas.py` (5).
