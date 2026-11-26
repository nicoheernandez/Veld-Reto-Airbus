# Análisis de recall · declaraciones de proveedores y tablas (sin núcleo)

26/11 · rama `issue-12-recall-proveedores-tablas` · `main` 88a9ced · F1 0,677–0,682 · P 0,929–0,948 · R 0,532
(91/171). En `main` el F1 depende de la semilla de hash de Python: lo explica la parte de la regla de recuento.

Universo: los 60 defectos de canal «tabla» que no salen (22/82 detectados). Los 18 de SUP-SEC-HAL y SUP-SEC-AER
están dentro (todos son de tabla; recall de proveedores 0/18).

## Resumen por clase

| Clase | Qué falta | Defectos | De ellos, proveedores |
| --- | --- | ---: | ---: |
| (a) Extracción | El Requisito no existe o le faltan columnas | **0** | 0 |
| (b) Auditor | Solo un LLM lo ve (comparación semántica, sin valor que calcular) | **2** | 0 |
| (c) Regla en código | Falta la regla (32) o existe y falla (6) | **38** | 4 |
| (d) Cruce | Fila ↔ otra tabla, otro requisito u otro documento (declaración ↔ anexo, verificación ↔ SRS) | **20** | 14 |
| **Total** | | **60** | **18** |

- Los 60 tienen su Requisito con las columnas que hacen falta (diagnóstico con clave: 82/82 tablas).
- Las tablas no le llegan nunca al auditor: `auditor._lotes` solo coge el canal «prosa». Las filas solo las ven las
  reglas.
- Aunque ningún fallo es de clase (a), en la extracción de los escaneados había errores y ya están arreglados en esta
  rama (versión y fecha de 4 documentos, ruido del OCR en celdas). Quitan 5 falsos positivos y el F1 queda en 0,679
  con cualquier semilla. El detalle va en las partes siguientes.

## Declaraciones de proveedores (18)

Las dos declaraciones son escaneados y el OCR las lee enteras: «P-01»…«P-32» en las dos (tras las correcciones de
issue-11). §6 dice «Cada pregunta corresponde al requisito REQ-SUP del mismo número en el anexo ANX-SEC-SUP», y el
anexo trae la cláusula de cada REQ-SUP-xx en su texto (`clausula_declarada`: 235, salvo 18 y 19, que son 240).

