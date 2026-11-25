"""Agente Extractor · puesto 1.

Lee los documentos a auditar (texto, tablas y figuras) y devuelve la lista de
`Requisito` con su ID, texto, tipo, sección, página, documento y origen.

Dataset oficial (25/11): 5 documentos de tipos distintos, cada uno en .md, .docx y .pdf,
con las figuras sueltas en png. 20 de los 41 defectos están en tablas (15) o figuras (5):
un extractor solo de prosa pierde la mitad de la nota.

Plan de la versión real:
1. Fuente: el **.md** (tablas ya en Markdown, figuras como png enlazados). Respaldo: .docx
   (python-docx o Document Intelligence). El .pdf solo si falla lo anterior.
2. Código del documento de su cabecera ('Documento | SRS-SEC-NIMBUS-GCS') → `Requisito.documento`.
3. Prosa: requisitos por patrón de ID (`SEC-REQ-\\d{3}`) con su texto completo, y la
   cláusula que declaran ('Tipo: … · IS.I.OR.210 · Verif.: …') → `clausula_declarada`.
   Documentos sin IDs (política, procedimiento): una unidad por sección numerada con ID
   '<código doc> §<n>' (convención en docs/decisiones.md).
4. Tablas: **una fila = un Requisito** con `origen="tabla"`, `tabla="Tabla N"` y el texto
   'cabecera: valor · …' (para que el auditor vea las celdas vacías o '—'). ID = la 1.ª
   columna si es un ID (SEC-REQ-051, P-03, INC-2026-003, RSK-03, AMN-01); si no,
   '<código doc> §<sección> Tabla N <1.ª celda>'. Las tablas de control de versiones,
   definiciones y referencias se ignoran (relleno).
5. Figuras: `figuras.describir()` (VLM) → `Requisito` con `origen="figura"` (pasos, flujos,
   zonas) y también la descripción en `figuras` del requisito o sección que la cita.
6. Remisiones ('ver SEC-REQ-025', 'Tabla 3 de la política ISMS-POL-NIMBUS') → `referencias`.
7. LLM solo para clasificar el tipo y separar requisitos compuestos; salida validada con `Requisito`.
Criterio de éxito: 100 % de los IDs y filas del gold de práctica extraídos (test contra el gold).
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
