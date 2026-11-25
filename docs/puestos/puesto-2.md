# Puesto 2 · Auditor y RAG

Eres el puesto 2. Lo tuyo es encontrar las cláusulas aplicables a cada requisito y emitir el veredicto.

## Tus archivos
`src/normativa/indexar.py` (pendiente de confirmar con el puesto 1), `src/agentes/auditor.py`, `fixtures/clausulas_ejemplo.json`, tests nuevos en `tests/test_auditor.py` y `tests/test_indexar.py`.

## Entradas y salidas
- Recibes `datos/normativa.json` (lista de `Clausula`, del puesto 1) y los `Requisito` del extractor.
- `indexar.py`: índice de Azure AI Search con campos id, titulo, texto, tipo, padre y `parte` (filtrable) + vector + configuración semántica.
- Filtro por documento (ver `src/normativa/NOTAS.md`): IS.I.OR → `parte` en (IS.I.OR, 2023/203); IS.D.OR → (IS.D.OR, 2022/1645).
- Entregas un `Hallazgo` por requisito con veredicto, justificación, citas literales y confianza. Lo consumen trazabilidad y crítico (puesto 3).

## Cómo se comprueba
- Tests en modo demo (sin Azure) y `/evaluar` tras cada cambio de prompt o búsqueda: si baja el F1, no entra.

## No es tuyo
La verificación de citas (puesto 3), `src/esquemas.py` (puesto 5).
