# Notas · evaluacion

## Referencia en main
(La anota el puesto 4 tras cada integración con `python -m evaluacion.medir datos/corpus --version main-HHMM --anotar`.
Formato: fecha · versión (commit) · sin núcleo: F1 · P · R · cláusula · aciertos/defectos · con núcleo: ídem · fuera de clave · tiempo del grafo.
La que cuenta para la nota es la de **sin núcleo**; objetivo de la organización: F1 ≥ 0,60 y ≥ 80 % de cláusulas.)
- 2026-11-25 23:21 · solo-reglas (auditor sin implementar) (1638833 = main 0da0181 + evaluación) · sin núcleo: F1 0.386 · P 0.827 · R 0.251 · cláusula 93% · 43/171 · con núcleo: F1 0.356 · P 0.842 · R 0.225 · cláusula 90% · 48/213 · fuera de clave 132 hallazgos en 29 docs · grafo 8 s · ⚠ cayeron: auditor
  - Referencia oficial «solo reglas», acordada con el puesto 5: el auditor lanza NotImplementedError en main (cuando entre `--sin-auditor` se repetirá sin el error). Reproduce exactamente la del puesto 5. Tiempo: 231 s en frío (puesto 5, caché borrada); los 8 s de aquí son con la caché del extractor caliente.
  - Por origen: los 9 FP y las 3 cláusulas incorrectas son de `regla:valor_prosa` (11 aciertos); el resto de reglas, 0 FP (plazo 9, cruce_per_acc 10, recomendacion 6, pxi 4, referencia 2, duplicado 1).
  - Recall por canal: cruzado 17/47 · tabla 15/82 · prosa 11/35 · figura 0/7. Familias a 0: 04_proveedores, 09_auditorías (sin OCR), 06_verificacion, 07_interfaces.
  - Sobreajuste: 4,55 hallazgos por documento sin clave frente a 7,12 en los de la clave; no hay señal de que las reglas solo funcionen en los documentos con clave.
- 2026-11-26 08:59 · main-88a9ced completo en frío (ensayo) (88a9ced) · sin núcleo: F1 0.682 · P 0.948 · R 0.532 · cláusula 97% · 91/171 · con núcleo: F1 0.642 · P 0.954 · R 0.484 · cláusula 96% · 103/213 · fuera de clave 222 hallazgos en 45 docs · grafo 404 s
- 2026-11-26 11:25 · main-0861b20 completo en frío (candidato 13h) (0861b20) · sin núcleo: F1 0.884 · P 0.986 · R 0.801 · cláusula 98% · 137/171 · con núcleo: F1 0.832 · P 0.981 · R 0.723 · cláusula 97% · 154/213 · fuera de clave 273 hallazgos en 48 docs · grafo 622 s · **sin semilla fija** (medida del puesto 5; las siguientes, con `evaluacion.medir` y semilla 0)
  - Auditor 441 s, extractor 111 s, figuras 63 s, reglas 5,5 s. Sobreajuste: 5,69 hallazgos por documento sin clave frente a 8,72 con clave (anoche 4,55 frente a 7,12).
- 2026-11-26 12:01 · main-0941670-frio (0941670) · sin núcleo: F1 0.925 · P 1.000 · R 0.860 · cláusula 98% · 147/171 · con núcleo: F1 0.874 · P 0.994 · R 0.779 · cláusula 97% · 166/213 · fuera de clave 300 hallazgos en 49 docs · grafo 658 s · semilla 0 · **referencia nueva** (medida por Claude Code del puesto 5: árbol idéntico al integrado, caché vacía)
  - Auditor 475 s (hoy: 441, 452 y 475 s), extractor 92 s, figuras 71 s, reglas 9 s. Sobreajuste: 6,12 hallazgos por documento sin clave frente a 9,28 con clave (0,66). Único FP con núcleo: SRS-SEC-NIMBUS-GCS · Capítulo 5 · Cobertura faltante (auditor). Con caché (puesto 4, 11:56): 0,928, un acierto más, dentro de lo que varía el auditor.
