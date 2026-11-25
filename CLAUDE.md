# Reto Airbus · IndesIAhack 2026

Auditoría automática de cumplimiento normativo: **5 documentos** de una organización ficticia (SRS, política ISMS, procedimiento de incidentes, declaración de proveedor, registro de incidentes) se auditan frente a la **Part-IS.I.OR** de la EASA (Reg. 2023/203). Para cada requisito, fila de tabla o sección: veredicto **Cumple / No cumple / Requiere revisión**, justificación, cláusula IS.I.OR y detección de inconsistencias dentro de cada documento y entre documentos. Grafo de agentes en LangGraph + panel en Streamlit.

## El dataset oficial (25/11)
- Documentos en `.md`, `.docx` y `.pdf` + figuras `png`. Se usan desde `datos/documentos/` (ignorado por git): **nunca se suben al repo**.
- Salida: una fila por requisito `requisito_id | veredicto | clausula | justificacion` (`salidas/entrega.json`, modelo `FilaSalida`).
- Se puntúa P/R/F1 sobre 41 defectos plantados y **solo cuenta si la cláusula IS.I.OR es la correcta**; los falsos positivos penalizan (lo sano debe salir Cumple).
- 20 de los 41 defectos están en tablas (15) o figuras (5): hace falta una fila de tabla = un requisito, y VLM para las figuras. Varios exigen cruzar documentos.
- El `GOLD_SET` del jurado **no se usa ni se sube** (llegó por error). Medimos con nuestro gold de práctica: `evaluacion/gold_practica.json`.

## Cómo se puntúa (decide las prioridades)
- 30 % detección (precisión, recall, F1 frente al gold; un acierto solo cuenta con la cláusula IS.I.OR correcta) · objetivo F1 ≥ 0,90
- 20 % trazabilidad hallazgo → cláusula correcta + cobertura · objetivo ≥ 97 % bien enlazados
- 15 % justificaciones citadas · 15 % diseño agéntico (LangGraph, reflexión, HITL) · 10 % panel · 10 % memoria
- Cualquier cambio en prompts, búsqueda o agentes se mide con `python -m evaluacion.evaluar` antes de subirlo. Si baja el F1, no entra.

## Comandos
- Entorno: `python -m venv .venv`, activar (`source .venv/bin/activate`; Windows: `.venv\Scripts\activate`) y `pip install -r requirements.txt`
- Tests (rápidos, sin red): `python -m pytest -q`
- Un test: `python -m pytest -q tests/test_contratos.py::test_nombre`
- Grafo de principio a fin con datos de prueba: `python -m src.grafo --demo`
- Grafo con los documentos reales: `python -m src.grafo datos/documentos/Doc_*.md`
- Evaluación: `python -m evaluacion.evaluar --pred salidas/entrega.json --gold evaluacion/gold_practica.json`
- Panel: `streamlit run app.py`

## Reglas del proyecto
- `src/esquemas.py` es el contrato entre agentes (ver "Trabajo en paralelo"); si cambia, se actualizan `fixtures/` y los tests en el mismo merge request.
- Los agentes se pasan objetos Pydantic, nunca texto libre. Toda salida del LLM se valida con su esquema.
- Ningún veredicto Cumple/No cumple sin al menos una cita. Sin evidencia → Requiere revisión.
- Normativa por defecto: IS.I.OR (`config.PARTE_POR_DEFECTO`, filtro `parte` en IS.I.OR / 2023/203). IS.D.OR no aplica a estos documentos.
- La cita se verifica en código contra el texto real de la cláusula (`src/agentes/trazabilidad.py`), nunca se da por buena la del LLM.
- Se cita la norma (IS.I.OR.xxx, IS.D.OR.xxx…) como fundamento; AMC y GM solo como apoyo, indicando el tipo.
- Claves en `.env` (ver `.env.example`). Nunca en el código, en los logs ni en Teams.
- Cada agente debe poder ejecutarse sin Azure usando `fixtures/` (modo demo). Los tests no llaman a servicios externos.

## Trabajo en paralelo (5 puestos)
- Tu puesto lo dice `CLAUDE.local.md` (no se sube; ver `docs/puestos/README.md`). Si no existe, pregunta al usuario qué puesto es antes de tocar nada.
- Edita solo los archivos de tu puesto (los lista tu ficha y `docs/equipo.md`). Para tocar uno ajeno, pregunta antes y avisa a su dueño en el merge request.
- Archivos compartidos (`requirements.txt`, `src/config.py`, `src/agentes/comun.py`, `.claude/`): solo se añaden líneas, no se reescribe ni se reordena lo que hay. Cada uno añade sus tests en su propio `tests/test_<modulo>.py`.
- `src/esquemas.py` lo edita solo el puesto 5. Los demás piden el cambio en una issue. Campos nuevos siempre opcionales (con valor por defecto) para no romper a nadie.
- Cada puesto mantiene el fixture de lo que produce (ver su ficha). Si cambias el formato de tu salida, actualiza tu fixture en el mismo merge request.

## Git (GitLab del equipo)
- Una rama por issue (`issue-12`). Nunca se hace commit ni push directo a `main` y nunca `push --force`.
- Commits: `issue-<n>: qué cambia`, en presente y pequeños.
- Antes del merge request: `git fetch && git merge origin/main`, tests en verde y, si tocas agentes, prompts o búsqueda, métricas antes y después en la descripción.
- Merge request a `main` cada 1–2 h; lo acepta el puesto 5 con `/integrar`. `main` siempre funciona.
- Referencia de F1 y enlazado: la última medición de `main` anotada en `evaluacion/NOTAS.md` (el `registro.jsonl` es local de cada uno).
- Al terminar una tarea, actualiza `NOTAS.md` de la carpeta y, si se tomó una decisión, añade una línea en `docs/decisiones.md` (siempre al final).

## Gotchas
- El README de la plantilla de GitLab apunta a otro remote: comprobar con `git remote -v`.
- Datos del reto: en Databricks, `Catalog → <catálogo> → raw_sch → raw_vol → datos_reto`. Se descargan a `datos/` (ignorado por git si son pesados). No borrar nada en `datos_reto`.
- Los nombres de los despliegues de Azure OpenAI (chat, embeddings, visión) se confirman el miércoles; van en `.env`.
