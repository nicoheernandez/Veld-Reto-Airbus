---
name: terminar
description: Cierra una tarea. Tests, evaluación, revisión independiente, notas y merge request a main.
disable-model-invocation: true
---
1. Ejecuta `python -m pytest -q`. Si falla, arréglalo antes de seguir.
2. Si la tarea toca agentes, prompts o búsqueda: ejecuta `/evaluar` y compara con la referencia de `main` en `evaluacion/NOTAS.md`. Si el F1 o el enlazado correcto bajan, para y avisa al usuario con los números.
3. Pide al subagente `revisor` que revise el diff frente a la issue. Corrige lo que afecte a la corrección.
4. Actualiza el `NOTAS.md` de la carpeta (hecho, pendiente, decisiones). Si se tomó una decisión de equipo, añade una línea a `docs/decisiones.md`.
5. Actualiza la rama con `git fetch && git merge origin/main` y repite los tests si entró algo.
6. Commit con mensaje claro (`issue-<n>: qué cambia`), `git push -u origin issue-<n>` y abre el merge request con `glab mr create --fill --target-branch main` (o indica al usuario cómo hacerlo en la web de GitLab). Incluye en la descripción las métricas antes y después.
