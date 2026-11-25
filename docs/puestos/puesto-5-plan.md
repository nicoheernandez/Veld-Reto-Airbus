# Puesto 5 · Plan de trabajo para Claude Code (MVP)

Objetivo de esta noche: `python -m src.grafo datos/corpus` termina siempre, sin fixtures, sin pausas y sin
intervención, y deja un `salidas/respuestas.csv` válido que el puesto 4 puede puntuar. Después, crítico real,
paralelismo, panel con revisión humana, informe y README. El horario del Word es orientativo: cada paso se
hace en cuanto el anterior está en verde.

## Reglas de trabajo (siempre)
- Rama propia: si `git branch --show-current` dice `main`, no se edita nada.
- Solo archivos del puesto 5: `src/grafo.py`, `src/agentes/trazabilidad.py`, `src/agentes/critico.py`,
  `src/informe/`, `app.py`, `README.md`, `docs/puestos/puesto-5*.md` y los tests `tests/test_grafo.py` (nuevo),
  `tests/test_entrega.py`, `tests/test_trazabilidad.py`.
- **No se tocan** `extractor.py`, `auditor.py`, `reglas.py`, `figuras.py`, `evaluacion/` ni `src/esquemas.py`.
  El grafo se adapta a esas funciones desde `src/grafo.py` (envoltorios), sin editar los archivos de otros.
- Única excepción prevista: la aserción `revision_humana == "aprobado"` de `tests/test_grafo_y_evaluacion.py`
  (puesto 4) si el modo lote la rompe. Se cambia lo mínimo y se avisa al 4 en el merge request.
- Tests sin red: el extractor y el auditor reales se simulan con `monkeypatch`. `--demo` sigue funcionando.
- Al acabar cada paso: `python -m pytest -q` en verde, `python -m src.grafo --demo` OK, commit pequeño
  `issue-50: <qué cambia>`. Nada de push sin preguntar.

## Estado de partida (revisado el 25/11 a las 19:10)
- Con cero requisitos el supervisor vuelve al extractor en bucle → `GraphRecursionError` (reproducido).
- `python -m src.grafo <carpeta>` sin `--demo` llama a `interrupt` en la revisión humana: el grafo se queda
  parado y la CLI falla al leer `final["informe"]`. La ejecución desatendida no funciona hoy.
- `auto_aprobar` marca todo como «aprobado» por un humano que no ha revisado nada.
- Fuera de demo: `trazabilidad.nodo` carga `clausulas_ejemplo`, `informe.generar` usa `requisitos_ejemplo.json`
  como documento, `critico.consistencia` y `auditor.reevaluar` lanzan `NotImplementedError`.
- El Estado no tiene `parametros` ni `documentos_info`; `auditar(requisitos, demo)` y `aplicar(requisitos)` aún no
  los reciben (los puestos 2 y 3 añadirán argumentos opcionales).
- `informe.a_filas` indexa requisitos solo por `id`: con 75 PDF se repiten IDs («§3», «R-01», «Tabla 1») entre
  documentos y se cruzarían ubicaciones.
- `a_filas` quita duplicados por (documento, ubicación, tipo), pero el puntuador cuenta como falso positivo una
  segunda fila en la misma ubicación aunque cambie el tipo, y `validar_csv` ya la marca como «fila repetida».
- Las citas de tipo `estandar` ('STD-SEC-001 §4.2') se buscan en el índice de Part-IS, donde no están: nunca se
  verifican.
- Datos listos en `datos/` (ignorado por git): `corpus/` (75 PDF), `kit/` (puntuar.py y clave) y `normativa.json`
  (318 cláusulas, 13 puntos IS.I.OR.200–260). `.env` sin rellenar: el auditor real necesita las claves.

## Fase MVP (esta noche)

### Paso 0 · Rama
`git checkout main && git pull && git checkout -b issue-50-grafo-mvp`. Comprobar `git branch --show-current`.
Primer commit: este archivo.

### Paso 1 · Supervisor con banderas de etapa
- Estado nuevo (todo opcional): `extraccion_hecha`, `modo_lote`, `parametros`, `documentos_info`, `errores: list[str]`,
  `tiempos: dict[str, float]`.
- El supervisor decide solo con banderas: extractor → auditor → reglas → trazabilidad → crítico (⇄ auditor si hay
  `reevaluar`) → revisión humana → informe → END. Cero requisitos o cero hallazgos es un resultado válido.
- Tests en `tests/test_grafo.py`: documento sin requisitos llega al informe con CSV vacío válido; documento con
  requisitos y sin hallazgos, igual.

### Paso 2 · Modo lote honesto
- `modo_lote=True` salta el `interrupt` y deja `revision_humana="pendiente"` con la traza «exportado en lote, sin
  revisar». `auto_aprobar` se acepta como alias de `modo_lote` (compatibilidad), pero ya no aprueba nada.
