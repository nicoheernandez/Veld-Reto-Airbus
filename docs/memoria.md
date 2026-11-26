# Memoria · Auditoría de cumplimiento normativo con IA agéntica

> Reto Airbus · IndesIAhack 2026. Criterio «Documentación y entregables» (10 %).
> Esta memoria explica **qué hemos construido, por qué así y cómo sabemos que funciona**. Cómo se instala
> y se ejecuta, y el diagrama de arquitectura, están en el `README.md`; aquí no se repiten.
> Los huecos marcados `[PENDIENTE: …]` se rellenan con datos medidos antes de la entrega.

## 1. El problema

NIMBUS Aerospace (operador ficticio de sistemas no tripulados) tiene **75 documentos de seguridad en PDF,
unas 570 páginas en 11 familias**, con defectos plantados. Hay que decir, con evidencia, qué incumple,
dónde y por qué, frente a una jerarquía de referencias:

1. **Part-IS de EASA** (IS.I.OR, Reglamento 2023/203): obligaciones y plazos del reglamento.
2. **STD-SEC-001**: estándar corporativo con los valores numéricos (plazos, longitudes, periodos). No tiene defectos.
3. **LISTA-DOC**: qué documentos y versiones están en vigor.
4. Políticas, manual, procedimientos y especificaciones, que deben respetar lo anterior.
5. Registros, informes y declaraciones, que demuestran si se cumple en la práctica.

Cinco tipos de defecto: No cumple, Inconsistencia, Cobertura faltante, Trazabilidad incorrecta y No verificable.
La salida es un CSV con una fila por defecto (`documento, ubicacion, tipo, clausula, justificacion`).

**Lo que hace difícil el reto** (y condiciona el diseño):
- La nota se calcula sobre **otro corpus** con la misma estructura y otros defectos, sin tocar el código.
  Cualquier lista hecha a mano o regla atada a un documento concreto no sirve.
- Un acierto exige **el mismo documento y el mismo identificador en la ubicación**. Un defecto bien visto
  con la ubicación mal escrita cuenta como fallo.
- Hay que **calcular** (plazos entre fechas, recuentos, P × I), **cruzar** registros entre sí y leer
  **escaneados y diagramas**: un LLM leyendo texto no basta.
- Señalar de más penaliza: un documento más exigente que el estándar no incumple.

## 2. Qué hemos construido

Un grafo de agentes en LangGraph que recorre el corpus y escribe el CSV, con un panel en Streamlit para
revisar y aprobar cada hallazgo. Cada pieza hace lo que mejor sabe hacer:

| Pieza | Qué hace | Herramienta | Por qué así |
| --- | --- | --- | --- |
| Extractor | Convierte cada PDF en unidades auditables (`Requisito`): un requisito por ID, una fila de tabla por requisito con sus columnas, el apartado si no hay IDs; lee la cabecera (`Documento`), los valores de STD-SEC-001 (`Parametro`) y la vigencia de LISTA-DOC | PyMuPDF; OCR con Document Intelligence para escaneados | La ubicación exacta sale de aquí: sin ella no hay acierto posible |
| Reglas | Plazos en registros frente al estándar, valores de prosa frente al estándar, P × I, IDs duplicados, referencias rotas, versiones frente a LISTA-DOC, cruces entre registros, recuentos | Python puro | Lo que es contar o restar fechas lo hace el código: exacto, rápido, gratis y generaliza |
| Auditor | Lo que las reglas no pueden: incumplimientos de fondo, cobertura faltante, requisitos no verificables, inconsistencias de texto, cláusulas mal asignadas | Azure OpenAI con salida estructurada | Juicio sobre lenguaje natural; se le pasa solo lo necesario (lotes por documento y pares relacionados) |
| Visión | Describe cada diagrama (tipo, elementos, pasos en orden con su etiqueta literal) como un `Requisito` de canal «figura» | Modelo de visión de Azure | Los defectos de figura son contradicciones entre lo dibujado y el texto |
| Trazabilidad | Verifica en código que cada cita existe literalmente en la cláusula o el documento | Python | Nunca se da por buena una cita del LLM |
| Crítico | Fusiona duplicados (un defecto, una fila), descarta lo que no tiene evidencia verificada y manda los dudosos a reevaluar una vez | Python + una reevaluación del auditor | Un duplicado cuenta como error; la reflexión sube la precisión |
| Revisión humana | Aprobar, rechazar o editar cada hallazgo; el modo lote no aprueba en nombre de nadie | `interrupt` de LangGraph + panel | El humano decide; la traza enseña por qué se propuso cada hallazgo |
| Informe | CSV oficial validado, informe HTML y métricas | Python + Jinja2 | `validar_csv()` antes de entregar |

