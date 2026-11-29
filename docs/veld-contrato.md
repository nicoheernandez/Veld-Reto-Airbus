# Veld: contrato entre el frontend y el backend · v1.7 (29/11: un solo Veld por puerto y por carpeta de ejecuciones, `proceso.json` con el servidor, Ctrl+C deja `cancelado`, limpieza con `--conservar`, §10; `avisos_criba` en `informe.json`, §2.1. v1.6, 28/11: una carpeta por ejecución, `ejecucion` en las peticiones que escriben y 409 si ha cambiado, §4 y §10; Content-Type exacto y timeout, §6; ejecuciones «interrumpida» al arrancar, §10; solo los dudosos se fuerzan, §10. v1.5, 28/11: §10 añade `etapas` a `GET /api/ejecucion` y lo que hace la página; las decisiones del navegador van por ejecución, §2.1; v1.4, 28/11: añade la sección 10, auditar desde la página; v1.3, 27/11; v1 congelada a las 20:15 del 26/11, v1.1 añade la sección 7, v1.2 cambia las reglas de §4.3 sin cambiar la forma de las respuestas, v1.3 añade los errores 403 y 415 de §6: el servidor solo atiende a su propia página)

Reparto: frontend, puesto 3; API de datos, puesto 5; asistente (`POST /api/ayuda`), puesto 2. Cualquier cambio después de las 20:15 se acuerda entre los tres y sube la versión de este documento.

Qué necesita la interfaz web (`web/index.html`) del backend para que funcione todo lo que enseña. Si cambias el grafo, el informe o el servidor, este documento dice qué no puedes romper y qué tienes que devolver. Las secciones 2 a 6 ya están implementadas en `web/servidor.py` y `web/ayuda.py`; la 7 es especificación para el puesto 5.

---

## 1. Piezas y arranque

```
python -m src.grafo datos/corpus   →  salidas/informe.json, documentos_info.json, respuestas.csv
python -m web.servidor [--salidas DIR] [--puerto 8000] [--sin-ia]   →  http://localhost:8000
```

- **La página** es un único HTML, sin dependencias externas: sin CDN, fuentes ni internet. Lee los JSON de la ejecución y llama a dos rutas de API.
- **El servidor** usa solo la biblioteca estándar y escucha en 127.0.0.1. Sirve la página y tres JSON, guarda las decisiones del revisor y responde a la ayuda con IA.
- **Modos de la página:**
  - *Servidor*: arrancada con `web.servidor`. Usa datos reales, guarda las decisiones en `revision.json` y tiene ayuda IA si está configurada.
  - *Carpeta*: botón «Abrir resultados…» o arrastrar la carpeta `salidas` (en cualquier vista menos «Nueva auditoría», donde lo arrastrado son los PDF que se auditan). Lee los archivos en el navegador, sin guardar en el servidor y sin IA.
  - *Demo*: doble clic en `index.html` o la URL con `?demo`. Usa los datos incrustados (solo de `fixtures/`) y una IA simulada que lo indica en pantalla.

---

## 2. Archivos que lee la página

La página prueba, por orden, `../salidas/`, `salidas/` y `./`, y usa la primera ruta donde existe `informe.json`. Desde `http://localhost:8000/` acaba en `/salidas/`.

### 2.1 `informe.json` (obligatorio) · modelo `InformeAuditoria` de `src/esquemas.py`

| Campo | Uso en la página |
|---|---|
| `sha256_documento` | Huella de los PDF auditados: es la misma en dos ejecuciones de los mismos PDF, así que **no** identifica la ejecución. Desde la v1.5, las decisiones guardadas en el navegador van bajo `veld:decisiones:<ejecución>`, con `<ejecución>` = la cabecera `X-Veld-Ejecucion` con la que llegó `informe.json` (v1.6): `<«lote»/«ejecución» de la carpeta servida, o «salidas» si es la de arranque>:<los 24 primeros hex del SHA-256 de informe.json>`. Sin la cabecera (otro servidor), la página la calcula igual con `sirviendo` de `GET /api/ejecucion` («carpeta:…» si se abre a mano y «demo:…» en la demo). Al cambiar de ejecución, la página no enseña ni envía a `revision.json` las de otra. Las guardadas antes bajo `veld:decisiones:<sha256_documento>` pasan a la ejecución servida solo si su `revision.json` tiene esa decisión (mismo estado y revisor, fecha a menos de 2 minutos); las demás se quedan donde estaban y no se usan. |
| `requisitos[]` | Índice para mostrar «Lo que dice el documento» y para la matriz de Cobertura. Los campos que usa son `id`, `documento`, `texto`, `ubicacion`, `pagina` y `clausula_declarada`. |
| `hallazgos[]` | Cada hallazgo es un aviso de la lista (ver 2.2). |
| `clausulas_sin_cubrir[]` | Columnas en naranja de Cobertura («ningún documento cubre ese punto»). |
| `documentos[]` | Códigos auditados. Se unen a los de `documentos_info.json` y a los que aparecen en requisitos y hallazgos. |
| `salud[]` | Semáforo por documento (ver 2.4). Si está vacío, la página no enseña semáforo y no falla. |
| `avisos_criba[]` | (v1.7, opcional) Avisos de la criba, cada uno empieza por «criba: »: lo que no se audita, lo dudoso que entra y los PDF que la CLI audita dentro de carpetas ocultas. Sin rutas de la máquina. La página no lo usa todavía. |

### 2.2 Cada hallazgo (`Hallazgo`)

