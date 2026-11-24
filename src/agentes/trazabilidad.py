"""Agente de Trazabilidad · puesto 3.

Valida que cada hallazgo apunta a una cláusula que existe, que la cita literal
está de verdad en esa cláusula, y calcula qué cláusulas de la norma no cubre
ningún requisito (cobertura).

La verificación de citas es código determinista: no se fía del LLM.
"""

from __future__ import annotations

import re
import unicodedata

from src.agentes.comun import cargar_fixture
from src.esquemas import Cita, Clausula, Hallazgo, TipoClausula, Veredicto


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKC", texto).lower()
    return re.sub(r"\s+", " ", texto).strip()


def verificar_cita(cita: Cita, clausulas: dict[str, Clausula]) -> bool:
    """True si la cláusula existe y contiene literalmente el texto citado."""
    clausula = clausulas.get(cita.clausula_id)
    if clausula is None or not cita.texto_literal.strip():
        return False
    return _normalizar(cita.texto_literal) in _normalizar(clausula.texto)


def cobertura(hallazgos: list[Hallazgo], clausulas: list[Clausula]) -> list[str]:
    """IDs de normas (no AMC/GM) que no cita ningún hallazgo."""
    citadas = {c.clausula_id for h in hallazgos for c in h.citas}
    citadas |= {cl.padre for cl in clausulas if cl.id in citadas and cl.padre}
    return sorted(cl.id for cl in clausulas if cl.tipo == TipoClausula.NORMA and cl.id not in citadas)


def nodo(estado: dict) -> dict:
    clausulas = estado.get("clausulas") or cargar_fixture("clausulas_ejemplo", Clausula)
    indice = {c.id: c for c in clausulas}
    hallazgos = []
    for h in estado["hallazgos"]:
        h = h.model_copy(deep=True)
        for cita in h.citas:
            cita.verificada = verificar_cita(cita, indice)
        if h.citas and not any(c.verificada for c in h.citas) and h.veredicto != Veredicto.REVISAR:
            h.veredicto = Veredicto.REVISAR
            h.traza.append("trazabilidad: ninguna cita verificada → Revisar")
        else:
            h.traza.append("trazabilidad: citas verificadas")
        hallazgos.append(h)
    return {
        "hallazgos": hallazgos,
        "clausulas": clausulas,
        "clausulas_sin_cubrir": cobertura(hallazgos, clausulas),
        "trazabilidad_hecha": True,
    }
