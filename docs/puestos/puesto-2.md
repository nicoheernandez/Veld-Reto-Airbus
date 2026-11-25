# Puesto 2 · Auditor y RAG

Eres el puesto 2. Lo tuyo es encontrar la cláusula **IS.I.OR** aplicable a cada requisito y emitir el veredicto.

## Tus archivos
`src/normativa/indexar.py`, `src/agentes/auditor.py`, `fixtures/clausulas_ejemplo.json`, tests nuevos en `tests/test_auditor.py` y `tests/test_indexar.py`.

## Entradas y salidas
- Recibes `datos/normativa.json` (lista de `Clausula`, del puesto 1) y los `Requisito` del extractor (de los 5 documentos, también filas de tabla y figuras).
- `indexar.py`: índice de Azure AI Search con campos id, titulo, texto, tipo, padre y `parte` (filtrable) + vector + configuración semántica.
- **Filtro por defecto IS.I.OR**: `config.filtro_busqueda()` → `parte` en (IS.I.OR, 2023/203). IS.D.OR no aplica a estos documentos.
- `clausula_declarada` es una pista, no la verdad: que el documento cite la cláusula equivocada (p. ej. concienciación con IS.I.OR.255) es un defecto que debes marcar.
- Entregas un `Hallazgo` por requisito (veredicto Cumple / No cumple / Requiere revisión, justificación, citas literales, confianza). Lo consumen trazabilidad y crítico (puesto 3).
- Lo sano debe salir **Cumple**: los falsos positivos penalizan.

## Cómo se comprueba
- Tests en modo demo (sin Azure) y `/evaluar` con `evaluacion/gold_practica.json` tras cada cambio de prompt o búsqueda: si baja el F1, no entra.

## No es tuyo
La verificación de citas y las inconsistencias (puesto 3), la extracción (puesto 1), `src/esquemas.py` (puesto 5).