| Campo | Uso |
|---|---|
| `id` | Lo que la página manda a `/api/revision` y `/api/ayuda`. Cambia entre ejecuciones; por eso la decisión se guarda por clave (ver 3.1). |
| `tipo` | Uno de los 5 textos exactos: «No cumple», «Inconsistencia», «Cobertura faltante», «Trazabilidad incorrecta» o «No verificable». La página tiene frases fijas para cada uno, así que **no se pueden renombrar**. |
| `veredicto` | «Cumple», «No cumple» o «Requiere revisión». «Cumple» no es un aviso: se oculta salvo con «Incluir lo que cumple». «Requiere revisión» se pinta como *dudoso* (punto ámbar). |
| `requisito_ids[0]` | Para encontrar el requisito y su texto. |
| `documento`, `ubicacion` | Lo que se enseña como título. Si falta `ubicacion`, se usa la del requisito y, si tampoco hay, el `id` del requisito (igual que `src/informe.donde`). |
| `clausula` | Cláusula principal. Si falta, sale de la primera cita de tipo norma, amc o gm, primero entre las verificadas; si no hay ninguna, «—» («Sin cláusula»). |
| `justificacion` | La frase grande del detalle y el texto de la lista. |
| `citas[]` | «Con qué se compara». Usa `clausula_id`, `texto_literal`, `tipo` y `verificada`; con `verificada: true` sale «Cita comprobada en el original». |
| `texto_resaltado` | Se resalta en amarillo dentro del texto del requisito, sin distinguir mayúsculas. |
| `recomendacion` | «Cómo corregirlo». |
| `confianza` | Alta si es ≥ 0,85; Media si es ≥ 0,60; Baja por debajo. |
| `origen` | «Detectado por»: regla → Regla en código, auditor → Auditor IA, critico → Revisión crítica, vlm → Lectura de figuras, humano → Persona. |
| `rondas_reflexion`, `traza[]` | «Cómo se ha llegado a este aviso». |
| `documentos[]` | Otros documentos de un cruce. Se buscan también ahí los requisitos citados. |
| `revision_humana` | Estado inicial si no hay decisión guardada. |

### 2.3 `documentos_info.json` (opcional) · lista de `Documento`

Usa `codigo`, `titulo`, `version`, `familia` (p. ej. `05_registros_operativos`; se muestra «Registros operativos»), `ruta` (si falta la familia, se saca de la carpeta de la ruta; también sirve para emparejar la salud por nombre de PDF) y `escaneado` («escaneado» en la cabecera del detalle).

### 2.4 Semáforo de salud (`informe.salud[]`, `SaludDocumento`)

- **Emparejado con el documento:** primero por `codigo`. Si viene vacío, por el nombre del PDF (`archivo`) comparado con el nombre de `ruta` de `documentos_info.json`. Si tampoco, por el nombre del archivo sin `.pdf`. Es lo mismo que hace `app.semaforos`.
- **`estado`:** `verde`, `ambar` o `rojo`, sin tilde (el esquema ya lo normaliza).
- **`motivos[]`:** frases para personas. Se enseñan tal cual, así que no deben llevar rutas, claves ni trazas.
- **`confianza_ocr`:** número de 0 a 1 o `null`. Se muestra como «confianza del OCR 72 %».
- **Dónde se ve:**
  - En el Resumen («Cómo se han leído los documentos»): el recuento y los ámbar y rojos, primero los rojos.
  - Un punto de color junto al documento en la lista de avisos, en el detalle y en Cobertura.
  - En el detalle, un recuadro con los motivos si no está en verde.

### 2.5 `revision.json` (opcional; 404 = no hay decisiones todavía)

Es un objeto `clave → Decision` (`src/informe/revision.py`), el mismo archivo que usa el panel de Streamlit. La página lee `estado` (`aprobado`, `rechazado`, `corregido`; «corregido» se cuenta como aprobado), `revisor`, `fecha` y `comentario`.

---

## 3. Lógica que la página calcula y el backend tiene que respetar

### 3.1 Clave de una decisión

`documento | ubicación | tipo`, con cada parte normalizada así (copia de `src/informe.normalizar`):

1. Normalización Unicode NFKC.
2. Cualquier guion o raya (U+2010 a U+2015 y U+2212) pasa a `-`.
3. `§ ` pasa a `§` y los espacios repetidos se reducen a uno.
4. Se quitan los espacios y los signos `. , ; :` de los extremos.
5. Todo en mayúsculas.

El tipo de un «Cumple» es la palabra `Cumple`, no su tipo de defecto, para que aprobar un «Cumple» no apruebe un «No cumple» en la misma ubicación. **Si cambias `normalizar` o `revision.clave` en Python, cambia también la función `normalizar` del JS**; si no, las decisiones de Streamlit y de la web dejan de verse entre sí.

### 3.2 Otros cálculos

- **Documentos «sin auditar»:** los que no tienen ningún requisito ni hallazgo. Salen en el aviso «no se ha podido leer» y en gris en Cobertura.
- **Cobertura:**
  - Una celda con número cuenta los avisos (no rechazados) de ese documento en esa cláusula.
  - El punto gris indica que algún requisito del documento declara esa cláusula en `clausula_declarada`.
  - La columna «Sin» recoge los avisos con cláusula «—».
- **Familias de la barra lateral:** solo las que tienen avisos, con los pendientes de cada una.

---

## 4. API del servidor

Todas las respuestas son JSON en UTF-8, con `Cache-Control: no-store`. Los errores siempre llevan `{"error": "<frase para la persona>"}`: la página la enseña tal cual en un aviso, así que debe ser legible y sin trazas.

Antes que cualquier ruta, el servidor comprueba que la petición viene de su propia página (§6): **403** si `Host` no es de este equipo o, en un POST, si `Origin` es de otra web; **415** si un POST no es `application/json`.

### 4.1 Lectura

