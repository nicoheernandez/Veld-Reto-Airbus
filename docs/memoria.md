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

[PENDIENTE: estado final de cada pieza el jueves a las 13:30 — qué funciona sobre los 75 PDF y qué no.]

## 3. Decisiones de diseño y su justificación

Fuente: `docs/decisiones.md` (una línea por decisión) y las medidas de `evaluacion/NOTAS.md`.

**3.1. Código antes que LLM.** Plazos, fechas, recuentos y P × I se calculan con reglas. El enunciado lo
pide («haced que el agente calcule con código») y en la clave de desarrollo el canal tabla (97 defectos)
y el cruzado (47) suman dos tercios del total. Una regla bien hecha acierta en cualquier corpus con la misma
estructura; un LLM leyendo una tabla de 60 filas, no. [PENDIENTE: F1 de solo reglas frente a reglas + auditor.]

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
[PENDIENTE: tiempo medido de los 75 PDF en frío y con caché; extrapolación a 5.000.]

**3.9. Medir antes de decidir.** Cada cambio en agentes, prompts o reglas se mide con el puntuador oficial
en `--sin-nucleo`; si baja el F1, no entra (ver §6).

[PENDIENTE: umbral de confianza y número de rondas de reflexión del crítico, con el dato que los justifica.]

## 4. Plan de trabajo

| Fase | Cuándo | Objetivo | Resultado |
| --- | --- | --- | --- |
| A · Esqueleto | Mié 25/11 18:30–23:00 | Los 75 PDF de texto → CSV válido medido con el puntuador oficial | [PENDIENTE] |
| B · Alcance completo | Jue 26/11 09:00–13:30 | Escaneados, figuras, cruces, versiones, crítico, revisión humana, panel, informe | [PENDIENTE] |
| Diferenciales | Jue 14:15–18:15 | Solo los que suben el F1 sin núcleo, medidos uno a uno | [PENDIENTE] |
| Corpus oculto | Jue 18:30–19:15 | Ejecución desatendida (límite 45 min) y entrega | [PENDIENTE] |
| Pitch | Vie 27/11 | Vídeo de la demo | [PENDIENTE] |

## 5. Equipo

| Puesto | Persona | Responsabilidad |
| --- | --- | --- |
| 1 | [PENDIENTE] | Lectura de PDF, tablas, OCR, STD-SEC-001 y LISTA-DOC |
| 2 | [PENDIENTE] | Normativa y auditor LLM |
| 3 | [PENDIENTE] | Reglas en código y registros |
| 4 | [PENDIENTE] | Evaluación, kit oficial y visión de figuras |
| 5 | [PENDIENTE] | Grafo, trazabilidad, crítico, revisión humana, panel e informe; integra los merge requests |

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

| Versión | Fecha | F1 sin núcleo | Precisión | Recall | Cláusula correcta | F1 con núcleo | Tiempo (75 PDF) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Solo reglas, nivel 1 | [PENDIENTE] | | | | | | |
| Fase A (75 PDF) | [PENDIENTE] | | | | | | |
| Fase B (MVP cerrado) | [PENDIENTE] | | | | | | |
| Entrega final | [PENDIENTE] | | | | | | |

Referencia de la organización: F1 ≥ 0,60 y ≥ 80 % de cláusulas correctas es «muy sólido».
[PENDIENTE: recall por canal y por familia de la versión final, y qué falta para llegar.]

**Coste y tiempo.** [PENDIENTE: latencia y tokens por llamada (`evaluacion/latencia.py`), TPM/RPM del despliegue,
tokens y segundos por documento y por familia, coste estimado por documento.]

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
- **Límites conocidos:** [PENDIENTE: qué tipos de defecto o familias se nos escapan y por qué.]

## 11. Siguientes pasos

[PENDIENTE: diferenciales que no dio tiempo a hacer y cómo se llevaría a producción.]