- 2026-11-26 12:57 · mr24-4eb1a78-frio (4a44689 = 95a7472 + 4eb1a78) · sin núcleo: F1 0.925 · P 1.000 · R 0.860 · cláusula 98% · 147/171 · con núcleo: F1 0.871 · P 0.994 · R 0.775 · cláusula 97% · 165/213 · fuera de clave 296 hallazgos en 48 docs · grafo 430 s · semilla 0 · auditor 239 s, 0 × 429 · **referencia nueva** (medida por Claude Code del puesto 5)
  - 4a44689 es el merge local de main 95a7472 (con issue-9) y el MR 24 (concurrencia del auditor, 8 llamadas a la vez); su árbol es idéntico al de main `d586646` (comprobado). Mismos aciertos que 0941670 con un 35 % menos de tiempo (658 → 430 s; auditor 475 → 239 s) y sin errores 429 (límite de peticiones de Azure).
- 2026-11-26 15:28 · main-143c662-frio (143c662) · sin núcleo: F1 0.988 · P 0.994 · R 0.982 · cláusula 99% · 168/171 · con núcleo: F1 0.935 · P 0.995 · R 0.883 · cláusula 98% · 188/213 · fuera de clave 344 hallazgos en 50 docs · grafo 356 s · auditor 166 s · semilla 0 · **referencia nueva, con aviso de sobreajuste** (medida por Claude Code del puesto 4, `medir --frio --salida`, cachés apartadas)
  - Extractor 94 s, auditor 166 s, figuras 66 s, reglas 17 s: 5,9 min en frío. Recall por canal: tabla 82/82 · cruzado 47/47 · prosa 33/35 · figura 6/7. Todas las familias al 100 % salvo especificaciones 56/58 e interfaces 4/5. 1 FP (AUD-2026-01 §4, `regla:valor_prosa`), 3 no detectados (SRS-SEC-MPS Figura 3, SRS-SEC-MDR MDR-SEC-018 ↔ MDR-SEC-091, ICD-C2L-OPC §14) y 2 cláusulas incorrectas del auditor (Capítulo 6 de C2L y MPS).
  - ⚠ **Sobreajuste:** 51 aciertos vienen de orígenes que solo disparan en documentos con clave (`cruce_acc_for` 15, `cruce_per_acc` 10, `prueba_restauracion` 6, `cuenta_privilegiada` 5, `cruce_vul_cam` 4, `plazo_evento_recurrente` 4, `cruce_vul_exc` 3, `revision_accesos` 2, `vulnerabilidad_sin_verificar` 2). Registros 15,2 frente a 2,9 hallazgos por documento (0,19; REG-CAM, REG-NOT y REG-PER a cero) y auditorías 8,0 frente a 3,8 (0,47). 16 aciertos con origen «?». El salto 0,925 → 0,988 no es el esperable en el corpus oculto: el 0,988 va siempre con esta advertencia.
- 2026-11-27 01:55 · main-a1e9c03 (a1e9c03) · sin núcleo: F1 0.991 · P 0.994 · R 0.988 · cláusula 98% · 169/171 · con núcleo: F1 0.938 · P 0.995 · R 0.887 · cláusula 97% · 189/213 · fuera de clave 354 hallazgos en 50 docs · grafo 28 s **con caché** · auditor 0 s · semilla 0 · **referencia nueva, con aviso de sobreajuste** (puesto 4, `medir` en un worktree aparte)
  - Con caché: el auditor sale entero de `datos/cache/auditor/`, cuya clave es el hash de los mensajes, así que ni su prompt ni su entrada han cambiado; el tiempo no es comparable con las medidas en frío. La última en frío es la de `3945250` (26/11 15:59, árbol `894fa3b`): el mismo 0,991, grafo 370 s (auditor 153 s). El CSV de a1e9c03 es idéntico byte a byte al de la rama del MR 68 (833b7f9).
  - Frente a 143c662: un acierto más (SRS-SEC-MPS Figura 3, `vlm`; figura 7/7) y una cláusula incorrecta más del auditor (SRS-SEC-MDR Capítulo 6: dice IS.I.OR.260, la clave IS.I.OR.230), de ahí cláusula 99 % → 98 %. Sigue 1 FP (AUD-2026-01 §4, `regla:valor_prosa`) y quedan 2 no detectados (SRS-SEC-MDR MDR-SEC-018 ↔ MDR-SEC-091, ICD-C2L-OPC §14).
  - ⚠ **Sobreajuste, igual que en 143c662:** 51 aciertos vienen de orígenes que solo disparan en documentos con clave (`cruce_acc_for` 15, `cruce_per_acc` 10, `prueba_restauracion` 6, `cuenta_privilegiada` 5, `cruce_vul_cam` 4, `plazo_evento_recurrente` 4, `cruce_vul_exc` 3, `revision_accesos` 2, `vulnerabilidad_sin_verificar` 2). Fuera de clave, 7,08 hallazgos por documento frente a 10,56 con clave; registros 15,2 frente a 2,9 (0,19) y auditorías 8,0 frente a 3,8 (0,47). El 0,991 va siempre con esta advertencia.

