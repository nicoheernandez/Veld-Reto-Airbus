# Puesto 1 · Documentos y extracción

Eres el puesto 1. Lo tuyo es convertir la normativa y el documento a auditar en objetos del contrato.

## Tus archivos
`src/normativa/cargar.py`, `src/normativa/extracto.py`, `src/agentes/extractor.py`, `src/normativa/NOTAS.md`, `fixtures/requisitos_ejemplo.json`, `fixtures/normativa_extracto.xml`, `tests/test_normativa.py`, tests nuevos en `tests/test_extractor.py`.

## Entradas y salidas
- Normativa: XML de las Easy Access Rules → `datos/normativa.json` (lista de `Clausula`, con `parte`). Lo consume el puesto 2 para indexar.
- Documento a auditar (PDF/Word) → lista de `Requisito` (ID literal, texto, tipo, sección, página, figuras). Lo consume el auditor (puesto 2).

## Cómo se comprueba
- `python -m pytest -q tests/test_normativa.py` y tus tests del extractor.
- Criterio: 100 % de los IDs de requisito del documento extraídos (contra el gold del puesto 4).

## Pendiente
- Ver `src/normativa/NOTAS.md` y el docstring de `src/agentes/extractor.py`.

## No es tuyo
`src/esquemas.py` (pide los cambios al puesto 5), el índice de búsqueda (puesto 2).
