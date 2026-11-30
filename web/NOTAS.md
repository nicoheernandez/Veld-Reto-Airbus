# Interfaz web (Veld) · puesto 4, acordado con el puesto 5

Contrato con el backend: `docs/veld-contrato.md` (ejemplos de cada respuesta en `fixtures/veld/`).

Una segunda interfaz de revisión, junto a la de Streamlit (`app.py`, que se queda como respaldo). No toca el grafo ni el CSV, así que no cambia el F1.

## Uso
1. Primero hay que tener una ejecución: `python -m src.grafo datos/corpus` (o `--demo`).
2. Arrancar el servidor con `python -m web.servidor` y abrir http://localhost:8000. Para ver otra ejecución, `--salidas DIR`. Para cambiar de puerto, `--puerto N`.
3. Sin servidor (abriendo `index.html` con doble clic) o con `?demo`, la página enseña los datos de demostración. Con «Abrir carpeta…» se carga una carpeta `salidas` a mano.

## Qué hace el servidor (`web/servidor.py`, solo biblioteca estándar)
- Sirve la página y, de la carpeta de salidas, solo `informe.json`, `documentos_info.json` y `revision.json`. Cualquier otra ruta da 404, también `respuestas.csv`, `.env` y `../`.
- `GET /api/estado` devuelve `{"asistente": false, "hallazgos": n}`. Con `asistente: false`, los botones de ayuda con IA no aparecen.
- `POST /api/revision` recibe aprobar, rechazar o deshacer y los guarda en `revision.json` con `decidir`, `clave` y `guardar` de `src/informe/revision.py`. Es el mismo archivo y la misma clave que el panel de Streamlit, así que las dos interfaces se ven las decisiones mutuamente. Si el aviso ya no está en `informe.json`, responde 409. «Corregido» (editar campos) solo se hace desde Streamlit.
- La página guarda también cada decisión en el navegador (`localStorage`). Si el servidor falla, avisa y la decisión se puede exportar con «Exportar revisión».
- `respuestas.csv` no se regenera desde la web: el entregable sale del grafo y, si hace falta, de Streamlit.

## Datos de demostración
`web/index.html` lleva incrustada la salida de `src.grafo --demo` (solo `fixtures/`). El diseño original traía códigos, ubicaciones y justificaciones del corpus real. No se pueden subir (son parecidos a la clave), así que se sustituyeron. Si cambian los fixtures o el contrato del informe, hay que regenerarla con `python -m web.demo`. El test `test_la_demo_de_la_pagina_sale_solo_de_fixtures` falla si alguien vuelve a pegar datos del corpus.

## Semáforo de salud
- Sale de `informe.salud` (`src/agentes/salud.py`, puesto 1), emparejado por código o, si no lo trae, por el nombre del PDF, igual que `app.semaforos`.
- Se ve en el Resumen («Cómo se han leído los documentos», con los ámbar y rojos primero), junto a cada documento en la lista y en Cobertura, y en el detalle con los motivos y la confianza del OCR.

## Ayuda con IA (`web/ayuda.py`, `POST /api/ayuda`)
- «Explícamelo» y «Redacta la corrección». Aparecen solos si `.env` tiene el chat de Azure (`AZURE_OPENAI_*` y `AZURE_OPENAI_DEPLOYMENT_CHAT`); `python -m web.servidor --sin-ia` los apaga.
- El LLM solo ve la prueba del aviso: texto del requisito, fragmento señalado, justificación, citas verificadas y recomendación. Nada más del documento ni de otros avisos.
- Salida estructurada validada con Pydantic. La corrección solo puede sustituir un fragmento literal del requisito; si no, se da como acción. Los números que no salen en la prueba vuelven en `sin_fuente` y la página pide comprobarlos. Lo que falta va entre corchetes.
- Cada respuesta se guarda en memoria por aviso y modo mientras el servidor esté arrancado (misma pregunta, misma respuesta, sin volver a pagar). Si Azure falla: 503 con el motivo y la revisión sigue.