**Estado el jueves a las 13:30** (main `d586646`, 75 PDF en frío, sin núcleo: F1 0,925 · P 1,000 · R 0,860 ·
147/171). Todas las piezas corren de principio a fin sobre los 75 PDF y en 430 s. Aciertos por origen (medida con
caché de `0941670`, 148 aciertos): reglas 90 · declaraciones de proveedores 18 · cruces tabla ↔ requisito 7 · auditor
26 · visión 7. Recall por familia: registros 61/61 · proveedores 18/18 · especificaciones 53/58 · riesgos 9/15 ·
verificación 4/7 · interfaces 2/5 · auditorías 1/7. Lo que no funciona todavía: las auditorías y actas escaneadas (el
OCR las lee, pero casi no hay reglas para ellas), las interfaces y la verificación, y los registros de tipos que solo
aparecen fuera de la clave (ver «Generalización» en §7).
[PENDIENTE: estado del crítico y de la revisión humana (puesto 5).]

## 3. Decisiones de diseño y su justificación

Fuente: `docs/decisiones.md` (una línea por decisión) y las medidas de `evaluacion/NOTAS.md`.

**3.1. Código antes que LLM.** Plazos, fechas, recuentos y P × I se calculan con reglas. El enunciado lo
pide («haced que el agente calcule con código») y en la clave de desarrollo el canal tabla (97 defectos)
y el cruzado (47) suman dos tercios del total. Una regla bien hecha acierta en cualquier corpus con la misma
estructura; un LLM leyendo una tabla de 60 filas, no. Medido sobre main `88a9ced` (sin núcleo, con caché): solo
reglas, F1 0,557; reglas + auditor, 0,641; el auditor suma 16 aciertos. En la medida de `0941670`, el código (reglas,
proveedores y cruces) da 115 de los 148 aciertos y el auditor, 26: el código hace el grueso y el LLM añade lo que
el código no puede juzgar.

**3.2. Nada atado al corpus.** Ningún ID ni valor del corpus está escrito en el código: todo se lee de los
PDF (los parámetros, del STD; la vigencia, de LISTA-DOC; los umbrales de riesgo, del propio documento).
Las reglas buscan columnas por el nombre de su cabecera, no por el documento. Los ejemplos de los prompts
son inventados, nunca filas de la clave, para no contaminar la medida.

**3.3. Contrato tipado entre agentes.** Los agentes se pasan objetos Pydantic (`src/esquemas.py`), nunca
texto libre, y toda salida del LLM se valida con su esquema (con un reintento). Así cinco personas trabajan
en paralelo con fixtures y cada pieza se prueba por separado sin Azure.

**3.4. Sin cita no hay veredicto.** Un Cumple o No cumple necesita al menos una cita (de Part-IS, de
STD-SEC-001 o del propio documento) y la cita se verifica en código. Sin evidencia, «Requiere revisión», que
no sale en el CSV. Es la regla que más protege la precisión y la que hace explicable cada fila.

**3.5. Cláusula: un único punto IS.I.OR.2xx.** El puntuador compara la cláusula como texto exacto; la guía
oficial pide un punto sin apartados (`IS.I.OR.210`) y «—» solo en referencias rotas. `FilaSalida` lo normaliza.