- La CLI va en modo lote por defecto (ejecución desatendida). `--revisar` activa la pausa para el flujo con humano.
- El `interrupt` con `reanudar()` sigue funcionando (test existente).

### Paso 3 · Ningún fixture fuera de `--demo`
- `ejecutar()` carga `datos/normativa.json` una vez (lista de `Clausula`) y la mete en el estado. Si no existe y no
  es demo: error claro «genera la normativa con `python -m src.normativa.cargar <xml>`».
- `trazabilidad.nodo`: fixture solo en demo; fuera de demo sin cláusulas → error claro.
- Citas `estandar`: si el `clausula_id` no está en el índice, se verifican contra el texto extraído del propio
  documento (primer token = código, p. ej. `STD-SEC-001`), como las de tipo `documento`. Test incluido.
- `informe.generar`: sin documento por defecto fuera de demo.
- `critico`: `consistencia` devuelve `[]` fuera de demo; no pide reevaluar si `auditor.reevaluar` lanza
  `NotImplementedError` (se captura y se anota en la traza).

### Paso 4 · Envoltorios en el grafo (sin tocar archivos ajenos)
- `paso_extractor` en `grafo.py`: `requisitos = extractor.extraer(rutas, demo)`; `documentos_info` y `parametros`
  con `extractor.documentos(rutas)` / `extractor.parametros(rutas)` si existen (`getattr`), y en demo con
  `fixtures/documentos_ejemplo.json` y `fixtures/parametros_ejemplo.json`.
- `paso_auditor` y `paso_reglas`: llaman a `auditor.auditar` y `reglas.aplicar` pasando `parametros` y
  `documentos` solo si su firma los acepta (`inspect.signature`). Así no se rompe nada cuando el 2 y el 3 cambien
  la firma. La reevaluación sigue usando `auditor.reevaluar`.
- IDs de hallazgo únicos: si dos etapas producen el mismo `id`, se renombra y se anota en la traza.
- Requisitos indexados siempre por `(documento, id)` en el grafo, en `a_filas`, en `a_html` y en `app.py`.

### Paso 5 · Robustez y registro
- Cada etapa dentro de un envoltorio `try`: si falla, se apunta en `errores`, se marca la etapa como hecha y se
  sigue (si falla el auditor, el CSV sale con las reglas). El extractor sin implementar fuera de demo es un error
  grave: CSV vacío válido, mensaje claro y código de salida 1.
- Log por etapa (`logging`, consola y `salidas/ejecucion.log`): duración, requisitos y hallazgos acumulados.
- `ejecutar()` con `try/finally`: si el grafo revienta, se escribe el CSV con lo que haya en
  `grafo.get_state(config).values` y se valida.

### Paso 6 · CSV de entrega
- `a_filas`: un defecto, una fila. Duplicados por (documento, ubicación normalizada), sin mirar el tipo; se queda
  el de más confianza. Hallazgos sin documento no salen (se anotan en `errores`).
- Tests en `tests/test_entrega.py` (misma ubicación con dos tipos → una fila; mismo ID en dos documentos → no se
  mezclan).

### Paso 7 · CLI desatendida
- `python -m src.grafo datos/corpus [--salida DIR] [--revisar] [--demo]`. PDF por sufijo sin distinguir mayúsculas.
- Imprime: tiempo total, documentos, requisitos, hallazgos, filas del CSV, errores y resultado de `validar_csv`.
  Código de salida 0 solo si el CSV es válido.
- Test: carpeta temporal con un PDF falso y extractor simulado → CSV válido.

### Paso 8 · Puerta A e integración
- En cuanto el puesto 1 suba el extractor: 1 PDF (SRS-SEC-C2L) → `validar_csv()` OK; luego los 9 del nivel 1 y
  los 75. Medir tiempo. Avisar al 4 para `python -m evaluacion.evaluar --sin-nucleo`.
- Merge requests en orden 1 → 3 → 2 → 4; tras cada uno, `pytest -q` y el grafo sobre el corpus.

## Después del MVP (en este orden)
9. Crítico real: fusiona duplicados entre reglas y auditor (mismo documento y ubicación), se queda con la mejor
   cita, descarta lo que no tenga ninguna cita verificada, umbral de confianza; dudosos → `reevaluar()` una vez.
10. Documentos en paralelo (un subgrafo o `ThreadPoolExecutor` por documento, cruces después), CSV progresivo
    (se reescribe tras cada documento) y tiempo medido sobre los 75. Objetivo: < 30 min en frío.
11. Panel: hallazgos por documento con evidencia, filtros por documento, familia, tipo y canal, aprobar /
    rechazar / editar, y regenerar el CSV con todo (lote) o solo con lo aprobado. Quién y cuándo revisó
    necesita campos opcionales en `Hallazgo` (cambio de `esquemas.py`, avisar al equipo).
12. Informe visual exportable: resumen por documento y familia, tipos, cláusulas más incumplidas, métricas del kit.
13. README: arquitectura con el diagrama del grafo, cómo se ejecuta, decisiones y límites conocidos.
