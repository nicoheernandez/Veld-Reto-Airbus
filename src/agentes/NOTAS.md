# Notas · src/agentes

## Hecho
- Esqueleto con modo demo (fixtures/).
- Extractor (puesto 1), `python -m src.agentes.extractor datos/corpus` → `salidas/extraccion/{documentos,requisitos,parametros,clausulas_estandar,lista_doc,avisos}.json` y `figuras/`:
  1. cabecera → `Documento`; 2. prosa → un `Requisito` por ID ('C2L-SEC-025 (§6.4)') y uno por apartado ('§6.4', 'Capítulo 6 (§6)');
  3. tablas → un `Requisito` por fila (con `columnas`) y uno por tabla, unidas entre páginas; 4. estándar vigente → `Parametro`
  y `Clausula` (tipo estandar) por apartado; LISTA-DOC → `Documento.vigente`; 5. OCR de escaneados; 6. figuras; 7. caché.
- Requisito de prosa (lo que usa el puesto 2): `id` tal cual (los duplicados salen dos veces), `documento` = código de la
  portada, `ubicacion` 'ID (§n.m)', `texto` literal en una línea con la cola «Tipo · cláusula · Verif.», `seccion` = línea
  del título del apartado ('6.4 Identidad y control de accesos (IS.I.OR.210)'), `clausula_declarada` = la de la cola o, si
  no trae, la del título; `canal`, `pagina`, `referencias`. En tablas y figuras `seccion` sigue siendo el número ('6.4').
- **OCR encendido** (`OCR_ACTIVO`, se apaga con `EXTRACTOR_OCR=0`): Document Intelligence 'prebuilt-layout' en 4 hilos,
  reintentos ante 429, plan B de visión por documento o por página, caché en `cache/ocr/` y `cache/vision/`. Sin claves,
  401/404 o servicio caído: aviso y se sigue sin OCR (tras 3 fallos seguidos se deja de llamar al servicio).
- Diagnóstico (mismo emparejamiento que `puntuar.py`, con el motivo de cada ubicación que falta):
  `python -m src.agentes.diagnostico_extraccion --sin-nucleo`. Hoy **171/171 sin núcleo** y 211/211 con núcleo (las 2
  restantes no tienen clave reconocible: solo un agente).