**3.6. Visión solo donde hay figuras.** El inventario del corpus (`evaluacion/inventario_figuras.py`) encuentra
**59 figuras con pie en 48 páginas**: unas 59 llamadas, ~2 min con 4 en paralelo y gratis en la segunda pasada
gracias a la caché por sha256 de la imagen. Pasar visión a las 571 páginas multiplicaría el coste por diez sin
aportar nada. La visión solo describe lo que ve (tipo, elementos, pasos con su etiqueta literal); la comparación
con el texto la hacen el auditor o el crítico. En la clave hay 12 defectos de figura (7 sin el núcleo): poco
recall, pero es el nivel 4 del enunciado.

**3.7. OCR solo en escaneados.** Hay **50 páginas escaneadas**, todas en proveedores (32) y auditorías (18).
Solo esas van a Document Intelligence; sus tablas se convierten en las mismas filas con columnas que las del
PDF de texto, para que reglas y auditor no noten la diferencia.

**3.8. Escalabilidad (~5.000 documentos).** Cada documento se procesa por separado y en paralelo, con caché
por hash del PDF; los cruces entre documentos se hacen después y al LLM solo le llegan los pares relacionados,
nunca el corpus entero. Añadir un documento no obliga a repetir los demás.
Medido: los 75 PDF tardan **430 s en frío** (main `d586646`; el auditor, 239 s con 8 llamadas a la vez y ningún error
429) y **10–12 s con caché** (mismo código ya ejecutado), unos 5,7 s por documento en frío. Extrapolación a 5 000
documentos (es una estimación, no una medida): al mismo ritmo, unas 8 h con la configuración actual. El límite real lo
pone la cuota de tokens del despliegue: con ~37 000 tokens de entrada por documento son ~185 M, y a 4,9 M por minuto
el mínimo teórico ronda los 40 min si subimos las llamadas en paralelo y la cuota es solo nuestra. Las peticiones
(~24 000, frente a un límite de 4 875 por minuto) no limitan. Coste: de 3 a 10 céntimos por documento, de 150 a 500 $
por pasada completa. Con la caché, una segunda pasada solo paga los documentos nuevos o cambiados. Lo que no escala
de forma lineal son los cruces entre documentos y LISTA-DOC, que crecen con el corpus.

**3.9. Medir antes de decidir.** Cada cambio en agentes, prompts o reglas se mide con el puntuador oficial
en `--sin-nucleo`; si baja el F1, no entra (ver §6).

[PENDIENTE: umbral de confianza y número de rondas de reflexión del crítico, con el dato que los justifica.]

## 4. Plan de trabajo

| Fase | Cuándo | Objetivo | Resultado |
| --- | --- | --- | --- |
| A · Esqueleto | Mié 25/11 18:30–23:00 | Los 75 PDF de texto → CSV válido medido con el puntuador oficial | Cumplido: 23:21, `0da0181`, solo reglas, F1 0,386 sin núcleo, 231 s en frío |
| B · Alcance completo | Jue 26/11 09:00–13:30 | Escaneados, figuras, cruces, versiones, crítico, revisión humana, panel, informe | Cumplido: 12:57, `d586646`, F1 0,925 (P 1,000), 430 s en frío; CSV de prueba a las 13:00 |
| Diferenciales | Jue 14:15–18:15 | Solo los que suben el F1 sin núcleo, medidos uno a uno | [PENDIENTE] |
| Corpus oculto | Jue 18:30–19:15 | Ejecución desatendida (límite 45 min) y entrega | [PENDIENTE] |
| Pitch | Vie 27/11 | Vídeo de la demo | [PENDIENTE] |

## 5. Equipo

| Puesto | Persona | Responsabilidad |
| --- | --- | --- |
| 1 | Hugo Valea | Lectura de PDF, tablas, OCR, STD-SEC-001 y LISTA-DOC; declaraciones de proveedores y cruces |
| 2 | Nicolás Hernández Martín | Normativa y auditor LLM |
| 3 | Gonzalo Leis Varela | Reglas en código y registros |
| 4 | Jose Carlos Tenreiro | Evaluación, kit oficial, visión de figuras y esta memoria |
| 5 | Francisco Martínez Ortiz | Grafo, trazabilidad, crítico, revisión humana, panel e informe; integra los merge requests |

