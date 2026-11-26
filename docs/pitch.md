# Pitch del viernes · esqueleto

Esqueleto para preparar el pitch. Solo lleva cifras que ya están en `README.md` o en `evaluacion/NOTAS.md`, o que salen de
las medidas en frío de los MR (semilla 0), cada una con su commit; lo que falta va marcado como **[viernes]**. Entre corchetes, el criterio de la guía al que responde cada bloque
(30 % detección · 20 % diseño técnico y agéntico · 15 % trazabilidad · 15 % visualización y usabilidad · 10 % justificaciones ·
10 % documentación).

Duración total: **[viernes]**. Quién presenta cada bloque: **[viernes]**.

## 1. El problema
- NIMBUS Aerospace tiene que demostrar que cumple Part-IS (IS.I.OR, Reg. 2023/203). Su documentación de seguridad son **75 PDF,
  571 páginas y 11 familias**: especificaciones, políticas, procedimientos, proveedores, registros, verificación, interfaces,
  riesgos y auditorías.
- No basta con leer: hay que cruzar valores con el estándar corporativo STD-SEC-001, comprobar qué versión está en vigor (LISTA-DOC),
  calcular plazos en los registros y leer escaneados (50 páginas) y diagramas (59 figuras).
- Para cada defecto se pide el documento, la ubicación exacta, el tipo, la cláusula IS.I.OR y una justificación con evidencia.
  Cada defecto ocupa una fila, y un duplicado cuenta como error.
- Mensaje: es trabajo de auditor, lento y propenso a errores cuando se hace a mano. **[viernes: cuánto tarda hoy una revisión manual]**

## 2. Cómo lo resolvemos: el grafo de agentes [diseño técnico y agéntico · trazabilidad]
Un grafo en LangGraph con un supervisor determinista. Los agentes se pasan objetos Pydantic, nunca texto libre.

| Etapa | Qué hace | Herramienta |
| --- | --- | --- |
| Extractor | De PDF a requisitos con su ubicación exacta (prosa, filas de tabla, figuras), parámetros de STD-SEC-001 y cabeceras | Código; OCR (Document Intelligence) para escaneados; caché por hash |
| Salud | Semáforo verde, ámbar o rojo por documento, con motivos y cifras: ¿se ha podido leer bien? No cambia qué se audita ni el CSV | Código, sin LLM (confianza del OCR, páginas sin texto, requisitos, avisos) |
| Auditor | Contrasta cada requisito con la norma | LLM con los 13 puntos IS.I.OR.200-260 y STD-SEC-001 por apartados en el prompt |
| Figuras | Lee los diagramas y los compara con la prosa | Modelo de visión, una llamada por figura |
| Reglas | Plazos, fechas, P × I, recuentos, valores frente al estándar, cruces entre registros, proveedores y cruces tabla ↔ requisito | Código determinista: el LLM no «lee» números |
| Trazabilidad | Comprueba cada cita contra el texto real de Part-IS, de STD-SEC-001 o del propio documento | Código |
| Crítico | Filtro de precisión y una fila por defecto | Código |
| Revisión humana | El revisor aprueba, corrige o rechaza en el panel | `interrupt` en LangGraph / panel |
| Informe | `respuestas.csv`, `informe.html` e `informe.json` | Código |

Tres ideas para decir en voz alta (vienen del README):
- **Lo que se puede calcular se calcula con código.**
- **Ninguna cita se da por buena** hasta comprobarla en el texto real.
- **Nada atado a un documento**: las reglas reconocen columnas y vocabulario, nunca nombres de archivo.

Robustez: el CSV se reescribe válido después de cada etapa; un PDF dañado no para la auditoría; `--tiempo-max` corta y cierra sin LLM.

Diagrama: el de `README.md` (mermaid). **[viernes: versión para diapositiva]**

## 3. Cifras medidas [detección · trazabilidad]
Con el puntuador oficial, **sin núcleo** (como se calcula la nota) y **en frío** (caché vacía). Fuente: `README.md` y `evaluacion/NOTAS.md`.

| `main` (commit) | Qué entra | F1 | P | R | Aciertos | Cláusula correcta |
| --- | --- | --- | --- | --- | --- | --- |
| 1638833 | Extractor y reglas | 0,386 | 0,827 | 0,251 | 43/171 | 93 % |
| 88a9ced | Grafo completo: auditor, OCR y visión | 0,682 | 0,948 | 0,532 | 91/171 | 97 % |
| 0861b20 | Reglas de registros, cobertura y proveedores | 0,884 | 0,986 | 0,801 | 137/171 | 98 % |
| 0941670 | Trazabilidad del auditor y cruces | 0,925 | 1,000 | 0,860 | 147/171 | 98 % |
| 8f50f76 | Cruces 2, cobertura por alcance, concurrencia del auditor, robustez del OCR y salud por documento | 0,944 | 1,000 | 0,895 | 153/171 | 99 % |
| **11376f2** | Valores del estándar, auditor estable y salvaguardas del crítico (OCR dudoso, ráfaga, ID mal leído) | **0,991** | **0,994** | **0,988** | **169/171** | **99 %** |