## Comprobado (26/11)
- `tests/test_web.py`: 19 tests; la batería completa da 966 pasados.
- En Chrome con la ejecución real (75 documentos, 480 avisos), sobre una copia de `salidas/`: resumen, lista, detalle, cobertura, aprobar y deshacer (llegan a `revision.json`), sin errores de consola.

## Entrega revisada desde la página (27/11, parte 1 de la noche)
- Botón «Generar entrega revisada» en la barra lateral y en el Resumen. Solo aparece con el servidor y sus salidas, nunca con la demo ni con una carpeta abierta a mano (`conServidor`).
- Abre un `<dialog>` con los dos alcances del contrato, `todo` y `aprobados`, y sus filas, sacadas de `GET /api/resumen` (`filas_csv`).
- Qué entra en cada alcance (`src/informe.elegir`): solo «No cumple», con las correcciones aplicadas y una fila por defecto. `todo` quita lo rechazado y deja lo que sigue por revisar; `aprobados` deja solo lo aprobado o corregido.
- Antes de generar, la página relee `revision.json` del servidor. Si hay decisiones que solo están en este navegador, no deja generar hasta enviarlas («Enviar las decisiones al servidor»).
- Resultado: filas, los dos ficheros `_revisado`, fecha y `problemas` del formato. Los errores (409 por un fichero abierto, 400, 404) salen con la frase del servidor.
- Probado en Edge contra la salida del corpus oculto: aprobados 3 filas, todo 528 con 1 rechazado, 409 con `respuestas_revisado.csv` abierto. `respuestas.csv` y `respuestas_entrega.csv` tienen el mismo hash antes y después.

## Corregir un aviso desde la página (27/11, parte 2 de la noche)
- Botón «Corregir…» (tecla C) en la barra de acciones de un aviso pendiente. Solo aparece con el servidor y sus salidas (`conServidor`), como la entrega.
- El formulario sale bajo el detalle, sin repintarlo, con los valores actuales: tipo (los 5), veredicto, cláusula (IS.I.OR.200-260 o «—», con sugerencias), ubicación y justificación.
- Se envía `POST /api/revision` con `estado: "corregido"`; en `correccion` va solo lo que cambia. Hace falta el nombre del revisor, como al aprobar, y sin ningún cambio no se envía nada.
- 400 y 409: la frase del servidor sale junto al formulario y no se guarda nada en el navegador. Con 200 se guarda lo que devuelve el servidor y se pasa al siguiente pendiente, como al aprobar.
- La lista, el detalle y los filtros pintan lo corregido con `efectivo(it)`, el equivalente de `revision.aplicar`. El detalle enseña «Corregido por…» con el valor anterior y el nuevo.
- La clave sigue saliendo del tipo original, como en el servidor. Deshacer (U) lo devuelve a pendiente y lo quita de `revision.json`.
- Probado en Edge con la salida del corpus oculto: el 400 por una cláusula mal escrita no guarda nada; la corrección queda en `revision.json` como «corregido»; la entrega «aprobados» da 1 fila con el tipo y la cláusula corregidos; al deshacer, `revision.json` vuelve a `{}`. Los hashes de `respuestas.csv` y `respuestas_entrega.csv` no cambian.

## Informe con tus decisiones (27/11, parte 3 de la noche)
- Enlace «Informe con tus decisiones» en el Resumen, junto a los otros dos botones, y en la barra lateral. Solo aparece con el servidor y sus salidas (`conServidor`).
- Abre `GET /api/informe.html` en otra pestaña (`target="_blank" rel="noopener"`). Su `title` avisa de que refleja lo guardado en el servidor (`revision.json`) y de que lo que solo está en el navegador no sale.
- Probado en Edge: tras corregir SEC-REQ-011, el informe sale con la cláusula IS.I.OR.205, la justificación nueva y «revisión: corregido». Al deshacer, el informe vuelve a lo de Veld y `revision.json` a `{}`.
- Arreglo de la parte 2: la tecla C llegaba al desplegable de tipo recién enfocado y lo cambiaba a «Cobertura faltante». Ahora hace `preventDefault`, y un test lo vigila.

