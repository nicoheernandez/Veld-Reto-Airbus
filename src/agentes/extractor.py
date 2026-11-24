"""Agente Extractor · puesto 1.

Lee el documento a auditar (texto, tablas y figuras) y devuelve la lista de
`Requisito` con su ID literal, texto, tipo, sección y página.

Plan de la versión real (se programa en el hackathon):
1. Lectura de documentos de Azure (o PyMuPDF como respaldo) → texto por página y tablas.
2. Localizar los requisitos por su patrón de ID (REQ-xxx u otro) y su texto completo.
3. LLM (Azure OpenAI) solo para clasificar el tipo y separar requisitos compuestos;
   salida validada con `Requisito`.
4. Figuras: modelo con visión → descripción en `Requisito.figuras`.
Criterio de éxito: 100 % de los IDs del documento extraídos (test contra el gold).
"""

from __future__ import annotations

from src.agentes.comun import cargar_fixture
from src.esquemas import Requisito


def extraer(ruta_documento: str | None, demo: bool = False) -> list[Requisito]:
    if demo:
        return cargar_fixture("requisitos_ejemplo", Requisito)
    raise NotImplementedError("Extractor real: se implementa en el hackathon (ver docstring)")


def nodo(estado: dict) -> dict:
    requisitos = extraer(estado.get("documento"), demo=estado.get("demo", False))
    return {"requisitos": requisitos}
