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

## Herramientas
- `python -m evaluacion.evaluar --sin-nucleo`: P, R, F1 y cláusulas del `puntuar.py` oficial, recall por canal/dificultad/familia, lista de fallos, reparto por origen (qué regla o agente produjo cada acierto y falso positivo) y hallazgos fuera de la clave (sobreajuste).
- `python -m evaluacion.cobertura_extraccion --sin-nucleo`: % de ubicaciones de la clave que aparecen en `salidas/extraccion/requisitos.json` (medida del puesto 1; techo del recall). Objetivo: > 60 % el miércoles, > 85 % el jueves.
- `python -m evaluacion.medir datos/corpus --version <etiqueta> [--anotar]`: grafo + evaluación con y sin núcleo en un comando; nunca mide un CSV viejo.

## Hecho
- 25/11 tarde · `evaluar.py` envuelve el `puntuar.py` oficial (datos/kit/) y lista falsos positivos, no detectados y cláusulas incorrectas con el mismo emparejamiento. Registro en `registro.jsonl`.
- Se quitan el gold de práctica y el gold de ejemplo: la referencia es `clave_desarrollo.csv` (213 defectos en 19 documentos). `fixtures/clave_ejemplo.json` es solo para los tests.
- 25/11 19:15 · Kit comprobado con un CSV de 3 filas (acierto, acierto con cláusula mal, falso positivo): `evaluar` y `puntuar.py` dan lo mismo, con y sin núcleo.
- 25/11 · `cobertura_extraccion.py`, `medir.py`, reparto por origen y vigilancia de sobreajuste en `evaluar.py`.

## Pendiente
- Medir la cobertura real en cuanto el puesto 1 genere `salidas/extraccion/requisitos.json`.
- Cuota y latencia (falta `.env` completo y los TPM/RPM del portal).
- Referencia de solo reglas sobre los 9 PDF del nivel 1 (necesita el extractor y que el grafo termine fuera de demo).
- Pedir al puesto 5 una columna `origen` en el CSV (columna extra, el puntuador la ignora) para no depender de `hallazgos.json`.

## Decisiones
- La cobertura de la extracción usa `claves()` del `puntuar.py` oficial: una sola definición de «casar».
