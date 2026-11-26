# Notas · src/agentes

## Hecho
- Esqueleto con modo demo (fixtures/).
- Extractor (puesto 1), `python -m src.agentes.extractor datos/corpus` → `salidas/extraccion/{documentos,requisitos,parametros,clausulas_estandar,lista_doc}.json`:
  1. cabecera → `Documento`; 2. prosa → un `Requisito` por ID ('C2L-SEC-025 (§6.4)') y uno por apartado ('§6.4', 'Capítulo 6 (§6)');
  3. tablas → un `Requisito` por fila (con `columnas`) y uno por tabla, unidas entre páginas; 4. estándar vigente → `Parametro`
  y `Clausula` (tipo estandar) por apartado; LISTA-DOC → `Documento.vigente`.
- Diagnóstico de cobertura contra la clave (mismo emparejamiento que `puntuar.py`): `python -m src.agentes.diagnostico_extraccion --sin-nucleo`.

- Caché por hash del PDF (`cache/extraccion/<sha256>-<versión del código>.json`): 75 PDF en ~90 s en frío y ~4 s en
  caliente. Lectura en serie (`PARALELO_PROCESOS = False`).
- `nodo` devuelve `requisitos` y `avisos` (list[str]); también en `salidas/extraccion/avisos.json`. Ojo: `Estado` de
  `src/grafo.py` aún no tiene `avisos` y LangGraph la descarta en silencio (pedido al puesto 5).

## Pendiente
- Ver docstrings de cada archivo: plan de la versión real.
- **OCR de escaneados (siguiente MR)**: código hecho (Document Intelligence 'prebuilt-layout' con hilos, reintentos 429 y
  plan B de visión) pero **apagado** (`OCR_ACTIVO = False`) hasta tener sus tests y el diagnóstico. Probado contra el
  servicio real: 13 escaneados / 50 páginas, 79 s en serie y 40 s con 4 hilos, sin errores.

## Decisiones
- Extractor · `Documento.fecha` es la **fecha de corte** cuando el documento la declara («Fecha de corte del registro: …»);
  si no, la de la versión actual en el historial, la de aprobación, la de emisión, el fin del periodo o (solo registros)
  la última entrada. `None` solo si no hay ninguna.

## Gotchas
- Lectura: una sola extracción de caracteres por página (`IndicePagina`); `get_text(clip=…)` por celda creaba una página de
  texto cada vez y era el 70 % del tiempo. `find_tables` solo en páginas con trazos dibujados. 75 PDF ≈ 70 s.
- Tablas sin bordes (LibreOffice): las filas se reconstruyen por separación vertical (interlineado ≈ 1,17 × letra; entre filas
  hay relleno de celda). Palabras cortadas sin guion ('Descripció' + 'n') se unen solo si el PDF deja espacio al final
  de los renglones normales (`espacio_al_final`).
- **PyMuPDF fijado a `pymupdf==2.1`.** `find_tables()` usa el modelo de layout de `pymupdf_layout` (ONNX, ~1,5 s/página)
  si el paquete está instalado. El extractor lo apaga con el interruptor interno `pymupdf._layout_enabled = False`
  (el público es `pymupdf4llm.use_layout(False)`, que no está en requirements) y solo lo enciende en los documentos
  cuyas tablas no tienen bordes (ninguna tabla por líneas y hay pies «Tabla N.»): en el corpus, los 5 del núcleo
  (PDF de LibreOffice). Si se actualiza PyMuPDF, comprobar que el atributo sigue existiendo (`tests/test_extractor.py`).
- `pymupdf_layout` no está en `requirements.txt` (está instalado en el venv del puesto 1). Sin él, las tablas sin bordes
  necesitan otra vía (estrategia `text`): ver el paso 3 del extractor.
- `find_tables().extract()` desordena caracteres en los PDF de LibreOffice ('30\n.' por '3.0'): el texto de cada celda
  se lee con `page.get_text(clip=bbox)`.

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