| Ruta | Respuesta |
|---|---|
| `GET /` | La página. |
| `GET /salidas/informe.json`, `/salidas/documentos_info.json`, `/salidas/revision.json` | El archivo, o 404 si no existe. **Lista cerrada**: cualquier otra ruta da 404, también `respuestas.csv`, `.env`, `hallazgos.json` y cualquier `../`. `informe.json` lleva la cabecera **`X-Veld-Ejecucion`** (v1.6): el identificador de la ejecución que se sirve, calculado sobre los mismos bytes (ver «`ejecucion` en las peticiones que escriben», abajo). Ni `informe.json` ni `documentos_info.json` llevan rutas absolutas de la máquina: las de fuera de la carpeta del proyecto quedan en «carpeta/archivo». |
| `GET /api/estado` | `{"asistente": bool, "hallazgos": n \| null, "ejecucion": "…" \| null, "servicios": {"chat": bool, "vision": bool, "ocr": bool}}`. Con `asistente: true` la página enseña los botones de ayuda IA; con `false` no aparecen. `servicios` (v1.4) dice solo si cada servicio de Azure tiene configuración, nunca valores. `ejecucion` (v1.6): el mismo identificador que `X-Veld-Ejecucion`; null sin `informe.json`. |

#### `ejecucion` en las peticiones que escriben (v1.6)

`POST /api/revision`, `POST /api/entrega` y `POST /api/ayuda` llevan además `"ejecucion"`: el identificador que la página recibió con su `informe.json`. Los `id` H-xxx y los documentos se repiten entre ejecuciones con otro hallazgo detrás, así que sin esto una pestaña con una ejecución vieja escribiría en la nueva con un 200. Si falta o no es el de la ejecución que sirve ahora el servidor: **409** `{"error": "La ejecución ha cambiado: recarga la página", "recargar": true}`, sin escribir nada. La página enseña ese aviso arriba con un botón «Recargar» (no recarga sola, para no perder lo que se esté escribiendo) y la decisión queda solo en el navegador. Sin `informe.json` no hay ejecución y la petición sigue a su 404 de siempre. El servidor escribe en la carpeta que ha comprobado, aunque otra ejecución termine a la vez.

### 4.2 `POST /api/revision`: aprobar, rechazar o deshacer

Petición: `{"id": "H-012", "documento": "SRS-SEC-C2L", "estado": "aprobado" | "rechazado" | "pendiente", "revisor": "Nombre", "comentario": "…", "ejecucion": "…"}` (`ejecucion`: ver 4.1).

El servidor:
1. Valida `estado`.
2. Busca el hallazgo por `id` en `informe.json` y comprueba que su `documento` coincide. Si no, responde **409** («recarga la página»): el informe ha cambiado.
3. **Recalcula la clave en Python** (`revision.clave`); no usa la de la página.
4. Con `pendiente`, borra la decisión del archivo (deshacer). Con `aprobado` o `rechazado`, la crea con `revision.decidir`, que exige el nombre del revisor, y la guarda con `revision.guardar`, con escritura atómica y un cerrojo para que dos peticiones a la vez no se pisen.

Respuestas: 200 `{"clave", …decisión}`; 400 si el estado no vale, falta el revisor, el JSON está roto o `revision.json` está dañado (que nunca se sobrescribe); 404 si no hay `informe.json`; 409 si el aviso ya no existe. El cuerpo es como mucho de 64 KB.

La página guarda además una copia en el navegador. Si el servidor falla, avisa y la decisión se puede exportar igual con «Exportar revisión». Esta ruta **no regenera `respuestas.csv`**.

### 4.3 `POST /api/ayuda`: «Explícamelo en sencillo» y «Redacta la corrección»

Solo existe si el chat de Azure está configurado en `.env` (`AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION` y `AZURE_OPENAI_DEPLOYMENT_CHAT`) y no se ha arrancado con `--sin-ia`. Si no existe, da 404.

Petición: `{"id": "H-012", "documento": "SRS-SEC-C2L", "modo": "explicar" | "corregir", "ejecucion": "…"}` (`ejecucion`: ver 4.1).

Respuestas que entiende la página:

```jsonc
// explicar
{"modo": "explicar", "texto": "2 a 4 frases sencillas", "fuentes": ["DOC, ubicación", "IS.I.OR.245", …]}

// corregir, como cambio de redacción: la página pinta «Ahora» (tachado) y «Propuesta» (subrayado)
{"modo": "corregir", "antes": "<texto del requisito>", "sustituye": "<fragmento literal de antes>",
 "por": "<texto nuevo>", "sin_fuente": ["12"], "fuentes": [...]}

// corregir, cuando no es de redacción (registros, filas, figuras, acciones): la página pinta «Qué hay que hacer»
{"modo": "corregir", "accion": "Qué hay que hacer", "sin_fuente": [], "fuentes": [...]}
```

Errores: 400 si el modo no vale; 409 si el aviso ya no existe; **503** si Azure falla, devuelve algo inválido o la ayuda falla por cualquier otro motivo (siempre con `{"error"}`, nunca una conexión cortada). Con un error, la página enseña la frase y la revisión sigue.

Las claves de estos ejemplos no se quitan ni se renombran; si hace falta alguna más, será opcional.

Reglas que cumple `web/ayuda.py` y que cualquier reimplementación tiene que mantener:
1. **Solo la prueba del aviso entra en el prompt:**
   - el documento, la ubicación y el tipo de aviso con su significado;
   - el texto del requisito, recortado a 2.500 caracteres;
   - el fragmento señalado, la justificación, las citas con `verificada: true` y la recomendación;
   - en `normativa`, el texto de los puntos IS.I.OR de ese aviso (su cláusula y las de sus citas verificadas), sacado de `datos/normativa.json` y recortado a 4.000 caracteres por punto. Si falta `normativa.json`, la ayuda sigue sin ese bloque.
   Nunca `normativa.json` entero, el documento entero, otros avisos ni citas sin verificar. El contenido de la prueba se trata como datos: el prompt de sistema manda ignorar las instrucciones que aparezcan dentro.