- **Cobertura sin clave** (generalización): `python -m src.agentes.diagnostico_extraccion --sin-clave [rutas]` busca en
  cada PDF lo que tiene forma de ubicación y si algún Requisito lo cubre: IDs al principio de una línea de prosa, IDs de la
  primera columna (o de cabecera ID/Código/Nº/#) de una tabla, pies «Tabla N»/«Figura N», títulos de apartado y cada fila;
  y, sobre el texto crudo (PyMuPDF u OCR), cada ID y cada título «n.m Título». No cuentan la portada, el historial ni las
  aprobaciones, ni las columnas «Ref.» (apuntan a otro registro). 26/11: 16 154/16 156 en los 75 PDF (~1,5 min); los 2
  que faltan son IDs que el OCR leyó «R 07» y el extractor ya escribe P-07 (el detector no cambia letras).
- **Escaneados sintéticos** (medir el OCR con cualquier familia): `python -m src.agentes.diagnostico_extraccion
  --escaneados-sinteticos <PDF de texto>… [--ppp 170]` convierte cada PDF en imágenes, lo pasa por el OCR real y compara
  documento, IDs, ubicaciones, filas y parámetros con la versión de texto. Imágenes e informe en
  `cache/escaneados_sinteticos/` (la rasterización se reutiliza: no es determinista y cambiaría el hash). 26/11, 6 PDF a
  170 ppp: SRS-SEC-MPS 100 %, REG-ACC-2026 100 %, POL-SEC-002 100 %, MAN-ISMS-001 100 %, LISTA-DOC 98,3 %, STD-SEC-001
  99,6 % (36/36 parámetros); al empezar, 36,8 / 41,9 / 53,4 / 81,5 / 3,9 / 96,9 %. Lo que queda son caracteres que el OCR
  no distingue (‘↔︎’, ‘–’ por ‘-’, ‘×’ por ‘x’).
- **Correcciones del OCR** (`normalizar_ocr`, `corregir_columna`, `_unir_filas_partidas`, márgenes difusos): « - » → « — »
  (en los PDF de texto el guion nunca va entre espacios), 'AMN- 01' → 'AMN-01', '...' → '…', 'ul111' → 'u1111' si la
  columna tiene una forma clara, IDs de una columna casi uniforme con otro separador ('P. 01', 'P+ 16', 'R 07' → 'P-01'…;
  sobre la tabla ya unida entre páginas), celdas que DI parte en varias filas ('IF-'/'MPS-'/'01', 'P.'/'21', celda de dos
  renglones con la misma clave), cabecera repetida que se parece en un 90 %, cabeceras de página leídas con variantes, y un título
  numerado sin rol debe empezar en mayúscula. Document Intelligence que no termina a tiempo → `TimeoutError` (antes un
  error raro); el despliegue de visión no admite `temperature=0` → se llama sin ella (el plan B no funcionaba).
- **Ruido del OCR en celdas y portada (issue-12)**: `version_portada` (sello o pie pegados a la versión: '1.0 N.º
  4179/2026', '1:0' → '1.0'; con eso la fecha sale del historial: SUP-SEC-HAL 02-28 → 02-22), cláusulas deformadas
  ('IS.LOR.220', '15.1.OR.245' → 'IS.I.OR.2xx'), acento grave y '®', `limpiar_celda_ocr` ('Si;' → 'Sí;', 'R: Ferrer',
  'K Vidal', puntuación suelta al final), y por columna ya unida entre páginas `normalizar_forma_columna` (IDs de varias
  partes: 'Ho01-11', 'ARD-2024:05', 'EVIAUD-836'), `normalizar_fechas_columna` ('2026.03-12') y
  `normalizar_categorias_columna` ('NC'menor' → 'NC menor'; solo si difiere en puntuación). Quita 5 FP sin perder
  aciertos. Análisis completo en `evaluacion/analisis_recall_proveedores_tablas.md`. El detector `--sin-clave` aplica
  las mismas correcciones por columna a las tablas leídas y cuenta como cubierta la celda (o el ID del texto crudo) si
  su forma corregida está en un Requisito: **16 158/16 159** (antes 16 154/16 156; falta la fila «r 14» de SUP-SEC-VIG).
- `salidas/extraccion/*.json` solo lo escribe la CLI del extractor, no el grafo: regenerarlo antes de diagnosticar.
- **Texto**: la última columna estrecha de una tabla con bordes salía vacía (se buscaba su celda con el ancho alargado):
  200 filas ganan valores en 18 documentos (p. ej. «N.º» de la Tabla 10 de los SRS; el ID de las acciones de ACT-RD).
- **Cláusula de los parámetros por similitud** (`SimilitudClausulas`, TF-IDF de palabras y n-gramas, sin LLM, contra
  norma + AMC + GM de `datos/normativa.json` y los títulos de la tabla de correspondencia del estándar): sola acierta
  12/36; como desempate, 33/36 (cambia 3 sin motivo). Por defecto (`MODO_CLAUSULA = "respaldo"`) solo decide cuando
  ningún tema casa: 36/36. Part-IS está en inglés y el estándar en español: la similitud léxica no salva el idioma.
- Test de no regresión contra `tests/umbral_cobertura.json`, opcional: `COBERTURA=1 python -m pytest -q -k cobertura`.
- `nodo` devuelve `requisitos` y solo los `avisos` nuevos (el `Estado` los acumula con operator.add).
- **Robustez por PDF**: un PDF ilegible (dañado, truncado, cifrado, sin páginas, no es un PDF) no tumba `extraer`,
  `documentos`, `parametros` ni `clausulas_estandar`: se salta y `avisos()` da «<archivo>: no se puede leer (<motivo>), no
  se audita (<motivo>)» (motivo sin rutas ni secretos, `motivo_error`; el principio es el mismo que usa el grafo). Si
  alguno se lee, `nodo` devuelve además `documentos` (los legibles) e `ilegibles` (como espera el `Estado`): el grafo no
  vuelve a avisar y el informe los enseña «sin auditar». Una página que falla en `find_tables`, en el texto o en el
  OCR se pierde sola; una etapa (prosa, tablas, figuras) que falla, también. Si entre los ilegibles puede estar el
  estándar o la lista maestra: aviso «ESTÁNDAR CORPORATIVO NO LEGIBLE» / «LISTA MAESTRA NO LEGIBLE».
- **Cláusula de los `Parametro`**: `clausula_parametro` → la que cite la fila (valor, «Origen»), luego el título del
  subapartado más cercano, el del apartado padre y, si nadie cita, el tema (`CLAUSULA_POR_TEMA`). `parametros_con_origen`
  dice de dónde sale cada una. Restauración y copia fallida → IS.I.OR.220; tener la copia → IS.I.OR.210.

- **Proveedores (issue-7)**: `src/agentes/proveedores.py`, `aplicar(requisitos, parametros, documentos)` sin red ni LLM.
  Una declaración es un documento con tabla «Pregunta» + «Respuesta…». Patrones: respuesta que no es un «Sí» limpio
  («Sí, salvo/aunque/pero…» cuenta como parcial; «No aplica» y vacía no se emiten), subcontrata sin autorización ↔ la
  pregunta que la exige (por su texto), certificado caducado en `Documento.fecha` y formación más antigua que el
  `Parametro` de formación. Medido sobre la salida de main + el módulo: 18/18 en HAL y AER, 0 FP, F1 sin núcleo 0,679 →
  0,762. En las 6 declaraciones sin clave, 7–10 filas por documento (HAL 10, AER 8). Lo engancha el puesto 5.

- **Cruces (issue-8)**: `src/agentes/cruces.py`, misma interfaz. Fila con «Requisito» + «Valor/Plazo…» cuyos números no
  están en el requisito citado → «Tabla N (§x) ↔ ID»; matriz con «Requisito» + «Método» frente al documento verificado
  (el que tiene la mayoría de sus IDs): ID inexistente, método «N/A» o método de catálogo distinto del «Verif.»; informe
  que verifica otro documento y deja fuera requisitos (cubre ≥ 75 %) → «Tabla N (§x), documento completo». Cláusula del
  requisito citado o IS.I.OR.210. Sin núcleo, sobre main + proveedores: 0,868 → 0,893 (+7, P 1,000); con núcleo, 0 FP.
- **Cruces 2 (issue-10)**: fila con «Clasificación» protegida (Confidencial, Restringido…) y un control negado en seco
  («No», «Ninguno»; no «No requerido») que exige una frase de obligación del propio documento o la tabla de clasificación
  del estándar vigente (cabecera genérica «Cifrado»: solo si se exige en reposo y en tránsito) → No cumple; matriz con
  «Resultado» Conforme y «Evidencia» vacía/«—» → No verificable; «Fecha» anterior a «El plan … se aprobó el …» del propio
  informe → Inconsistencia. Sin núcleo 0,921 → 0,941 (+6, P 1,000); aciertos de código 115 → 121, 0 FP; +18 filas en
  documentos sin clave (5 revisadas a mano: correctas).

- **Robustez ante escaneados degradados (issue-9, 26/11)**. Se mide con `python -m src.agentes.diagnostico_extraccion
  --niveles`: 14 documentos de la clave sin núcleo rasterizados y degradados, con el OCR real en caché.
  | Nivel | Coincidencia con texto | Ubicaciones de la clave | Hallazgos de los módulos | Códigos mal leídos |
  | --- | ---: | ---: | ---: | --- |
  | limpio | 95,1 → 95,2 % | 170 → 170/171 | 22 → **25/25** | — |
  | n1 (giro 1°) | 87,8 → 89,7 % | 168 → 170/171 | 19 → **25/25** | — |
  | n2 (150 ppp, 2°, ruido) | 65,9 → 84,3 % | 154 → **171/171** | 16 → **25/25** | — |
  | n3 (+ JPEG 35, sello) | 56,3 → 71,3 % | 139 → 158/171 | 2 → 19/25 | 1 → 0 |
  | n4 (100 ppp, 3°, JPEG 25) | 19,0 → 20,5 % | 57 → 99/171 | 0 → 0/25 | 3 → 0 |
  Arreglos: sin el espacio que el OCR mete antes de la puntuación («Verif .:» rompía la matriz); código de la portada
  arbitrado con el del nombre del archivo y con LISTA-DOC (distancia de edición 1–2, sin empate, sin quitárselo a otro
  documento); coordenadas enderezadas con `pages[].angle` antes de calcular cajas (la de una tabla girada se comía el
  pie «Tabla N.»; no hizo falta enderezar la imagen); cifras con O/l/I, «Sí» deformado (S1, 5í, Sl, Sú) y columnas de
  IDs sin mayoría canónica («P. 01», «P 02»…). F1 sin núcleo con main + proveedores + cruces: 0,914 → 0,914.
  Lo que queda en n3: dos «Tabla 5 (§4) ↔ ID» (valor) y cuatro de SUP-SEC-HAL (continuación de la Tabla 5 en otra
  página que sale como «§6»). n4 (100 ppp) es ilegible para el OCR: no compensa.

## Coste de Azure del extractor por ejecución (26/11, 75 PDF en frío, sin caché)
- **Document Intelligence ('prebuilt-layout')**: 13 llamadas, una por escaneado: 8 SUP-SEC (4 páginas cada uno),
  AUD-2026-01/02/03 (4) y ACT-RD-2025/2026 (3). **50 páginas en total.** Los otros 62 PDF tienen texto y no se envían.
- **Visión (plan B)**: **0 llamadas.** Solo se usa si Document Intelligence falla en un documento o en una página. En
  el peor caso (DI caído entero) serían 50 llamadas, una por página. Las figuras (59 llamadas de visión) son del
  puesto 4, no del extractor.
- Con la caché (`cache/ocr/`, por hash del PDF), la segunda ejecución hace 0 llamadas. Los diagnósticos
  (`--escaneados-sinteticos`) no forman parte de la ejecución: su coste va aparte.

## Tiempos (25/11 noche, portátil del puesto 1; varían ±40 % entre sesiones)
- 75 PDF en frío con OCR real (4 hilos): **168 s (2 min 49 s)**; con el OCR en caché y sin caché de extracción, 53 s
  (26/11; una pasada de 429 s el mismo día fue la máquina, no el código: medido documento a documento). Con caché caliente: ~4 s. Diagnóstico: ~18 s.
- Por fases: OCR de los 13 escaneados (50 páginas) 79 s en serie / 40 s con 4 hilos; lectura local de los 75 PDF
  ~90–175 s según la sesión. Perfil sin caché: `find_tables` (make_chars/make_edges) ~40 %, modelo ONNX de layout en las
  16 páginas del núcleo ~30 %, `get_textpage` ~13 %; `es_escaneado` era el 4 % y ya está cacheado.
- PDF más lentos (sin caché): Doc_1 núcleo 20 s (incluye ~10 s de cargar el modelo ONNX), Doc_5 núcleo 9 s, Doc_4 núcleo
  8 s, REG-CAM-2026 6 s, Doc_2 núcleo 5 s, SRS-SEC-C2L 5 s, REG-VUL-2026 5 s, Doc_3 núcleo 5 s, REG-ACC-2026 5 s.
- El OCR ya va en un hilo en segundo plano mientras se leen los PDF de texto (candado `PYMUPDF`: PyMuPDF no admite
  hilos). **Sin medir en frío**: la medición se paró a propósito porque 2 min 49 s sobra para los 45 min del jueves.

## Pendiente
- OCR de SUP-SEC-FOR: P-22 sale dos veces (fila partida, una con la respuesta vacía) y por eso todas sus filas llevan la
  respuesta en la ubicación; SUP-SEC-VIG: el pie de la Tabla 4 no se lee y la tabla sale como «§5». SUP-SEC-VIG «r 14».
- Ver docstrings de cada archivo: plan de la versión real.
- Rendimiento (si hiciera falta): medir en frío el solape del OCR; `find_tables` solo en páginas con pie «Tabla N.» o
  con rejilla; cargar el modelo ONNX una vez fuera del primer documento.

## Decisiones
- Extractor · `Documento.fecha` es la **fecha de corte** cuando el documento la declara («Fecha de corte del registro: …»);
  si no, la de la versión actual en el historial, la de aprobación, la de emisión, el fin del periodo o (solo registros)
  la última entrada. `None` solo si no hay ninguna.
- Extractor · serie + caché por defecto, Azure en hilos; DI con plan B de visión; código del nombre del archivo solo en
  escaneados ilegibles (ver `docs/decisiones.md`).

## Gotchas
- Lectura: una sola extracción de caracteres por página (`IndicePagina`); `get_text(clip=…)` por celda creaba una página de
  texto cada vez y era el 70 % del tiempo. `find_tables` solo en páginas con trazos dibujados.
- Tablas sin bordes (LibreOffice): las filas se reconstruyen por separación vertical (interlineado ≈ 1,17 × letra; entre filas
  hay relleno de celda). Palabras cortadas sin guion ('Descripció' + 'n') se unen solo si el PDF deja espacio al final
  de los renglones normales (`espacio_al_final`).
- **PyMuPDF fijado a `pymupdf==2.1` y `pymupdf_layout==2.1`** (este trae `pymupdf4llm` y `onnxruntime`). `find_tables()`
  usa el modelo de layout (ONNX, ~1,5 s/página) si el paquete está instalado. El extractor lo apaga con el interruptor
  interno `pymupdf._layout_enabled = False` y solo lo enciende en los documentos cuyas tablas no tienen bordes (ninguna
  tabla por líneas y hay pies «Tabla N.»): en el corpus, los 5 del núcleo. Sin el paquete esas tablas se pierden. Si se
  actualiza PyMuPDF, comprobar que el atributo sigue existiendo (`tests/test_extractor.py`).
- `find_tables().extract()` desordena caracteres en los PDF de LibreOffice ('30\n.' por '3.0'): el texto de cada celda
  se lee del índice de caracteres por su caja.
- OCR: el valor de «Documento» puede traer pegado un sello que hay debajo ('SUP-SEC-AER NIMBUS AEROSPACE REGISTRO…') y el
  OCR confunde '-' con ':' o '.': `codigo_portada` prueba renglón a renglón y corrige separadores solo en escaneados.
- Git Bash: los heredoc de Python con `\\n` llegan como salto de línea real; mejor escribir el script a un archivo.

## Auditor (puesto 2)
- `auditar()` juzga solo la prosa (`canal="prosa"`): No cumple frente a Part-IS/STD e Inconsistencia entre pares
  ('A (§x) ↔ B (§y)'). Lotes de 10 requisitos por documento + una llamada de contradicciones por documento.
- Prefijo fijo en el mensaje de sistema: prompt + los 13 puntos IS.I.OR.200-260 enteros (`normas_isior()`, de
  `datos/normativa.json`) + STD-SEC-001 por apartados (`Clausula` tipo estandar de `estado["clausulas"]`; si no hay,
  los `Parametro`). Azure cachea ~83 % de la entrada.
- En documentos con requisitos con ID no se juzgan los apartados sin ID ('§1.1', 'Capítulo 6'): son contexto.
- La ubicación y la cláusula las rehace y valida el código; el LLM solo elige el ID. Un requisito, un defecto.
- Confianza = la del LLM + 0,05 si las dos citas son literales (`BONO_CITAS`): lo explícito (0,95) gana a las reglas
  (0,9) en la deduplicación de `a_filas`; lo interpretativo (0,65), no.
- `reasoning_effort=low` (con `medium`, mismos hallazgos y 1,7× más lento); `temperature` no la acepta el despliegue.
  4 llamadas en paralelo, un reintento, caché por hash en `datos/cache/auditor/`, uso en `auditor.consumo`.
- Medición (C2L/MPS/MDR, extractor de main): auditor solo 14/14, P 1,00 · R 0,24 · F1 0,39, cláusula 100 %;
  combinado con reglas F1 0,69. Corpus completo: 1 635 unidades → 259 llamadas, ~8 min.
- Pendiente: No verificable, Trazabilidad incorrecta (cláusula declarada que no corresponde) y Cobertura faltante.
- Trazabilidad incorrecta (issue-23), en los mismos lotes y sin llamadas de más: el LLM compara el contenido con la
  cláusula declarada (cola «Tipo · IS.I.OR.2xx · Verif.») y propone la correcta; el lote lleva también la que
  declara el apartado como pista. Filtros en código: se descarta si el requisito no declara un punto, si la
  propuesta coincide con una declarada o si la cola coincide con la de su apartado y la propuesta no es de ese
  apartado. Ese último quita los «revisar logs → 220» de §6.5 y «detectar interferencias → 220» de §6.16: el
  documento los clasifica así de forma coherente, y en la clave no son defecto. Dentro del auditor, Trazabilidad
  cede ante cualquier otro defecto del requisito. Frente a las reglas manda la confianza (0,95 con citas
  literales > 0,9).
  Medición (C2L/MPS/MDR, `datos/medir_todo.py`): combinado F1 0,759 → 0,782 (P 0,82 → 0,83, R 0,71 → 0,74,
  cláusula 90 → 93 %); auditor solo 0,513 → 0,568 con P 1,00. Mismas 37 llamadas; en frío, +15 s de reloj
  (86 → 100 s) y +5 % de entrada. En OPC/TLM (fuera de la clave) salen OPC-SEC-039 (recuperación declarada 245 → 220)
  y TLM-SEC-057 (registro de cambios declarado 240 → 255).
  Umbral propio de 0,8 para Trazabilidad (`UMBRAL_TRAZABILIDAD`): en los 56 documentos sin clave, 13 → 11 filas (los
  dos dudosos, con 0,65, pasan a Requiere revisión); C2L/MPS/MDR sin cambios.
  Tras el merge de main (9cf3548, PYTHONHASHSEED=0): combinado F1 0,800 (main) → 0,835 (rama), P 0,952 → 0,956,
  R 0,690 → 0,741; auditor solo 0,513 → 0,568. Sin clave: 10 filas de Trazabilidad en 10 documentos.
- Concurrencia y reintentos (rama issue-concurrencia): `AUDITOR_CONCURRENCIA` llamadas a la vez (por defecto 8),
  hasta 5 reintentos ante 429 y errores transitorios (Retry-After o espera exponencial), 120 s como máximo por llamada
  y 2 reintentos como mucho si se agota (el SDK esperaba hasta 600 s). Un fallo definitivo deja lo de esa llamada en
  Requiere revisión y se sigue. `consumo` cuenta `n429` y `reintentos`; el `usage` de cada llamada va a
  `datos/costes/auditor.jsonl`. Medido en frío con 10 documentos variados (53 llamadas): 4 → 118 s, 8 → 71 s,
  12 → 57 s; 0 × 429 y 0 errores en las tres. Extrapolado a los 75 PDF (304 llamadas): 11,3 / 6,8 / 5,5 min y
  unos 1,3–1,6 $. Los hallazgos varían 5–6 de ~31 entre pasadas por el propio LLM (sin temperatura), no por la
  concurrencia. C2L/MPS/MDR con concurrencia 8: F1 combinado 0,835, igual que en issue-23, con caché y en frío.

- Cobertura por alcance y precisión frente al STD (rama issue-cobertura-politicas):
  1. Cobertura: el mensaje lleva el alcance declarado (apartados de objeto o alcance; si no, el título) y el prompt
     solo exige lo que cae dentro y una fase entera del propio tema (no obligaciones accesorias del punto). A una
     especificación no se le piden obligaciones de toda la organización ante la autoridad u otras organizaciones.
  2. No cumple igual o más estricto que el parámetro del STD que cita → fuera (`_igual_o_mas_estricto`): la cita
     lleva cifra, cae en un solo aspecto del parámetro (los separa «;») y todas las cifras del requisito de esa
     dimensión cumplen max/min. Sin el «un solo aspecto» se perdía un defecto real de «formación previa al acceso».
  3. Prompt: probar «tras cada cambio, antes de la puesta en servicio» = probar antes de implantar.
  4. Si la cita literal no está en el requisito nombrado y sí en exactamente otro del lote, el defecto pasa a ese.
  Medición (PYTHONHASHSEED=0, `evaluacion.medir`): sin núcleo F1 0,925 → 0,928, P 1,000 → 1,000, R 0,860 → 0,865
  (+ICD §14); con núcleo P 0,994 → 1,000 (fuera GCS Capítulo 5). En frío ×2 sobre 19 documentos afectados: main
  P 0,971 · F1 0,449/0,459, rama P 1,000 · F1 0,463/0,473. Cobertura en políticas, manual y anexo: 7 → 3 (quedan
  POL-SEC-002/004 y ANX-SEC-SUP según la pasada); las Cobertura de la clave siguen todas.

### Propuesta (issue siguiente): Cobertura faltante comparando con documentos hermanos
La issue-22 ya hace No verificable (en los lotes) y Cobertura faltante con una llamada por documento. Lo que falla:
Los huecos de C2L y MPS son **un requisito de la plantilla que se ha quitado de un SRS**. MPS no tiene el requisito de
recuperación que sí tienen C2L-SEC-040 y MDR-SEC-047, y C2L no tiene «medida de tratamiento con responsable y plazo»,
que sí está en MPS-SEC-011 y MDR-SEC-010. Mirando solo ese documento, el LLM lo da por cubierto porque hay requisitos
parecidos alrededor. Probé a obligarle a revisar punto por punto y fue peor: entre 15 y 20 «faltantes» por documento,
y seguía sin encontrar estos dos.

Propuesta: **comparar con los documentos hermanos de la misma familia**.
- Código: busca los requisitos que tienen equivalente en la mayoría de los SRS y no en este. Compara textos sin el
  nombre del subsistema, en todo el documento y no solo en el mismo apartado.
- LLM: recibe esos candidatos y decide cuál es una obligación sustantiva de los puntos que declara el documento.
- Cláusula: la que declara el requisito de la plantilla.
Generaliza al corpus oculto (misma estructura, 10 SRS) y no añade llamadas, porque los candidatos van en la llamada de
cobertura que ya existe. Con esto la cláusula de la cobertura debería pasar de 1 de 3 a 3 de 3.

## Salud de la extracción (issue-12, puesto 1)
`salud.evaluar(rutas, documentos=None, requisitos=None, avisos=None) -> list[dict]` da `{archivo, codigo, estado, motivos}` por PDF, en orden. No relee los PDF: usa los argumentos del grafo y, si falta alguno, `extractor.extraccion_en_cache()` (memoria o disco; nunca extrae) y `cache/ocr`. Nunca lanza. Tarda 0,13 s en los 75 PDF dentro del proceso y 0,56 s en un proceso nuevo con la caché. Para ver la tabla: `python -m src.agentes.salud datos/corpus`. Umbrales en `docs/decisiones.md`.
- **Confianza por página (issue-15):** `confianzas_pagina(resultado_DI)` da (página 1-based, media de la confianza de sus palabras) leyendo `cache/ocr` (solo escaneados; páginas sin palabras, p. ej. transcritas con visión, no cuentan). Una página por debajo de `UMBRAL_CONF_PAGINA` (= `CONFIANZA_OCR_AMBAR`, 0,80) añade el motivo «página N: confianza 0,xx» (truncado, coma decimal) y pasa el documento a ámbar; un rojo sigue rojo. Cache ausente, JSON roto o sin palabras: se ignora. Solo informa.

## Probado y descartado: contradicciones con embeddings (puesto 2)
Rama `issue-contradicciones-embeddings` (0a76874, sin MR). En documentos con al menos `MIN_REQ_CONTRADICCIONES_EMB`
(40) requisitos de prosa, cada requisito permisivo («podrá», «sin…», «no será necesario») se empareja con sus 2
vecinos más cercanos por embedding (text-embedding-3-large) en otros apartados, como mucho 15 pares, en una llamada
más de contradicciones. La selección cubre los 6 pares de la clave (la pareja sale 1.ª o 2.ª entre los vecinos).
- En frío, sin núcleo y con semilla 0: F1 0,948 = 0,948, P 1,000, auditor 26 aciertos en las dos, reglas sin cambios,
  0 falsos positivos nuevos. Coste: +10 llamadas de embeddings y ~10 de chat en el corpus.
- MDR-018 ↔ 091 llega al LLM en la llamada nueva, pero no lo marca: lee «reutilizar al retirar» y «eliminar al final
  de la vida útil» como momentos distintos, también con una regla general sobre omitir un control.
- Única detección nueva: TLM-021 ↔ 061 (MFA frente a usuario y contraseña en mantenimiento urgente), fuera de la
  clave; convence. No suma en la clave: no entra en main.
- Antes, con TF-IDF de palabras: el par quedaba en la posición 281 de 3 907 (solo comparten «soportes»).

## Salvaguardas del crítico (puesto 5, issue-63)
Antes del CSV, en este orden: OCR dudoso (`confianza_ocr` < 0,65 → todo el documento a Requiere revisión), ráfaga
(`RAFAGA_FRACCION` 0,5 de una tabla de `RAFAGA_MIN_FILAS` 10, por regla) e ID no encontrado con un escaneado de
`confianza_ocr` < `UMBRAL_OCR_ID` 0,85 (`REGLAS_ID_NO_ENCONTRADO`). La regla sale de la primera línea de la traza
(«regla plazo», «cruces: matriz», «proveedores: formacion»), no del ID. Medido con los degradados del puesto 1 en
`docs/decisiones.md`. Lo que queda en n3 (61 FP: REG-VUL 27, SUP-SEC-HAL 7, REG-ACC 7, REG-FOR 6…) es de extracción
y reglas: tablas que pierden su «Tabla N», nombres leídos como filas, fechas con punto.

## Límites conocidos del auditor (puesto 2, 26/11 antes del congelado)
- Ubicaciones de contradicciones entre apartados a veces con el formato «§5 ↔ Capítulo 7 (§7)» en vez de «§5 ↔ §7.x» (2 filas fuera de la clave); no se toca antes del congelado.
- Contradicción MDR-018 ↔ MDR-091 no detectada: el LLM lo lee como dos momentos distintos (ni con embeddings).
- Variación del LLM entre pasadas (gpt-6.1-sol no acepta temperatura 0): cambian unos 5-6 de ~31 hallazgos; el FP de ICD §13 reaparece a veces.
- Cobertura faltante de C2L y MPS: ubicación correcta, pero la cláusula sale 260 (faltan tratamiento 210 y recuperación 220); haría falta comparar con los SRS hermanos.
- El auditor solo ve prosa, no tablas (p. ej. ICD Tabla 8).
- `reevaluar()` (issue 24) aparcado en local: el crítico no marca hallazgos del auditor y los FP vistos salen con confianza 0,95.

## Celdas dudosas del OCR (issue-16, puesto 1, después del congelado)
`src/agentes/celdas.py` marca en origen las celdas de tabla de OCR que probablemente están mal leídas:
`Requisito.celdas_dudosas` = {cabecera: motivo}. El texto no cambia (vaciarla dispararía «celda vacía»). Las reglas
leen con `comun.valor_fiable(req, columna)` (None si está marcada → no comparan) en `plazo_registro` y
`cruce_personal_cuentas`, que tomaban una fecha ilegible por «abierta»/«activa»; el resto queda cubierto por la red
`comun.apartar_celdas_dudosas` al final de `aplicar()` de reglas, cruces y proveedores: un «No cumple» cuya evidencia
nombra la columna dudosa de su fila o trae su valor (o el valor entero de una fila de otro registro que cita) pasa a
Requiere revisión, con el motivo en la traza.
- Motivos: sello (`SELLOS`; en texto libre solo si tapa el principio), varias fechas o códigos, fecha mal formada o
  imposible, año aislado a más de 5 del resto de la columna o posterior al documento + 1, código con otro
  prefijo/forma/tramo fijo que la mayoría de la columna, variante a una letra del vocabulario («Sf» en Sí/No), celda
  vacía en una columna casi siempre llena dentro de una fila ya mal leída, y número con otra cantidad de cifras **y**
  confianza < 0,5. Nunca la primera columna (ID).
- Confianza por celda (`extractor.confianza_celdas_ocr`): mínima de las palabras de DI cuyos spans caen en la celda.
  **No separa** lo mal leído de lo bien leído (n3: el «8» por «81» sale con 0,96–0,99, «Sí» bien leídos con 0,40–0,50;
  en los escaneados reales del limpio hay 52 celdas < 0,3 bien leídas), así que sola no marca nada.
- Medido (semilla 0, sin núcleo, corpus = 75 PDF con los 14 de la clave degradados):
  | Nivel | main 11376f2 | issue-16 |
  | --- | --- | --- |
  | limpio | 169/171 · P 0,994 · F1 0,991 | igual, CSV idéntico, 0 marcas |
  | n1 | 159/171 · P 0,994 · F1 0,961 | igual, CSV idéntico |
  | n2 | 158/171 · P 0,981 · F1 0,952 | igual, CSV idéntico |
  | n3 | 148/171 · 59 FP · P 0,715 · F1 0,783 | 148/171 · 24 FP · P 0,860 · F1 0,863 |
  | n4 | 34/171 · P 0,850 · F1 0,322 | igual, CSV idéntico |
  FP de n3 por origen: cruce_vul_cam 18 → 1, plazo 7 → 1, cruce_acc_for 6 → 3, cruce_per_acc 4 → 2,
  prueba_restauracion 3 → 1, vulnerabilidad_sin_verificar 2 → 0, fecha_imposible 1 → 0, valor_prosa 1 → 0,
  cruces/proveedores 10 → 9; sin cambio: auditor 3, revision_accesos 2, seguimiento_evidencia 1, alcance_declarado 1.
- Lo que queda en n3 no tiene forma rara: lecturas con la forma correcta («RFC-2026-101» por 181, «2026-09-29» por
  12, «E-9045», «8» por «81» con confianza 0,96), nombres («€. Izquierdo»), respuestas de texto libre ilegibles y una
  tabla partida en dos tablas lógicas (u1259, tres fechas en «Revocación» de una tabla con «—» en casi todas).
  Probado y descartado: contar «—» como vacío para el tipo de columna (marca «2026-04-2» de AUD-2026-01 y pierde el
  acierto H-01-14, que salía leyendo esa fecha truncada).

## Plazos de la tabla de actividades (issue-18, puesto 1)
`src/agentes/plazos_tabla.py`, llamado desde `cruces.aplicar` (el grafo no cambia; `cruces.nodo` le pasa los hallazgos
de las reglas como `previos`). Tabla con columna «Actividad» y «Plazo» → cada fila se une con su apartado (N.º 6 de una
tabla del §7 → §7.6; si no hay número, por nombre normalizado con similitud ≥ 0,85; número y nombre en desacuerdo, o
nombre que casa con dos apartados → nada).
- Plazos a rango en horas (laborables n → n a n + 2·⌈n/5⌉ días; meses 28–31 días), en cifra o letra, con su forma
  (máximo, «cada», «al menos», «… antes») y su evento («desde el cierre»). Enumeraciones («90 / 180 / 365 días») cuentan
  como varios plazos y no se comparan.
- **Tabla ↔ apartado** (Inconsistencia, «§7.n ↔ Tabla K, «actividad»», cláusula del documento: la de su fila de
  referencias al Reglamento 2023/203): un único plazo comparable en cada lado (del apartado solo cuentan los de la misma
  forma y evento que la celda) y rangos que no se solapan.
- **Celda ↔ STD-SEC-001** (No cumple, cláusula del parámetro): tema con `reglas._mejor_parametro_prosa` más «tema claro»
  (la actividad nombra una palabra distintiva de la clave —en ≤ 2 familias de parámetros— y actividad + apartado cubren
  al menos la mitad). No se compara si el apartado da el mismo plazo (el defecto es suyo) o lo remite a otro («el plazo
  acordado con la autoridad»).
- Medido (semilla 0, sin núcleo): limpio 169/171 · P 0,994 · F1 0,991 igual que antes; +3 filas fuera de la clave
  (PR-SEC-021 §7.9, PR-SEC-024 §7.6, PR-SEC-027 §7.5). Detalle en `resultados/plazos-tabla-nuevos.md`.
- En el corpus oculto (sin clave, solo para ver cómo generaliza) salen 4 cruces y ninguna celda ↔ estándar: PR-SEC-025
  §7.5 (12 meses / 30 días), PR-SEC-026 §7.2 (10 días / 72 horas), PR-SEC-027 §7.5 y PR-SEC-029 §7.4 (al menos 12
  meses / al menos 5 años).
- Descartado por FP de tema al probarlo en el oculto: comparar «Notificación al titular del diseño» con «notificación
  de incidentes por el proveedor» y «Conservación» con «registros técnicos de auditoría» (de ahí «tema claro»).

## «Optativo» en la regla `recomendacion` (issue-17, puesto 1 con el visto bueno del 3)
- `recomendacion` también marca un control obligatorio redactado como **optativo**: «opcional/optativo», «cuando/si … lo permita(n)» (p. ej. «cuando la disponibilidad de recursos lo permite»), «en la medida de lo posible», «si/cuando sea posible». Misma cláusula (`_punto`) y una sola fila por requisito: si también dice «debería», sale la recomendación.
- Lo optativo se mira en toda la prosa, también en los apartados sin ID (§7.n de los procedimientos). No dispara en definiciones, glosario, objeto, alcance, notas o ejemplos (por el título del apartado o de sus padres), con la frase negada («no es opcional», «en ningún caso»), ni si el `Parametro` de STD-SEC-001 del tema lo deja como opcional o recomendado. Part-IS no se comprueba: no tiene ningún punto que deje un control a voluntad.
- Medido por patrón en los 75 PDF: «opcional» 27 requisitos (9 apartados §7.n de procedimientos + sus 18 filas o tablas, que no se tocan); «cuando … lo permita» 9 (los mismos 9 apartados); «en la medida de lo posible» 5 y «cuando sea posible» 3 (todos con «debería»: ya salían). 0 FP.
- Resultado en el CSV: +5 filas (PR-SEC-021 §7.4, 023 §7.3, 024 §7.9, 028 §7.8, 029 §7.7) en limpio y en n1–n4. Las de 020, 025, 026 y 030 ya las saca el auditor y `reglas.nodo` no las duplica.
- «cuando/si … lo permita» solo dispara si lo que lo permite son recursos (recursos, disponibilidad, carga de trabajo, tiempo, presupuesto, personal), y nunca tras «solo/únicamente si», «siempre que», «salvo que» o «excepto»: «solo si el propietario lo permite» es una autorización.
- Cláusula de lo optativo: la declarada; si no hay, la de `CLAUSULA_POR_TEMA` del extractor (`clausula_parametro`, modo temas) en la frase, el título del apartado y el del documento, en ese orden; si no, .210. «Se recomienda» sigue con `_punto`. Resultado: PR-SEC-021 .255, 023 .220 (dudosa: el título dice «Recuperación»), 028 .240, 029 .245; 024 sigue en .210.
- Medido y descartado: aplicar el tema en `_punto` a todas las reglas que caen en .210 por defecto (con el texto del requisito). Cambia EVR-C2L Tabla 3 R-17 (acierta en la clave con .210) a .205 y baja la cláusula correcta (limpio 167/169 → 166/169; n1 157 → 156; n2 154 → 153).

## `llamar_llm`: parámetros opcionales (puesto 2, MR 60)
`auditor.llamar_llm` acepta argumentos con nombre para que otros usos (la ayuda de la web) reutilicen el mismo mecanismo
(Retry-After, tiempo máximo, opciones rechazadas, coste) con otros valores:
- `ruta_costes`: archivo de la línea de coste (por defecto `RUTA_COSTES`).
- `max_reintentos` / `max_reintentos_tiempo`: reintentos ante 429, 5xx o red / ante tiempo agotado (por defecto
  `MAX_REINTENTOS` y `MAX_REINTENTOS_TIEMPO`).
- `tiempo_max`: segundos por intento (por defecto `TIEMPO_MAX_LLAMADA`).
- `opciones`: sustituye a `{temperature, reasoning_effort}`; `{}` = no se manda ninguna.
- `etiquetas`: identificadores que se añaden a la línea de coste (nunca texto del prompt).
- `espera_max`: si el servicio pide esperar más (Retry-After), no se reintenta: `FalloTransitorio` enseguida.

Sin ellos, el auditor se comporta igual que antes: comprobado en el MR 60 con el CSV idéntico. La ayuda
(`web/ayuda.py`) los usa con 30 s, 1 reintento, `espera_max` 5 s, `opciones={}` y etiquetas modo + id del aviso; su
coste va a `datos/costes/ayuda.jsonl` (solo números e ids).
