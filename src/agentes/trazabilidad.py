"""Agente de Trazabilidad · puesto 3.

Valida que cada hallazgo apunta a una cláusula que existe, que la cita literal
está de verdad en esa cláusula, y calcula qué cláusulas de la norma no cubre
ningún requisito (cobertura).

La verificación de citas es código determinista: no se fía del LLM.
Además, una cita solo vale si la cláusula es de la Part que aplica al documento
(por defecto IS.I.OR: parte en IS.I.OR o 2023/203). Citar IS.D.OR en una auditoría
IS.I.OR no puntúa: el jurado solo cuenta la cláusula IS.I.OR correcta.

Las citas de tipo `documento` (evidencia del propio corpus: un requisito, una fila de un
registro) se comprueban contra el texto de los `Requisito` extraídos de ese documento: el
`clausula_id` empieza por el código del documento ('SRS-SEC-C2L C2L-SEC-025').
Las de tipo `estandar` (STD-SEC-001) contra sus `Clausula` de tipo estandar.
"""

from __future__ import annotations

import re
import unicodedata

from src.agentes.comun import cargar_fixture
from src.config import PARTE_POR_DEFECTO, PARTES_FILTRO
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


def parte_correcta(cita: Cita, clausulas: dict[str, Clausula], parte: str = PARTE_POR_DEFECTO) -> bool:
    """True si la cláusula citada pertenece a la Part del documento (o no tiene `parte` anotada)."""
    clausula = clausulas.get(cita.clausula_id)
    if clausula is not None and clausula.tipo == TipoClausula.ESTANDAR:
        return True
    return clausula is not None and (clausula.parte is None or clausula.parte in PARTES_FILTRO[parte])


def verificar_en_documento(cita: Cita, textos_por_doc: dict[str, list[str]]) -> bool:
    """True si el texto citado está en algún requisito/fila del documento que nombra la cita."""
    doc = cita.clausula_id.split(" ", 1)[0]
    lit = _normalizar(cita.texto_literal)
    return bool(lit) and any(lit in _normalizar(t) for t in textos_por_doc.get(doc, []))


def verificar(cita: Cita, indice: dict[str, Clausula], textos_por_doc: dict[str, list[str]], parte: str) -> bool:
    if cita.tipo == TipoClausula.DOCUMENTO:
        return verificar_en_documento(cita, textos_por_doc)
    return verificar_cita(cita, indice) and parte_correcta(cita, indice, parte)


def cobertura(hallazgos: list[Hallazgo], clausulas: list[Clausula]) -> list[str]:
    """IDs de normas (no AMC/GM) que no cita ningún hallazgo."""
    citadas = {c.clausula_id for h in hallazgos for c in h.citas}
    citadas |= {cl.padre for cl in clausulas if cl.id in citadas and cl.padre}
    return sorted(cl.id for cl in clausulas if cl.tipo == TipoClausula.NORMA and cl.id not in citadas)


def nodo(estado: dict) -> dict:
    clausulas = estado.get("clausulas") or cargar_fixture("clausulas_ejemplo", Clausula)
    indice = {c.id: c for c in clausulas}
    parte = estado.get("parte") or PARTE_POR_DEFECTO
    textos: dict[str, list[str]] = {}
    for r in estado.get("requisitos", []):
        textos.setdefault(r.documento or "", []).append(r.texto)
    hallazgos = []
    for h in estado["hallazgos"]:
        h = h.model_copy(deep=True)
        for cita in h.citas:
            cita.verificada = verificar(cita, indice, textos, parte)
        if h.citas and not any(c.verificada for c in h.citas) and h.veredicto != Veredicto.REVISAR:
            h.veredicto = Veredicto.REVISAR
            h.traza.append("trazabilidad: ninguna cita verificada → Requiere revisión")
        else:
            h.traza.append("trazabilidad: citas verificadas")
        hallazgos.append(h)
    return {
        "hallazgos": hallazgos,
        "clausulas": clausulas,
        "clausulas_sin_cubrir": cobertura(hallazgos, clausulas),
        "trazabilidad_hecha": True,
    }