## Personalización (27/11, parte 4)
- a) Selector «Orden» en la cabecera de la lista. Tres órdenes:
  - Por documento: el de siempre y el que sale por defecto.
  - Por gravedad: No cumple → Inconsistencia → Trazabilidad incorrecta → Cobertura faltante → No verificable; dentro de cada tipo, por confianza de mayor a menor; lo que cumple, al final.
  - Por cláusula: de IS.I.OR.200 a IS.I.OR.260, con «—» al final.
- La lista se agrupa por lo mismo que ordena. Fuera del orden por documento, cada aviso lleva su documento.
- `ordenar` solo reordena una copia; usa los valores corregidos, como lo que se pinta. El aviso elegido sigue elegido al cambiar de orden.
- Probado en Edge: los tres órdenes muestran los mismos 554 avisos; «Por documento» da el mismo orden que antes; ningún dato cambia; sin errores de JavaScript.
- Arreglo: con una carpeta abierta a mano y el servidor encendido, las decisiones ya no se envían a `api/revision`. Los avisos son de otro informe y podían caer en otro hallazgo del `revision.json` del servidor. `conEntrega` se llama ahora `conServidor` y también la usa `sincronizar`.
- Arreglo (`web/servidor.py`): `POST /api/revision` pasa por `_datos`, igual que la API de datos. Con `revision.json` abierto en otro programa, el servidor contesta 409 «revision.json está abierto en otro programa: ciérralo y repite»; antes cortaba la conexión y la página decía «Sin conexión». Sin informe, el 404 conserva su frase de siempre, sin rutas de la máquina. En `_datos`, `PermissionError` y `LookupError` comparten el 409.
- Limpieza sin cambiar el comportamiento: fuera el código muerto (`huecos` estaba dos veces y `revisado` no se usaba). Los avisos del formulario de corregir y del diálogo de entrega comparten `.alerta` y `.pie`. En `tests/test_web.py`, un solo `_api`; `_post` es `_api` sobre `/api/revision`.
- Pendiente para cuando entre el MR 69 (test de navegador): una sola `api()` para los `fetch` y que las teclas A/R/C/U pulsen el botón visible. Rompen aserciones que leen el texto del HTML, que antes tienen que pasar al test de navegador: en `tests/test_web.py`, `test_la_pagina_guarda_en_el_servidor_solo_si_lo_hay` (`fetch("api/revision"`), `test_la_pagina_entrega_solo_con_servidor_y_tras_confirmar` (`fetch("api/entrega"` solo en `generarEntrega`, `fetch("api/resumen"` en `abrirEntrega`), `test_la_pagina_usa_los_alcances_del_contrato_y_no_nombra_la_salida_del_grafo` (el cuerpo del alcance) y `test_la_correccion_solo_viaja_con_corregido_y_solo_con_servidor` (`fetch("api/revision"` dos veces, `if (!r.ok) throw` antes de `S.local[it.clave] = d` en `guardarCorreccion` y la tecla C con `preventDefault`). Aquí se quedan dos guardas sueltas: `api/entrega` solo desde el diálogo y `correccion` solo con «corregido».
- Arreglo: sin red, aprobar, corregir, abrir la entrega y generarla enseñaban el mensaje del navegador («Failed to fetch» en Edge y Chromium, otro en Firefox y Safari). Ahora solo el rechazo del propio `fetch` cuenta como «Sin conexión…», con la frase de siempre de cada sitio; cualquier otro fallo enseña su mensaje. En `sincronizar`, un error sin frase da «El servidor ha respondido N», como en los demás. Probado en Edge contra el 8002: con `revision.json` bloqueado, aprobar y corregir enseñan la frase del 409; con el servidor parado, las cuatro acciones enseñan «Sin conexión…».
- Accesibilidad, sin cambiar nada de lo que se ve:
  - Aprobar, Rechazar, Corregir… y Deshacer llevan `aria-keyshortcuts`, y su `<kbd>` lleva `aria-hidden`, así que el nombre accesible es solo «Aprobar», etc.
  - La decisión del detalle es `#decision` con `role="status"`.
  - El contador de «Avisos» queda fuera del nombre: `aria-hidden` en el número, que pasa a ser la descripción (`aria-describedby`).
  - Cada aviso de la lista lleva `data-clave`, la clave documento | ubicación | tipo de `revision.json`, igual a `clave()` del servidor. Es estable entre ejecuciones, pero no única: en el corpus oculto hay 554 avisos y 538 claves, porque los avisos con el mismo documento, ubicación y tipo comparten clave y decisión.
