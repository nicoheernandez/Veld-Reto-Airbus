---
paths:
  - "src/normativa/**"
---
- Los IDs de cláusula siguen el formato de `src/normativa/NOTAS.md` (oficial en IS.*, reglamento en artículos, Part en apéndices). El gold y la trazabilidad dependen de ello.
- `Clausula.parte` solo toma `IS.AR`, `IS.I.OR`, `IS.D.OR`, `2023/203` o `2022/1645`. Es el campo filtrable del índice.
- El XML completo y `datos/normativa.json` no se suben. Los tests usan `fixtures/normativa_extracto.xml`.
- Nada de este módulo llama a Azure en los tests. `indexar.py` se prueba con el cliente sustituido.
