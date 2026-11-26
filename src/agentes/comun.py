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


# ---------------------------------------------------------------- Celdas dudosas del OCR (puesto 1, issue-16)


def valor_fiable(requisito, columna: str) -> str | None:
    """Valor de la celda `columna` de una fila de tabla, o None si falta o el extractor la marcó como dudosa
    (`Requisito.celdas_dudosas`, solo en escaneados). Con None la regla no compara: ni falso positivo ni «vacía»."""
    if columna in (getattr(requisito, "celdas_dudosas", None) or {}):
        return None
    return requisito.columnas.get(columna)


def celda_dudosa_citada(hallazgo, requisitos) -> str | None:
    """Si un hallazgo de una regla se apoya en una celda dudosa, «<doc> <fila> [<columna>]: <motivo>»; si no, None.

    Se apoya si (a) en la fila del propio hallazgo, la evidencia (citas, justificación y fragmento) nombra la columna
    dudosa o trae su valor; o (b) en una fila de otro registro (cruces), la evidencia trae el valor dudoso entero
    (de 6 caracteres o más y como palabra entera: «C2L-SEC-» no casa con «C2L-SEC-087») y nombra ese documento. Es la red de seguridad para las reglas
    que no leen con `valor_fiable`."""
    texto = " ".join([hallazgo.justificacion or "", hallazgo.texto_resaltado or "",
                      *(c.texto_literal or "" for c in hallazgo.citas)])
    propios = set(hallazgo.requisito_ids or [])
    for r in requisitos:
        dudosas = getattr(r, "celdas_dudosas", None)
        if not dudosas:
            continue
        propia = r.documento == hallazgo.documento and r.id in propios
        for col, motivo in dudosas.items():
            valor = (r.columnas.get(col) or "").strip()
            citado = bool(valor) and _re.search(rf"(?<![\w-]){_re.escape(valor)}(?![\w-])", texto) is not None
            if propia:
                apoyo = f"{col}:" in texto or f"({col})" in texto or (len(valor) >= 2 and citado)
            else:
                apoyo = len(valor) >= 6 and citado and bool(r.documento) and r.documento in texto
            if apoyo:
                return f"{r.documento} {r.id} [{col}]: {motivo}"
    return None


def apartar_celdas_dudosas(hallazgos: list, requisitos) -> list:
    """Los hallazgos «No cumple» que se apoyan en una celda dudosa (`celda_dudosa_citada`) pasan a «Requiere
    revisión» (siguen en el panel, no en el CSV), con el motivo en la traza. Sin celdas dudosas no cambia nada."""
    from src.esquemas import Veredicto

    con_dudas = [r for r in requisitos if getattr(r, "celdas_dudosas", None)]
    if not con_dudas:
        return hallazgos
    out = []
    for h in hallazgos:
        if h.veredicto == Veredicto.NO_CUMPLE and (motivo := celda_dudosa_citada(h, con_dudas)):
            h = h.model_copy(update={"veredicto": Veredicto.REVISAR,
                                     "traza": [*h.traza, f"celda dudosa del OCR: {motivo}"]})
        out.append(h)
    return out
