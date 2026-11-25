# Puesto 1 · Lectura de documentos (niveles 1 y 2)

Eres el puesto 1. Lo tuyo es convertir los 75 PDF en objetos del contrato **con la ubicación exacta**: sin ubicación exacta, un hallazgo no se puede emparejar con la clave y no puntúa.

## Tus archivos
`src/agentes/extractor.py`, `src/normativa/` (cargar, extracto y lo nuevo de STD-SEC-001 y LISTA-DOC), `src/normativa/NOTAS.md`, `fixtures/requisitos_ejemplo.json`, `fixtures/documentos_ejemplo.json`, `fixtures/parametros_ejemplo.json`, `fixtures/normativa_extracto.xml`, `tests/test_normativa.py`, tests nuevos en `tests/test_extractor.py`.

## Entradas y salidas
- `datos/corpus/` (75 PDF, 11 familias; algunos escaneados) → `Documento` (código, versión, fecha, familia, vigente, escaneado) y `Requisito` (id, texto, `ubicacion`, `canal`, `tabla`, `columnas`, `clausula_declarada`, `referencias`).
- **Tablas: una fila = un Requisito** con `columnas` {cabecera: valor}. De ahí comen las reglas del puesto 3.
- **STD-SEC-001** → `Clausula` (tipo estandar) por apartado + `Parametro` por cada valor (revocación 24 h, parcheo 7/30/90 días, retención 5 años…). Lo usan el 2 y el 3.
- **LISTA-DOC** → `Documento.vigente` y versión en vigor de cada código.
- Normativa Part-IS (hecho): `datos/normativa.json`.
- Plan detallado en el docstring de `extractor.py`. Los escaneados: texto con OCR aquí; las figuras, el puesto 4.

## Orden recomendado
1. Los 9 PDF del nivel 1 (STD-SEC-001, LISTA-DOC, SRS C2L y MPS, núcleo). 2. Tablas multipágina. 3. Resto del corpus y escaneados.

## Pendiente (apuntado por el puesto 5, 25/11 noche)
- **Capturar el error por PDF dentro del extractor.** Un PDF dañado, vacío o con contraseña hace fallar `_documentos()`, y con él `extraer()`, `documentos()` y `parametros()` de todo el lote. El grafo ya lo salva (`extraer_lote` en `src/grafo.py`: busca cuál falla uno a uno y repite sin él), pero lo suyo es que el extractor se lo salte con un aviso.

## Cómo se comprueba
- `python -m pytest -q tests/test_normativa.py tests/test_extractor.py`.
- Criterio: todas las ubicaciones de `clave_desarrollo.csv` aparecen en tu extracción (script del puesto 4).

## No es tuyo
`src/esquemas.py` (pide cambios al puesto 5), el índice (puesto 2), las reglas (puesto 3), las figuras (puesto 4).
