# src/seguridad · NOTAS (puesto 4, issue-401)

Respuesta a «Veld · Riesgos de seguridad para revisar» (Paco, 26/11). Tres piezas con sus tests
(`tests/test_seguridad.py`, 57 tests, sin red).

**Conectado (MR de issue-401, con el OK de Paco y Gonzalo):**
- `src/informe/__init__.py`: `escribir_csv` y `escribir_entrega` sanean SOLO `justificacion` y `evidencia`;
  documento, ubicacion, tipo y clausula (la clave del puntuador) no se tocan nunca. Prueba: 0 bytes distintos al
  reescribir saneados el `respuestas.csv` de desarrollo (467 filas) y el CSV ENTREGADO del corpus oculto (529 filas,
  SHA-256 760f7ebd…, comprobado en solo lectura por el puesto 5): columnas de la clave intactas y ninguna celda que
  empiece por = + - @; CSV de `--demo` con la misma huella.
- `src/informe/revision.py` `guardar()` y `web/servidor.py` `quitar()`: anotan «decidir» / «deshacer» en
  `salidas/revision_registro.jsonl`, dentro de un try (nunca rompen la decisión). `revision.json` sale idéntico con y
  sin registro y la respuesta de `/api/revision` no cambia (tests).
- Pendiente: `/api/entrega` (Paco, en web-datos, con `sanear_fila`) y el detector en el semáforo (MR aparte con
  Hugo, después de la integración de las 22:00).

**Detector en el semáforo (issue-402, MR aparte con el OK de Hugo):** `salud.evaluar` llama a `_inyeccion()` tras
cada documento: los avisos van a `motivos` («posible inyección para la IA: …») y un verde pasa a ámbar (un rojo sigue
rojo), dentro de un try. Busca órdenes a la IA y Unicode oculto en el texto ya extraído (requisitos de la caché o del
grafo, y el OCR de los escaneados, que es lo único que ve el texto dentro de la imagen) y, con
`INYECCION_LEER_PDF = True`, el texto oculto en el PDF (color, tamaño, posición, que la caché no guarda). Medido con el
grafo solo de reglas (`--sin-auditor --sin-figuras`, sin Azure) sobre los 75 PDF, sin y con detector: CSV y entrega
idénticos byte a byte, semáforo idéntico (74 verdes, 1 ámbar previo), 0 avisos de inyección; salud 0,4 s → 13,6 s.
Con `INYECCION_LEER_PDF = False`, coste ~0 pero sin texto oculto. El motivo dice dónde y de qué tipo («posible inyección para la IA:
página 3, texto oculto (del color del fondo)») y nunca copia el texto encontrado: lo escribe el atacante y no se
enseña en la web ni llega a la ayuda IA (revisión de Gonzalo). El texto completo solo está en el JSON del CLI.

## Estado (26/11, medido)

| Pieza | Riesgo | Medida |
|---|---|---|
| `inyeccion.escanear_pdf(ruta)` | 2 · instrucciones ocultas para la IA | 75 PDF: **0 avisos, 13 s**. Las 9 trampas de los tests (blanco sobre blanco, render invisible, < 2 pt, fuera de página, tapado, Unicode oculto, orden visible, metadatos, notas) se detectan. Margen en el corpus: letra mínima 5,25 pt (umbral 2), contraste mínimo 4,03 (umbral 1,25). |
| `csv_seguro.sanear_celda(v)` / `comprobar_csv(ruta)` | 1 · inyección en el CSV | `salidas/respuestas.csv` (467 filas): 0 celdas de riesgo; saneado → **idéntico byte a byte**. Celda más larga: 440 caracteres (límite 4 000). |
| `registro.anadir / verificar / decisiones_vigentes` | 4 · registro falsificable | Detecta en su línea una edición, un borrado o un cambio de orden; con clave (HMAC), también una huella recalculada a mano. 20 escrituras a la vez: la cadena sigue íntegra. |
| `pip-audit` (aparte, no es código) | 3 · PDF malicioso / dependencias | 85 paquetes fijados del `.venv`: **sin fallos conocidos** (pip-audit 2.10.1, 26/11). |

Comandos:
```
python -m src.seguridad.inyeccion datos/corpus          # → salidas/seguridad/inyeccion.json
python -m src.seguridad.csv_seguro salidas/respuestas.csv
python -m src.seguridad.registro verificar salidas/revision_registro.jsonl
```

## Issues para conectarlo (una línea cada uno, cuando su dueño quiera)

**Puesto 1 (Hugo) · salud (MR aparte, tras las 22:00).** En `evaluar()`, `motivos_salud(p)` → motivos ámbar (nunca
cambia un rojo), dentro de un try. Hugo pide reutilizar lo ya extraído: las frases y el Unicode oculto salen del texto
del extractor sin coste; color, opacidad y posición no están en la caché, así que el texto oculto necesita una lectura
ligera (~0,2 s por PDF, 13 s los 75). Tests: PDF con inyección → ámbar; limpio → sin cambio.

**Puesto 5 (Paco) · `/api/entrega`.** Al escribir `respuestas_revisado.csv` y `respuestas_entrega_revisado.csv`,
pasar cada fila por `sanear_fila(fila)` (solo toca `justificacion` y `evidencia`). A quien integre Veld: cargar el CSV
con consultas parametrizadas.

**Registro (hecho).** Siguiente paso de producción: clave en `.env` (`VELD_REGISTRO_CLAVE`) y la `huella_final()`
anotada en el informe; verificar con `python -m src.seguridad.registro verificar salidas/revision_registro.jsonl`.

**Gonzalo · web (cuando esté en main).** En el POST, rechazar un `Origin` que no sea el propio (otra página abierta
en el navegador podría registrar decisiones en `localhost`) y añadir la cabecera `Content-Security-Policy`.

## Para el pitch

Se puede decir: «Lo calculable no depende de la IA, y lo que la IA dice se comprueba con código. Un detector
busca en cada PDF texto oculto u órdenes dirigidas al modelo; el CSV sale protegido contra fórmulas; cada decisión
del revisor queda en un registro encadenado en el que cualquier retoque se nota. Dependencias auditadas sin fallos
conocidos».
Sin conectar todavía: decir «está preparado y probado; se conecta en producción».
No decir: que Veld «es seguro» o que está «probado contra ataques». Lo honesto: «medidas de diseño; antes de
producción, prueba de intrusión independiente».

## Límites conocidos

- Texto oculto dentro de imágenes escaneadas (eso es OCR), recortes por trazado, capas opcionales ocultas y texto
  tapado por una imagen: no se miran.
- Las frases dirigidas a la IA son una lista en código (español e inglés): una orden redactada de otra forma
  pasa. El texto oculto sí salta sin depender de la frase.
- Registro: borrar las ÚLTIMAS líneas solo se ve con la huella final anotada; sin clave, quien conozca el método
  puede recalcular la cadena; el revisor sigue siendo un nombre (en producción, SSO). El cerrojo vale entre hilos
  y entre programas (archivo `.lock` atómico, Windows y Mac), con espera máxima de 5 s y retirada de cerrojos
  huérfanos de más de 30 s.
