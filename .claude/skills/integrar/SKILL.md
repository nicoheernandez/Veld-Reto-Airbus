---
name: integrar
description: Comprobación del coordinador antes de aceptar merge requests en main y antes de cada hito.
disable-model-invocation: true
---
1. `git fetch` y lista los merge requests abiertos (`glab mr list`).
2. Para cada uno, en orden de llegada: comprueba que los tests pasan en su rama y que no baja el F1 (última línea de su descripción). Si cambia `src/esquemas.py`, avisa al equipo antes de aceptarlo.
3. Tras integrar, en `main`: `python -m pytest -q`, `python -m src.grafo --demo` y, si hay Azure, una auditoría real + `/evaluar --version main-<hora>`, y anota la nueva referencia en `evaluacion/NOTAS.md`.
4. Resume para el canal del equipo: qué entró, métricas actuales frente al hito y qué queda bloqueado.