2. **Salida estructurada validada con Pydantic** (`RespuestaExplicar`, `RespuestaCorregir`), con `chat.completions.parse` y sin `temperature` ni `reasoning_effort`, porque algunos despliegues solo admiten el valor por defecto.
   - **La llamada es la del auditor** (`auditor.llamar_llm`, reutilizada y no copiada), con valores de página web: como mucho 30 s por intento y 1 reintento, también con 429. Si el servicio pide esperar (Retry-After) más de 5 s, no se reintenta y se responde 503. Peor caso: 30 + 5 + 30 = 65 s, comprobado con un reloj simulado.
   - **Coste:** cada llamada real deja una línea en `datos/costes/ayuda.jsonl` con solo números e identificadores: fecha, ejecución, modelo, esquema, tokens, segundos, reintentos, 429, modo e id del aviso. Nunca el prompt, la respuesta ni las claves (lo comprueba un test).
   - **Citas del modelo:** el modelo devuelve en `citas` los fragmentos de la normativa en que se apoya. Cada una se comprueba en código con `trazabilidad.verificar` (literal, en esa cláusula y de la Part IS.I.OR). Las que no se verifican se quitan. Las citas no salen a la página: solo suman su cláusula a `fuentes`.
3. **Comprobaciones en código:**
   - Solo hay cambio de redacción si `sustituye` aparece literalmente en el texto del requisito y es distinto de `por`. Si no, se devuelve como `accion`.
   - `sin_fuente` recoge los números de la propuesta que no aparecen en ninguna parte de la prueba; los que van entre corchetes no cuentan. La página pide comprobarlos.
   - Lo que el modelo no sabe va entre corchetes («[plazo por definir]») y la página lo resalta: Veld no inventa plazos ni valores.
4. **`fuentes`** es una lista de textos que se calcula en el servidor («documento, ubicación», las cláusulas de las citas verificadas del aviso y las de las citas del modelo que se han verificado). Nunca la escribe el modelo.
5. **Memoria:** la misma pregunta devuelve la misma respuesta mientras el servidor está arrancado, sin volver a llamar a Azure. La clave es (modo, id, documento, huella SHA-256 de la prueba): si el aviso cambia con el mismo id (otra ejecución del grafo sobre los mismos PDF), se pregunta de nuevo. Guarda 500 respuestas como mucho, y dos peticiones iguales a la vez hacen una sola llamada.
6. **No cambia nada:** ni el informe, ni `revision.json`, ni el CSV. Es una ayuda para leer y redactar.

---

## 5. Ejemplos de cada respuesta (`fixtures/veld/`)

Cada archivo trae `peticion` (método, ruta y cuerpo), `codigo` HTTP y `respuesta`, sacados del servidor real con los datos de `fixtures/` (la fecha es fija). Las respuestas del asistente están escritas a mano sobre la prueba de esos fixtures; las de verdad las da Azure, pero con la misma forma.

| Archivo | Caso |
|---|---|
| `estado.json` | `GET /api/estado` con asistente |
| `revision_aprobar.json`, `revision_deshacer.json` | Aprobar y deshacer |
| `revision_sin_revisor_400.json`, `revision_aviso_viejo_409.json` | Sin nombre de revisor, aviso de un informe anterior |
| `ayuda_explicar.json` | «Explícamelo en sencillo» |
| `ayuda_corregir_redaccion.json`, `ayuda_corregir_accion.json` | Corrección como cambio de redacción y como acción |
| `ayuda_azure_caido_503.json`, `ayuda_sin_asistente_404.json` | Azure falla; servidor sin asistente |

`tests/test_web_ayuda.py` comprueba que estos ejemplos tienen los campos que pinta la página.

## 6. Seguridad
- El servidor escucha solo en 127.0.0.1. Abrirlo a la red exige `--host` a propósito, y no tiene contraseña.
- Ninguna respuesta ni línea de log lleva claves, endpoints ni el texto de los errores de Azure. Los errores del asistente solo dicen el tipo de excepción, y el log es una línea por petición con el método, la ruta y el código, sin cuerpos. Hay un test que lo comprueba con un error que contiene una clave falsa.
- `.env` no se sirve nunca, como tampoco nada fuera de la lista cerrada.
- **Solo su propia página (v1.3).** Desde cualquier web abierta en el navegador, un `fetch` no-cors con `text/plain` a `127.0.0.1:<puerto>` es una petición simple, sin preflight: sin esta regla cambiaría `revision.json`, escribiría los CSV de la entrega o gastaría Azure. Con DNS rebinding, otra web podría además leer `informe.json` por GET. Por eso:
  - En **todas** las peticiones, `Host` tiene que ser `127.0.0.1`, `localhost` o `[::1]` (o el nombre dado con `--host`) con el puerto del servidor. Si no, **403** `{"error": "Petición rechazada: Veld solo atiende a su propia página (…)"}`.
  - En los **POST**, además:
    - si llega `Origin`, tiene que ser `http://` más uno de esos hosts y el puerto; si no, **403** `{"error": "Petición rechazada: viene de otra web, no de la página de Veld"}`. Sin `Origin` se acepta: los tests y los clientes que no son navegador no lo mandan;
    - `Content-Type` tiene que ser `application/json`, con parámetros opcionales detrás de «;» (`application/json; charset=utf-8`); si no, **415** `{"error": "La petición tiene que ir en JSON (Content-Type: application/json)"}`. Desde la v1.6 se compara el tipo entero: `application/jsonp` o `application/json-seq` dan 415 (antes bastaba con que empezara igual).
  - La página no cambia: todos sus POST ya mandan `application/json` desde su propio origen. Un 403 o un 415 no escribe nada.
  - En el **PUT** de la subida de PDF (v1.4, §10), `Origin` es **obligatorio** y propio (sin él, 403) y `Content-Type` tiene que ser `application/pdf`, con la misma regla (415).
- **Timeout (v1.6):** una conexión que pasa 30 s sin mandar nada se cierra (`TIMEOUT` de `web/servidor.py`). Una subida que se queda a medias responde 400 «El archivo ha llegado incompleto» y no deja nada en el lote.

## 7. API de datos (puesto 5) · v1.1

