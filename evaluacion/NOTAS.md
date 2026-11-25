# Notas · evaluacion

## Referencia en main
(La anota el puesto 4 tras cada integración con `python -m evaluacion.medir datos/corpus --version main-HHMM --anotar`.
Formato: fecha · versión (commit) · sin núcleo: F1 · P · R · cláusula · aciertos/defectos · con núcleo: ídem · fuera de clave · tiempo del grafo.
La que cuenta para la nota es la de **sin núcleo**; objetivo de la organización: F1 ≥ 0,60 y ≥ 80 % de cláusulas.)
- (sin medición real todavía)

## Cuota y latencia de Azure OpenAI
(Paso 3 del puesto 4. Los límites TPM/RPM salen del portal de Azure; la latencia, de `evaluacion/latencia.py`.)
| Despliegue | TPM | RPM | Latencia media (s) | Tokens entrada/salida por llamada | Medido |
| --- | --- | --- | --- | --- | --- |
| chat | | | | | |
| visión | | | | | |

Estimación para los 75 PDF: nº de llamadas × latencia / llamadas en paralelo, limitado por TPM.
| Llamadas en paralelo | Tiempo estimado | ¿Cabe en 30 min? |
| --- | --- | --- |
| 4 | | |
| 8 | | |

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
- `python -m evaluacion.evaluar --sin-nucleo`: P, R, F1 y cláusulas del `puntuar.py` oficial, recall por canal/dificultad/familia, lista de fallos, reparto por origen (qué regla o agente produjo cada acierto y falso positivo) y hallazgos fuera de la clave (sobreajuste).
- `python -m evaluacion.cobertura_extraccion --sin-nucleo`: % de ubicaciones de la clave que aparecen en `salidas/extraccion/requisitos.json` (medida del puesto 1; techo del recall). Objetivo: > 60 % el miércoles, > 85 % el jueves.
- `python -m evaluacion.medir datos/corpus --version <etiqueta> [--anotar]`: grafo + evaluación con y sin núcleo en un comando; nunca mide un CSV viejo.

## Hecho
- 25/11 tarde · `evaluar.py` envuelve el `puntuar.py` oficial (datos/kit/) y lista falsos positivos, no detectados y cláusulas incorrectas con el mismo emparejamiento. Registro en `registro.jsonl`.
- Se quitan el gold de práctica y el gold de ejemplo: la referencia es `clave_desarrollo.csv` (213 defectos en 19 documentos). `fixtures/clave_ejemplo.json` es solo para los tests.
- 25/11 19:15 · Kit comprobado con un CSV de 3 filas (acierto, acierto con cláusula mal, falso positivo): `evaluar` y `puntuar.py` dan lo mismo, con y sin núcleo.
- 25/11 · `cobertura_extraccion.py`, `medir.py`, reparto por origen y vigilancia de sobreajuste en `evaluar.py`.
- 25/11 · `latencia.py` listo (sin medir: la clave de LLM da 401 en todos los endpoints, lo arregla la organización).
- 25/11 · `src/agentes/figuras.py` con visión sustituible y caché; `inventario_figuras.py` y su tabla arriba.

## Pendiente
- Medir la cobertura real en cuanto el puesto 1 genere `salidas/extraccion/requisitos.json`.
- Cuota y latencia (falta `.env` completo y los TPM/RPM del portal).
- Referencia de solo reglas sobre los 9 PDF del nivel 1 (necesita el extractor y que el grafo termine fuera de demo).
- Pedir al puesto 5 una columna `origen` en el CSV (columna extra, el puntuador la ignora) para no depender de `hallazgos.json`.

## Decisiones
- La cobertura de la extracción usa `claves()` del `puntuar.py` oficial: una sola definición de «casar».