- Arreglo e (`web/servidor.py`, contrato v1.3 §6): el servidor solo atiende a su propia página.
  - Antes, desde cualquier web abierta en el navegador, un `fetch` no-cors con `text/plain` a `/api/revision` cambiaba `revision.json`, porque es una petición simple y no hay preflight. Lo mismo pasaba con `/api/entrega` (escribe los CSV) y `/api/ayuda` (gasta Azure). Con DNS rebinding se podía leer `informe.json`.
  - Ahora, en GET y POST, `Host` tiene que ser `127.0.0.1`, `localhost` o `[::1]` (o el de `--host`) con su puerto; si no, 403. En POST, además, un `Origin` ajeno da 403, y un `Content-Type` que no es `application/json` da 415. Sin `Origin` se acepta.
  - Antes de responder, el servidor lee el cuerpo sin usarlo; si no, Windows corta la conexión.
  - La página no cambia. En `tests/test_web_datos.py`, el POST de `test_sin_informe_404` ahora manda `application/json`; antes no mandaba ninguno, y urllib ponía form-urlencoded.

## Auditar desde la página: servidor (28/11, rama criba-y-selector, fase 3)
- `web/analisis.py` (nuevo): lotes en `datos/entradas/<id>/`, subida de PDF con sus subcarpetas, criba del lote y una ejecución del grafo en un subproceso (`PYTHONHASHSEED=0`, una a la vez). Rutas en el contrato v1.4, §10. Al principio, en `salidas/ejecuciones/<lote>`; desde los arreglos de la revisión (abajo), cada ejecución en `salidas/ejecuciones/<lote>/<ejecución>`.
- `web/servidor.py`: la carpeta servida vive en `Analisis.carpeta` y cambia al terminar bien una ejecución. `PUT` nuevo solo para la subida (Origin obligatorio, `application/pdf`). Al parar con Ctrl+C se cancela la ejecución en marcha.
- Tests: `tests/test_web_analisis.py`, con un lanzador falso (ni Azure ni el grafo real).
- Prueba real (28/11): 9 PDF del nivel 1 + la guía del reto + un .txt. El .txt da 400 (no es .pdf) y renombrado a .pdf, 400 (no empieza por %PDF-); la criba deja fuera la guía (sin código); auditar sin auditor ni figuras tarda 3,2 s con la caché y da 31 filas; el servidor pasa a servir la ejecución, y su informe lista la guía como descartada.
- Falta la página (fase 4).
## Auditar desde la página: «Nueva auditoría» (28/11, rama criba-y-selector, fase 4)
- `web/index.html`: vista nueva en tres pasos (elegir y subir, criba, ejecución). Qué hace cada paso: contrato v1.5, §10.1. Sin librerías y con el mismo estilo; pasos, tabla, opciones y etapas con nombres accesibles (`aria-current="step"`, casillas «Auditar <archivo>», barra con `aria-valuetext`).
- Decisiones del navegador por ejecución (contrato §2.1): clave `veld:decisiones:<sirviendo o salidas>:<huella de informe.json>`. La de antes (`sha256_documento`) era igual en dos ejecuciones de los mismos PDF. Las antiguas solo pasan a una ejecución si su `revision.json` tiene la misma decisión.
- «Abrir carpeta…» pasa a «Abrir resultados…». En «Nueva auditoría», lo que se arrastra son PDF; en las demás vistas, la carpeta de resultados.
- Servidor: `GET /api/ejecucion` da también `etapas`. Dos arreglos de la fase 3 que salieron en la prueba real:
  - Subidas a la vez: un 400 «sale del lote» falso, en 1 de cada 6 subidas del corpus. Se debía a resolver la ruta fuera del cerrojo mientras otra subida creaba la carpeta.
  - Al cancelar, `segundos` era el de la última etapa (4,4 s) y no el real.
