# Puesto 1 · Documentos y extracción (texto, tablas y figuras)

Eres el puesto 1. Lo tuyo es convertir la normativa y los **5 documentos del reto** en objetos del contrato, sin perder nada de lo que hay en tablas y figuras.

## Por qué importa
20 de los 41 defectos están en tablas (15) o figuras (5). Si el extractor solo lee prosa, el equipo pierde la mitad de la nota.

## Tus archivos
`src/normativa/cargar.py`, `src/normativa/extracto.py`, `src/agentes/extractor.py`, `src/agentes/figuras.py` (nuevo, VLM), `src/normativa/NOTAS.md`, `fixtures/requisitos_ejemplo.json`, `fixtures/normativa_extracto.xml`, `tests/test_normativa.py`, tests nuevos en `tests/test_extractor.py` y `tests/test_figuras.py`.

## Entradas y salidas
- Normativa (hecho): XML de las Easy Access Rules → `datos/normativa.json` (lista de `Clausula`, con `parte`). Lo consume el puesto 2.
- Documentos: `datos/documentos/Doc_1..5` (usa el **.md**; respaldo .docx) → lista de `Requisito` con `documento`, `origen` (texto/tabla/figura), `tabla`, `clausula_declarada` y `referencias`.
  - Prosa: SRS por ID `SEC-REQ-nnn`; política y procedimiento (sin IDs) por sección: `ISMS-POL-NIMBUS §11`.
  - Tablas: **una fila = un Requisito**, texto `cabecera: valor · …`. ID = 1.ª columna si es un ID (`SEC-REQ-051`, `P-03`, `INC-2026-003`, `RSK-03`); si no, `<código> §<sección> Tabla N <1.ª celda>`. Ignora control de versiones, definiciones y referencias.
  - Figuras: `figuras.describir()` con el VLM → `Requisito` de origen `figura` con los pasos en orden (el crítico los compara con la prosa).
- Plan detallado en los docstrings de `extractor.py` y `figuras.py`. Convención de IDs en `docs/decisiones.md`.

## Orden recomendado
1. Prosa + tablas del .md (lo más rentable). 2. Figuras con VLM y cache. 3. Remisiones (`referencias`).

## Cómo se comprueba
- `python -m pytest -q tests/test_normativa.py tests/test_extractor.py`.
- Criterio: el 100 % de los `requisito_id` de `evaluacion/gold_practica.json` aparecen en tu salida (pídele al puesto 4 el script).

## No es tuyo
`src/esquemas.py` (pide los cambios al puesto 5), el índice de búsqueda (puesto 2), comparar figura con prosa (puesto 3).
