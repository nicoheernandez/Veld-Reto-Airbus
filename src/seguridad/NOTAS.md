# src/seguridad · NOTAS (puesto 4, issue-401)

Respuesta a «Veld · Riesgos de seguridad para revisar» (Paco, 26/11). Tres piezas sueltas con sus tests
(`tests/test_seguridad.py`, 43 tests, sin red). **Hoy ningún agente las importa:** el CSV y el F1 no cambian.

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
python -m src.seguridad.registro verificar salidas/revision_historial.jsonl
```

## Issues para conectarlo (una línea cada uno, cuando su dueño quiera)

**Puesto 1 (Hugo) · salud.** En `src/agentes/salud.py`, por cada PDF:
`avisos = [a for a in escanear_pdf(ruta) if a.severidad in ("alta", "media")]`; si hay alguno → ámbar con motivo
`avisos[0].resumen()`. Nunca quita filas: el documento va a revisión humana. Coste: ~0,2 s por PDF.

**Puesto 5 (Paco) · CSV.** En `src/informe/__init__.py`, `escribir_csv` y `escribir_entrega`: escribir
`sanear_fila(fila)` en vez de la fila tal cual. Medir con `python -m evaluacion.evaluar --sin-nucleo` (en el CSV
actual no cambia nada). A quien integre Veld: cargar el CSV con consultas parametrizadas.

**Puestos 5 y Gonzalo · registro.** Al guardar una decisión (Streamlit y `web/servidor.py`):
`anadir(carpeta / "revision_historial.jsonl", {"accion": "decidir", "clave": k, **decision.model_dump(mode="json")})`;
al deshacer, `{"accion": "deshacer", "clave": k, "revisor": ...}`. `revision.json` sigue igual. Clave en `.env`
(`VELD_REGISTRO_CLAVE`) y la `huella_final()` anotada en el informe.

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
  puede recalcular la cadena; el revisor sigue siendo un nombre (en producción, SSO). El cerrojo es por proceso:
  dos programas que escriben a la vez (Streamlit y la web) necesitarían un bloqueo de archivo.
