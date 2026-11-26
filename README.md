# Reto Airbus · IndesIAhack 2026

Auditoría automática de cumplimiento normativo de la documentación de seguridad de **NIMBUS Aerospace** (ficticia). Un grafo de agentes en LangGraph lee los PDF, los contrasta con Part-IS (IS.I.OR, Reg. 2023/203) y con el estándar corporativo STD-SEC-001, y entrega un CSV con **una fila por defecto**: documento, ubicación exacta, tipo, cláusula y justificación con evidencia. Después, una persona lo revisa en un panel.

Tres ideas mandan en el diseño:

- **Lo que se puede calcular se calcula con código.** Plazos, fechas, P × I y cruces entre registros son reglas deterministas; el LLM no «lee» números.
- **Ninguna cita se da por buena.** Se busca en el texto real de la cláusula, del estándar o del documento, y si no está no se marca como verificada.
- **Nada atado a un documento.** La nota final usa otro corpus: las reglas reconocen columnas y vocabulario, nunca nombres de archivo.

## Arquitectura

```mermaid
flowchart LR
    PDF[("PDF")] --> EX["Extractor<br/>prosa, tablas, figuras"]
    NORMA[("Part-IS")] --> TR
    EX -->|"requisitos, parámetros,<br/>cabeceras"| AU["Auditor<br/>LLM + búsqueda"]
    AU --> FI["Figuras<br/>visión"]
    FI --> RE["Reglas<br/>código"]
    RE --> TR["Trazabilidad<br/>verifica las citas"]
    TR --> CR["Crítico<br/>filtro de precisión"]
    CR -.->|"dudosos, 2 vueltas como máximo"| AU
    CR --> RH["Revisión humana<br/>interrupt"]
    RH --> IN["Informe"]
    IN --> CSV[("respuestas.csv")]
    IN --> HTML[("informe.html")]
    IN --> JSON[("informe.json")]
    JSON --> PANEL["Panel Streamlit"]
    PANEL -->|"revision.json"| CSV
```

Los nodos se pasan objetos Pydantic (`src/esquemas.py`), nunca texto libre. Un supervisor determinista decide el paso siguiente con banderas de etapa, y cada nodo va envuelto en una red de seguridad: si falla, el error queda apuntado y la auditoría sigue. **El CSV se escribe siempre.**

| Pieza | Qué hace | Dónde | Estado |
| --- | --- | --- | --- |
| Extractor | PDF → `Requisito` con ubicación exacta (prosa, filas de tabla, pies de figura), `Parametro` de STD-SEC-001 y cabeceras. Caché por hash | `src/agentes/extractor.py` | Hecho; el OCR de escaneados está escrito pero apagado |
| Auditor | Contrasta cada requisito con la norma (LLM + búsqueda) | `src/agentes/auditor.py` | Solo demo |
| Reglas | Recomendaciones, referencias rotas, duplicados, P × I, plazos, valores frente al estándar, cruce de personal y cuentas | `src/agentes/reglas.py` | Hecho; faltan cruces entre otros registros |
| Figuras | Describe los diagramas con un modelo de visión | `src/agentes/figuras.py` | Solo demo |
| Trazabilidad | Comprueba en código cada cita y la cobertura de cláusulas | `src/agentes/trazabilidad.py` | Hecho |
| Crítico | Pide reevaluar lo dudoso y filtra antes del CSV | `src/agentes/critico.py` | Bucle hecho; la consistencia con LLM, pendiente |
| Informe | CSV oficial (una fila por defecto), JSON y HTML | `src/informe/` | Hecho |
| Panel | Filtros, evidencia resaltada, revisión firmada, regenerar el CSV | `app.py` | Hecho |
| Evaluación | Puntuador oficial y lista de fallos | `evaluacion/evaluar.py` | Hecho |

## Puesta en marcha

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # claves de Azure; no hacen falta para la demo, los tests ni las reglas

