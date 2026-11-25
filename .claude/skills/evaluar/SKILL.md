---
name: evaluar
description: Mide la auditoría con el puntuador oficial (precisión, recall, F1, cláusula correcta) contra la clave de desarrollo y lista los fallos concretos. Úsalo tras cualquier cambio en agentes, prompts, reglas o búsqueda.
---
1. Comprueba que existen `datos/kit/puntuar.py` y `datos/kit/clave_desarrollo.csv` (kit de desarrollo del Drive; no se suben). Si faltan, pídelos al usuario.
2. Genera respuestas: `python -m src.grafo datos/corpus` (o `--demo` si aún no hay Azure). Salen en `salidas/respuestas.csv`.
3. Ejecuta `python -m evaluacion.evaluar --sin-nucleo --version <etiqueta>` (y sin `--sin-nucleo` si interesa el núcleo).
4. Informa de F1, precisión, recall, % de cláusula correcta y el recall por canal, dificultad y familia, y la diferencia con la referencia de `main` en `evaluacion/NOTAS.md`.
5. Para cada falso positivo, no detectado o cláusula incorrecta, explica en una línea la causa probable (extracción/ubicación, regla, auditor, crítico o visión) para convertirlo en issue. Nunca ajustes el código a un documento concreto: la nota final usa otro corpus.
