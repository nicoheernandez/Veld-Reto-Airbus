"""Figuras y escaneados con modelo de visión (VLM) · puesto 4 (nivel 4 · multimodal).

En la clave de desarrollo los defectos de figura se repiten: el diagrama conecta sistemas
externos directamente a la zona operativa sin DMZ ni cortafuegos; omite un paso que el texto
exige (aprobación del propietario, recuperación, autenticación mutua, «Actuar» del PDCA); o
dibuja un protocolo sin protección. Siempre se contrastan con la prosa o un requisito.

Plan de la versión real:
1. Entrada: imágenes extraídas del PDF (PyMuPDF `get_images`) con su página y el pie
   'Figura N. …' más cercano (para la ubicación 'Figura N (§x)').
2. VLM (despliegue 'vision' de `config.despliegue`) con salida estructurada `FiguraDescrita`:
   tipo (flujo, arquitectura, ciclo, topología), elementos y, en los flujos, la lista
   ordenada de pasos con sus etiquetas literales.
3. Se devuelve como `Requisito` con `origen="figura"`, `tabla="Figura N"`, el texto
   'Pasos: a → b → c' y `referencias` a la sección que la cita.
4. El crítico (puesto 3) compara los pasos de la figura con la prosa de su sección.
Cache en `cache/figuras.json` por sha256 de la imagen (el VLM es lento y caro).
Modo demo: sin figuras (lista vacía) para no depender de Azure.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from src.esquemas import Requisito


class FiguraDescrita(BaseModel):
    figura: str = Field(description="'Figura 1'")
    tipo: str = Field(description="flujo, arquitectura, ciclo, topología…")
    elementos: list[str] = Field(default_factory=list)
    pasos: list[str] = Field(default_factory=list, description="Pasos en orden, con su etiqueta literal")


def describir(rutas_png: list[str], documento: str, demo: bool = False) -> list[Requisito]:
    if demo:
        return []
    raise NotImplementedError("VLM real: se implementa en el hackathon (ver docstring)")