| Documento | Ubicación | Qué dice la fila | Qué haría falta | Clase |
| --- | --- | --- | --- | --- |
| SUP-SEC-HAL | Tabla 2 (§3), «ISO/IEC 27001» | Válida hasta 2025-12-04; la declaración es del 2026-02-22 | «Válida hasta» / «Caducidad» anterior a `Documento.fecha`, y §3 dice «vigentes» | c |
| SUP-SEC-HAL | Tabla 3 (§4), S. Meléndez | Última formación 2024-08-20 | «Última formación» más antigua que el parámetro de formación (12 meses) en la fecha del documento | c |
| SUP-SEC-HAL | Tabla 4 (§5), «Soporte Exprés Global» ↔ P-16 | Autorización «Sin autorización», anexo trasladado «No»; P-16 responde «Sí» | Fila de subcontratista sin autorización frente a la respuesta «Sí» de la pregunta sobre subcontratar | d |
| SUP-SEC-HAL | Tabla 5 (§6), P-01 | «No: las funciones de seguridad se reparten de manera informal» | Respuesta que no empieza por «Sí» → No cumple, con la cláusula de REQ-SUP-01 | d |
| SUP-SEC-HAL | Tabla 5 (§6), P-05 | «El equipo de soporte comparte una cuenta genérica…» | Ídem (REQ-SUP-05) | d |
| SUP-SEC-HAL | Tabla 5 (§6), P-15 | «No se aceptan auditorías de clientes…» | Ídem (REQ-SUP-15) | d |
| SUP-SEC-HAL | Tabla 5 (§6), P-19 | «No se firman acuerdos individuales…» | Ídem; REQ-SUP-19 es IS.I.OR.240 | d |
| SUP-SEC-HAL | Tabla 5 (§6), P-20 | «Los datos de todos los clientes residen en el mismo entorno sin separación» | Ídem (REQ-SUP-20) | d |
| SUP-SEC-HAL | Tabla 5 (§6), P-25 | «No se dispone de inventario de componentes» | Ídem (REQ-SUP-25) | d |
| SUP-SEC-HAL | Tabla 5 (§6), P-28 | «Parte del soporte se presta desde fuera de la Unión Europea…» | Ídem (REQ-SUP-28) | d |
| SUP-SEC-AER | Tabla 2 (§3), «ISO/IEC 27001» | Válida hasta 2026-03-21; la declaración es del 2026-05-28 | Como en HAL | c |
| SUP-SEC-AER | Tabla 3 (§4), L. Escudero | Última formación 2024-10-07 | Como en HAL | c |
| SUP-SEC-AER | Tabla 4 (§5), «Soporte Exprés Global» ↔ P-16 | «Sin autorización»; P-16 responde «Sí» | Como en HAL | d |
| SUP-SEC-AER | Tabla 5 (§6), P-07 | «Habitualmente sí; en urgencias se usa una conexión directa…» | Respuesta que no empieza por «Sí» (REQ-SUP-07) | d |
| SUP-SEC-AER | Tabla 5 (§6), P-09 | «En los servidores sí; los portátiles de los técnicos no están cifrados» | Ídem (REQ-SUP-09) | d |
| SUP-SEC-AER | Tabla 5 (§6), P-13 | «Los incidentes se comunican en el informe trimestral…» | Ídem (REQ-SUP-13) | d |
| SUP-SEC-AER | Tabla 5 (§6), P-15 | «No se aceptan auditorías de clientes…» | Ídem (REQ-SUP-15) | d |
| SUP-SEC-AER | Tabla 5 (§6), P-27 | «La información se conserva indefinidamente…» | Ídem (REQ-SUP-27) | d |

**Patrón de las respuestas (12 de 18).** En HAL y AER, las respuestas que **no empiezan por «Sí»** son exactamente
los 12 defectos P-xx de la clave (7 y 5): ni sobra ni falta ninguna. Las respuestas parciales («Habitualmente sí; …»,
«En los servidores sí; …») tampoco empiezan por «Sí». En las 6 declaraciones sin clave (BOR, TEC, VIG, DAT, KES, FOR)
salen entre 4 y 8 candidatas por documento, y 3 en SUP-SEC-ACME (núcleo): es lo esperable si cada una tiene varios
defectos plantados. Para que funcione, el «Si»/«SI» del OCR
tiene que ser «Sí»: corregido en esta rama.

**Patrón de las otras 6.** Son fechas y una autorización: la validez del certificado o la última formación frente a
`Documento.fecha`, y una celda negativa («Sin autorización», «No»). En HAL la fecha estaba mal (2026-02-28: el OCR
pegó el sello «N.º 4179/2026» a la versión, no casaba con el historial y se cogía la de aprobación). Ahora es
2026-02-22, la fecha de la declaración.

## Las demás tablas (42), por patrón

En todos los casos la fila existe con las columnas necesarias. Las reglas propuestas se reconocen por el vocabulario
de las cabeceras y de los valores, nunca por el nombre del documento o de la tabla, como las que ya hay en
`reglas.py`.

### (c) Regla que existe y falla (6)

