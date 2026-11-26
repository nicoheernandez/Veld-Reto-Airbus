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
    NORMA[("Part-IS y<br/>STD-SEC-001")] --> TR
    NORMA --> AU
    EX --> SA["Salud<br/>semáforo por documento"]
    SA -->|"requisitos, parámetros,<br/>cabeceras"| AU["Auditor<br/>LLM con Part-IS y<br/>STD-SEC-001 en el prompt"]
    SA -.->|"verde, ámbar, rojo"| JSON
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
| Extractor | PDF → `Requisito` con ubicación exacta (prosa, filas de tabla, pies de figura), `Parametro` de STD-SEC-001 y cabeceras. Caché por hash | `src/agentes/extractor.py` | Hecho, con OCR de escaneados |
| Salud del documento | Semáforo verde, ámbar o rojo por PDF, con los motivos y sus cifras: rojo si no se puede leer, no tiene código en la portada o no da requisitos; ámbar si da menos de 3, tiene páginas sin texto, el OCR tiene confianza baja o caracteres basura, o el extractor avisó de algo. Sin LLM y sin releer el PDF; no cambia qué se audita ni da filas en el CSV: sale en `informe.json`, el HTML y el panel (pestaña Documentos, filtro y aviso en el detalle) | `src/agentes/salud.py`, nodo `salud` en `src/grafo.py` | Hecho (!35, !36) |
| Auditor | Contrasta cada requisito con la norma: LLM con los 13 puntos IS.I.OR.200-260 y STD-SEC-001 por apartados en el prompt; citas verificadas en código | `src/agentes/auditor.py` | Hecho |
| Reglas | Recomendaciones, referencias rotas, duplicados, P × I, plazos, valores frente al estándar, cruce de personal y cuentas | `src/agentes/reglas.py` | Hecho; faltan cruces entre otros registros |
| Proveedores | Declaraciones de proveedores (cuestionario): respuestas que no son un «Sí», subcontratas sin autorizar, certificados caducados, formación vencida. Va en la etapa de reglas, detrás de ellas, sin repetir documento y ubicación; si falla, siguen las reglas | `src/agentes/proveedores.py` | Hecho (!19) |
| Cruces | Valor de una tabla frente a su requisito, matriz de verificación e informe de verificación frente a la especificación. Igual que proveedores: en la etapa de reglas, detrás de proveedores (`REGLAS_EXTRA` en `src/grafo.py`) | `src/agentes/cruces.py` | Hecho (!20, !23) |
| Figuras | Describe los diagramas con un modelo de visión | `src/agentes/figuras.py` | Hecho |
| Trazabilidad | Comprueba en código cada cita y la cobertura de cláusulas | `src/agentes/trazabilidad.py` | Hecho |
| Crítico | Pide reevaluar lo dudoso y filtra antes del CSV | `src/agentes/critico.py` | Bucle hecho; la consistencia con LLM, pendiente |
| Informe | CSV oficial (una fila por defecto), JSON y HTML | `src/informe/` | Hecho |
| Panel | Filtros, evidencia resaltada, revisión firmada, regenerar el CSV, semáforo de salud por documento | `app.py` | Hecho |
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

Por defecto va **en modo lote**: no espera a nadie y no da nada por aprobado. El código de salida es 0 solo si la auditoría ha terminado y el CSV es válido. Que falte una etapa (por ejemplo, el auditor sin Azure) no es un fallo grave: se apunta en `Errores` y el CSV sale con el resto.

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

## Entrega desatendida

El corpus oculto se audita con un solo comando, sin intervención y sin la clave:

```bash
PYTHONHASHSEED=0 python -m src.grafo <carpeta del corpus> --tiempo-max 38
# PowerShell: $env:PYTHONHASHSEED = "0"; python -m src.grafo <carpeta del corpus> --tiempo-max 38
```

Deja `salidas/respuestas.csv` validado (código de salida 0). Hoy tarda unos 6 min en frío en los 75 PDF (8f50f76; en el peor caso medido del auditor, unos 17 min). `--tiempo-max 38` es la red de seguridad frente a los 45 min del reto: a los 38 min corta la etapa en curso y cierra sin LLM en unos segundos (como mucho 2 min), así que el CSV está antes de los 40 min. `PYTHONHASHSEED=0` es la misma semilla de las referencias de abajo.

## Resultados (75 PDF, puntuador oficial)

