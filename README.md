# Veld · Auditoría normativa con agentes de IA

**Reto Airbus / Altia · IndesIAhack 2026**

Un grafo de agentes (LLM, reglas en código, OCR y visión) audita la documentación de seguridad de una empresa aeroespacial frente a Part-IS (Reg. 2023/203). Entrega cada defecto con su ubicación exacta, la cláusula que incumple y la evidencia. **Veld** es la web donde una persona revisa esos avisos antes de entregarlos.

| | |
| --- | --- |
| **Evento** | [IndesIAhack 2026](https://indesiahack.org) (3.ª edición), ETSIT-UPM, Madrid, 25–27 de noviembre de 2026 |
| **Reto** | Airbus / Altia: verificar especificaciones aeroespaciales con NLP, RAG, LLM/VLM y agentes |
| **Equipo** | Hugo Valea · Nicolás Hernández Martín · Gonzalo Leis Varela · Jose Carlos Tenreiro · Francisco Martínez Ortiz ([quién hizo qué](#equipo)) |
| **Resultado** | Con el puntuador oficial, sin núcleo (como se calcula la nota): **F1 0,994** (P 0,994 · R 0,994 · 170 de 171 defectos) en el ensayo de entrega en frío, y 0,991 en la referencia de `main`. Los 75 PDF se auditan en 5–7 min. La organización consideraba «muy sólido» un F1 ≥ 0,60. La cifra [sobreestima la nota en un corpus nuevo](#límites-conocidos) |
| **Stack** | Python · LangGraph · Pydantic · Azure OpenAI (chat y visión) · Azure AI Document Intelligence (OCR) · PyMuPDF · Streamlit |

![Veld: detalle de un aviso con la evidencia y la cita comprobada en el original](docs/img/veld/veld-detalle.png)

## Qué hace

Audita la documentación de seguridad de **NIMBUS Aerospace**, una empresa ficticia: 75 PDF (unas 570 páginas en 11 familias: políticas, especificaciones, procedimientos, registros, declaraciones de proveedores, auditorías…) con defectos plantados, algunos en tablas, escaneados o diagramas. Un grafo de agentes en LangGraph lee los PDF, los contrasta con Part-IS (IS.I.OR) y con el estándar corporativo STD-SEC-001, y entrega un CSV con **una fila por defecto**: documento, ubicación exacta, tipo, cláusula y justificación con evidencia. Después, una persona lo revisa en Veld o en un panel de Streamlit.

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
    JSON --> VELD["Veld<br/>revisión en el navegador"]
    PANEL <-->|"decisiones"| REV[("revision.json")]
    VELD <-->|"decisiones"| REV
    PANEL -->|"regenera"| CSV
    VELD -->|"entrega revisada"| REVCSV[("*_revisado.csv")]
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
| Veld | Revisión en el navegador: lista, detalle con la evidencia y la cita comprobada, decisiones con teclado, cobertura, entrega revisada e informe con las decisiones | `web/` | Hecho |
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

Probado desde un clon limpio con Python 3.13: los tests pasan sin red ni claves (1249 en unos 80 s) y `--demo` escribe el CSV y el informe.

Para ver Veld sin instalar nada, abre `web/index.html` en el navegador: sin servidor enseña la demo, hecha solo con `fixtures/`.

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
| `respuestas_entrega.csv` | **El fichero que se entrega**: las 5 columnas, cada celda en una línea (espacios y saltos reducidos a un espacio), UTF-8 sin BOM, fin de línea `\n`. Se escribe junto a `respuestas.csv` |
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

## Veld (revisión en el navegador)

Una página web (`web/index.html`) con un servidor que solo usa la biblioteca estándar de Python (`web/servidor.py`). Es para revisar rápido los avisos de una ejecución y, con «Nueva auditoría», lanzar una desde el navegador. La página no usa librerías externas y la revisión funciona sin internet.

```bash
python -m web.servidor                                   # salidas/ en http://127.0.0.1:8000
python -m web.servidor --salidas salidas/prueba --puerto 8002 --sin-ia
```

- `--salidas`: la carpeta con `informe.json` (por defecto `salidas/`).
- `--puerto`: por defecto 8000.
- `--sin-ia`: apaga la ayuda de Azure OpenAI aunque `.env` la tenga. Sin ella Veld funciona igual.
- `--host`: por defecto `127.0.0.1`, solo este equipo.
- `--conservar N`: cuántas ejecuciones lanzadas desde la página se guardan (por defecto 20; una del corpus ocupa unos 12 MB). Al arrancar y al terminar cada ejecución se borran las más antiguas que pasen de N, y los lotes de `datos/entradas/` sin ninguna ejecución y sin tocar en más de 7 días. Al arrancar se borran también las subidas que quedaron a medias (`.subiendo-*`). Nunca se borra la ejecución que se sirve ni la que está en curso. La consola dice lo que borra («Limpieza: 2 ejecuciones antiguas borradas…»).

Un solo Veld a la vez. Si el puerto ya lo tiene otro (en Windows también: el puerto se pide en exclusiva), o si otro Veld está usando `salidas/ejecuciones` (aunque sea en otro puerto), el segundo sale con un mensaje y no toca nada.

Qué hace (tres secciones en la barra superior: Inicio, Avisos y Cobertura):

- **Inicio:** cuántos avisos quedan por revisar y, en tarjetas, qué se ha encontrado por tipo y gravedad, dónde mirar primero, cómo se han leído los PDF y cuántos avisos hay en cada punto de IS.I.OR. Cada fila lleva a esos avisos y cada tarjeta se pliega desde su cabecera. En Avisos, la lista y Veld se pliegan a un lado con el botón de su cabecera. El logotipo lleva a Inicio y, al pasar el ratón por la cabecera de la página, aparece a su lado el eslogan: «Veld coteja cada documento. El auditor, por fin, audita.».
- **Semáforo de lectura:** el punto verde, ámbar o rojo de cada documento dice cómo se ha leído su PDF (sin problemas, conviene revisarla, con problemas). Avisos y Cobertura llevan su leyenda.
- **Avisos, en tres columnas:** la lista a la izquierda, el aviso en el centro y Veld, el asistente, a la derecha (en pantallas estrechas se abre desde el aviso).
  - La lista se filtra por estado, texto, tipo y familia, y se ordena por documento, gravedad o cláusula. La gravedad (alta, media, baja) solo es una ayuda visual: sale del tipo.
  - El aviso enseña el requisito en su sitio del documento, entre sus vecinos y con el fragmento resaltado, y las citas de la norma, del estándar o del documento marcadas «Cita comprobada en el original» cuando el código las ha encontrado en el texto real.
- **Decisiones con el teclado:** A aprueba, R rechaza, C abre «Corregir…» y U deshace; J y K (o las flechas) pasan de aviso, y / o Ctrl+K van a la búsqueda. Tras aprobar o rechazar, el aviso flotante ofrece «Deshacer» durante unos segundos.
  - Corregir permite cambiar tipo, veredicto, cláusula, ubicación y justificación, y el aviso queda «Aprobado con cambios».
  - Una corrección sin citas no se guarda.
  - Cada decisión va firmada con el nombre del revisor y la fecha.
- **Cobertura:** una matriz de documentos × IS.I.OR.200–260, con las cláusulas que ningún documento cubre.
- **Entrega revisada:** escribe `respuestas_revisado.csv` y `respuestas_entrega_revisado.csv` con «Todo menos lo rechazado» o con «Solo lo aprobado», y comprueba el formato.
  - Lo dudoso y lo que cumple nunca salen, y dos avisos que señalan lo mismo dan una sola fila.
  - La salida del grafo (`respuestas.csv`, `respuestas_entrega.csv`) no se toca.
- **Informe con tus decisiones:** el informe HTML con lo aprobado, lo rechazado y lo corregido, en una pestaña nueva. Tiene el mismo aspecto que Veld (logotipo, tema claro u oscuro, secciones que se pliegan) y sigue siendo un solo archivo sin JavaScript que se abre sin conexión y se imprime.
- **Nueva auditoría** (solo con el servidor), en tres pasos:
  1. Elegir PDF sueltos o carpetas enteras, o arrastrarlos. Se suben a `datos/entradas/<lote>/` con sus subcarpetas. Lo que no es `.pdf`, lo oculto y `__MACOSX` no se sube; los límites (50 MB por archivo, 500 MB y 500 archivos por lote) se comprueban antes de subir.

     La página y la línea de comandos no dejan fuera lo mismo, y ninguna de las dos cambia por eso lo que audita:
     - **Página:** no sube nada cuya ruta tenga un nombre que empiece por punto ni una carpeta `__MACOSX`, ni archivos ni carpetas. En «Qué se ignora» avisa de que la CLI sí auditaría los PDF de esas carpetas.
     - **CLI** (`python -m src.grafo <carpeta>`, con criba y con `--sin-criba`): solo deja fuera los archivos que empiezan por punto (`._x.pdf` de macOS, `.x.pdf`), que salen en el informe como «oculto». Los PDF dentro de carpetas ocultas o de `__MACOSX` y los que tienen el atributo oculto de Windows se auditan. De los de carpetas ocultas avisa en el log y en `informe.json` (`avisos_criba`).
  2. La criba (`src/criba.py`) mira solo la portada, sin Azure, y propone qué auditar. Ve los mismos PDF que el grafo sin criba (una sola lista, `src/rutas.py`), y todo lo que no se audita sale en el informe con su motivo. Se marca o desmarca cada PDF (solo los dudosos se pueden forzar; los duplicados y los PDF sin código no tienen casilla) y se elige si se usan el auditor IA y la lectura de figuras.
  3. El grafo corre en el servidor, cada ejecución en su carpeta (`salidas/ejecuciones/<lote>/<ejecución>`, sin las decisiones de otra), con su progreso por etapas y un botón para cancelarlo. Al terminar bien, Veld enseña esa ejecución; mientras tanto, y si falla, sigue la de antes sin tocarla.

  Con los 10 PDF del paquete de inicio: subir 0,3 s, criba 0,7 s y grafo sin auditor ni figuras 3,3 s (11 s hasta ver el Resumen, con el arranque de Python). Las decisiones que guarda el navegador van por ejecución: lo aprobado en una no aparece en otra, y una pestaña que se quedó con una ejecución vieja no puede escribir en la nueva (el servidor responde 409 «La ejecución ha cambiado: recarga la página» y la página ofrece recargar).

  Ctrl+C en la consola del servidor no le llega al grafo, que corre en otro grupo de procesos: lo para el servidor, y la ejecución queda «cancelado» con la frase «Cancelada al parar el servidor (Ctrl+C)». Si el servidor muere con una auditoría en marcha (cerrado a la fuerza, apagón…), en Windows el grafo muere con él. En cualquier sistema, al arrancar otra vez, el servidor termina el que siga vivo y la deja como «interrumpida». Solo lo hace si el servidor que la lanzó ya no existe: `proceso.json` guarda el pid y la hora de creación del grafo y de su servidor.

| 1. Elegir | 2. Criba | 3. Auditoría |
|---|---|---|
| ![Elegir los PDF](docs/img/veld/auditar-1-elegir.png) | ![Criba del lote](docs/img/veld/auditar-2-criba.png) | ![Auditoría en marcha](docs/img/veld/auditar-3-ejecucion.png) |
- **Tema claro u oscuro:** por defecto sigue al del sistema; el botón de la barra superior pasa a claro, a oscuro o de vuelta a sistema, y la página lo recuerda.

Lee la misma salida que el CSV: `informe.json`, que escribe el grafo, y `revision.json`, donde quedan las decisiones. `revision.json` es el mismo archivo que usa el panel de Streamlit, con la misma clave estable (documento | ubicación | tipo), así que lo que se decide en uno se ve en el otro.

Seguridad:
- Escucha solo en `127.0.0.1` y sirve una lista cerrada de archivos (nunca `.env`).
- **Solo atiende a su propia página.**
  - `Host` tiene que ser este equipo; si no, 403.
  - En un POST, un `Origin` de otra web da 403, y lo que no es `application/json` da 415.
  - La subida de PDF (`PUT`) exige además `Origin` propio y `application/pdf`.
  - Así, otra web abierta en el navegador no puede cambiar decisiones ni escribir la entrega.

Las rutas, las respuestas y los errores están en [`docs/veld-contrato.md`](docs/veld-contrato.md).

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

El corpus oculto se audita con un solo comando, sin intervención y sin la clave. **El fichero que se entrega es `respuestas_entrega.csv`** (la CLI lo imprime al final como «FICHERO A ENTREGAR»): solo las 5 columnas, una línea por fila, UTF-8 sin BOM. Se entrega **comprimido en un zip** y **nunca se abre con Excel** (al guardar cambia separadores, codificación y fechas). `respuestas.csv` sigue siendo el que mide `evaluar`.

```bash
PYTHONHASHSEED=0 python -m src.grafo <carpeta del corpus> --tiempo-max 38
# PowerShell: $env:PYTHONHASHSEED = "0"; python -m src.grafo <carpeta del corpus> --tiempo-max 38
```

Deja `salidas/respuestas.csv` validado (código de salida 0). En el ensayo final en frío sobre `main` (11376f2, 26/11 17:57) tardó 5 min 21 s en los 75 PDF (grafo 314 s, código de salida 0). `--tiempo-max 38` es la red de seguridad frente a los 45 min del reto: a los 38 min corta la etapa en curso y cierra sin LLM en unos segundos (como mucho 2 min), así que el CSV está antes de los 40 min. `PYTHONHASHSEED=0` es la misma semilla de las referencias de abajo.

## Resultados (75 PDF, puntuador oficial)

Medidas con `python -m evaluacion.medir` sobre `main`, **en frío** (caché vacía) y **sin núcleo**, que es como se calcula la nota. Referencia de la organización: F1 ≥ 0,60 y ≥ 80 % de cláusulas correctas.

| Fecha | `main` (commit) | Qué entra | F1 | P | R | Aciertos | Cláusula | Grafo |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 25/11 23:21 | 1638833 (= 0da0181 + evaluación) | Extractor y reglas; sin auditor, OCR ni visión | 0,386 | 0,827 | 0,251 | 43/171 | 93 % | 231 s |
| 26/11 08:59 | 88a9ced | Grafo completo: auditor, OCR y visión de figuras | 0,682 | 0,948 | 0,532 | 91/171 | 97 % | 404 s |
| 26/11 11:25 | 0861b20 | Reglas de registros, cobertura y proveedores (!19, !22) | 0,884 | 0,986 | 0,801 | 137/171 | 98 % | 622 s |
| 26/11 12:01 | 0941670 | Trazabilidad del auditor (!21) y cruces (!20, !23) | 0,925 | 1,000 | 0,860 | 147/171 | 98 % | 650 s |
| 26/11 13:48 | 8f50f76 | Cruces 2 (!29), cobertura por alcance (!27), concurrencia del auditor (!24), robustez del OCR (!26) y salud por documento (!35, !36) | 0,944 | 1,000 | 0,895 | 153/171 | 99 % | 357 s |
| 26/11 17:57 | **11376f2** | Salud 2 (!39), OCR dudoso (!41), valores del estándar (!42), UTF-8 en la evaluación (!40), auditor estable (!43) y salvaguardas del crítico (!44) | **0,991** | **0,994** | **0,988** | **169/171** | **99 %** | **314 s** |

- Con núcleo (213 defectos), 11376f2 da F1 0,935 · P 0,995 · R 0,883 · cláusula 98 % · 188/213 (8f50f76: F1 0,894 · P 1,000 · 172/213).
- 11376f2 tarda 314 s: extractor 107 s, salud 0,2 s, auditor 138 s, figuras 58 s, reglas 8 s y el resto, 3 s (8f50f76: 357 s, con el auditor en 167 s gracias a la concurrencia de !24; antes, 475 s).
- Por origen, 11376f2 acierta 137 con código (104 reglas y 33 cruces), 25 con el auditor y 7 con visión, con 1 falso positivo (regla de valor en prosa); 537 filas en el CSV, 74 documentos en verde y 1 en ámbar (SUP-SEC-VIG) (8f50f76: 90, 18, 13, 26 y 6; 481 filas).
- La de 0861b20 se midió con `src.grafo` directamente, sin fijar `PYTHONHASHSEED`; las demás, con semilla 0.
- La lista completa, con los aciertos por canal y por familia, está en `evaluacion/NOTAS.md`.
- **Sin Azure** (30/11, `6c237b1`, `--sin-auditor --sin-figuras`, sin OCR): solo con las reglas en código, **F1 0,792 · P 1,000 · R 0,655 · 112/171 · cláusula 100 %**, sin ningún falso positivo. Se pierden la prosa que juzga el auditor (26 de 35), las 7 figuras y los dos escaneados con clave (proveedores 0/18 y auditoría 0/7), que necesitan Document Intelligence. Las tablas y los cruces se mantienen (cruzado 46/47, registros operativos 61/61).

### Robustez ante escaneados degradados

El puesto 1 generó escaneados sintéticos de los 14 documentos con clave sin núcleo (171 defectos), a cuatro niveles de degradación, y los pasamos por Document Intelligence. Cada variante es el corpus de 75 con esos 14 sustituidos por su escaneado; se mide con caché, semilla 0 y `evaluar --sin-nucleo`. Con los PDF nativos, el mismo código da 167/171 y 1 falso positivo. Lo que se busca es que la **precisión no baje**: perder recall en un documento ilegible es aceptable, inventar defectos no. Con las salvaguardas del crítico (!44), los falsos positivos bajan en los cuatro niveles; los aciertos que se pierden son defectos reales que caen en una tabla apartada o en un escaneado ilegible, y siguen en el panel como Requiere revisión.

| Nivel | Degradación | `confianza_ocr` (semáforo) | Aciertos antes → después de !44 | Falsos positivos antes → después |
| --- | --- | --- | --- | --- |
| n1 | 170 ppp, giro 1° | 0,885–0,992 (14 verdes) | 156 → 153 | 79 → **1** |
| n2 | 150 ppp, giro 2°, ruido y desenfoque | 0,872–0,990 (14 verdes) | 156 → 152 | 83 → **3** |
| n3 | 150 ppp, giro 2,5°, más ruido, JPEG 35 % y sello | 0,767–0,968 (11 verdes, 3 ámbar) | 149 → 148 | 65 → 61 |
| n4 | 100 ppp, giro 3°, ruido, JPEG 25 % y sello | 0,392–0,828 (12 ámbar, 2 verdes) | 39 → 34 | 26 → **5** |

- Las salvaguardas solo miran números y la traza, nunca el texto: **OCR dudoso** (`confianza_ocr` < 0,65 → todo el documento a revisión), **ráfaga** (una regla que marca ≥ 50 % de las filas de una tabla de ≥ 10 → esas filas a revisión) e **ID no encontrado** en un escaneado con `confianza_ocr` < 0,85 (referencias rotas y cruces de matriz → revisión).
- En n4 salen además 25 filas menos en IVS-SEC-MDR, fuera de la clave: no estaba degradado, pero cruzaba con la SRS-SEC-MDR mal leída.
- Con los 75 nativos el CSV sale idéntico con y sin !44 (la mayor proporción de una regla en una tabla es 3 de 8, y los escaneados reales dan 0,871–0,933).

## Límites conocidos

- **El 0,991 de 11376f2 sobreestima la nota.** Unos 51 de sus aciertos salen de reglas que solo disparan en documentos con clave, sobre todo cruces entre registros ACC, FOR, PER, VUL y CAM. Se contaron en 143c662, y la densidad fuera de la clave no ha cambiado desde entonces. `docs/memoria.md` (§7, «Generalización») estima entre 0,70 y 0,90 en el corpus oculto. Es una estimación, no una medida.
- **La precisión medida solo vale para los documentos de la clave** (14 sin el núcleo). Para vigilar el sobreajuste se cuentan las filas fuera de ella: en 8f50f76, 309 en 49 documentos, 6,31 por documento frente a 10,93 en los de la clave (en 0941670, 6,12 frente a 9,28).
- **El auditor no es determinista.** Con el mismo código, sus falsos positivos van de 0 a 2 entre ejecuciones, y su tiempo, de unos 7 min a 17 min en el peor caso medido.
- **Quedan 2 defectos sin detectar sin núcleo** en 11376f2 (18 en 8f50f76; los 2 son de prosa). En 0941670 eran 24, y todos tenían su requisito extraído: 20 de tablas o cruces donde una regla no disparaba (los cruces 2 recuperaron 6), 3 del auditor y 1 de visión.
- **Un escaneado ilegible no inventa defectos, pero se pierde.** Con un sintético de REG-ACC-2026 a 100 ppp, girado, con ruido y sello (confianza media del OCR del 56 %) salían 271 filas, ninguna de las 18 del PDF limpio. Desde !41 la salvaguarda de OCR dudoso manda todo el documento a revisión: 0 filas en el CSV, y también 0 aciertos.
- **Un escaneado medio (n3) aún da falsos positivos: 61** con los 14 documentos de la clave degradados. 51 son celdas mal leídas que una regla toma por un valor: códigos de cambio («RRE-2026-007» por «RFC-2026-007»), fechas rotas («2026883-24», «2076-03-31»), un «Sí» leído «Sf» o «SE», el texto del sello dentro de una celda. Otros 7 son defectos reales con la ubicación estropeada (la tabla pierde su «Tabla N» o el ID se lee «P. 25»), y 3 son del auditor. Por documento: REG-VUL-2026 27, SUP-SEC-HAL 7, REG-ACC-2026 7, REG-FOR-2026 6, REG-BKP-2026 5 y 9 repartidos. El semáforo deja 11 de los 14 en verde (0,767–0,968), así que las salvaguardas no los apartan. Lo trata el puesto 2 en `reglas.py`: no fiarse de un valor que no se interpreta. El MR del puesto 2 queda fuera de la entrega: n3 sigue en 61 [viernes].
- El CSV es progresivo por etapa, no por documento: si se corta el auditor, se pierde lo que llevaba de esa etapa (su caché en disco se conserva para la siguiente ejecución).

## Cómo trabajamos

- `CLAUDE.md`: contexto común de Claude Code. Cada persona crea su `CLAUDE.local.md` con su puesto (`docs/puestos/README.md`). Reglas por carpeta en `.claude/rules/`.
- Una rama por tarea; a `main` solo se llega por merge request. Skills: `/empezar <issue>`, `/terminar`, `/evaluar`, `/integrar`, y el agente `revisor`.
- Al acabar cada turno, Claude Code ejecuta los tests (hook en `.claude/settings.json`), y no puede leer `.env`.
- Dueños de cada carpeta: `docs/equipo.md` · decisiones: `docs/decisiones.md` · estado de cada módulo: su `NOTAS.md` · memoria: `docs/memoria.md`.

## Equipo

| Persona | Qué hizo |
| --- | --- |
| Hugo Valea | Lectura de PDF, tablas, OCR, STD-SEC-001 y LISTA-DOC; declaraciones de proveedores y cruces |
| Nicolás Hernández Martín | Normativa y auditor LLM; asistente de IA de Veld (`/api/ayuda`) |
| Gonzalo Leis Varela | Reglas en código y registros; primera versión de Veld |
| Jose Carlos Tenreiro | Evaluación con el kit oficial, visión de figuras y la memoria |
| Francisco Martínez Ortiz | Grafo, trazabilidad, crítico, revisión humana, panel, informe e interfaz de Veld; integración de los merge requests |

## Trabajo futuro

Ramas que se quedaron fuera de `main`:

| Rama | Qué tiene | Estado |
| --- | --- | --- |
| `costes-por-ejecucion` | Coste de cada ejecución del auditor (llamadas, tokens de entrada, cacheados y de salida, y su precio) a partir de `datos/costes/auditor.jsonl`, en `evaluacion/NOTAS.md`. Una pasada del auditor costó unos 0,25 $ el 26/11 | Solo documentación; se puede integrar tal cual |
| `issue-48-concurrencia` | Auditor con 8 llamadas a la vez, reintentos ante 429 y tiempo máximo por llamada | Lo esencial ya entró en `main` con el MR !24; la rama solo guarda una mezcla posterior de `main` y se ha quedado atrás |
| `issue-contradicciones-embeddings` | Pares de requisitos cercanos por embeddings para buscar contradicciones en documentos grandes (hasta 15 pares por documento, en una llamada más) | Medido en frío sin núcleo: mismo F1 y misma precisión que su base. No recuperó la contradicción que buscaba: el par llegaba al LLM, pero no la marcaba como contradicción |

Lo que no dio tiempo a hacer (más detalle en `docs/memoria.md`, §11):

- **Reglas generales para los registros que no están en la clave** (REG-PER, REG-CAM, REG-NOT), en vez de reglas que solo disparan en los que conocemos. Es el mayor riesgo para generalizar a un corpus nuevo.
- **Validar el OCR celda a celda** antes de que una regla use el valor: con escaneados de calidad media (n3) aún salen 61 falsos positivos.
- Más detección en auditorías escaneadas, riesgos, verificación e interfaces.
- Visión estable entre pasadas, sin falsos positivos nuevos.
- Estimar la precisión fuera de la clave revisando 30 filas a mano.
- Para producción: Veld dentro de la plataforma de datos de la organización con inicio de sesión corporativo, PDF leídos en un proceso aislado sin red ni claves, y las decisiones de `revision.json` como registro de auditoría.

## Licencia y datos

El código está bajo licencia [MIT](LICENSE), a nombre del equipo. Las bases del IndesIAhack piden una licencia permisiva para lo que se desarrolla durante el evento.

El corpus de NIMBUS Aerospace (los 75 PDF), la clave de desarrollo y el puntuador oficial son de la organización y **no están en este repositorio** (`.gitignore`). Para probarlo sin ellos están `python -m src.grafo --demo` y la demo de Veld, que solo usan `fixtures/`. `fixtures/normativa_extracto.xml` es un extracto de Part-IS de las Easy Access Rules de EASA, y los textos de `fixtures/` son de ejemplo, no la norma real.