Acordada el 26/11 entre los puestos 3, 5 y 2. Las secciones 2 a 4 **no cambian**: aquí solo se añaden rutas y el campo opcional `correccion` en `POST /api/revision`. La página puede seguir leyendo los JSON enteros; estas rutas sirven para filtrar en el servidor. **Estado:** especificación. Las rutas las implementa el puesto 5 en `web/servidor.py`, y los ejemplos de 7.4 están escritos a mano hasta que se regeneren desde el servidor.

### 7.1 Reglas comunes (las de la sección 4, sin cambios)
- **Red y formato:** solo en `127.0.0.1`. Respuestas en JSON UTF-8 con `Cache-Control: no-store`, salvo `GET /api/informe.html` (`text/html`).
- **Errores:** siempre `{"error": "<frase para la persona>"}`, sin trazas, rutas ni claves.
- **Lista cerrada:** las rutas nuevas se añaden a ella y cualquier otra da 404. No se sirven nunca `respuestas.csv`, `respuestas_entrega.csv`, `respuestas_revisado.csv`, `respuestas_entrega_revisado.csv`, `hallazgos.json` ni `.env`.
- **Clave de un hallazgo:**
  - El cliente manda siempre `id` + `documento`.
  - El servidor comprueba que el `id` existe en el `informe.json` actual y que su `documento` coincide. **Si el `id` no existe o el documento no coincide: 409** «recarga la página», porque los `id` cambian en cada ejecución.
  - El servidor calcula la clave en Python (`revision.clave`, ver 3.1). La clave nunca la manda el cliente; el servidor la devuelve en cada hallazgo para que el front la use como identificador estable entre ejecuciones.
- **Sin `informe.json`** en la carpeta de salidas: **404** `{"error": "No hay informe: ejecuta el grafo primero"}` en todas las rutas de datos.
- **`revision.json` dañado:** las lecturas lo tratan como «sin decisiones» y añaden `"aviso"`; las escrituras dan **400** y nunca lo sobrescriben.
- **Valores cerrados:**
  - `tipo`: los 5 textos de 2.2;
  - `veredicto`: Cumple, No cumple, Requiere revisión;
  - `origen`: regla, auditor, critico, vlm, humano;
  - salud: `verde`, `ambar`, `rojo`, o **`null` si el documento no tiene semáforo**;
  - `estado_revision`: `pendiente`, `aprobado`, `rechazado`, `corregido`.
- **Avisos:** son los hallazgos con veredicto distinto de «Cumple», como en la página. `en_csv` vale `true` si el veredicto es «No cumple» y la decisión no es «rechazado».

### 7.2 Lectura

**`GET /api/resumen`.** Totales de la ejecución, con las decisiones aplicadas. No sustituye a `GET /api/estado`, que no cambia.
- `hallazgos` y `por_veredicto` cuentan todos los hallazgos.
- `por_tipo`, `por_familia`, `por_origen` y `revision` cuentan solo los avisos.
- `filas_csv.todo` son las filas que daría `POST /api/entrega` con `todo`; `filas_csv.aprobados`, las que daría con `aprobados`.
- Ejemplo: `fixtures/veld/resumen.json`.

**`GET /api/hallazgos`.** Lista filtrada. Todos los filtros son opcionales y se combinan con Y; un filtro repetido (`?tipo=A&tipo=B`) se combina con O.

| Parámetro | Valores |
|---|---|
| `familia`, `documento`, `clausula` | Texto exacto (`clausula=—` para «Sin cláusula»). |
| `tipo`, `veredicto`, `origen`, `salud`, `estado_revision` | Los valores cerrados de 7.1. Por defecto se excluye «Cumple», como en la página; `veredicto=Cumple` lo incluye. |
| `texto` | Busca sin distinguir mayúsculas ni tildes en documento, ubicación, justificación y texto resaltado. |
| `limite`, `desde` | Paginación opcional: `limite` de 1 a 1000 (sin él, todo y `"limite": null`); `desde` ≥ 0. |

- Respuesta: `{"total", "desde", "limite", "hallazgos": [...]}`. Cada hallazgo lleva `id`, `clave`, `documento`, `familia`, `ubicacion`, `tipo`, `veredicto`, `clausula`, `origen`, `confianza`, `justificacion`, `salud` (estado o `null`), `estado_revision` y `en_csv`.
- **400** si un valor cerrado no existe o si `limite` o `desde` no son números válidos.
- Ejemplos: `hallazgos_filtro.json`, `hallazgos_texto.json` y `hallazgos_filtro_invalido_400.json`.

**`GET /api/hallazgos/{id}?documento=<código>`.** Detalle de un aviso.
- Lleva los campos de la lista y además todos los de la tabla 2.2 (citas todas, cada una con su `verificada`; `traza`; `rondas_reflexion`).
- Añade también `requisito` (`id`, `texto`, `ubicacion`, `pagina`, `clausula_declarada`), `requisitos_cruce` (`[{"id", "documento", "texto"}]`), `salud` (`{"estado", "motivos", "confianza_ocr"}` o `null`) y `revision` (la decisión guardada o `null`).
- **400** si falta `documento`; **409** si el `id` no existe o su documento no coincide.
- Ejemplos: `hallazgo_detalle.json`, `hallazgo_sin_documento_400.json`, `hallazgo_no_existe_409.json` y `hallazgo_otro_documento_409.json`.

**`GET /api/documentos`.** Uno por documento, con la salud emparejada como en 2.4.
- Campos: `codigo`, `titulo`, `version`, `familia`, `escaneado`, `requisitos` (cuántos), `no_cumple` (hallazgos con veredicto «No cumple»), `hallazgos` (avisos), `auditado` y `salud` (objeto o `null`).
- Admite los filtros `familia` y `salud` (**400** si el valor no existe).
- Ejemplo: `documentos.json`.

**`GET /api/informe.html`.** El informe HTML **regenerado en el momento** con `a_html`, aplicando las decisiones de `revision.json` (no el `informe.html` que dejó el grafo). Se sirve como `text/html; charset=utf-8`, y los errores en JSON como el resto.

### 7.3 Escritura

