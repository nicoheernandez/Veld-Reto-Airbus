"""Seguridad de Veld · puesto 4 (issues 401–403).

Tres piezas, todas conectadas en main (estado y medidas en src/seguridad/NOTAS.md):

- `inyeccion.escanear_pdf(ruta) -> list[Aviso]`: texto escondido o dirigido a la IA dentro de un PDF
  (prompt injection indirecta). Lo usa el semáforo de salud (`salud.evaluar`).
- `csv_seguro.sanear_celda(texto)`: neutraliza fórmulas de hoja de cálculo, caracteres de control y campos
  enormes (inyección de CSV, OWASP). Lo usan `escribir_csv` y `escribir_entrega`. `comprobar_csv` solo lee.
- `registro.anadir(ruta, evento)` / `registro.verificar(ruta)`: registro de solo añadir, encadenado con SHA-256,
  para las decisiones del revisor (IS.I.OR.245). Lo usan `revision.guardar` y `quitar` de la web.

Uso desde la terminal:
    python -m src.seguridad.inyeccion datos/corpus
    python -m src.seguridad.csv_seguro salidas/respuestas_entrega.csv
    python -m src.seguridad.registro verificar salidas/revision_registro.jsonl
"""