## Evolución de la referencia (puntuador oficial, 75 PDF)
La que cuenta es **sin núcleo** (171 defectos). Desde el 26/11 09:30 se mide con `PYTHONHASHSEED=0` (`medir --semilla`):
antes, el orden de un `set` en la regla de recuento movía el F1 ±0,005 entre ejecuciones del mismo código.
«En frío» = cachés apartadas (extracción, OCR, auditor y figuras); «con caché» = mismo código ya ejecutado.

| Fecha y hora | Commit | Qué hay | F1 | P | R | Cláusula | Aciertos | F1 con núcleo | Tiempo 75 PDF |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 25/11 23:21 | main `0da0181` | Solo reglas (auditor sin implementar; sin OCR ni visión) | 0,386 | 0,827 | 0,251 | 93 % | 43/171 | 0,356 | 231 s en frío (puesto 5) · 8 s con caché |
| 26/11 08:59 | main `88a9ced` | + auditor, OCR, figuras, cruces de registros, panel (ensayo en frío, sin semilla) | 0,682 | 0,948 | 0,532 | 97 % | 91/171 | 0,642 | **404 s en frío** (extractor 66 · auditor 250 · figuras 70 · reglas 4) |
| 26/11 09:30 | main `88a9ced` | Lo mismo con semilla 0 (base comparable) | 0,677 | 0,929 | 0,532 | 97 % | 91/171 | 0,638 | 10 s con caché |
| 26/11 10:04 | main `9cf3548` | + issue-32 `4ab3e84` (registros), 22 (cobertura y no verificable), 12 (OCR), 53, 42 | 0,818 | 0,992 | 0,696 | 98 % | 119/171 | 0,764 | 205 s (auditor con caché parcial) |
| 26/11 10:05 | `9cf3548` + issue-23 `01b9955` (rama local) | + Trazabilidad incorrecta del auditor | 0,833 | 1,000 | 0,713 | 98 % | 122/171 | 0,777 | 12 s con caché |
| 26/11 11:25 | main `0861b20` | + proveedores (issue-7, issue-56); CSV de prueba de las 13:00 · sin semilla fija, medida del puesto 5 | 0,884 | 0,986 | 0,801 | 98 % | 137/171 | 0,832 | **622 s en frío** (auditor 441 · extractor 111 · figuras 63 · reglas 5,5) |
| 26/11 11:42 | main `0e7e745` | + issue-23 (Trazabilidad incorrecta del auditor) · con caché parcial | 0,904 | 1,000 | 0,825 | 98 % | 141/171 | 0,853 | 303 s (auditor 210 con caché parcial) |
| 26/11 12:01 | main `0941670` | + cruces tabla ↔ requisito y verificación ↔ especificación (issue-8, issue-57) · **en frío, referencia** | 0,925 | 1,000 | 0,860 | 98 % | 147/171 | 0,874 | **658 s en frío** (auditor 475 · extractor 92 · figuras 71 · reglas 9) |
| 26/11 12:57 | main `d586646` (= `4a44689`) | + robustez del OCR (issue-9) y concurrencia del auditor (MR 24) · **en frío, referencia** (puesto 5) | 0,925 | 1,000 | 0,860 | 98 % | 147/171 | 0,871 | **430 s en frío** (auditor 239 · 0 × 429) |
| 26/11 15:28 | main `143c662` | + cruces 2 (issue-10), cobertura de políticas, salud (issue-12, issue-60), UTF-8 (issue-400) · **en frío, referencia** (puesto 4) · ⚠ 51 aciertos de orígenes que solo disparan con clave | 0,988 | 0,994 | 0,982 | 99 % | 168/171 | 0,935 | **347 s en frío** (extractor 94 · auditor 166 · figuras 66 · reglas 17) |
| 27/11 01:55 | main `a1e9c03` | + auditor-estabilidad, auditor-limites, issue-63-rafaga, issue-64-cabeceras, issue-15 a issue-18, seguridad (issue-401 a 403), web y asistente · **con caché** (puesto 4; en frío, `3945250` dio lo mismo) · ⚠ 51 aciertos de orígenes que solo disparan con clave | 0,991 | 0,994 | 0,988 | 98 % | 169/171 | 0,938 | 28 s con caché · **370 s en frío** (`3945250`, auditor 153) |
| (final) | | Tras la tanda de las 14:00 | | | | | | | |

