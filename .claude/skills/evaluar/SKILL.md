---
name: evaluar
description: Mide la calidad de la auditoría contra el gold (F1, precisión, recall, % de hallazgos bien enlazados) y lista los fallos concretos. Úsalo tras cualquier cambio en agentes, prompts o búsqueda.
---
1. Genera hallazgos nuevos: `python -m src.grafo <documento>` (o `--demo` si aún no hay Azure). Salen en `salidas/hallazgos.json`.
2. Ejecuta `python -m evaluacion.evaluar --pred salidas/hallazgos.json --gold <gold> --version <etiqueta>`. El gold real está en `datos/`; si no, usa `fixtures/gold_ejemplo.json`.
3. Informa al usuario de: F1, precisión, recall y enlazado correcto, y la diferencia con la referencia de `main` en `evaluacion/NOTAS.md` (y con tu medición anterior de `evaluacion/registro.jsonl`).
4. Para cada falso positivo, no detectado o mal enlazado, explica en una línea la causa probable (extracción, búsqueda, juicio del auditor o crítico) para convertirlo en issue.