Trabajo en paralelo: una rama por tarea, cada puesto edita solo sus archivos y se comunica por el contrato
de `src/esquemas.py`; integración en `main` en ventanas fijas, con los tests en verde y la medida antes y después.

## 6. Cómo medimos

- **Métrica oficial.** El `puntuar.py` del kit, el mismo de la nota final, contra `clave_desarrollo.csv`
  (213 defectos en 19 de los 75 documentos). `evaluacion/evaluar.py` solo lo envuelve: P, R y F1 salen
  siempre del oficial. Comprobado con un CSV de 3 filas hecho a mano (acierto, acierto con cláusula
  incorrecta, falso positivo): mismos números con y sin núcleo.
- **Referencia: `--sin-nucleo`.** La nota final excluye los 5 documentos del núcleo (iguales en los dos
  corpus), así que medimos sobre los **171 defectos restantes**. Por canal: tabla 82, cruzado 47, prosa 35, figura 7.
- **Fallos con dueño.** Además de las cifras, `evaluar.py` lista no detectados (por familia, canal y
  dificultad), falsos positivos y cláusulas incorrectas, y reparte aciertos y falsos positivos **por origen**
  (qué regla o agente los produjo): cada fallo va al puesto que lo puede arreglar.
- **Techo del recall.** `evaluacion/cobertura_extraccion.py` mide qué % de las ubicaciones de la clave
  aparece en la extracción, con la misma función de emparejamiento del puntuador. Lo que no se extrae no
  se puede acertar. Objetivo: > 60 % el miércoles, > 85 % el jueves.
- **Sobreajuste.** Los 56 documentos sin clave no puntúan, pero vigilamos cuántos hallazgos salen en ellos
  por documento frente a los 19 con clave: una diferencia grande es señal de reglas o prompts ajustados a
  lo que conocemos.
- **Una medida, un comando.** `python -m evaluacion.medir` ejecuta el grafo, cronometra, evalúa con y sin
  núcleo y anota la línea en `evaluacion/NOTAS.md`. Nunca mide un CSV de una ejecución anterior.

## 7. Resultados

Puntuador oficial sobre los 75 PDF. Detalle de cada medida (aciertos, tiempo por etapa, semilla) en
`evaluacion/NOTAS.md`, sección «Evolución de la referencia».

| Versión | Fecha · commit | F1 sin núcleo | Precisión | Recall | Cláusula correcta | F1 con núcleo | Tiempo (75 PDF) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Fase A: solo reglas | 25/11 23:21 · `0da0181` | 0,386 | 0,827 | 0,251 | 93 % | 0,356 | 231 s en frío |
| Fase B: auditor, OCR, figuras y cruces | 26/11 08:59 · `88a9ced` | 0,682 | 0,948 | 0,532 | 97 % | 0,642 | 404 s en frío |
| Integración de las 11:00 (registros, cobertura, OCR) | 26/11 10:04 · `9cf3548` | 0,818 | 0,992 | 0,696 | 98 % | 0,764 | — |
| + Trazabilidad incorrecta del auditor | 26/11 10:05 · `9cf3548` + issue-23 | 0,833 | 1,000 | 0,713 | 98 % | 0,777 | — |
| + Declaraciones de proveedores (CSV de prueba de las 13:00) | 26/11 11:25 · `0861b20` | 0,884 | 0,986 | 0,801 | 98 % | 0,832 | 622 s en frío |
| + Cruces tabla ↔ requisito y verificación ↔ especificación | 26/11 12:01 · `0941670` | 0,925 | 1,000 | 0,860 | 98 % | 0,874 | 658 s en frío |
| + Robustez del OCR y auditor en paralelo (8 llamadas a la vez) | 26/11 12:57 · `d586646` | 0,925 | 1,000 | 0,860 | 98 % | 0,871 | 430 s en frío |
| Entrega final | [PENDIENTE: tras la tanda de las 14:00] | | | | | | |

Referencia de la organización: F1 ≥ 0,60 y ≥ 80 % de cláusulas correctas es «muy sólido»; lo superamos desde la
fase B. Desde el jueves a las 09:30 medimos con `PYTHONHASHSEED=0`: sin fijarla, el orden de un `set` movía el F1
±0,005 entre ejecuciones del mismo código y una rama parecía mejor o peor por azar.