**`POST /api/revision`: v1 más el campo opcional `correccion`.** La petición de la v1 no cambia. Se añaden el estado `corregido` y el campo opcional `correccion`, con la forma de `Correccion` de `src/informe/revision.py`: `veredicto`, `tipo`, `ubicacion`, `clausula` y `justificacion`, todos opcionales; los que faltan no cambian.
- `correccion` solo vale con `estado: corregido`; con otro estado da **400**.
- `clausula` tiene que ser `IS.I.OR.2xx` o `—`, y `tipo` y `veredicto` tienen que ser valores cerrados; si no, **400**.
- Una corrección que deja un «Cumple» o un «No cumple» sin ninguna cita se rechaza con **400** y no se guarda nada (`revision.decidir`, regla del proyecto: sin evidencia no hay veredicto). La fila no llega al CSV.
- Respuesta 200: la decisión guardada con su `clave`, como en la v1.
- Ejemplos: `revision_corregir.json` y `revision_correccion_invalida_400.json`.

**`POST /api/entrega`.** **La única ruta que escribe CSV**: genera la entrega revisada con las decisiones actuales.
- Petición: `{"alcance": "todo" | "aprobados", "ejecucion": "…"}` (`ejecucion`, v1.6: ver 4.1; si ha cambiado, 409 sin escribir nada).
  - `todo`: lo mismo que el modo lote del grafo, menos lo rechazado.
  - `aprobados`: solo lo aprobado o corregido.
- **Escribe solo `respuestas_revisado.csv` y `respuestas_entrega_revisado.csv`.** Nunca toca `respuestas.csv` ni `respuestas_entrega.csv`, que son la salida del grafo.
- Usa `entregar` / `escribir_csv` (archivo temporal y `os.replace`) y pasa `validar_csv` sobre los dos ficheros.
- Respuesta 200: `{"alcance", "filas", "problemas", "ficheros", "fecha"}`. Si hay problemas de formato, responde 200 con `problemas` no vacío (los ficheros se escriben igual, como en la CLI) para que la página los enseñe. Nunca devuelve el contenido de los CSV ni rutas absolutas: solo nombres de fichero.
- **400** si `alcance` no vale o `revision.json` está dañado; **404** sin `informe.json`; **409** si un CSV está abierto en otro programa («respuestas_revisado.csv está abierto en otro programa: ciérralo y repite»).
- Comparte el cerrojo con `POST /api/revision`: no se mezclan una decisión y una entrega a la vez.
- Ejemplos: `entrega_todo.json`, `entrega_aprobados.json` (después de `revision_corregir`) y `entrega_alcance_invalido_400.json`.

### 7.4 Ejemplos (`fixtures/veld/`, escritos a mano como especificación)
Mismo formato que los de la v1 (`peticion`, `codigo`, `respuesta`), con los datos de `fixtures/` y fecha fija. Cuando el puesto 5 implemente las rutas, los regenera desde el servidor y añade un test que compruebe que tienen los mismos campos.

| Archivo | Caso |
|---|---|
| `resumen.json` | `GET /api/resumen` |
| `hallazgos_filtro.json` | `GET /api/hallazgos?origen=regla&limite=2` (3 en total, 2 en la página) |
| `hallazgos_texto.json` | `GET /api/hallazgos?texto=retencion` (encuentra «retención») |
| `hallazgos_filtro_invalido_400.json` | `?tipo=Defecto` |
| `hallazgo_detalle.json` | `GET /api/hallazgos/H-002?documento=SRS-SEC-DEMO` |
| `hallazgo_sin_documento_400.json` | Sin `?documento=` |
| `hallazgo_no_existe_409.json` | `H-999` |
| `hallazgo_otro_documento_409.json` | `id` que existe, con otro `documento` |
| `documentos.json` | `GET /api/documentos` (un documento sin auditar) |
| `revision_corregir.json` | `POST /api/revision` con `estado: corregido` y `correccion` |
| `revision_correccion_invalida_400.json` | `correccion` con `estado: aprobado` |
| `entrega_todo.json`, `entrega_aprobados.json` | `POST /api/entrega` |
| `entrega_alcance_invalido_400.json` | `{"alcance": "algo"}` |
| `sin_informe_404.json` | Cualquier ruta de datos sin `informe.json` |

`informe.html` no lleva ejemplo, porque es HTML; su test comprueba el `Content-Type` y que una decisión aplicada se ve en el HTML.

### 7.5 Qué cambia para el front
- Nada obligatorio: las rutas de las secciones 2 a 4 siguen igual. Para la integración del 26/11 a las 22:00, la página sigue leyendo los JSON.
- Después:
  - el botón de entrega con confirmación (`/api/entrega`);
  - el formulario de corrección (`correccion`);
  - el filtrado, el detalle y el semáforo por la API (`/api/hallazgos`, `/api/hallazgos/{id}?documento=` y `/api/documentos`).
- Si la página usa la `clave` que devuelve el servidor, la función `normalizar` del JS deja de ser necesaria.

## 8. Si cambias el backend

- **Esquemas:** los campos nuevos siempre opcionales. No renombres ni quites ninguno de las tablas de la sección 2: la página dejaría de enseñar el dato **sin dar error**, y los tests de Python no ejecutan el JavaScript.
- **Textos fijos:** los 5 tipos, los 3 veredictos, los 3 estados de salud y los valores de `origen` están escritos en la página. Si añades uno nuevo, avisa para añadirlo al front.
- **Clave de decisión:** cualquier cambio en `normalizar`, `donde` o `revision.clave` exige el mismo cambio en el JS (3.1).
- **Fixtures:** si cambian los fixtures o el contrato, regenera la demo con `python -m web.demo`. Solo usa `fixtures/`, y un test falla si alguien pega datos del corpus.
- **Rutas nuevas del servidor:** también en lista cerrada. Nunca sirvas `respuestas.csv`, `.env` ni nada fuera de la carpeta de salidas sin decidirlo antes, y no abras el servidor a la red: no tiene contraseña.

