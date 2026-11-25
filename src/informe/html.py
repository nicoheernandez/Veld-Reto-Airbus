"""Evidencia en HTML para el panel y el informe · puesto 5."""

from __future__ import annotations

import re
from collections.abc import Iterable
from html import escape

from src.esquemas import Hallazgo, TipoClausula

_CLASES = {**dict.fromkeys("-‐‑‒–—―−", "[-‐-―−]"), **dict.fromkeys("'‘’´`", "['‘’´`]"),
           **dict.fromkeys('"“”«»', '["“”«»]')}  # tipografía que cambia entre el PDF y lo que escribe el LLM


def _tramos(texto: str, fragmento: str) -> list[tuple[int, int]]:
    """Dónde aparece un fragmento, sin depender de mayúsculas, espacios, guiones ni comillas."""
    palabras = fragmento.split()
    if len("".join(palabras)) < 2:  # marcar un carácter suelto no ayuda a nadie
        return []
    patron = r"\s+".join("".join(_CLASES.get(c) or re.escape(c) for c in p) for p in palabras)
    # Si empieza o acaba en letra o cifra, va suelto: «30 días» no está en «130 días»
    patron = (r"(?<!\w)" if palabras[0][0].isalnum() else "") + patron + (r"(?!\w)" if palabras[-1][-1].isalnum() else "")
    return [m.span() for m in re.finditer(patron, texto, re.IGNORECASE)]


def resaltar(texto: str, fragmentos: Iterable[str]) -> str:
    """HTML del texto, escapado y con los fragmentos dentro de <mark>.

    Una cita de varias celdas («a · b») que no está seguida en el texto se marca celda a celda.
    """
    tramos = []
    for f in fragmentos:
        tramos += _tramos(texto, f) or [t for parte in f.split(" · ") for t in _tramos(texto, parte)]
    salida, fin = [], 0
    for a, b in sorted(tramos):
        if b <= fin:
            continue
        a = max(a, fin)  # tramos que se pisan: se marca lo que queda
        salida += [escape(texto[fin:a]), "<mark>", escape(texto[a:b]), "</mark>"]
        fin = b
    return "".join([*salida, escape(texto[fin:])])


def fragmentos(h: Hallazgo) -> list[str]:
    """Lo que hay que resaltar del documento: el texto que incumple y las citas del propio documento."""
    return [f for f in (h.texto_resaltado, *(c.texto_literal for c in h.citas if c.tipo == TipoClausula.DOCUMENTO)) if f]
