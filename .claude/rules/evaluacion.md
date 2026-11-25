---
paths:
  - "evaluacion/**"
  - "fixtures/gold_*"
---
- La métrica es la que puntúa el jurado: no cambies cómo se calcula F1 o enlazado sin una línea en `docs/decisiones.md`.
- El gold real no se modifica a mano para que cuadre: si su formato cambia, se adapta `cargar_gold`.
- Tras medir `main`, anota la referencia en `evaluacion/NOTAS.md` (fecha, versión, F1, precisión, recall, enlazado).