Contribución de cada pieza sobre main `88a9ced` (26/11 09:02, con caché, sin semilla; `--sin-auditor` y `--sin-figuras`):
solo reglas 0,557 (P 0,932 · R 0,398) · reglas + auditor 0,641 (P 0,923 · R 0,491) · reglas + figuras 0,593 (P 0,915 ·
R 0,439) · todo 0,682 (P 0,948 · R 0,532). El auditor aporta +16 aciertos y la visión +7 (7 de 7 figuras, 0 FP).

Última medida (`9cf3548` + issue-23), recall por canal: prosa 33/35 · cruzado 41/47 · figura 7/7 · **tabla 41/82**.
Por familia: 05_registros 61/61 · 01_especificaciones 49/58 · 08_riesgos 9/15 · **04_proveedores 0/18** ·
06_verificación 1/7 · 07_interfaces 1/5 · 09_auditorías 1/7. Fuera de la clave: 5,44 hallazgos por documento frente a
9,13 en los de la clave (pendiente de la revisión de 30 filas sin clave para estimar la precisión fuera).

## Cuota y latencia de Azure OpenAI
(Paso 3 del puesto 4. Los límites TPM/RPM salen del portal de Azure; la latencia, de `evaluacion/latencia.py`.)
Medido el 25/11 a las 20:40 con `evaluacion/latencia.py` (3 llamadas mínimas con salida estructurada) y las
cabeceras `x-ratelimit-*` de la respuesta. El recurso es Azure OpenAI (`*.cognitiveservices.azure.com`).
| Despliegue | TPM | RPM | Latencia media (s) | Tokens entrada/salida | Imagen + salida estructurada |
| --- | --- | --- | --- | --- | --- |
| `gpt-6.1-sol` | 4.875.000 | 4.875 | 2,56 | 47 / 23–40 | Sí · 2,4 s · 765 / 50 |
| `gpt-6-luna` | 4.875.000 | 4.875 | 1,15 | 47 / 11–48 | Sí · 1,9 s · 765 / 50 |

- **Ninguno admite `temperature=0`** (error 400: solo el valor por defecto, 1). Afecta a la regla «temperatura 0» de `.claude/rules/agentes.md` y a todo el que llame al LLM: hay que quitar el parámetro.
- Otros despliegues del recurso: `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`, `text-embedding-3-large`, `text-embedding-3-small`, `Cohere-rerank-v4.0-fast`, `Cohere-rerank-v4.0-pro`, `Decision-1`.
- La cuota es por despliegue y sobra: 4,9 M tokens/min frente a unos pocos millones en toda la ejecución.

**Estimación para los 75 PDF** (supuestos, a confirmar con el auditor real): ~400 llamadas de chat de ~6.000 tokens
y ~10 s cada una (el prompt real es mucho más largo que el de la medida), más 59 de visión de ~2,5 s.
| Llamadas en paralelo | Chat (400 × 10 s) | Visión (59 × 2,5 s) | ¿Cabe en 30 min? |
| --- | --- | --- | --- |
| 4 | ~17 min | ~0,6 min | Sí, justo |
| 8 | ~8 min | ~0,3 min | Sí |
| 16 | ~4 min | ~0,2 min | Sí; la cuota (RPM/TPM) no limita |

