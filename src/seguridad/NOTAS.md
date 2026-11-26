# src/seguridad · NOTAS (puesto 4, issues 401–403)

Respuesta a «Veld · Riesgos de seguridad para revisar» (Paco, 26/11). **Todo está en main y conectado** (!58, !63,
!64), con 67 tests en `tests/test_seguridad.py` (sin red). Medidas de diseño, no una prueba de intrusión.

## Qué hay y dónde está conectado

| Pieza | Riesgo | Conectada en | Medida |
|---|---|---|---|
| `inyeccion` · detector de inyección para la IA | 2 · instrucciones ocultas para la IA | `salud.evaluar` → motivo ámbar (!63, OK de Hugo) | 75 PDF de desarrollo: **0 avisos**; corpus oculto: **0 motivos** (puesto 5, salud en 14,8 s). CSV y semáforo idénticos sin y con detector. Salud +7–14 s por ejecución. Caza las 9 trampas de sus tests. |
| `csv_seguro` · saneado del CSV | 1 · inyección en el CSV | `escribir_csv` y `escribir_entrega` (!58), así que también `/api/entrega` | CSV entregado del corpus oculto (529 filas, 760f7ebd…) y CSV de desarrollo (467): **0 bytes distintos**. Si recorta una celda (> 4 000 caracteres), deja una línea en el log sin el texto (!64). |
| `registro` · registro de revisión encadenado | 4 · registro falsificable | `revision.guardar` (panel y web) y `quitar` de la web (!58) | `revision.json` y la respuesta de `/api/revision` no cambian. Detecta en su línea una edición, un borrado o un cambio de orden; cerrojo entre programas, con espera máxima de 5 s. |
| `pip-audit` (aparte, no es código) | 3 · PDF malicioso / dependencias | — | 85 paquetes fijados: **sin fallos conocidos** (26/11). |

**Detector.** Busca órdenes a la IA y Unicode oculto en el texto ya extraído (requisitos y OCR, sin coste; en un
escaneado, el OCR es lo único que ve el texto dentro de la imagen) y texto oculto leyendo color, tamaño y posición del
PDF (`salud.INYECCION_LEER_PDF`; con False, coste ~0 pero sin texto oculto). Un verde pasa a ámbar y un rojo sigue
rojo; nunca quita ni añade filas al CSV y nunca lanza. El motivo dice dónde y de qué tipo («posible inyección para la
IA: página 3, texto oculto (del color del fondo)») y **nunca copia el texto encontrado**: lo escribe el atacante y no se
enseña en la web ni llega a la ayuda IA. El detalle completo solo está en el JSON del CLI. Margen en el corpus: letra
mínima 5,25 pt (umbral 2), contraste mínimo 4,03 (umbral 1,25).

**Saneado.** Solo `justificacion` y `evidencia`; documento, ubicacion, tipo y clausula (la clave del puntuador) no se
tocan nunca. Antepone `'` a las celdas que empiezan por `= + - @`, tabulador o retorno de carro (OWASP), quita los
caracteres de control y recorta lo que pase de 4 000 caracteres.

**Registro.** `salidas/revision_registro.jsonl`, de solo añadir: cada línea guarda la huella de la anterior (SHA-256, o
HMAC si hay clave en `VELD_REGISTRO_CLAVE`); deshacer es una línea nueva. Si el registro falla, la decisión se guarda
igual y el fallo queda en el log (solo el tipo de error).

## Comandos

```
python -m src.seguridad.inyeccion datos/corpus                       # → salidas/seguridad/inyeccion.json
python -m src.seguridad.csv_seguro salidas/respuestas.csv            # celdas de riesgo
python -m src.seguridad.csv_seguro --saneado salidas/respuestas.csv  # cuántas cambiaría el saneado (0 = mismos bytes)
python -m src.seguridad.registro verificar salidas/revision_registro.jsonl
```

## Para el pitch

Se puede decir: «Lo calculable no depende de la IA, y lo que la IA dice se comprueba con código. Cada PDF pasa por un
detector de texto oculto y de órdenes dirigidas al modelo: un documento con trampa sale en ámbar y lo revisa una
persona. El CSV sale protegido contra fórmulas, y cada decisión del revisor queda en un registro encadenado donde
cualquier retoque se nota. Dependencias auditadas sin fallos conocidos».
No decir: que Veld «es seguro» o que está «probado contra ataques». Lo honesto: «medidas de diseño; antes de
producción, prueba de intrusión independiente».

## Pendiente (producción, no hoy)

- Registro: clave en `.env` (`VELD_REGISTRO_CLAVE`) y la `huella_final()` anotada en el informe; revisor con usuario
  corporativo (SSO) en vez de un nombre.
- Web (Gonzalo): rechazar en el POST un `Origin` que no sea el propio y añadir la cabecera `Content-Security-Policy`.
- Leer los PDF en un proceso aislado (sin red ni claves, con límites de tamaño y tiempo); en los prompts del auditor,
  marcar el texto del documento como datos; `pip-audit` antes de cada despliegue.
- Demo para el pitch (idea de Paco): generador de un PDF sintético con trampa, fuera de `datos/` y del corpus, que el
  semáforo ponga en ámbar.

## Límites conocidos

- Texto oculto dentro de imágenes de PDF nativos, recortes por trazado, capas opcionales ocultas y texto tapado por
  una imagen: no se miran.
- Las órdenes a la IA son una lista en código (español e inglés): una redactada de otra forma pasa. El texto oculto sí
  salta sin depender de la frase.
- Registro: borrar las ÚLTIMAS líneas solo se ve con la huella final anotada; sin clave, quien conozca el método puede
  recalcular la cadena.
- Aparte, no es de seguridad (para el puesto 3): en `reglas.py`, `_mejor_parametro_prosa` elige entre parámetros
  empatados según el orden de un set, así que la justificación de `valor_prosa` cambia entre ejecuciones (3 filas en
  desarrollo). No cambia el F1; por eso las comparaciones de CSV de estas medidas se hacen con `PYTHONHASHSEED` fijo.
