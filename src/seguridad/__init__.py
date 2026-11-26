"""Seguridad de Veld · puesto 4 (issue-401).

Piezas sueltas, sin dependencias del grafo: hoy ningún agente las importa, así que no cambian el CSV ni el F1.
Cada dueño las conecta con una línea cuando quiera (ver docs/memoria.md, apartado de seguridad):

- `inyeccion.escanear_pdf(ruta) -> list[Aviso]`: texto escondido o dirigido a la IA dentro de un PDF
  (prompt injection indirecta). Para el semáforo de salud (puesto 1).
- `csv_seguro.sanear_celda(texto)`: neutraliza fórmulas de hoja de cálculo, caracteres de control y campos
  enormes (inyección de CSV, OWASP). Para `escribir_csv` (puesto 5). `comprobar_csv(ruta)` solo lee.
- `registro.anadir(ruta, evento)` / `registro.verificar(ruta)`: registro de solo añadir, encadenado con SHA-256,
  para las decisiones del revisor (IS.I.OR.245). Para el panel y la web.

Uso desde la terminal:
    python -m src.seguridad.inyeccion datos/corpus
    python -m src.seguridad.csv_seguro salidas/respuestas_entrega.csv
    python -m src.seguridad.registro verificar salidas/revision_historial.jsonl
"""