**Qué aporta cada pieza** (main `88a9ced`, sin núcleo): solo reglas 0,557 · reglas + auditor 0,641 · reglas +
visión 0,593 · todo 0,682. El auditor suma 16 aciertos y la visión 7 (las 7 figuras con defecto, 0 falsos positivos).

**Dónde estamos y qué falta** (sin núcleo). A las 10:05 (`9cf3548` + issue-23) faltaban sobre todo las tablas
(41/82): proveedores 0/18 · especificaciones 49/58 · verificación 1/7 · interfaces 1/5. Las reglas de las
declaraciones de proveedores y los cruces tabla ↔ requisito lo cerraron: en `0941670` (con caché, 148 aciertos),
registros 61/61 · proveedores 18/18 · especificaciones 53/58 · riesgos 9/15 · verificación 4/7 · interfaces 2/5 ·
auditorías 1/7. Quedan 23 defectos sin detectar, casi todos en riesgos, auditorías escaneadas, verificación e
interfaces.

**Generalización.** La nota se calcula sobre otro corpus, así que no basta con acertar en el nuestro. Cada fila
indica de dónde sale su cifra:

| Prueba | Qué mide | Resultado | Fuente |
| --- | --- | --- | --- |
| Patrones sin IDs | Códigos de documento o IDs del corpus escritos a mano en el código de detección (`reglas.py`, `proveedores.py`, `cruces.py`, `auditor.py`, `figuras.py`) | **0**: los 5 que aparecen son ejemplos en comentarios | búsqueda en main `d586646` |
| Densidad fuera de la clave | Hallazgos por documento en los 56 documentos sin clave frente a los 19 con clave, en total y por familia (contando los documentos sin hallazgos) | total 6,1 frente a 9,3 (0,66) · especificaciones 17,7 frente a 17,7 · proveedores 7,7 frente a 9,0 · riesgos 4,7 frente a 4,5 · verificación 3,3 frente a 4,0 · **registros 2,9 frente a 15,2 (0,19)** | `evaluacion.evaluar --sin-nucleo` sobre main `0941670` (sobreajuste, issue-47) |
| Hallazgos fuera de la clave | Cuántos salen en documentos que la clave no cubre | 296 hallazgos en 48 documentos | medida en frío de main `d586646` (`4a44689`, puesto 5) |
| Variantes de estructura | Copias de SUP-SEC-DAT, SRS-SEC-XIG e IVS-SEC-IAM + SRS-SEC-IAM con otra tabla, otro prefijo de ID y otra redacción: ¿salen los mismos hallazgos de proveedores y cruces? | **17/17** | `python -m src.agentes.diagnostico_extraccion --variantes`, commit `ada29bf` (puesto 1) |
| Escaneados degradados | Los 14 documentos de la clave rasterizados y degradados por niveles, con el OCR real: hallazgos de proveedores y cruces que se mantienen | limpio, n1 (giro de 1°) y n2 (150 ppp, 2°, ruido): **25/25** · n3 (+ JPEG y sello): 19/25 · n4 (100 ppp): 0/25, ilegible para el OCR | `python -m src.agentes.diagnostico_extraccion --niveles`, commit `12aa8a4`, `src/agentes/NOTAS.md` (puesto 1) |

Lectura: las especificaciones, los proveedores, los riesgos y la verificación generalizan, porque dan la misma
densidad con clave y sin ella. Los registros no: 9 o 10 reglas solo disparan en tipos de registro que únicamente
existen en los documentos con clave (ACC, FOR, VUL, BKP), y REG-PER, REG-CAM y REG-NOT salen a cero. Si en el corpus
oculto los defectos de registros caen en tipos que no cubrimos, el F1 bajará. Es una estimación, no una medida: hacia
~0,70 en ese caso y ~0,90 si son los mismos tipos. Por eso el equipo acordó que un origen que solo dispara con clave no
entra sin una regla general, y que en el pitch el F1 de desarrollo va siempre junto a esta tabla.