La cuota no es el cuello de botella: lo es la latencia. Recomendación al puesto 5: 8 llamadas a la vez.

## Inventario de figuras (25/11 20:22, `python -m evaluacion.inventario_figuras`)
| Familia | PDF | Páginas | Con imagen | Con dibujo vectorial | Con pie de figura | Figuras | Escaneadas |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 00_nucleo | 5 | 22 | 16 | 19 | 4 | 5 | 0 |
| 01_especificaciones | 10 | 161 | 20 | 93 | 20 | 30 | 0 |
| 02_politicas_y_estandares | 9 | 49 | 8 | 47 | 8 | 8 | 0 |
| 03_procedimientos | 12 | 97 | 12 | 97 | 12 | 12 | 0 |
| 04_proveedores | 9 | 36 | 32 | 4 | 0 | 0 | 32 |
| 05_registros_operativos | 11 | 107 | 0 | 107 | 0 | 0 | 0 |
| 06_verificacion | 4 | 24 | 0 | 24 | 0 | 0 | 0 |
| 07_interfaces | 4 | 28 | 4 | 28 | 4 | 4 | 0 |
| 08_evaluaciones_de_riesgos | 5 | 25 | 0 | 25 | 0 | 0 | 0 |
| 09_auditorias_y_revision | 5 | 18 | 18 | 0 | 0 | 0 | 18 |
| 10_cumplimiento_normativo | 1 | 4 | 0 | 4 | 0 | 0 | 0 |
| **Total** | **75** | **571** | **110** | **448** | **48** | **59** | **50** |

- **Visión:** 59 figuras con pie en 48 páginas → 59 llamadas. Con 8 s por llamada (supuesto, falta medirlo): ~8 min en serie, **~2 min con 4 a la vez**, ~1 min con 8. Cabe de sobra en los 45 min; con la caché por sha256, la segunda pasada es gratis.
- **Escaneados:** 50 páginas casi sin texto y con imagen, todas en 04_proveedores (32) y 09_auditorias_y_revision (18). Van a OCR (puesto 1). Ojo: si un escaneado tiene figuras, su pie no se ve hasta después del OCR, así que no están en las 59.
- «Con dibujo vectorial» es una cota superior: los bordes de las tablas también cuentan (los registros salen al 100 % y no tienen figuras).
- En la clave hay 12 defectos de canal «figura» (7 sin núcleo): recall máximo que aporta la visión, ~4 % sin núcleo.

## Herramientas
- `python -m evaluacion.coste datos/corpus --frio [--precio-entrada … --precio-cacheada … --precio-salida … --precio-ocr …]`: tokens (entrada, cacheada por Azure, salida, razonamiento) y páginas de OCR por pieza en una ejecución completa; con `--frio`, cachés apartadas (coste del corpus oculto). Euros solo si se dan los precios.
- `python -m evaluacion.evaluar --sin-nucleo`: P, R, F1 y cláusulas del `puntuar.py` oficial, recall por canal/dificultad/familia, lista de fallos, reparto por origen (qué regla o agente produjo cada acierto y falso positivo) y hallazgos fuera de la clave (sobreajuste).
- `python -m evaluacion.cobertura_extraccion --sin-nucleo`: % de ubicaciones de la clave que aparecen en `salidas/extraccion/requisitos.json` (medida del puesto 1; techo del recall). Objetivo: > 60 % el miércoles, > 85 % el jueves.
- `python -m evaluacion.medir datos/corpus --version <etiqueta> [--anotar]`: grafo + evaluación con y sin núcleo en un comando; nunca mide un CSV viejo (si `respuestas.csv` estaba abierto en Excel, mide el `respuestas_HHMMSS.csv`). Lee `salidas/ejecucion.log`: tiempo por etapa y etapas caídas; con una etapa caída no anota (sería una referencia falsa) salvo con `--aunque-falle`, que lo marca en la línea.