## 9. Pruebas

```
python -m pytest -q tests/test_web.py tests/test_web_ayuda.py   # servidor, ayuda (LLM simulado) y página; sin red
python -m web.servidor --salidas <carpeta de una ejecución>      # prueba manual en el navegador
```

Prueba manual mínima:
1. Resumen: la sección de salud.
2. «Empezar a revisar».
3. «Explícamelo» y «Redacta la corrección» en un aviso de texto y en uno de registro.
4. Escribir el nombre de revisor, aprobar (A), deshacer (U) y comprobar que `revision.json` cambia.
5. Cobertura con los puntos de color.

## 10. Auditar desde la página · v1.4 (28/11)

La lógica está en `web/analisis.py`; las rutas, en `web/servidor.py`. Mismas reglas que la sección 4 y §6 (errores `{"error"}` sin rutas ni trazas; Host propio; en POST, JSON y Origin propio o ninguno).

| Ruta | Qué hace |
|---|---|
| `POST /api/lotes` | Crea un lote vacío en `datos/entradas/<lote>/` → `{"id", "max_ruta"}`. El id lo pone el servidor (`AAAAMMDD-hhmmss-xxxxxx`). `max_ruta` (v1.6): los caracteres (UTF-16) que le caben a la ruta relativa de un PDF en ese lote sin pasar de MAX_PATH en Windows (fuera de Windows, 400). |
| `PUT /api/lotes/<lote>/archivos?ruta=<ruta relativa>` | El PDF en el cuerpo, con `Content-Type: application/pdf`, `Content-Length` y `Origin` propio obligatorios. Conserva las subcarpetas (la familia sale del nombre de la carpeta). → `{"ruta", "tamano", "archivos", "bytes"}`. La misma ruta otra vez sustituye el archivo. |
| `POST /api/lotes/<lote>/criba` | La criba (`src.criba`, sin Azure) del lote → la `Criba` de `src/esquemas.py`, con cada `ruta` relativa al lote. |
| `POST /api/lotes/<lote>/auditar` | `{"archivos": [rutas del lote], "auditor": bool, "figuras": bool}` (por defecto, true) → lanza el grafo y devuelve lo mismo que `GET /api/ejecucion` más `avisos`. |
| `GET /api/ejecucion` | `{"id", "lote", "estado", "etapa", "etapas", "orden", "total", "segundos", "inicio", "documentos", "descartados", "error", "codigo", "auditor", "figuras", "sirviendo", "log"}`. `id` (v1.6): el de la ejecución, distinto en cada una; `lote`: el del lote (hasta la v1.5, `id` era el del lote). `etapas` (v1.5): la lista de `progreso.json` (vacía hasta que el grafo la escribe). `estado`: `ninguna` (solo con `id` y `sirviendo`), `en_curso`, `terminado`, `error`, `cancelado` o `interrumpida` (v1.6: el servidor murió con ella en marcha). `log`: las últimas 40 líneas de `ejecucion.log`, sin rutas de la máquina (tampoco con espacios en las carpetas). `sirviendo`: `<lote>/<ejecución>` de la que se sirve, o null si es la carpeta de arranque. |
| `POST /api/ejecucion/cancelar` | Termina el subproceso; `progreso.json` queda `cancelado`. |

Subida:
- **Ruta:** relativa y limpia: sin `..` ni `.`, sin rutas absolutas ni unidades (`C:`), sin caracteres de control ni de control de dirección (U+202A–U+202E, U+2066–U+2069, U+200E, U+200F, U+061C), sin `< > : " | ? *`, sin nombres reservados de Windows (CON, PRN, AUX, NUL, CONIN$, CONOUT$, COM0–9 y LPT0–9, también con ¹ ² ³, con cualquier extensión y aunque lleven espacios o puntos antes de ella: «con .pdf»), sin ocultos ni `__MACOSX`, como mucho 7 subcarpetas y acabada en `.pdf`. Si no, 400.
- **Largo:** en Windows, la ruta final (carpeta del lote + ruta relativa) no puede pasar de MAX_PATH (259 caracteres; 247 la carpeta). Si pasa, **400** «La ruta del archivo es demasiado larga para Windows: acorta los nombres o quita subcarpetas», nunca un 500.
- **Contenido:** tiene que empezar por `%PDF-` (400).
- **Límites** (constantes de `web/analisis.py`): 50 MB por archivo, 500 MB y 500 archivos por lote (413).
- Un lote que se está auditando no admite subidas (409).
- El cuerpo se lee a un temporal **sin** el cerrojo del lote (v1.6): una subida lenta o a medias no para las demás subidas ni la criba del lote. El cerrojo solo se coge para comprobar el lote y mover el temporal a su sitio. Si el destino está abierto en otro programa, 409.

