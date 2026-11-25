# Notas · src/agentes

## Hecho
- Esqueleto con modo demo (fixtures/).
- Extractor · paso 1 (puesto 1): cabecera de los PDF → `Documento` (código, versión, fecha, familia, nivel, escaneado).

## Pendiente
- Ver docstrings de cada archivo: plan de la versión real.

## Decisiones
- Extractor · `Documento.fecha` es la **fecha de corte** cuando el documento la declara («Fecha de corte del registro: …»);
  si no, la de la versión actual en el historial, la de aprobación, la de emisión, el fin del periodo o (solo registros)
  la última entrada. `None` solo si no hay ninguna.

## Gotchas
- **PyMuPDF fijado a `pymupdf==2.1`.** `find_tables()` usa el modelo de layout de `pymupdf_layout` (ONNX, ~1,5 s/página)
  si el paquete está instalado. El extractor lo apaga con el interruptor interno `pymupdf._layout_enabled = False`
  (el público es `pymupdf4llm.use_layout(False)`, que no está en requirements) y solo lo enciende en los documentos
  cuyas tablas no tienen bordes (ninguna tabla por líneas y hay pies «Tabla N.»): en el corpus, los 5 del núcleo
  (PDF de LibreOffice). Si se actualiza PyMuPDF, comprobar que el atributo sigue existiendo (`tests/test_extractor.py`).
- `pymupdf_layout` no está en `requirements.txt` (está instalado en el venv del puesto 1). Sin él, las tablas sin bordes
  necesitan otra vía (estrategia `text`): ver el paso 3 del extractor.
- `find_tables().extract()` desordena caracteres en los PDF de LibreOffice ('30\n.' por '3.0'): el texto de cada celda
  se lee con `page.get_text(clip=bbox)`.
