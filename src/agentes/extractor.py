"""Agente Extractor · puesto 1.

Lee los PDF del corpus y devuelve `Documento` (cabecera) y `Requisito` (unidades auditables)
con la **ubicación exacta** que pide el CSV. Sin ubicación exacta no hay acierto posible.

Corpus (25/11 tarde): 75 PDF (unas 570 páginas) en 11 familias (`00_nucleo` … `10_cumplimiento_normativo`),
algunos escaneados. Solo hay PDF (ya no hay .md ni .docx).

Plan de la versión real:
1. Cabecera → `Documento`: código ('SRS-SEC-C2L'), versión, fecha, familia (carpeta) y si es escaneado
   (sin capa de texto → OCR con Document Intelligence 'prebuilt-layout').
2. LISTA-DOC → marcar `Documento.vigente` y la versión en vigor de cada código (las referencias a
   versiones sustituidas son 'Trazabilidad incorrecta').
3. STD-SEC-001 → `Clausula` (tipo estandar) por apartado y `Parametro` por cada valor numérico
   (plazos, longitudes, periodos). Es la referencia de casi todos los defectos 'cruzado'.
4. Prosa: un `Requisito` por ID (patrones tipo `XXX-SEC-nnn`, `SEC-REQ-nnn`, `REQ-SUP-nn`, `DIR-nn`) con
   `ubicacion` = 'C2L-SEC-025 (§6.4)' y `clausula_declarada`; documentos sin IDs → uno por apartado ('§13').
5. Tablas (PyMuPDF `find_tables` o Document Intelligence): **una fila = un Requisito**, `columnas`
   = {cabecera: valor}, `ubicacion` = 'Tabla N (§x), <ID de fila>' (P-03, VUL-2026-071, cuenta u1005,
   R-17, RSK-C2L-01, H-01-07…). Las tablas que continúan en otra página se unen.
6. Figuras: `figuras.describir()` → `Requisito` con `canal="figura"`, ubicación 'Figura N (§x)'.
7. Remisiones a otros IDs o documentos → `referencias`.
Criterio de éxito: todas las ubicaciones de `clave_desarrollo.csv` aparecen en la extracción
(script del puesto 4).
"""


from __future__ import annotations

from src.agentes.comun import cargar_fixture
from src.esquemas import Requisito


def extraer(rutas: list[str] | str | None, demo: bool = False) -> list[Requisito]:
    """Extrae los requisitos de uno o varios documentos (los 5 del reto se auditan juntos)."""
    if demo:
        return cargar_fixture("requisitos_ejemplo", Requisito)
    raise NotImplementedError("Extractor real: se implementa en el hackathon (ver docstring)")


def nodo(estado: dict) -> dict:
    rutas = estado.get("documentos") or estado.get("documento")
    requisitos = extraer(rutas, demo=estado.get("demo", False))
    return {"requisitos": requisitos}