Medidas con `python -m evaluacion.medir` sobre `main`, **en frío** (caché vacía) y **sin núcleo**, que es como se calcula la nota. Referencia de la organización: F1 ≥ 0,60 y ≥ 80 % de cláusulas correctas.

| Fecha | `main` (commit) | Qué entra | F1 | P | R | Aciertos | Cláusula | Grafo |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 25/11 23:21 | 1638833 (= 0da0181 + evaluación) | Extractor y reglas; sin auditor, OCR ni visión | 0,386 | 0,827 | 0,251 | 43/171 | 93 % | 231 s |
| 26/11 08:59 | 88a9ced | Grafo completo: auditor, OCR y visión de figuras | 0,682 | 0,948 | 0,532 | 91/171 | 97 % | 404 s |
| 26/11 11:25 | 0861b20 | Reglas de registros, cobertura y proveedores (!19, !22) | 0,884 | 0,986 | 0,801 | 137/171 | 98 % | 622 s |
| 26/11 12:01 | 0941670 | Trazabilidad del auditor (!21) y cruces (!20, !23) | 0,925 | 1,000 | 0,860 | 147/171 | 98 % | 650 s |
| 26/11 13:48 | **8f50f76** | Cruces 2 (!29), cobertura por alcance (!27), concurrencia del auditor (!24), robustez del OCR (!26) y salud por documento (!35, !36) | **0,944** | **1,000** | **0,895** | **153/171** | **99 %** | **357 s** |

- Con núcleo (213 defectos), 8f50f76 da F1 0,894 · P 1,000 · R 0,808 · cláusula 98 % · 172/213.
- 8f50f76 tarda 357 s: extractor 101 s, salud 0,2 s, auditor 167 s, figuras 65 s, reglas 12 s y el resto, 1 s. El auditor bajó de 475 s a 167 s con la concurrencia (!24).
- Por origen, 8f50f76 acierta 90 con reglas, 18 con proveedores, 13 con cruces, 26 con el auditor y 6 con visión; 481 filas en el CSV.
- La de 0861b20 se midió con `src.grafo` directamente, sin fijar `PYTHONHASHSEED`; las demás, con semilla 0.
- La lista completa, con los aciertos por canal y por familia, está en `evaluacion/NOTAS.md`.

## Límites conocidos

- **La precisión medida solo vale para los documentos de la clave** (14 sin el núcleo). Para vigilar el sobreajuste se cuentan las filas fuera de ella: en 8f50f76, 309 en 49 documentos, 6,31 por documento frente a 10,93 en los de la clave (en 0941670, 6,12 frente a 9,28).
- **El auditor no es determinista.** Con el mismo código, sus falsos positivos van de 0 a 2 entre ejecuciones, y su tiempo, de unos 7 min a 17 min en el peor caso medido.
- **Quedan 18 defectos sin detectar sin núcleo** en 8f50f76. En 0941670 eran 24, y todos tenían su requisito extraído: 20 de tablas o cruces donde una regla no disparaba (los cruces 2 recuperaron 6), 3 del auditor y 1 de visión.
- **Un escaneado muy degradado da filas falsas.** Con un sintético de REG-ACC-2026 a 100 ppp, girado, con ruido y sello (OCR con confianza media del 56 %), salen 37 filas y ninguna coincide con las 18 del PDF limpio: fechas y nombres mal leídos. El semáforo lo marca en ámbar para que se revise; no las quita del CSV.
- El CSV es progresivo por etapa, no por documento: si se corta el auditor, se pierde lo que llevaba de esa etapa (su caché en disco se conserva para la siguiente ejecución).

## Cómo trabajamos

- `CLAUDE.md`: contexto común de Claude Code. Cada persona crea su `CLAUDE.local.md` con su puesto (`docs/puestos/README.md`). Reglas por carpeta en `.claude/rules/`.
- Una rama por tarea; a `main` solo se llega por merge request. Skills: `/empezar <issue>`, `/terminar`, `/evaluar`, `/integrar`, y el agente `revisor`.
- Al acabar cada turno, Claude Code ejecuta los tests (hook en `.claude/settings.json`), y no puede leer `.env`.
- Dueños de cada carpeta: `docs/equipo.md` · decisiones: `docs/decisiones.md` · estado de cada módulo: su `NOTAS.md` · memoria: `docs/memoria.md`.