**Coste y tiempo.** Los 75 PDF en frío tardan 430 s (main `d586646`; auditor 239 s con 8 llamadas a la vez; el
jueves por la mañana, 404–658 s según la versión), muy por debajo de los 45 min del corpus oculto. La visión: 59 figuras, una llamada cada una, 8 a la vez, ~4 s
por llamada. Cuota del despliegue: 4 875 peticiones y 4,9 M tokens por minuto, lejos de ser el límite.
Medido con `evaluacion/coste.py` en una ejecución en frío de los 75 PDF (main `9cf3548`): 365 llamadas a Azure
OpenAI, 2,80 M tokens de entrada (el 94 % los cachea Azure: la normativa y el estándar van como prefijo fijo del
prompt del auditor), 94 000 de salida y 50 páginas de OCR. Por documento, unos 37 000 tokens de entrada y 1 300 de
salida. Con los precios que hemos encontrado (no hay tarifa oficial visible para el modelo: 2 $/M de entrada y 10 $/M
de salida según un comparador; la entrada cacheada se cobra aparte y más barata), sale entre **1,8 y 2,6 $ por
ejecución**, con una cota alta de 6,5 $ si la entrada cacheada se cobrara entera: **de 3 a 10 céntimos por
documento**. Ese día, en frío, la ejecución tardó 17 min, 14 de ellos del auditor.

## 8. Trazabilidad y explicabilidad

- Cada fila del CSV lleva la ubicación exacta (requisito, fila, tabla, figura o apartado) y una justificación
  con la evidencia; en los plazos, con las cuentas («Parche aplicado a los 41 días; el estándar exige 15»).
- Cada hallazgo guarda sus citas verificadas (de la norma, del estándar o del documento) y una traza con
  los pasos de los agentes, que el panel enseña.
- Se cita la norma (IS.I.OR) como fundamento; AMC y GM solo como apoyo, indicando el tipo.

## 9. Visualización y revisión humana

[PENDIENTE: capturas del panel — hallazgos por documento con su evidencia, aprobar/rechazar/editar con quién
y cuándo, resumen por familia y tipo, cláusulas más incumplidas, métricas, exportación.]

## 10. Uso responsable de la IA

- **Transparencia:** citas verificadas en código y traza por hallazgo.
- **El humano decide:** la revisión humana es explícita; el modo lote exporta como «pendiente», sin aprobar
  en nombre de nadie. Ante la duda, «Requiere revisión».
- **Privacidad:** todo dentro del Azure de la plataforma; documentos sintéticos; claves solo en `.env`.
- **Juego limpio:** la clave de desarrollo solo se usa para medir; no entra en el código ni en los prompts.
- **Límites conocidos:**
  - **La visión de figuras no es determinista.** El modelo no admite temperatura 0 y en el corpus oculto no hay
    caché. En 4 pasadas sin caché, la Figura 3 (§2.5) de SRS-SEC-MDR, defecto real de la clave, sale 1 de 4 veces
    (6–7 de las 7 figuras con defecto por pasada, 0 falsos positivos). Un prompt más estricto, que obliga a listar
    cada afirmación de la prosa antes de comparar, la deja estable en 7/7, pero mete unos 6 falsos positivos fuera
    de la clave; unir dos pasadas tampoco compensa. Nos quedamos con el prompt actual.
  - Tres figuras del núcleo no se detectan porque la prosa de su apartado no enumera lo que falta (p. ej. un ciclo
    PDCA sin «Actuar»): señalarlas exigiría que el modelo opinara sin texto que lo respalde.
  - Declaraciones de proveedores (0 de 18 en la clave) y buena parte de los defectos de tablas (41 de 82): la
    extracción los tiene, pero falta la regla o el cruce que los detecte.
  - La precisión medida (1,000) solo vale para los 14 documentos con clave; fuera salen 5,4 hallazgos por
    documento frente a 9,1 dentro. [PENDIENTE: precisión estimada con la revisión de 30 filas sin clave.]

## 11. Siguientes pasos

[PENDIENTE: diferenciales que no dio tiempo a hacer y cómo se llevaría a producción.]
