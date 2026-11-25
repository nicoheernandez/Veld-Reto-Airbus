"""Utilidades compartidas por los agentes."""

from __future__ import annotations

import json
from typing import TypeVar

from pydantic import BaseModel, TypeAdapter

from src.config import FIXTURES

T = TypeVar("T", bound=BaseModel)


def cargar_fixture(nombre: str, modelo: type[T]) -> list[T]:
    """Carga fixtures/<nombre>.json validándolo contra el esquema."""
    datos = json.loads((FIXTURES / f"{nombre}.json").read_text(encoding="utf-8"))
    return TypeAdapter(list[modelo]).validate_python(datos)


# ---------------------------------------------------------------- IDs (dataset oficial, 25/11)
import re as _re

_PUNTO = _re.compile(r"IS\.(?:I\.OR|D\.OR|AR)\.\d+")


def punto_norma(clausula_id: str | None) -> str | None:
    """Punto de la norma al que se reduce un ID: 'AMC1 IS.I.OR.245(a)' → 'IS.I.OR.245'. Es lo que puntúa el jurado."""
    if not clausula_id:
        return None
    m = _PUNTO.search(clausula_id.replace(" ", "").upper())
    return m.group(0) if m else None


def normalizar_id(requisito_id: str) -> str:
    """Compara IDs sin depender de mayúsculas, espacios ni guiones raros: ' sec-req-025 ' → 'SEC-REQ-025'."""
    return _re.sub(r"\s+", " ", requisito_id.replace("–", "-").replace("—", "-")).strip().upper()
