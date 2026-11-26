# Reto Airbus · IndesIAhack 2026

Auditoría automática de cumplimiento normativo de la documentación de seguridad de **NIMBUS Aerospace** (ficticia): **75 documentos PDF** (unas 570 páginas, 11 familias) con defectos plantados. Para cada defecto: documento, ubicación exacta, tipo, cláusula de Part-IS (IS.I.OR) y justificación con evidencia. Grafo de agentes en LangGraph (LLM + reglas en código + visión) y panel en Streamlit.

## Antes de tocar nada: tu rama y tus tareas (obligatorio)
Somos 5 personas trabajando a la vez en el mismo repo. Para no romperlo, Claude Code comprueba esto al empezar cada sesión y antes de cada commit:
1. **Puesto:** lee `CLAUDE.local.md`. Si no existe, pregunta qué puesto es (1–5) y no edites nada hasta saberlo.
2. **Rama:** ejecuta `git branch --show-current`. Si es `main`, no edites: crea la rama de la tarea con `git checkout -b issue-<n>-<tarea>` (por ejemplo `issue-11-extractor`). Cada persona trabaja en su propia rama, con una rama por tarea.
3. **Tareas:** trabaja solo en las tareas de tu puesto (`docs/puestos/puesto-N.md` y el plan del MVP) y solo en los archivos que lista tu ficha. Si hace falta tocar un archivo de otro puesto, para y pregunta.
4. **Nunca** se hace commit, push ni merge directo a `main`, ni `push --force`. Lo tuyo llega a `main` solo por merge request, que aceptan el puesto 5 o el puesto 2 (revisor).

## El reto (dataset del 25/11 tarde, "Dataset-airbus-NUEVA")
- Se audita contra, de mayor a menor rango: **Part-IS** (IS.I.OR, Reg. 2023/203) → **STD-SEC-001** (estándar corporativo: plazos y valores; no tiene defectos) → **LISTA-DOC** (qué versión está en vigor) → políticas, manual, procedimientos y especificaciones → registros, informes y declaraciones.
- Salida: `salidas/respuestas.csv`, **una fila por defecto** con `documento, ubicacion, tipo, clausula, justificacion` (modelo `FilaSalida`). Tipos: No cumple, Inconsistencia, Cobertura faltante, Trazabilidad incorrecta, No verificable.
- Acierto = mismo documento + mismo identificador en la ubicación (requisito, fila, tabla, figura, apartado). La cláusula se compara como texto exacto.
- La nota final se calcula sobre **otro corpus** con la misma estructura y otros defectos, sin tocar el código, y sin los 5 documentos del núcleo (`--sin-nucleo`). **Hay que generalizar**: nada de listas a mano ni reglas atadas a un documento concreto.
- Cuatro niveles: 1 arranque (9 PDF), 2 volumen y normativa, 3 registros (calcular plazos con código y cruzar registros), 4 multimodal (escaneados y diagramas).
- Kit oficial: `puntuar.py` + `clave_desarrollo.csv` (213 defectos en 19 documentos). Van en `datos/kit/`; el corpus en `datos/corpus/`. **Nada de esto se sube al repo.**

## Cómo se puntúa (guía oficial 01_Guia_Reto_Airbus, decide las prioridades)
- 30 % detección: P/R/F1 del `puntuar.py` oficial sobre el corpus oculto, ejecución desatendida · 20 % diseño técnico y agéntico (herramientas: cálculo, cruces, OCR, visión; generalización; coste) · 15 % trazabilidad (cláusula correcta y ubicación exacta) · 15 % visualización y usabilidad · 10 % justificaciones · 10 % documentación.
- Referencia de la organización: F1 ≥ 0,60 y ≥ 80 % de cláusulas correctas es "muy sólido". Nuestro objetivo: superarlo en `--sin-nucleo`.
- El puntuador solo mira documento, ubicación y cláusula. El tipo y la justificación los valora el jurado.
- Cláusula: **un único punto** `IS.I.OR.2xx` (sin apartados); «—» solo en referencias rotas. Un defecto, una fila: un duplicado cuenta como error.
- Calendario: jueves 13:00 CSV de prueba (formato) · 18:30 nos dan el corpus oculto · **19:15 límite (45 min de ejecución)** · congelar código antes de las 18:30 · viernes pitch.
- Cualquier cambio en prompts, búsqueda, reglas o agentes se mide con `python -m evaluacion.evaluar --sin-nucleo` antes de subirlo. Si baja el F1, no entra.

## Comandos
- Entorno: `python -m venv .venv`, activar (`source .venv/bin/activate`; Windows: `.venv\Scripts\activate`) y `pip install -r requirements.txt`
- Tests (rápidos, sin red): `python -m pytest -q`
- Un test: `python -m pytest -q tests/test_contratos.py::test_nombre`
- Grafo de principio a fin con datos de prueba: `python -m src.grafo --demo`
- Grafo con el corpus: `python -m src.grafo datos/corpus` (una carpeta = todos sus PDF)
- Evaluación (puntuador oficial): `python -m evaluacion.evaluar --sin-nucleo` (lee `salidas/respuestas.csv` y `datos/kit/`)
- Panel: `streamlit run app.py`

## Reglas del proyecto
- `src/esquemas.py` es el contrato entre agentes (ver "Trabajo en paralelo"); si cambia, se actualizan `fixtures/` y los tests en el mismo merge request.
- Los agentes se pasan objetos Pydantic, nunca texto libre. Toda salida del LLM se valida con su esquema.
- Ningún veredicto Cumple/No cumple sin al menos una cita (de Part-IS, de STD-SEC-001 o del propio documento). Sin evidencia → Requiere revisión. Solo los No cumple salen en el CSV.
- Normativa por defecto: IS.I.OR (`config.PARTE_POR_DEFECTO`, filtro `parte` en IS.I.OR / 2023/203). IS.D.OR no aplica.
- Plazos, fechas, recuentos y P × I se calculan con código (`src/agentes/reglas.py`), nunca los «lee» el LLM.
- Mejor pocos hallazgos bien fundamentados que muchos dudosos: un documento más exigente que el estándar no incumple.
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
- Merge request a `main` cada 1–2 h; lo revisa y acepta el puesto 5 o el 2 con `/integrar`. El puesto 2 no revisa MR que toquen el auditor o sus prompts: esos los revisa el puesto 3 y los acepta el 5. `main` siempre funciona.
- Referencia de F1 y enlazado: la última medición de `main` anotada en `evaluacion/NOTAS.md` (el `registro.jsonl` es local de cada uno).
- Al terminar una tarea, actualiza `NOTAS.md` de la carpeta y, si se tomó una decisión, añade una línea en `docs/decisiones.md` (siempre al final).

## Gotchas
- El README de la plantilla de GitLab apunta a otro remote: comprobar con `git remote -v`.
- Datos del reto: en Databricks, `Catalog → <catálogo> → raw_sch → raw_vol → datos_reto`. Se descargan a `datos/` (ignorado por git si son pesados). No borrar nada en `datos_reto`.
- Los nombres de los despliegues de Azure OpenAI (chat, embeddings, visión) se confirman el miércoles; van en `.env`.