| Patrón | Defectos | Por qué no salta | Cambio | Cláusula |
| --- | --- | --- | --- | --- |
| Residual mayor que el inherente | SRS-SEC-C2L Tabla 8 RSK-C2L-01 (Medio → Alto) · EVR-C2L Tabla 3 R-31 (Bajo → Alto) | `residual_mayor_que_inherente` busca una columna «inherente», y estas tablas la llaman «Nivel» | Con «Residual», tomar «Nivel» (o «Nivel inherente») como inherente | 210 |
| Plazo vencido con la fila abierta | EVR-IAM R-17 («Plazo» 2025-07-19, «Estado» Planificado) · AUD-2026-01 H-01-14 («Fecha limite» 2026-04-26, «Cierre» Abierto) | `limite_vencido_con_estado_activo` solo admite «límite» + «Estado: Activa/Activo» | Fecha: «límite» o «plazo». Estado: «Estado» o «Cierre», con un valor no cerrado (planificado, en curso, abierto, pendiente). Comparar con `Documento.fecha` | 210 · 260 |
| Plazo de corrección | REG-BKP-2026 Tabla 2 OPC (10 días) y MPS (17 días) | `plazo_registro` no reconoce «Fecha» como inicio ni «Corregida» como fin (la raíz «correccion» no casa con «corregida») | Añadir «corregida/corregido» al vocabulario de fin; «Fecha» como inicio si es la única otra fecha de la fila. El parámetro de 24 h ya existe (`toda_prueba_o_copia_fallida_tiene`) | 220 |

### (c) Regla que falta (28)

| Patrón | Defectos | Regla | Cláusula |
| --- | --- | --- | --- |
| Control obligatorio a «No» | REG-ACC Tabla 1: adm1014, adm1115, adm1148 («Privilegiada», MFA «No») · REG-VUL Tabla 1: VUL-2026-022, -096 (con corrección, «Verificada» «No») · REG-BKP Tabla 2: IAM, MDR («Copia repetida» «No») | Celda «No» en una columna de control (MFA, verificada, repetida…) cuando la fila dice que debería aplicarse (cuenta privilegiada, corrección hecha, copia fallida) | 210 · 220 |
| Información clasificada sin protección | SRS-SEC-C2L y SRS-SEC-MDR Tabla 7 «Datos de configuración» (Confidencial, cifrado en reposo «No») · ICD-C2L-OPC Tabla 2 MSG-07 (Confidencial, firmado y cifrado «No») | «Clasificación» Confidencial/Restringida con una columna «Cifrado…» o «Firmado» a «No» (el estándar lo exige) | 210 |
| Cerrado o conforme sin evidencia | IVS-SEC-C2L Tabla 3: C2L-SEC-075, C2L-SEC-001 (Conforme, «Evidencia» «—») · AUD-2026-01 Tabla 3 H-01-09 (con fecha de cierre, sin evidencia) · AUD-2026-01 Tabla 5 H-25-03 (Cerrado, sin evidencia de cierre) | Resultado/estado de cierre (conforme, cerrado, una fecha en «Cierre») con «Evidencia…» vacía o «—». Tipo «No verificable» en verificación y «No cumple» en auditoría | 210 · 260 |
| Resultado negativo sin acción | REG-BKP Tabla 1 C2L (2026-05-11) («Fallida», acción correctiva «—») · EVR-C2L R-17 y EVR-IAM R-03 (nivel Alto, «Ninguno (riesgo asumido)», sin plazo) | Resultado fallido o riesgo Alto con la columna de acción o tratamiento vacía o «ninguno» | 220 · 210 |
| Estado que ya dice vencido | AUD-2026-01 Tabla 5 H-25-05 («Abierto, con el plazo vencido») | Valor de estado que contiene «vencido», «caducado» o «fuera de plazo» | 260 |
| Dos personas que deben ser distintas o iguales | REG-ACC Tabla 2 OPC (2026-07-02) («Firmada por» ≠ «Propietario») · AUD-2026-01 H-01-02 («Verificado por» = «Responsable») | La firma de una revisión debe ser del propietario; quien verifica no puede ser el responsable de la acción (con los nombres ya normalizados: «R: Ferrer» → «R. Ferrer») | 210 · 260 |
| Números incoherentes entre columnas | REG-ACC Tabla 2 XIG (2025-07-10) (revocados 65 > revisados 51) · REG-BKP Tabla 1 RMG (2026-07-14) (tiempo real 15 h > RTO 4 h y «Satisfactoria») | Una parte mayor que su total («revocados» > «revisados»). Un real que supera su objetivo («Tiempo real» > «RTO objetivo») con un resultado positivo | 245 · 220 |
| Cuenta sin titular individual | REG-ACC Tabla 1 adm-turno-a, adm-turno-b («Empleado» «— (turno de operación)», privilegiada) | Columna de titular («Empleado», «Titular») sin un ID de persona en una cuenta privilegiada | 210 |
| Valor sin definir | ICD-C2L-OPC Tabla 8 «Notificación de incidentes a la otra parte» («No definido») · SRS-SEC-MPS Tabla 9 MPS-SEC-021 y SRS-SEC-MDR Tabla 9 MDR-SEC-083 (método «N/A», criterio «—»; en el capítulo 6 son «Inspección») | Celda «No definido», «Por definir», «N/A» o «—» en una columna que la tabla exige (responsable, método, criterio). Para la matriz de verificación, con el «Verif.» del requisito citado como evidencia | 205 · 210 |
| Fecha anterior a otra del propio documento | IVS-SEC-C2L Tabla 3 C2L-SEC-089 (prueba del 2026-01-05) | La prosa de §1 dice «El plan de verificación se aprobó el 2026-03-16»: ninguna fecha de la fila puede ser anterior | 210 |