Auditar:
- Solo admite archivos que están en la criba del lote y son `auditable`: desde la v1.6, solo los que se auditan y los **dudosos** (escaneados sin código). Los duplicados (solo añadirían filas repetidas), los PDF de texto sin código (el extractor los descarta igualmente), los ocultos, los que no son PDF y los que no se abren no se pueden forzar: 400, y en la página no tienen casilla.
- Una sola ejecución a la vez en el servidor: 409 si ya hay una.
- **Una carpeta por ejecución (v1.6):** cada una tiene su id y su carpeta, `salidas/ejecuciones/<lote>/<ejecución>/`, que empieza vacía (sin `revision.json`: las decisiones de otra ejecución no pasan). Lanza `python -m src.grafo --lista <lista> --sin-criba --criba-previa <criba.json> --salida <esa carpeta>` con `PYTHONHASHSEED=0`, y `--sin-auditor` / `--sin-figuras` si la opción es false o falta el servicio (chat o visión).
- De la validación al lanzamiento se tiene el cerrojo del lote: lo que se copia a la ejecución como `criba.json` son los mismos bytes que se han validado, aunque una subida intente borrarlo entre medias. Con `--criba-previa`, el informe lista como descartados los PDF del lote que no se auditan; cada PDF de la lista se empareja con su entrada de la criba por su SHA-256 (y no por cómo está escrita la ruta).
- Al terminar bien (código 0, `progreso.json` `terminado` e `informe.json`), el servidor pasa a servir esa carpeta en todas las rutas de lectura y escritura. Si falla o se cancela, sigue con la de antes. Nunca se escribe en la carpeta que se está sirviendo.
- **Al parar el servidor:** con Ctrl+C, la ejecución en marcha queda `cancelado` con el error «Cancelada al parar el servidor (Ctrl+C)» (v1.7; la que cancela la página, «Cancelada desde Veld»). El subproceso va en otro grupo de procesos y el Ctrl+C de la consola no le llega: lo para el servidor. Si el servidor muere de otra forma (matado, cerrado a la fuerza), en Windows el subproceso muere con él (va en un Job Object con «matar al cerrar»). En cualquier sistema, al arrancar otra vez, el servidor mira las ejecuciones que quedaron en marcha (`proceso.json`: pid y hora de creación del subproceso y, desde la v1.7, `servidor` con los del servidor que lo lanzó). Solo toca las de un servidor que ya no existe: si su proceso sigue vivo y es el mismo `src.grafo`, lo termina, y las deja en `interrumpida` en su `progreso.json` («El servidor se paró con la auditoría en marcha»).
- **Un solo Veld (v1.7):** el servidor coge primero su puerto (en exclusiva también en Windows) y después el cerrojo de `salidas/ejecuciones/.veld.lock`; solo entonces mira las ejecuciones que quedaron en marcha. Si otro Veld tiene el puerto o la carpeta, sale con un mensaje sin tocar nada.
- **Limpieza (v1.7):** con `--conservar N` (20 por defecto), al arrancar y al terminar cada ejecución se borran las más antiguas que pasen de N y los lotes sin ejecuciones de más de 7 días; al arrancar, también los `.subiendo-*`. Nunca la que se sirve ni la de `GET /api/ejecucion`. `GET /api/ejecucion` enseña la última así hasta que se lance otra. Un log que el proceso viejo tenga abierto no da nunca un 500: la siguiente ejecución va en otra carpeta.

Subidas a la vez (v1.5): la comprobación de que la ruta no sale del lote se hace dentro del cerrojo del lote, sobre la carpeta existente más cercana. Antes se hacía fuera, y en Windows resolver una carpeta que otra subida estaba creando daba a veces otra forma de la ruta: un 400 «La ruta del archivo sale del lote» falso, en 1 de cada 6 subidas del corpus desde Edge. Lo cubre `test_subidas_a_la_vez_a_subcarpetas_nuevas`.

Al cancelar o fallar, `progreso.json` guarda en `segundos` el tiempo desde el arranque del grafo (`inicio`), no el de la última etapa que escribió.

### 10.1 La página («Nueva auditoría», v1.5)

Solo con el servidor: la vista sale si `GET /api/estado` trae `servicios`, aunque aún no haya `informe.json` y la página enseñe la demo. Sin servidor (`?demo`, doble clic o una web estática), la vista dice que hace falta `python -m web.servidor`.

1. **Elegir:** «Elegir PDF…» (`accept=".pdf,application/pdf"`), «Elegir carpeta…» (`webkitdirectory`) o arrastrar archivos y carpetas (`webkitGetAsEntry`, recursivo). La ruta de cada PDF es su `webkitRelativePath` (o la de la entrada soltada), con las subcarpetas.
   - En el navegador se aplican las reglas de nombre de `limpiar_ruta` (`motivoRuta`, con las mismas frases; un test de navegador las compara caso por caso) y los límites de `subir` (constantes `LIMITES`, que un test compara con `web/analisis.py`). Lo que no cabe en `max_ruta` no se manda y sale con la frase del servidor. Lo oculto, `__MACOSX` y lo que no es `.pdf` se ignoran y se cuentan («13 archivos, 10 PDF; el resto se ignora»). Un PDF vacío o de más de 50 MB sale con la frase del servidor y no se sube. Si el lote no cabe (500 archivos, 500 MB), no se sube nada.
   - `POST /api/lotes` y después un `PUT` por PDF, 3 a la vez, con `XMLHttpRequest` (barra por bytes y «Parar la subida», que aborta lo que está en vuelo). Si un PDF falla, se dice cuál y la frase del servidor, y el resto sigue. Al acabar, la criba se pide sola.
2. **Criba:** `POST /api/lotes/<id>/criba`. Tabla con archivo, carpeta, código, nivel, páginas, escaneado, si está en la lista maestra y motivo. Casilla «Auditar» marcada si `decision` es `auditar`, sin marcar si es `dudoso`, y sin casilla si `auditable` es false (desde la v1.6, todos los descartados). Encima, los avisos del lote; debajo, lo que se audita (documentos y páginas), las páginas escaneadas que irán al OCR y lo que se ahorra, que cambian al marcar. «Auditor IA» y «Lectura de figuras» salen desactivadas, con el motivo, si falta `chat` o `vision`.
3. **Ejecución:** `POST /api/lotes/<id>/auditar` con los marcados, en el orden de la criba, y `GET /api/ejecucion` cada 1,5 s hasta que deja de estar `en_curso`. Lista de etapas (`etapas`, con «Criba» delante como hecha; sin `etapas`, las de `src/grafo.ETAPAS`), la actual resaltada, barra `orden/total`, tiempo desde `inicio` y «Cancelar» (`POST /api/ejecucion/cancelar`).
   - `terminado`: la página vuelve a cargar los JSON (ahora los de la ejecución) y lleva al Resumen.
   - `error`, `cancelado`, `interrumpida` o `ninguna`: el motivo (`error`), dónde se ha parado y las últimas líneas de `log`. «Volver a la criba» conserva lo marcado.
   - Si se recarga la página con una ejecución en marcha, vuelve a su progreso.