- Referencia de la organización: F1 ≥ 0,60 y ≥ 80 % de cláusulas correctas, que consideran «muy sólido».
- **Precisión 0,994 sin núcleo en 11376f2**: 1 falso positivo en los documentos de la clave (una regla de valor en prosa).
- **De dónde salen los 169 aciertos**: 137 de código (104 de reglas y 33 de cruces), 25 del
  auditor y 7 de visión.
- **Tiempo: 5 min 21 s para los 75 PDF en frío** (ensayo final de las 17:57, grafo 314 s: extractor 107 s, auditor
  138 s, figuras 58 s, reglas 8 s), frente al límite de 45 min. El auditor bajó de 475 s a 167 s al hacer las
  llamadas en paralelo. La entrega desatendida lleva `--tiempo-max 38`.
- Con núcleo (213 defectos), 11376f2 da F1 0,935 con P 0,995 (8f50f76: 0,894 con P 1,000).
- **Corpus oculto, ejecución real desatendida** (26/11 18:43–18:48, código bf2dbf6, etiqueta `entrega-oculto-2026-11-26`):
  75 PDF, 8794 requisitos, **529 filas** en `respuestas_entrega.csv`, formato OK. Grafo 258 s: extractor 92 s, auditor 105 s,
  figuras 51 s, reglas 7 s. Un aviso: SRS-SEC-OPC no pudo recortar sus figuras (fallo de PyMuPDF); el resto del documento
  se auditó. La nota oficial: **[viernes]**.

## 4. Generalización: ¿solo funciona con la clave? [diseño técnico · detección]
- La nota se calcula sobre **otro corpus**, sin tocar el código. Por eso no hay listas a mano ni reglas atadas a un documento.
- Señal que medimos: los hallazgos por documento **fuera de la clave** frente a los de dentro. En 0941670: **6,12 por documento en
  los 49 sin clave frente a 9,28 en los que tienen clave**; en 8f50f76, **6,31 frente a 10,93**. Las reglas nuevas disparan
  también donde no hay clave que mirar: los cruces 2 dieron 6 aciertos en la clave y 18 filas del mismo tipo en 12 documentos
  hermanos sin clave.
- La extracción se mide también sin la clave: todo lo que en un PDF tiene forma de ubicación debe salir como requisito
  (`docs/decisiones.md`, 26/11).
- El OCR se ha probado con escaneados sintéticos, corregido solo con reglas genéricas (`docs/decisiones.md`, 26/11).
- **Robustez: escaneamos los 14 documentos de la clave a cuatro niveles de degradación** y medimos con el puntuador oficial.
  La regla: perder recall en un documento ilegible es aceptable; inventar defectos, no. Tres salvaguardas del crítico que solo
  miran números (confianza del OCR, proporción de filas marcadas, ID no encontrado) bajan los falsos positivos sin tocar el
  CSV de los nativos:

  | Nivel | Aciertos (de 171) | Falsos positivos antes → después |
  | --- | --- | --- |
  | n1 · 170 ppp, giro 1° | 153 | 79 → **1** |
  | n2 · 150 ppp, ruido y desenfoque | 152 | 83 → **3** |
  | n3 · más ruido, JPEG 35 % y sello | 149 | 65 → 61 → **24** con !51 |
  | n4 · 100 ppp, JPEG 25 % y sello (ilegible) | 34 | 26 → **5** |

## 5. Demo del panel [visualización y usabilidad · justificaciones]
Guion (`streamlit run app.py` con la salida del ensayo final, 11376f2, o la del corpus oculto, bf2dbf6):
1. Resumen: hallazgos por veredicto, cláusulas sin cubrir y revisados.
2. Filtrar por familia (p. ej. 07_interfaces), documento, tipo y canal.
3. Abrir un hallazgo: texto resaltado en el documento, citas verificadas de Part-IS o STD-SEC-001 y los pasos de los agentes.
4. Revisar: firmar con nombre, aprobar, corregir o rechazar. Queda en `revision.json` y sobrevive a otra ejecución.
5. Salud del documento: pestaña Documentos con el semáforo y el caso ámbar de abajo.
6. Entrega: regenerar `respuestas.csv` («Todo» o «Solo lo aprobado») con formato comprobado, y exportar el informe HTML.

Tres hallazgos para enseñar en el paso 3 (elegidos en 0941670 y comprobados de nuevo en 8f50f76). Los tres son aciertos de la clave de desarrollo, sin núcleo, con la
misma ubicación, tipo y cláusula que la clave, y todas sus citas están verificadas en código:

| Fuente | Documento · ubicación | Tipo · cláusula | Qué enseña | Citas |
| --- | --- | --- | --- | --- |
| Reglas (código) | REG-BKP-2026 · Tabla 1, SUS | No cumple · IS.I.OR.220 | Plazo **calculado con código**: última prueba de restauración el 2026-01-03, 270 días hasta la fecha de corte del registro (2026-09-30), frente a un máximo de 6 meses en STD-SEC-001 v3.0 §7 | Celda del registro: «Fecha de la prueba: 2026-01-03» |
| Cruces (código) | SRS-SEC-C2L · Tabla 5 (§4) ↔ C2L-SEC-075 | Inconsistencia · IS.I.OR.210 | **Cruce dentro del documento**: la tabla de parámetros da «30 / 90 / 180 días» para corregir vulnerabilidades y el requisito C2L-SEC-075 da 5 / 21 / 60 días | La fila de la tabla y el texto del requisito |
| Auditor (LLM) | SRS-SEC-MDR · MDR-SEC-037 (§6.5) | No cumple · IS.I.OR.245 | **Lectura de la norma**: registros del ISMS conservados 24 meses, frente a los 5 años como mínimo que exige Part-IS | El requisito y el texto literal de IS.I.OR.245: «shall be retained at least for a period of 5 years» |

Recambios con las mismas condiciones, por si alguno no sale en la ejecución del día:
- Reglas: EVR-IAM · Tabla 3 (§5), R-19, con P = 4 × I = 4 = 16, que es Alto pero figura como Medio.
- Cruces: IVS-SEC-C2L · Tabla 3 (§4), documento completo. El informe verifica 94 de los 99 requisitos de SRS-SEC-C2L y lista los 5 que faltan.
- Auditor: SRS-SEC-MPS · MPS-SEC-054 ↔ MPS-SEC-066, dos requisitos del mismo documento que se contradicen (conexión directa frente a DMZ obligatoria).

Caso de salud para el paso 5: un escaneado **sintético** muy degradado de REG-ACC-2026, hecho con la herramienta del puesto 1
(`python -m src.agentes.diagnostico_extraccion --escaneados-sinteticos <PDF> --ppp 100 --rotacion 3 --ruido 15 --desenfoque 1
--jpeg 25 --sello`). Queda en `cache/escaneados_sinteticos/100ppp_rot3_ruido15_blur1_jpeg25_sello/`, no en `datos/`, y se
audita solo, en su propia carpeta de salida:
`python -m src.grafo cache/escaneados_sinteticos/100ppp_rot3_ruido15_blur1_jpeg25_sello/05_registros_operativos --salida salidas/demo-salud`
(4 s con la caché de OCR; el panel se abre con esa salida).
- Sale **ámbar**: «confianza media del OCR 56 % (< 80 %); 30 % de palabras con confianza < 50 %; 1 aviso del extractor: código
  tomado del nombre del archivo (portada ilegible con OCR y visión)».
- Qué enseña: sin salvaguardas ese documento daba 271 filas y **ninguna** coincidía con las 18 del PDF limpio, que son justo sus
  18 defectos de la clave. Son fechas y nombres mal leídos («2626-03-15», «MFA: 54»). Ahora la salvaguarda de OCR dudoso
  (confianza < 65 %) las manda todas a Requiere revisión, con el motivo: **0 filas inventadas en el CSV**, y el revisor las ve.
- Ráfaga (n2): una regla que marca más de la mitad de una tabla de 10 filas o más es una tabla mal leída, no defectos; esas
  filas pasan a revisión con el motivo «ráfaga: … marca n de m filas de Tabla N».
- En los 75 PDF del corpus, 11376f2 da 74 verdes, 1 ámbar y 0 rojos (8f50f76: 74 verdes y 1 ámbar,
  SUP-SEC-VIG, código de la portada corregido del OCR).

**[viernes: quién conduce la demo]** Plan B si falla la red o el panel: capturas en `..\pitch-capturas\` (fuera del repo), con la
salida de `main`: pestañas Hallazgos, Documentos y Entrega; un hallazgo abierto con la cita verificada; un documento en ámbar;
un hallazgo apartado por la salvaguarda de ráfaga en n2.

## 6. Impacto económico
**[viernes]** Pendiente de cifras: horas de auditor por documento, coste por ejecución (tokens y páginas de OCR) y coste por
hallazgo. El coste por ejecución lo mide el puesto 4 (`evaluacion/coste.py`, issue-45).

## 7. Límites y lo siguiente [documentación · honestidad]
Del README:
- La precisión medida solo vale para los documentos de la clave (14 sin el núcleo).
- El auditor no es determinista: sus falsos positivos van de 0 a 2 entre ejecuciones.
- Quedan 2 defectos sin detectar sin núcleo en 11376f2, los dos de prosa (18 en 8f50f76; eran 24 en 0941670).
- Un escaneado ilegible no inventa defectos, pero se pierde: sus filas van a revisión, no al CSV.
- Un escaneado medio (n3) aún da falsos positivos: celdas mal leídas que una regla toma por un valor («Sf» por «Sí», fechas
  rotas, códigos de cambio). Con !51 (celdas dudosas del OCR, puesto 1) bajan de 59 a 24 sobre 5a20609, sin perder aciertos (149/171 antes y después; en n1 y n2 no cambia nada).
- El CSV es progresivo por etapa, no por documento.

Lo siguiente: **[viernes: lo que salga de la reunión de las 13:30]**

## 8. Cierre
**[viernes: una frase]**. Propuesta: «Cada fila del CSV lleva su cita comprobada en código, y lo que no se puede comprobar no sale».