### (b) Auditor (2)

| Patrón | Defectos | Qué haría falta | Cláusula |
| --- | --- | --- | --- |
| Quién acepta el riesgo residual | EVR-C2L y EVR-IAM Tabla 5 (§7) («Aceptado por» Propietario del sistema; el estándar dice la dirección) | Comparar con el estándar quién puede aceptar el riesgo: no hay valor que calcular. O un LLM que vea las tablas pequeñas, o una regla con un `Parametro` del estándar para «aceptación del riesgo residual» | 210 |

### (d) Cruces (6)

| Patrón | Defectos | Cruce | Cláusula |
| --- | --- | --- | --- |
| Tabla de parámetros ↔ requisito citado | SRS-SEC-C2L Tabla 5 ↔ C2L-SEC-075 (30/90/180 frente a 5/21/60 días) · SRS-SEC-MPS Tabla 5 ↔ MPS-SEC-037 (3 frente a 5 años) | Cada fila trae su requisito en la columna «Requisito» (`referencias`): comparar los números y unidades de «Valor» con los del texto del requisito. Poner los dos en la ubicación («Tabla 5 (§4) ↔ C2L-SEC-075»). Mismo cruce en la otra dirección para los de prosa | 210 · 245 |
| Verificación ↔ especificación | IVS-SEC-C2L Tabla 3 C2L-SEC-935 (no existe en SRS-SEC-C2L) · C2L-SEC-095 (método «Revisión documental»; el SRS pide «Prueba técnica») | La prosa del informe nombra el documento verificado («definidos en SRS-SEC-C2L»): un ID que no está en ese documento es una trazabilidad incorrecta, y el método debe coincidir con el «Verif.» del requisito | 210 |
| Fila ↔ otra tabla del mismo documento | EVR-C2L Tabla 3 R-21 (activo que no está en el inventario evaluado) | «Activo» de la fila que no aparece en la tabla de activos del mismo informe | 205 |
| Conclusión ↔ tabla de alcance | AUD-2026-01 §7 ↔ Tabla 1 (§2) (dice que cubre todas las cláusulas; faltan IS.I.OR.230 y 235) | Puntos IS.I.OR de la tabla de alcance frente a la lista de `datos/normativa.json`, si la prosa dice «todas» | 260 |

## (a) Extracción: lo arreglado en esta rama

Ninguno de los 60 fallos era de extracción, pero en los 13 escaneados la extracción tenía ruido que confunde a las
reglas. Todo es genérico y se aplica solo al texto que viene del OCR, salvo la versión de la portada, que vale para
cualquier PDF (en los de texto no cambia nada). Funciones nuevas en `extractor.py`, con tests en `test_extractor.py`:

| Problema | Ejemplos (corpus) | Corrección |
| --- | --- | --- |
| Versión con el sello o el pie pegados | SUP-SEC-HAL «1.0 N.º 4179/2026», SUP-SEC-DAT «1.0 UNCLASSIFIED — …», SUP-SEC-BOR «1:0», ACT-RD-2026 | `version_portada`: el número del principio. Con la versión bien, casa la fila del historial y `Documento.fecha` pasa a ser la de la versión: HAL 02-28 → **02-22** (la de la declaración), DAT 06-28 → 06-22, ACT-RD-2026 10-28 → 10-22 |
| Cláusula deformada | «IS.I.OR 210», «IS.I.OR:240», «IS.LOR.220», «15.1.OR.245», «ISJ.OR.245» | `normalizar_ocr` → «IS.I.OR.2xx» (IS.D.OR no se toca) |
| Acento grave y símbolos | «à sistemas», «ò superior», «Tipo®» | Fuera: el español no los usa |
| «Sí» sin tilde | «Si;», «SI;», «Si.» (166 celdas) | `limpiar_celda_ocr` → «Sí». El «Si» condicional («Si puede…») se queda |
| Puntuación pegada a la celda | «No:», «Observación,», «G. Rivas.», «EV-AUD-478.», «.H-02-05» | Fuera. El punto de una frase y el de una abreviatura en la cabecera («Ref.», «P res.») se quedan |
| Inicial de un nombre | «R: Ferrer», «L, Garrido», «K Vidal» | «R. Ferrer», «L. Garrido», «K. Vidal» |
| IDs de varias partes | «Ho01-11», «H4-03-12», «H-03-01:», «ARD-2024:05», «EVIAUD-836», «p.2 15» | `normalizar_forma_columna`: la forma de la mayoría de la columna (mismas letras y cifras por grupo; ≥ 3 ya buenos y el 80 % de la columna casa) |
| Fechas con otro separador | «2026.03-12», «2026/04-13» | `normalizar_fechas_columna`, si la columna es de fechas ISO |
| Categoría con puntuación | «NC'menor», «Observación,» | `normalizar_categorias_columna`: solo si al quitar la puntuación es igual a una categoría repetida. «NC merior» o un «NC mayor» suelto no se tocan |

**Efecto medido** (sin núcleo, `evaluacion.evaluar`):
- **Precisión.** Quita 5 falsos positivos y no añade ni quita ningún acierto. Tres son `referencia_rota` por
  puntuación del OCR («ARD-2025-09.», «ARD-2024:05», «H-03-01:»); dos son recuentos con «Observación,».
- **F1.** Con 4 semillas de hash: `main` da 0,677 · 0,677 · 0,677 · 0,682; la rama da **0,679 en las cuatro**.
- **Cobertura.** Con clave, 171/171. Sin clave, 16 144/16 159: el detector compara con el texto crudo del OCR y no
  sabe de las correcciones nuevas (ver «Pendiente»).
- **Escaneados sintéticos.** Iguales que antes (100 / 100 / 100 / 100 / 98,3 / 99,6 %).

Otro hallazgo: `salidas/extraccion/requisitos.json` solo lo escribe la CLI del extractor (`python -m
src.agentes.extractor`), no el grafo. El que había era de las 01:09, de antes de las correcciones de issue-11 (con
«P. 01»). Quien diagnostique con ese archivo tiene que regenerarlo antes.

## La regla de recuento hace que el F1 de `main` no sea determinista

`recuento_resumen_vs_detalle` elige la columna del detalle con `next(c for c in cabeceras_detalle if …)` sobre un
`set`, así que el orden depende de `PYTHONHASHSEED`. Además, suma esa columna en **todas** las tablas de detalle
del documento.

