# Equipo y dueños de cada carpeta

El dueño responde de que su parte funcione y revisa los merge requests que la tocan. Cualquiera puede ayudar en cualquier carpeta desde su propia rama, avisando al dueño. Detalle de cada puesto (tareas, entradas, salidas, fixtures): `docs/puestos/`.

| Puesto | Persona | Archivos de los que es dueño |
| --- | --- | --- |
| 1 · Documentos y extracción | | `src/normativa/cargar.py`, `src/normativa/extracto.py`, `src/agentes/extractor.py`, `fixtures/requisitos_ejemplo.json`, `fixtures/normativa_extracto.xml`, `tests/test_normativa.py` |
| 2 · Auditor y RAG | | `src/normativa/indexar.py`*, `src/agentes/auditor.py`, `fixtures/clausulas_ejemplo.json` |
| 3 · Trazabilidad y crítico | | `src/agentes/trazabilidad.py`, `src/agentes/critico.py`, `fixtures/hallazgos_ejemplo.json`, `tests/test_trazabilidad.py` |
| 4 · Evaluación y documentación | | `evaluacion/`, `docs/memoria.md`, `fixtures/gold_*`, `tests/test_grafo_y_evaluacion.py` |
| 5 · Orquestación, panel y pitch (coordina) | | `src/grafo.py`, `src/informe/`, `app.py`, `src/esquemas.py`, `tests/test_contratos.py`, `README.md`, `CLAUDE.md` |

\* Pendiente de confirmar: `indexar.py` puede pasar al puesto 1. Si cambia, se edita esta tabla y las fichas 1 y 2.

**Compartidos (sin dueño, solo se añaden líneas):** `requirements.txt`, `src/config.py`, `src/agentes/comun.py`, `.claude/`, `docs/decisiones.md`, `docs/preguntas-mentor.md`.

Plan completo: documento "Plan para ganar el reto Airbus – IndesIAhack 2026".