## Hecho
- 25/11 tarde · `evaluar.py` envuelve el `puntuar.py` oficial (datos/kit/) y lista falsos positivos, no detectados y cláusulas incorrectas con el mismo emparejamiento. Registro en `registro.jsonl`.
- Se quitan el gold de práctica y el gold de ejemplo: la referencia es `clave_desarrollo.csv` (213 defectos en 19 documentos). `fixtures/clave_ejemplo.json` es solo para los tests.
- 25/11 19:15 · Kit comprobado con un CSV de 3 filas (acierto, acierto con cláusula mal, falso positivo): `evaluar` y `puntuar.py` dan lo mismo, con y sin núcleo.
- 25/11 · `cobertura_extraccion.py`, `medir.py`, reparto por origen y vigilancia de sobreajuste en `evaluar.py`.
- 25/11 · `latencia.py`: cuota y latencia medidas a las 20:40 (tabla arriba). Los dos gpt-6.x aceptan imagen y salida estructurada.
- 25/11 · `src/agentes/figuras.py` con visión sustituible y caché; `inventario_figuras.py` y su tabla arriba.
- 25/11 noche · Adaptado al `main` con red de seguridad por etapa: `medir` detecta etapas caídas en el log (el grafo sale con 0 aunque caiga una) y `evaluar` atribuye el origen solo con los hallazgos que salen en el CSV y el de más confianza, como el informe.
- 25/11 noche · `figuras.py` adaptado al extractor de `issue-11` sin tocarlo: completa el requisito de figura del extractor (por documento y ubicación) en vez de duplicarlo, genera `figuras.json` en `<salida>/figuras/` con `extractor.exportar_figuras()` en cada ejecución y llama a la visión con 8 a la vez. Probado con el código real de `issue-11` en 3 PDF: 7 de 7 figuras completadas, 0 requisitos de más. Falta que el puesto 5 añada la etapa `figuras` al grafo, después del extractor.
- 25/11 noche · **Cobertura real de la extracción** (main 0da0181, OCR apagado, 75 PDF en 97 s, 8086 requisitos, 59 figuras): **146/171 = 85,4 % sin núcleo** (techo del recall). prosa 35/35 · cruzado 47/47 · figura 7/7 · tabla 57/82. Las 25 que faltan son todas de 3 escaneados sin OCR (SUP-SEC-HAL 10, SUP-SEC-AER 8, AUD-2026-01 7); el resto de familias, 100 %. `cobertura_extraccion` y `diagnostico_extraccion` (puesto 1) dan exactamente lo mismo: se mantienen los dos de momento. Con recall 0,251 y techo 0,854, lo que falta es detección (auditor y reglas), no extracción, salvo el OCR.
- 25/11 noche · 301 pares (documento, id) repetidos en la extracción (224 prosa + fila de matriz de la misma ID). En la clave no hay dos defectos con el mismo ID específico en un documento, así que no cuesta aciertos; solo afecta a qué texto sale como evidencia en el informe.
- 26/11 madrugada · **Figuras con visión (issue-41)**: una llamada por figura (imagen + pie + prosa del documento) que describe y compara; el código exige cita literal en la prosa y punto IS.I.OR.2xx. Medido sobre main 0da0181 (solo reglas) + hallazgos de figura, con el CSV generado como el informe:
  | Versión del prompt | Sin núcleo F1 · P · R | Figuras en docs con clave | Fuera de clave |
  | --- | --- | --- | --- |
  | (solo reglas) | 0.386 · 0.827 · 0.251 | — | — |
  | v2 | 0.429 · 0.806 · 0.292 | 9/12 aciertos · 3 FP (Figura 2 de C2L, MPS, MDR) | 39 |
  | v3 (+ flechas sin etiqueta, detalles de otros requisitos, opcional) | 0.435 · 0.847 · 0.292 | 9/12 · 0 FP | 30 (1 FP visto a mano: ICD-RMG-PRV) |
  | v4 (+ manda el párrafo que presenta la figura) | 0.433 · 0.833 · 0.292 | 9/12 · 1 FP (C2L Fig. 2: TLS 1.2 frente a «TLS 1.3 o equivalente») | 29 |
  | **v5** (+ alternativa equivalente no es defecto) | **0.435 · 0.847 · 0.292** | **9/12 · 0 FP · cláusula 100 %** | 29 |
  v5 en dos pasadas independientes (sin caché): resultado idéntico. 59 figuras en ~1 min 40 s con 8 llamadas a la vez. Sin núcleo: +7 aciertos (7/7 figuras), 0 FP.
  No detecta 3 del núcleo (GCS Fig. 1 y 2, ISMS-POL Fig. 2): la prosa de su apartado no enumera lo que falta (p. ej. el PDCA sin «Actuar» solo se ve sabiendo la norma). Límite aceptado: pedirlo sin texto que lo respalde dispara los FP.
