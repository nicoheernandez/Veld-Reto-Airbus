# Pitch del viernes · esqueleto

Esqueleto para preparar el pitch. Solo lleva cifras que ya están en `README.md` o en `evaluacion/NOTAS.md`, cada una con su
commit; lo que falta va marcado como **[hueco]**. Entre corchetes, el criterio de la guía al que responde cada bloque
(30 % detección · 20 % diseño técnico y agéntico · 15 % trazabilidad · 15 % visualización y usabilidad · 10 % justificaciones ·
10 % documentación).

Duración total: **[hueco]**. Quién presenta cada bloque: **[hueco]**.

## 1. El problema
- NIMBUS Aerospace tiene que demostrar que cumple Part-IS (IS.I.OR, Reg. 2023/203). Su documentación de seguridad son **75 PDF,
  571 páginas y 11 familias**: especificaciones, políticas, procedimientos, proveedores, registros, verificación, interfaces,
  riesgos y auditorías.
- No basta con leer: hay que cruzar valores con el estándar corporativo STD-SEC-001, comprobar qué versión está en vigor (LISTA-DOC),
  calcular plazos en los registros y leer escaneados (50 páginas) y diagramas (59 figuras).
- Para cada defecto se pide el documento, la ubicación exacta, el tipo, la cláusula IS.I.OR y una justificación con evidencia.
  Cada defecto ocupa una fila, y un duplicado cuenta como error.
- Mensaje: es trabajo de auditor, lento y propenso a errores cuando se hace a mano. **[hueco: cuánto tarda hoy una revisión manual]**

## 2. Cómo lo resolvemos: el grafo de agentes [diseño técnico y agéntico · trazabilidad]
Un grafo en LangGraph con un supervisor determinista. Los agentes se pasan objetos Pydantic, nunca texto libre.

| Etapa | Qué hace | Herramienta |
| --- | --- | --- |
| Extractor | De PDF a requisitos con su ubicación exacta (prosa, filas de tabla, figuras), parámetros de STD-SEC-001 y cabeceras | Código; OCR (Document Intelligence) para escaneados; caché por hash |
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

Diagrama: el de `README.md` (mermaid). **[hueco: versión para diapositiva]**

## 3. Cifras medidas [detección · trazabilidad]
Con el puntuador oficial, **sin núcleo** (como se calcula la nota) y **en frío** (caché vacía). Fuente: `README.md` y `evaluacion/NOTAS.md`.

| `main` (commit) | Qué entra | F1 | P | R | Aciertos | Cláusula correcta |
| --- | --- | --- | --- | --- | --- | --- |
| 1638833 | Extractor y reglas | 0,386 | 0,827 | 0,251 | 43/171 | 93 % |
| 88a9ced | Grafo completo: auditor, OCR y visión | 0,682 | 0,948 | 0,532 | 91/171 | 97 % |
| 0861b20 | Reglas de registros, cobertura y proveedores | 0,884 | 0,986 | 0,801 | 137/171 | 98 % |
| **0941670** | Trazabilidad del auditor y cruces | **0,925** | **1,000** | **0,860** | **147/171** | **98 %** |

- Referencia de la organización: F1 ≥ 0,60 y ≥ 80 % de cláusulas correctas, que consideran «muy sólido».
- **Precisión 1,000 sin núcleo en 0941670**: ningún falso positivo en los documentos de la clave.
- **Tiempo: unos 11 min para los 75 PDF** (grafo 650 s en 0941670: extractor 92 s, auditor 475 s, figuras 71 s, reglas 9 s),
  frente al límite de 45 min. La entrega desatendida lleva `--tiempo-max 38`.
- Con núcleo (213 defectos), 0941670 da F1 0,874.
- **[hueco: cifra del corpus oculto, si nos la dan antes del pitch]**

## 4. Generalización: ¿solo funciona con la clave? [diseño técnico · detección]
- La nota se calcula sobre **otro corpus**, sin tocar el código. Por eso no hay listas a mano ni reglas atadas a un documento.
- Señal que medimos: los hallazgos por documento **fuera de la clave** frente a los de dentro. En 0941670: **6,12 por documento en
  los 49 sin clave frente a 9,28 en los que tienen clave**, con la misma proporción que antes de añadir los cruces. Las reglas nuevas
  disparan también donde no hay clave que mirar.
- La extracción se mide también sin la clave: todo lo que en un PDF tiene forma de ubicación debe salir como requisito
  (`docs/decisiones.md`, 26/11).
- El OCR se ha probado con escaneados sintéticos, corregido solo con reglas genéricas (`docs/decisiones.md`, 26/11).

## 5. Demo del panel [visualización y usabilidad · justificaciones]
Guion (`streamlit run app.py` con la salida de 0941670):
1. Resumen: hallazgos por veredicto, cláusulas sin cubrir y revisados.
2. Filtrar por familia (p. ej. 07_interfaces), documento, tipo y canal.
3. Abrir un hallazgo: texto resaltado en el documento, citas verificadas de Part-IS o STD-SEC-001 y los pasos de los agentes.
4. Revisar: firmar con nombre, aprobar, corregir o rechazar. Queda en `revision.json` y sobrevive a otra ejecución.
5. Entrega: regenerar `respuestas.csv` («Todo» o «Solo lo aprobado») con formato comprobado, y exportar el informe HTML.

Tres hallazgos de `main` 0941670 para enseñar en el paso 3. Los tres son aciertos de la clave de desarrollo, sin núcleo, con la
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

**[hueco: quién conduce la demo; plan B con capturas si falla la red]**

## 6. Impacto económico
**[hueco]** Pendiente de cifras: horas de auditor por documento, coste por ejecución (tokens y páginas de OCR) y coste por
hallazgo. El coste por ejecución lo mide el puesto 4 (`evaluacion/coste.py`, issue-45).

## 7. Límites y lo siguiente [documentación · honestidad]
Del README:
- La precisión medida solo vale para los documentos de la clave (14 sin el núcleo).
- El auditor no es determinista: sus falsos positivos van de 0 a 2 entre ejecuciones, y su tiempo, de unos 7 a 17 min.
- Quedan 24 defectos sin detectar sin núcleo, todos con su requisito extraído: 20 de tablas o cruces donde una regla no dispara,
  3 del auditor y 1 de visión.
- El CSV es progresivo por etapa, no por documento.

Lo siguiente: **[hueco: lo que salga de la reunión de las 13:30]**

## 8. Cierre
**[hueco: una frase]**. Propuesta: «Cada fila del CSV lleva su cita comprobada en código, y lo que no se puede comprobar no sale».