python -m pytest -q                # sin red
python -m src.grafo --demo         # grafo de principio a fin con fixtures/
streamlit run app.py               # http://localhost:8501
```

Los datos del reto **no se suben**. Se copian a `datos/` (ignorado por git):

```
datos/corpus/          los 75 PDF (00_nucleo … 10_cumplimiento_normativo)
datos/kit/             puntuar.py y clave_desarrollo.csv, solo para evaluar
datos/normativa.json   python -m src.normativa.cargar <xml de las Easy Access Rules>
```

`datos/normativa.json` es obligatoria fuera de la demo: sin ella no se puede verificar ninguna cita y el grafo no arranca. Los textos de `fixtures/` son de ejemplo; no son la norma real.

Las claves salen siempre de `.env`, aunque la terminal tenga otras `AZURE_*` de antes (`load_dotenv(override=True)`). Al empezar, la CLI escribe qué servicios tienen configuración (chat, visión y OCR) y si conectan, sin ningún valor: `Servicios de Azure: chat configurado · … / chat: conecta (6.8 s)`. Si alguno falla, lo dice y sigue.

## Cómo se ejecuta

```bash
python -m src.grafo datos/corpus                 # una carpeta = todos sus PDF
python -m src.grafo doc1.pdf doc2.pdf --salida salidas/prueba
python -m src.grafo datos/corpus --revisar       # se para a preguntar por cada hallazgo
python -m src.grafo datos/corpus --sin-auditor --sin-figuras   # solo reglas; cada opción se salta su etapa, para medir
python -m src.grafo datos/corpus --tiempo-max 40 # a los 40 min cierra con lo que haya (corpus oculto: 45 min)
python -m evaluacion.evaluar --sin-nucleo        # P, R, F1 y fallos con el puntuador oficial
```

Por defecto va **en modo lote**: no espera a nadie y no da nada por aprobado. El código de salida es 0 solo si la auditoría ha terminado y el CSV es válido. Que falte una etapa (hoy, el auditor) no es un fallo grave: se apunta en `Errores` y el CSV sale con el resto.

**`respuestas.csv` es válido en todo momento.** Se reescribe tras cada etapa, entero (un temporal que sustituye al anterior) y solo si pasa `validar_csv`, con las citas ya comprobadas: si la ejecución muere a mitad, queda el de la última etapa terminada. Con `--tiempo-max MIN`, al llegar a esos minutos (desde que arranca, con la comprobación de Azure) se corta la etapa en curso y lo que falta se hace sin LLM: reglas, trazabilidad, crítico e informe, unos segundos. Si se corta el auditor, sale el CSV de solo reglas (medido: corte al minuto con el auditor en frío, 4 s de cierre, F1 0,557 sin núcleo). Se apunta en `Errores`, y el código es 0 si el CSV es válido. Si el cierre tampoco acaba en 2 min, vale el CSV de la última etapa, y si se corta antes de terminar la extracción no hay nada que auditar: CSV vacío y código 1.

| En `salidas/` | Contenido |
| --- | --- |
| `respuestas.csv` | La entrega: `documento, ubicacion, tipo, clausula, justificacion`, y al final `confianza, pagina, evidencia`. Se reescribe válida tras cada etapa |
| `informe.html` | Informe para leer o imprimir, en un solo archivo y sin conexión |
| `informe.json`, `documentos_info.json`, `hallazgos.json` | Lo que lee el panel |
| `revision.json` | Decisiones del revisor. Sobrevive a otra ejecución |
| `ejecucion.log` | Una línea por etapa, avisos y detalle de los fallos |

### Revisar y entregar con el panel

1. Escribe tu nombre en **Revisor**: cada decisión queda firmada y con fecha.
2. Filtra por familia, documento, veredicto, tipo, canal, cláusula o estado de revisión. Cada hallazgo enseña su texto resaltado, las citas (verificadas o no) y los pasos de los agentes.
3. Aprueba, corrige o rechaza. Se guarda por documento + ubicación + tipo, porque los `H-xxx` cambian entre ejecuciones.
4. En **Entrega** elige «Todo (lote)» o «Solo lo aprobado», regenera `respuestas.csv` y comprueba el formato.

Qué sale en el CSV: solo los «No cumple» que no estén rechazados. Un «Requiere revisión» solo sale si alguien lo corrige a «No cumple» y tiene citas.

## Decisiones de diseño

- **Una fila por defecto.** Si dos hallazgos señalan lo mismo queda el aprobado o el de más confianza: un duplicado cuenta como error.
- **El puntuador no se importa** en la ejecución: no tiene por qué estar en la final.
- **Los requisitos se identifican por (documento, ID).** Con 75 documentos, «§3» o «Tabla 1» se repiten.
- **Lo que no se ha podido leer se dice.** Un documento sin requisitos sale «sin auditar» en el panel y en el informe; callarlo parecería que cumple.
- **Un PDF ajeno no se audita:** lo que llega sin código de documento se descarta con un aviso.
- **Un PDF dañado no para la auditoría:** se salta con un aviso y sale «sin auditar». Si no se puede leer ninguno, es un error grave (código 1), nunca un CSV vacío que parezca bueno.
- **La visión solo suma:** una figura descrita sustituye a la del extractor; el resto de requisitos y hallazgos no se toca.

El resto, con su motivo, en `docs/decisiones.md`.

## Resultados y límites conocidos (25/11, 75 PDF)

Solo extractor y reglas, **sin auditor, sin OCR y sin visión**:

| | |
| --- | --- |
| Tiempo | 231 s en frío y unos 10 s con caché, en un portátil |
| Extracción | 62 documentos con requisitos, 8 086 requisitos |
| `--sin-nucleo` | F1 0,386 · precisión 0,827 · recall 0,251 (43 de 171) · cláusula correcta 93 % |

- **13 documentos escaneados sin auditar** (8 proveedores y 5 de auditorías) hasta que se active el OCR. En la clave son 25 de los 171 defectos; el resto de ubicaciones de la clave están todas en la extracción.
- **Sin auditor no hay cobertura, contradicciones ni requisitos vagos**, y sin visión no hay defectos de figuras.
- **La precisión medida solo vale para los documentos de la clave** (14 sin el núcleo). Fuera hay picos sospechosos, como 20 filas en `REG-EXC-2026`, y los 9 falsos positivos medidos vienen de la regla de valores en prosa.
- El corpus se procesa en serie. El CSV es progresivo por etapa, no por documento: si se corta el auditor, se pierde lo que llevaba de esa etapa (su caché en disco sí se conserva para la siguiente ejecución).
- **La visión de figuras no es determinista** (el modelo no admite temperatura 0 y en el corpus oculto no hay caché). En 4 pasadas sin caché, la Figura 3 (§2.5) de SRS-SEC-MDR, defecto real de la clave, sale 1 de 4 veces (6–7 de las 7 figuras con defecto por pasada, 0 falsos positivos). Un prompt más estricto, que obliga a listar cada afirmación de la prosa antes de comparar, la deja estable en 7/7, pero mete unos 6 falsos positivos fuera de la clave (detalles de quién aprueba una actividad); unir dos pasadas tampoco compensa. Nos quedamos con el prompt actual (detalle en `evaluacion/NOTAS.md`).

## Cómo trabajamos

- `CLAUDE.md`: contexto común de Claude Code. Cada persona crea su `CLAUDE.local.md` con su puesto (`docs/puestos/README.md`). Reglas por carpeta en `.claude/rules/`.
- Una rama por tarea; a `main` solo se llega por merge request. Skills: `/empezar <issue>`, `/terminar`, `/evaluar`, `/integrar`, y el agente `revisor`.
- Al acabar cada turno, Claude Code ejecuta los tests (hook en `.claude/settings.json`), y no puede leer `.env`.
- Dueños de cada carpeta: `docs/equipo.md` · decisiones: `docs/decisiones.md` · estado de cada módulo: su `NOTAS.md` · memoria: `docs/memoria.md`.
