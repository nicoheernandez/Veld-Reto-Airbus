# Veld: contrato entre el frontend y el backend · v1.1 (congelado el 26/11 a las 20:15; v1.1: reglas de §4.3 sin cambiar la forma de las respuestas)

Reparto: frontend, puesto 3; API de datos, puesto 5; asistente (`POST /api/ayuda`), puesto 2. Cualquier cambio después de las 20:15 se acuerda entre los tres y sube la versión de este documento.

Qué necesita la interfaz web (`web/index.html`) del backend para que funcione todo lo que enseña. Si cambias el grafo, el informe o el servidor, este documento dice qué no puedes romper y qué tienes que devolver. Lo que aparece aquí ya está implementado en `web/servidor.py` y `web/ayuda.py`; sirve de especificación para mantenerlo o rehacerlo.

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
  - *Carpeta*: botón «Abrir carpeta…» o arrastrar la carpeta `salidas`. Lee los archivos en el navegador, sin guardar en el servidor y sin IA.
  - *Demo*: doble clic en `index.html` o la URL con `?demo`. Usa los datos incrustados (solo de `fixtures/`) y una IA simulada que lo indica en pantalla.

---

## 2. Archivos que lee la página

La página prueba, por orden, `../salidas/`, `salidas/` y `./`, y usa la primera ruta donde existe `informe.json`. Desde `http://localhost:8000/` acaba en `/salidas/`.

### 2.1 `informe.json` (obligatorio) · modelo `InformeAuditoria` de `src/esquemas.py`

| Campo | Uso en la página |
|---|---|
| `sha256_documento` | Identifica la ejecución. Las decisiones guardadas en el navegador van bajo `veld:decisiones:<sha>`. Si cambia, la página empieza de cero en el navegador, no en el servidor. |
| `requisitos[]` | Índice para mostrar «Lo que dice el documento» y para la matriz de Cobertura. Los campos que usa son `id`, `documento`, `texto`, `ubicacion`, `pagina` y `clausula_declarada`. |
| `hallazgos[]` | Cada hallazgo es un aviso de la lista (ver 2.2). |
| `clausulas_sin_cubrir[]` | Columnas en naranja de Cobertura («ningún documento cubre ese punto»). |
| `documentos[]` | Códigos auditados. Se unen a los de `documentos_info.json` y a los que aparecen en requisitos y hallazgos. |
| `salud[]` | Semáforo por documento (ver 2.4). Si está vacío, la página no enseña semáforo y no falla. |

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

### 4.1 Lectura

| Ruta | Respuesta |
|---|---|
| `GET /` | La página. |
| `GET /salidas/informe.json`, `/salidas/documentos_info.json`, `/salidas/revision.json` | El archivo, o 404 si no existe. **Lista cerrada**: cualquier otra ruta da 404, también `respuestas.csv`, `.env`, `hallazgos.json` y cualquier `../`. |
| `GET /api/estado` | `{"asistente": bool, "hallazgos": n \| null}`. Con `asistente: true` la página enseña los botones de ayuda IA; con `false` no aparecen. |

### 4.2 `POST /api/revision`: aprobar, rechazar o deshacer

Petición: `{"id": "H-012", "documento": "SRS-SEC-C2L", "estado": "aprobado" | "rechazado" | "pendiente", "revisor": "Nombre", "comentario": "…"}`.

El servidor:
1. Valida `estado`.
2. Busca el hallazgo por `id` en `informe.json` y comprueba que su `documento` coincide. Si no, responde **409** («recarga la página»): el informe ha cambiado.
3. **Recalcula la clave en Python** (`revision.clave`); no usa la de la página.
4. Con `pendiente`, borra la decisión del archivo (deshacer). Con `aprobado` o `rechazado`, la crea con `revision.decidir`, que exige el nombre del revisor, y la guarda con `revision.guardar`, con escritura atómica y un cerrojo para que dos peticiones a la vez no se pisen.

Respuestas: 200 `{"clave", …decisión}`; 400 si el estado no vale, falta el revisor, el JSON está roto o `revision.json` está dañado (que nunca se sobrescribe); 404 si no hay `informe.json`; 409 si el aviso ya no existe. El cuerpo es como mucho de 64 KB.

La página guarda además una copia en el navegador. Si el servidor falla, avisa y la decisión se puede exportar igual con «Exportar revisión». Esta ruta **no regenera `respuestas.csv`**.

### 4.3 `POST /api/ayuda`: «Explícamelo en sencillo» y «Redacta la corrección»

Solo existe si el chat de Azure está configurado en `.env` (`AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION` y `AZURE_OPENAI_DEPLOYMENT_CHAT`) y no se ha arrancado con `--sin-ia`. Si no existe, da 404.

Petición: `{"id": "H-012", "documento": "SRS-SEC-C2L", "modo": "explicar" | "corregir"}`.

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
   - **La llamada es la del auditor** (`auditor.llamar_llm`, reutilizada y no copiada), con valores de página web: como mucho 60 s por intento y 1 reintento, también con 429.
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

## 7. Pendiente de acordar (API de datos del puesto 5)
Hoy la página lee los tres JSON enteros y filtra en el navegador; con ~500 avisos va fluido. El puesto 5 prepara rutas de datos para filtrar en el servidor: estado, hallazgos con filtros, detalle con evidencia, citas y traza, documentos con salud, regenerar la entrega y el informe. Cuando estén definidas, se añaden aquí con su ejemplo en `fixtures/veld/` y la página pasa a usarlas. Hasta entonces, las rutas y los campos de las secciones 2 a 4 no cambian.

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
