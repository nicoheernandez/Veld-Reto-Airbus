---
name: empezar
description: Empieza una tarea a partir de una issue de GitLab. Crea la rama, lee el contexto del módulo y propone un plan antes de tocar código.
disable-model-invocation: true
---
Argumento: número de issue (p. ej. `/empezar 12`).

1. Lee la issue con `glab issue view <n>`. Si `glab` no está instalado, pide al usuario que pegue el texto de la issue.
2. Asegúrate de estar en `main` actualizado (`git pull`) y crea la rama `issue-<n>`.
3. Lee tu ficha de puesto (`CLAUDE.local.md`; si no existe, pregunta el puesto), el `NOTAS.md` de la carpeta afectada, `docs/decisiones.md` y la parte de `src/esquemas.py` que use la tarea.
4. Propón un plan corto: archivos que tocarás, cómo se comprobará que funciona (test o `/evaluar`) y qué queda fuera. Espera la confirmación del usuario antes de escribir código.