- Tests:
  - `tests/test_web.py`: límites, etapas y niveles iguales a los del backend; rutas de §10; clave por ejecución.
  - `tests/test_web_navegador.py`: flujo completo, cancelar, decisiones de dos ejecuciones, decisiones antiguas y vista sin servidor. Usan Playwright y el lanzador falso. Para correrlos: `pip install playwright` y `VELD_NAVEGADOR=msedge`.
  - `tests/test_web_analisis.py`: subidas a la vez y segundos al cancelar.
- Prueba real (28/11, Edge contra `python -m web.servidor`):
  1. `../02_paquete_inicio_NIMBUS` con «Elegir carpeta…» da 13 archivos y 10 PDF. Se ignoran el .csv y los dos .md. La criba descarta `ENUNCIADO_por_niveles.pdf` (sin código en la portada; 3 páginas) y deja 9 documentos y 65 páginas, ninguna escaneada. Tiempos: elegir 0,1 s, subir 0,3 s, criba 0,7 s, grafo sin auditor ni figuras 3,3 s y 11 s desde «Auditar» hasta el Resumen (el arranque de Python y la carga de la normativa van antes de la primera etapa). El Resumen enseña esa ejecución: 9 de 9 documentos y 32 avisos, todos de reglas.
  2. `datos/corpus` da 75 PDF, subidos en 2,4 s y cribados en 6,1 s: 75 a auditar, 571 páginas, 50 de ellas al OCR. Con auditor y figuras, el extractor empieza a los 6,7 s y la salud a los 11,2 s. «Cancelar» en la salud responde en 0,2 s. No queda ningún proceso `src.grafo`, `progreso.json` queda `cancelado` (etapa salud, 8,1 s) y el servidor sigue con la ejecución del paquete.
  3. Capturas en `docs/img/veld/auditar-{1-elegir,2-criba,3-ejecucion}.png`, solo con el paquete de inicio.

## Arreglos de la revisión independiente (28/11, rama criba-y-selector; contrato v1.6)
- **Una carpeta por ejecución.** Antes, reauditar un lote escribía en `salidas/ejecuciones/<lote>`, la carpeta que se podía estar sirviendo: quedaba el `informe.json` de una ejecución con el `respuestas.csv` de otra, y el `revision.json` pasaba de una a otra. Ahora cada ejecución tiene su id y su carpeta (`salidas/ejecuciones/<lote>/<ejecución>`), que empieza sin `revision.json`, y la servida solo cambia cuando una termina bien. `GET /api/ejecucion` da `id` (de la ejecución) y `lote`; `sirviendo` es `<lote>/<ejecución>`.
- **La ejecución que tiene cargada la página.** `informe.json` llega con la cabecera `X-Veld-Ejecucion` (carpeta + huella de esos bytes) y la página la manda como `ejecucion` en `/api/revision`, `/api/entrega` y `/api/ayuda`. Si ya no es la que se sirve: 409 «La ejecución ha cambiado: recarga la página» con `recargar: true`, sin escribir nada; la página lo avisa arriba con un botón «Recargar». Antes, rechazar en una pestaña vieja rechazaba otro hallazgo de la nueva (mismo H-xxx y documento) con un 200.
- **Subidas.** El cuerpo se lee a un temporal fuera del cerrojo del lote, y el servidor cierra una conexión callada a los 30 s (`TIMEOUT`): una subida a medias ya no bloquea el lote. Reglas nuevas de ruta, iguales en `motivoRuta`: reservados con espacios o puntos antes de la extensión, CONIN$, CONOUT$, COM/LPT con superíndices, controles de dirección y MAX_PATH de Windows (400 con frase; el lote dice su `max_ruta`). El Content-Type se compara entero.
- **Matar el servidor.** `proceso.json` guarda pid y hora de creación del subproceso. Al arrancar, `Analisis.recuperar` termina el grafo que siga vivo (si es el mismo proceso) y deja esas ejecuciones en `interrumpida`. En Windows, además, el subproceso va en un Job Object con «matar al cerrar» (ctypes, sin dependencias): muere con el servidor aunque sea a la fuerza. Fuera de Windows solo queda lo primero (en Linux reconoce el proceso por `/proc`; en macOS no lo termina, solo lo marca).
- **Auditar.** De la validación al lanzamiento se tiene el cerrojo del lote y se copian los bytes de `criba.json` que se han validado: una subida ya no puede dar un 500 borrándolo entre medias. Solo se fuerzan los dudosos.
- Lo de la criba y `--criba-previa` (lista común, ocultos en `descartados`, emparejar por SHA-256, sin rutas absolutas en el informe): `src/criba.py`, `src/rutas.py` y `docs/decisiones.md`.