- 26/11 · `python -m pytest` ejecutaba el grafo en demo **sobre `salidas/`** y el hook Stop pisó una medición. Arreglado en issue-42: la demo de los tests escribe en una carpeta temporal y la suite deja `salidas/` intacta.

- 26/11 10:00 · **Estabilidad de la visión de figuras** (4 pasadas sin caché de las 59 figuras por versión del prompt; TP sin núcleo /7 · FP en documentos con clave · hallazgos de figura sin clave):
  | Prompt | Por pasada | FP clave | Sin clave |
  | --- | --- | --- | --- |
  | v5 (el de main) | 6 · 7 · 6 · 6 (MDR Fig. 3 sale 1 de 4) | 0 | 25–28 |
  | v5, unión de 2 pasadas | 6–7 | 0 | 27–30 |
  | v6: lista cada afirmación de la prosa antes de comparar | 7 · 7 · 7 · 7 | 0 | 33–36 (~6 nuevos, revisados: detalles de quién aprueba una actividad, p. ej. PR-SEC-028 §7.2, PR-SEC-029 §7.8; probables FP) |
  | v7 / v8: afirmaciones restringidas al párrafo de la figura | 1–4 | 0 | 15–26 |
  Decisión: se queda v5. v6 gana <1 acierto de media y mete ~6 FP probables (con P ≈ 1, 6 FP restan ~0,02 de F1 y 1 acierto suma ~0,004). Límite conocido en docs/memoria.md (§10).
- 26/11 10:53 · **Coste de Azure de una ejecución en frío** (main `9cf3548`, 75 PDF, `evaluacion.coste --frio`): 365 llamadas · 2,80 M tokens de entrada, de ellos 2,62 M (94 %) cacheados por Azure · 93 844 de salida (11 039 de razonamiento) · OCR 13 documentos, 50 páginas. Auditor 304 llamadas (2,43 M entrada, 97 % cacheada); figuras 59 (374 k entrada). Por documento: 37 k tokens de entrada y 1,3 k de salida. Tiempo 1 032 s (auditor 847 s: el triple que a las 09:00, con las etapas nuevas de issue-22). F1 sin núcleo de esta ejecución: 0,822.
  Euros (estimación: no hay precio oficial visible; 2 $/M entrada y 10 $/M salida para gpt-6.1-sol según AzureSpeed; cacheada sin precio publicado; OCR ~10–14 $/1000 páginas): 1,8–2,6 $ por ejecución si la entrada cacheada cuesta el 10–25 %; 6,5 $ como cota alta (cacheada a precio completo). Unos **3–10 céntimos por documento**.

## Pendiente
- Referencia de solo reglas sobre los 9 PDF del nivel 1 (necesita el extractor y que el grafo termine fuera de demo).
- Pedir al puesto 5 una columna `origen` en el CSV (columna extra, el puntuador la ignora) para no depender de `hallazgos.json`.

## Decisiones
- La cobertura de la extracción usa `claves()` del `puntuar.py` oficial: una sola definición de «casar».

## Referencia local desde el 28/11 (portfolio)
- 28/11 · **Referencia para comparar cada cambio a partir de ahora**: main `fb6f788`, caché actual y `PYTHONHASHSEED=0` → F1 **0,988** · P 0,994 · R 0,982 · 168/171 sin núcleo. El `respuestas.csv` (SHA-256 `1BAE2136…D17599`) es idéntico al de la rama `criba-y-selector` con criba y sin ella.
  La diferencia con el 0,991 de `a1e9c03` es SRS-SEC-C2L Figura 3 (vlm): la respuesta del modelo de visión guardada en `cache/figuras.json` no detecta el defecto en C2L ni en TLM, y sí en las otras 5 especificaciones con la misma imagen. No es una regresión del código.