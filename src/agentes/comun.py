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