## Segunda revisión independiente (29/11, rama criba-y-selector; contrato v1.7)
- **Un solo Veld.** Un segundo servidor mataba la auditoría del primero: `recuperar()` iba antes de abrir el puerto, en Windows `_es_grafo` siempre da True y el puerto se podía enlazar dos veces (SO_REUSEADDR). Ahora `servidor.arrancar` coge primero el puerto (`Servidor`: sin SO_REUSEADDR y con SO_EXCLUSIVEADDRUSE en Windows), después el cerrojo de `salidas/ejecuciones/.veld.lock` (`analisis.tomar_cerrojo`: msvcrt o fcntl) y solo entonces llama a `recuperar` y `limpiar`. Si falta cualquiera de los dos, sale con una frase sin tocar nada. Además, `proceso.json` guarda el pid y la hora de creación del servidor, y `recuperar` no toca la ejecución de un servidor que sigue vivo.
- **Ctrl+C.** El grafo va en otro grupo de procesos (`CREATE_NEW_PROCESS_GROUP`; fuera de Windows, `start_new_session`): el Ctrl+C de la consola no le llega. Lo para el servidor (`Analisis.parar`), y queda `cancelado` con «Cancelada al parar el servidor (Ctrl+C)», aunque el grafo acabe de morir con `error`.
- **Limpieza** (`--conservar N`, 20 por defecto). Al arrancar y al terminar cada ejecución se borran las que pasan de N (por el id, que empieza por la fecha) y los lotes sin ejecuciones de más de 7 días (por la última escritura dentro). Al arrancar se borran también los `.subiendo-*`. Nunca se borra la servida ni la de `/api/ejecucion`. Lo que no se puede borrar (un archivo abierto) se queda, y la consola dice lo borrado.
- **Página.** «Qué se ignora» dice que la CLI sí auditaría los PDF de carpetas ocultas o de `__MACOSX` (solo si hay alguno que la CLI auditaría: los que empiezan por punto, tampoco).
- Tests que antes pasaban con el código roto: atar el proceso (Atadura falsa inyectada) y `main` de verdad (puerto ocupado → no recupera; recupera y limpia después de puerto y cerrojo; Ctrl+C → `cancelado`).
- **Encontrado en la prueba real: `progreso.json` final perdido.** En Windows, `os.replace` falla si otro proceso tiene el destino abierto, aunque sea para leerlo. Si Veld leía `progreso.json` para `/api/ejecucion` justo cuando el grafo escribía «terminado», ese último progreso se perdía: una auditoría que había ido bien (código 0) salía como «error… (código 0)» y no se servía. Pasó 1 de 2 veces con la página consultando cada 0,5 s. Ahora el grafo y el servidor sustituyen con `src.rutas.sustituir`, que reintenta durante 2 s.