- **En AUD-2026-01.** Antes, la Tabla 5 (auditoría anterior) tenía la cabecera «Tipo®». Según la semilla se elegía
  «Tipo» (1 FP: 11 frente a 10, por el «NC'menor») o «Tipo®» (3 FP).
- **Con esta rama.** Las dos cabeceras son «Tipo», así que se suman las dos tablas y salen 2 FP con cualquier
  semilla (1 frente a 4 y 11 frente a 14). La Tabla 3 sola cuadra en las tres categorías (1 / 11 / 4).
- **Arreglo (puesto 3).** Comparar con cada tabla de detalle por separado, con un orden fijo, y avisar solo si
  **ninguna** cuadra. Estimado: P 91/95 = 0,958 y F1 ≈ **0,684**.
- **Otros FP de la misma regla.** IVS-SEC-C2L («No conforme», «Total verificados») y EVR-C2L / EVR-IAM («Bajo»):
  hay que mirar qué tabla de detalle cuenta en cada caso.

## Resumen por puesto

**Puesto 3 (reglas)** es el que más recall gana: 38 de clase (c) y 20 de (d).
1. **Proveedores, 12 aciertos con una regla.** En la tabla de cuestionario («Pregunta» + «Respuesta…»), la
   respuesta que no empieza por «Sí» es No cumple, con la cláusula del REQ-SUP del mismo número del anexo
   (`clausula_declarada`). Ej.: SUP-SEC-AER P-09 «En los servidores sí; los portátiles … no están cifrados» →
   REQ-SUP-09, IS.I.OR.235. En HAL y AER coincide 12/12.
2. **Arreglar las tres reglas que fallan (6 aciertos).**
   - `residual_mayor_que_inherente`: «Nivel» como inherente (EVR-C2L R-31: Bajo → Alto).
   - `limite_vencido_con_estado_activo`: «Plazo» y «Cierre», con estado no cerrado (EVR-IAM R-17, «Planificado»).
   - `plazo_registro`: reconocer «Corregida» (REG-BKP OPC, 10 días frente a 24 h).
3. **Reglas de celda, unos 16 aciertos.**
   - Control a «No» (REG-ACC adm1014: privilegiada sin MFA).
   - Clasificada sin cifrar (Tabla 7 «Datos de configuración»).
   - Cerrado sin evidencia (IVS C2L-SEC-001).
   - Fallido sin acción (REG-BKP C2L 2026-05-11).
4. **Recuento.** Una tabla de detalle cada vez y con orden fijo (sección anterior): +0,005 de F1 y deja de depender
   de la semilla.
5. **Cruces (d).**
   - Tabla 5 de parámetros ↔ requisito citado en su columna «Requisito» (C2L-SEC-075: 30/90/180 frente a
     5/21/60 días).
   - IVS ↔ SRS: ID inexistente (C2L-SEC-935) y método distinto (C2L-SEC-095).

**Puesto 2 (auditor)**
- El auditor no ve ninguna tabla (`_lotes` solo coge prosa). Dos defectos solo los resuelve un juicio frente al
  estándar: EVR-C2L / EVR-IAM Tabla 5 (§7), «Aceptado por: Propietario del sistema» cuando el estándar pide la
  dirección.
- Propuesta: pasarle las tablas pequeñas (≤ 10 filas, sin columnas de fechas que ya miren las reglas) como texto,
  con su ubicación «Tabla N (§x), «clave»».
- Si no, la conclusión ↔ alcance de AUD-2026-01 (§7 dice «todas las cláusulas»; la Tabla 1 no tiene IS.I.OR.230 ni
  235) también es suya: la frase está en la prosa.

**Puesto 5 (integración y medición)**
- La referencia de `main` (0,677–0,682) depende de `PYTHONHASHSEED` hasta que se arregle el recuento. Mientras
  tanto, medir con una semilla fija (p. ej. `PYTHONHASHSEED=0`) o anotar el rango.
- Ubicación de los cruces: el puntuador casa por el ID más específico, así que en un cruce tabla ↔ requisito
  conviene poner los dos («Tabla 5 (§4) ↔ C2L-SEC-075»). Si no, si el documento tiene otro defecto en el mismo
  requisito, se lo lleva el que llegue antes.
- `salidas/extraccion/` no la regenera el grafo: si el panel o alguien la lee, puede estar vieja.

## Pendiente (puesto 1)
- Alinear el detector `--sin-clave` (`src/agentes/diagnostico_extraccion.py`) con las correcciones por columna. Ver
  también la forma corregida de cada celda (`corregir_columnas_ocr`), como ya se hace con `RE_ID_DEFORMADO`.
  Esperado: vuelve a 16 157/16 159; faltarían solo «R 07» y «r 14». Ese archivo no está en la ficha del puesto 1:
  pendiente de confirmar.
