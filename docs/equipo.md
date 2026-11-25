# Equipo y dueños de cada carpeta

El dueño responde de que su parte funcione y revisa los merge requests que la tocan. Cualquiera puede ayudar en cualquier carpeta desde su propia rama, avisando al dueño. Detalle de cada puesto (tareas, entradas, salidas, fixtures): `docs/puestos/`.

| Puesto | Persona | Archivos de los que es dueño |
| --- | --- | --- |
| 1 · Documentos y extracción (texto, tablas, figuras VLM) | | `src/normativa/cargar.py`, `src/normativa/extracto.py`, `src/agentes/extractor.py`, `src/agentes/figuras.py`, `fixtures/requisitos_ejemplo.json`, `fixtures/normativa_extracto.xml`, `tests/test_normativa.py` |
| 2 · Auditor y RAG (IS.I.OR) | | `src/normativa/indexar.py`, `src/agentes/auditor.py`, `fixtures/clausulas_ejemplo.json` |
| 3 · Trazabilidad, crítico y cruce entre documentos | | `src/agentes/trazabilidad.py`, `src/agentes/critico.py`, `fixtures/hallazgos_ejemplo.json`, `tests/test_trazabilidad.py` |
| 4 · Evaluación, gold de práctica y documentación | | `evaluacion/` (con `gold_practica.json`), `docs/memoria.md`, `fixtures/gold_*`, `tests/test_grafo_y_evaluacion.py` |
| 5 · Orquestación, panel y pitch (coordina) | | `src/grafo.py`, `src/informe/`, `app.py`, `src/esquemas.py`, `tests/test_contratos.py`, `tests/test_entrega.py`, `README.md`, `CLAUDE.md` |

## Dependencias (quién espera a quién)
- 1 → 2: `datos/normativa.json` (hecho) y los `Requisito` de los 5 documentos. Mientras, el 2 trabaja con `fixtures/requisitos_ejemplo.json`.
- 1 → 3: las figuras descritas (para figura vs. prosa) y todos los `Requisito` con `documento` (para el cruce).
- 2 → 3: los `Hallazgo` con citas IS.I.OR.
- 4 → todos: `gold_practica.json` revisado; sin él no se puede medir nada real. Es lo primero.
- 5 → todos: el contrato (`esquemas.py`) y `entrega.json`.

**Compartidos (sin dueño, solo se añaden líneas):** `requirements.txt`, `src/config.py`, `src/agentes/comun.py`, `.claude/`, `docs/decisiones.md`, `docs/preguntas-mentor.md`.

Plan completo: documento "Plan para ganar el reto Airbus – IndesIAhack 2026".