## Rediseño de la interfaz (30/11, portfolio)
Elegido por el equipo sobre un lienzo de maquetas: disposición «lista, documento y Veld» y sin compilación (sigue siendo un solo `index.html`, sin Node ni dependencias). Estética de neutros zinc con microinteracciones cortas. La API, el contrato y lo que se guarda no cambian.
- **Barra superior** en lugar de la barra lateral: logotipo, secciones (Inicio, Avisos, Cobertura) con una pastilla que se desliza a la activa, progreso de la revisión, aviso de demo, el revisor (con sus iniciales) y un menú «Exportar» con exportar, entrega revisada, informe y abrir carpeta. Las familias pasan al filtro «Familia».
- **Inicio** en tarjetas: qué ha encontrado (por tipo y gravedad), dónde mirar primero (documentos con más avisos por revisar, los de gravedad alta antes), cómo se han leído los PDF y los avisos por cláusula. Cada fila lleva a esos avisos.
  - Título: «Quedan N avisos por revisar», en grande y sin subtítulo (más limpio); debajo, la barra con el % revisado.
  - Eslogan: en pequeño, a la derecha del logotipo, en dos líneas. «Veld coteja cada documento.» en el color del texto (negro en claro, blanco en oscuro) y «El auditor, por fin, audita.» en el verde del logotipo de cada tema (`--marca-verde`: #1E9E62 en claro, #3DD68C en oscuro; el #3DD68C sobre blanco apenas se lee). Solo aparece al pasar el ratón por la cabecera: se abre hasta su ancho (medido al cargar, `medirLema`) y empuja las secciones hacia el centro. Lo abre `abrirLema` al entrar el ratón (o el lápiz) en la cabecera, solo si cabe entre las secciones y lo de la derecha; con el dedo y por debajo de 861 px no sale. (Antes dependía de `hover: hover` y `pointer: fine`, que algunos portátiles con pantalla táctil no cumplen.)
  - El logotipo es un botón que lleva a Inicio.
  - Semáforo de lectura (verde, ámbar, rojo: sin problemas, conviene revisarla, con problemas): leyenda al pie de la lista de Avisos (también en el móvil) y en la de Cobertura; en Inicio la explica la propia tarjeta «Cómo se han leído los documentos».
  - Cada tarjeta se pliega y despliega pulsando su cabecera (la flecha mira arriba si está abierta). Se recuerda en `veld:plegadas` (localStorage). La altura se anima de la de antes a la de después y el contenido se desvanece; con «reducir movimiento», cambia sin más.
- **Avisos en tres columnas:** lista | aviso | Veld. Por debajo de 1200 px, Veld se abre desde el botón del aviso; por debajo de 860 px, todo va en una columna. La lista (desde 861 px) y Veld (desde 1201 px) se pliegan con el botón de su cabecera y quedan en un raíl de 52 px que las vuelve a abrir; se recuerda en `veld:paneles`.
  - Lista: búsqueda (/ o Ctrl+K), estado y un botón «Filtros» (tipo, familia, incluir lo que cumple). Cada filtro activo sale como una etiqueta que se quita con un clic.
  - Aviso: gravedad, tipo, cláusula, origen y confianza; la ubicación y la justificación; «En el documento», el requisito entre sus vecinos del mismo documento (ordenados por apartado), con el fragmento resaltado y un punto de color en los requisitos con otros avisos (pulsarlo lleva a ese aviso). Las filas de tabla salen como columna: valor.
  - Las acciones (comentario, Corregir…, Rechazar, Aprobar o Deshacer) flotan abajo. Aprobar, como todos los botones principales (Empezar o Seguir revisando, Generar entrega, Guardar corrección, la ayuda de Veld activa), va en el verde de la marca (`--marca-verde`) con texto oscuro, que se lee en los dos temas, y es algo más alto y holgado; los botones de la botonera no se encogen, para que su texto no quede apretado. Tras aprobar o rechazar, un aviso flotante ofrece «Deshacer» unos segundos; se va en cuanto se elige otro aviso.
- **Gravedad** (Alta = No cumple; Media = Inconsistencia y Trazabilidad incorrecta; Baja = Cobertura faltante y No verificable): solo es una ayuda visual que sale del tipo. No cambia ningún dato ni el orden «Por gravedad».
- **Veld:** mientras piensa o escribe, un borde de luz recorre la tarjeta; la explicación se escribe palabra a palabra y debajo salen sus fuentes. Lo que ya ha contestado de un aviso vuelve a salir al volver a él (misma memoria por aviso y modo).
- **Movimiento:** entradas con un leve desenfoque solo al cambiar de vista o de aviso, números que suben al entrar en Inicio y el resaltado que se dibuja. Con «reducir movimiento» del sistema no se anima nada.
- **Tema:** por defecto el del sistema, como antes. El botón de la barra superior (icono de pantalla, sol o luna) pasa a claro, oscuro y de vuelta a sistema, y lo guarda en `veld:tema` (localStorage). Un `<script>` en la cabecera lo aplica antes de pintar (sin parpadeo) poniendo `data-theme` en `<html>`; los colores oscuros cuelgan de `:root[data-theme="dark"]`, así que hay un solo bloque que mantener. Al cambiar, el tema nuevo se abre en círculo desde el botón (View Transitions; sin ellas o con «reducir movimiento», cambia sin más). En «sistema», si el equipo cambia de claro a oscuro con la página abierta, la página le sigue.
- Sin peticiones fuera: la fuente es la del sistema (Geist o Inter si están instaladas).
- **Exportar** (barra superior) también en el verde de la marca.
- Capturas del README y de `docs/memoria.md` (`docs/img/veld/`) rehechas con la interfaz nueva, desde la demo (`fixtures/veld/salida_demo`, revisor «Equipo Veld»): detalle de un aviso, «Corregir…» y la entrega revisada.
- **Informe con tus decisiones** (`src/informe/html.py`, el mismo `informe.html` del grafo): mismos colores que Veld (zinc y verde de la marca, gravedad Alta/Media/Baja junto a cada tipo, semáforo con leyenda), cabecera con el logotipo de Veld (el de la web, con su degradado) y el eslogan, el mismo botón de tema que la web (icono de pantalla, sol o luna; cada pulsación pasa al siguiente) y cada sección se pliega desde su título. Orden como el Inicio: cifras, tipos y cláusulas, por documento, salud, familia × tipo y el detalle. Sigue sin JavaScript ni recursos externos (tema y plegado con casillas y `:has`, sin ids; el degradado del logotipo es el fondo de su caja y encima va el fondo de la página con la forma recortada, para no usar `url()`). Las cifras de arriba van en tarjetas iguales, con la cifra y su texto alineados en todas; al imprimir sale en claro y todo desplegado.
- Los anclajes de los tests se mantienen (ids, `aria-keyshortcuts`, `data-clave`, `#decision`, `fetch` y funciones). `tests/test_web.py` y los tres tests de navegador pasan sin cambios; un cuarto test de navegador comprueba el botón de tema.

## «Nueva auditoría» con la interfaz nueva (30/11)
- La rama de Paco (criba, «Nueva auditoría», una carpeta por ejecución) se hizo sobre la interfaz anterior. Al mezclarla con el rediseño, «Nueva auditoría» pasa a ser la cuarta sección de la barra superior (con el giro mientras audita) y sus estilos usan los colores nuevos: paso actual y botón principal en `--marca-verde`, fondos en `--panel`. «Abrir carpeta…» del menú Exportar pasa a «Abrir resultados…».
- Tests de navegador de Paco adaptados: la sección se llama «Inicio» (antes «Resumen») y, en Avisos, «Generar entrega revisada» está dentro del menú Exportar.
- `web/analisis.creado`: en Linux, un proceso zombi (muerto y sin recoger por su padre) cuenta como muerto. Antes `terminar` esperaba 10 s y daba False, y `test_al_arrancar_termina_el_grafo_huerfano_y_lo_marca_interrumpida` fallaba fuera de Windows.
