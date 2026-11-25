# Equipo y dueños de cada carpeta

El dueño responde de que su parte funcione y revisa los merge requests que la tocan. Cualquiera puede ayudar en cualquier carpeta desde su propia rama, avisando al dueño. Detalle de cada puesto (tareas, entradas, salidas, fixtures): `docs/puestos/`.

| Puesto | Persona | Archivos de los que es dueño |
| --- | --- | --- |
| 1 · Lectura de documentos (PDF, tablas, OCR, STD-SEC-001, LISTA-DOC) | | `src/agentes/extractor.py`, `src/normativa/` (salvo `indexar.py`), `fixtures/requisitos_ejemplo.json`, `fixtures/documentos_ejemplo.json`, `fixtures/parametros_ejemplo.json`, `fixtures/normativa_extracto.xml`, `tests/test_normativa.py` |
| 2 · Auditor y RAG | | `src/normativa/indexar.py`, `src/agentes/auditor.py`, `fixtures/clausulas_ejemplo.json`, `fixtures/hallazgos_ejemplo.json` |
| 3 · Reglas en código y registros | | `src/agentes/reglas.py`, `tests/test_reglas.py` |
| 4 · Evaluación y multimodal | | `evaluacion/`, `src/agentes/figuras.py`, `docs/memoria.md`, `fixtures/clave_ejemplo.json`, `tests/test_grafo_y_evaluacion.py` |
| 5 · Orquestación, trazabilidad, crítico, panel y pitch (coordina) | | `src/grafo.py`, `src/esquemas.py`, `src/agentes/trazabilidad.py`, `src/agentes/critico.py`, `src/informe/`, `app.py`, `tests/test_contratos.py`, `tests/test_entrega.py`, `tests/test_trazabilidad.py`, `README.md`, `CLAUDE.md` |

**Compartidos (sin dueño, solo se añaden líneas):** `requirements.txt`, `src/config.py`, `src/agentes/comun.py`, `.claude/`, `docs/decisiones.md`, `docs/preguntas-mentor.md`.

## Dependencias (quién espera a quién)
- 1 → 2, 3: `Requisito` con ubicación exacta y filas de tabla con `columnas`; `Parametro` de STD-SEC-001. Mientras, todos trabajan con `fixtures/`.
- 1 → 4: imágenes de figuras con su página y pie; texto OCR de escaneados.
- 2, 3, 4 → 5: `Hallazgo` con documento, ubicación, tipo, cláusula y cita.
- 4 → todos: el kit en `datos/kit/` y la medición de referencia. Es lo primero (10 minutos).
- 5 → todos: el contrato (`esquemas.py`) y el CSV.

Orden por niveles del enunciado: nivel 1 (9 PDF) funcionando de punta a punta antes de pasar al 2, 3 y 4.
