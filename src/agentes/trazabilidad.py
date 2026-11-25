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
Las de tipo `estandar` (STD-SEC-001) contra sus `Clausula` de tipo estandar si están en el índice;
si no, contra el texto extraído del propio estándar, como las de tipo `documento`.

Fuera de `--demo` no se usa ningún fixture: sin normativa, error.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from src.agentes.comun import cargar_fixture, punto_norma
from src.config import PARTE_POR_DEFECTO, PARTES_FILTRO
from src.esquemas import Cita, Clausula, Hallazgo, TipoClausula, Veredicto

# Lo que cambia al copiar de un PDF o al pasar por un LLM sin que el texto deje de ser literal
_TIPOGRAFIA = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "«": '"', "»": '"',
                             "‐": "-", "‑": "-", "–": "-", "—": "-", "­": None, "​": None})


@lru_cache(maxsize=100_000)
def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKC", texto).translate(_TIPOGRAFIA).lower()
    return re.sub(r"\s+", " ", texto).strip()


def _literal(cita: Cita) -> str:
    """Texto citado listo para buscarlo: sin las comillas ni la puntuación que se añaden al citar."""
    return _normalizar(cita.texto_literal).strip(' ".,;:…')


def buscar_clausula(clausula_id: str, clausulas: dict[str, Clausula]) -> Clausula | None:
    """Cláusula con ese ID o, si el ID trae apartados que no están en el índice, la que los contiene.

    La normativa se indexa por punto ('IS.I.OR.210') y se suele citar el apartado ('IS.I.OR.210(a)(1)').
    Un AMC/GM nunca se sustituye por su norma: son textos distintos.
    """
    id_ = clausula_id.strip()
    while id_ not in clausulas:
        recortado = re.sub(r"\s*\([^()]*\)$", "", id_)
        if recortado == id_:
            break
        id_ = recortado
    if id_ in clausulas:
        return clausulas[id_]
    if re.search(r"\b(?:AMC|GM)\d*\b", clausula_id, re.IGNORECASE):
        return None
    return clausulas.get(punto_norma(clausula_id) or "")


def verificar_cita(cita: Cita, clausulas: dict[str, Clausula]) -> bool:
    """True si la cláusula existe y contiene literalmente el texto citado."""
    clausula = buscar_clausula(cita.clausula_id, clausulas)
    literal = _literal(cita)
    return clausula is not None and bool(literal) and literal in _normalizar(clausula.texto)


def parte_correcta(cita: Cita, clausulas: dict[str, Clausula], parte: str = PARTE_POR_DEFECTO) -> bool:
    """True si la cláusula citada pertenece a la Part del documento (o no tiene `parte` anotada)."""
    clausula = buscar_clausula(cita.clausula_id, clausulas)
    if clausula is not None and clausula.tipo == TipoClausula.ESTANDAR:
        return True
    return clausula is not None and aplica(clausula, parte)


def aplica(clausula: Clausula, parte: str = PARTE_POR_DEFECTO) -> bool:
    return clausula.parte is None or clausula.parte in PARTES_FILTRO[parte]


def verificar_en_documento(cita: Cita, textos_por_doc: dict[str, list[str]]) -> bool:
    """True si el texto citado está en algún requisito/fila del documento que nombra la cita.

    Las filas de tabla son 'col: valor · col: valor' y la evidencia puede ser solo algunas celdas, aunque no
    sean contiguas: se exige cada una, literal y todas en la misma fila.
    """
    doc = cita.clausula_id.split(" ", 1)[0]
    celdas = [c for c in _literal(cita).split(" · ") if c]
    return bool(celdas) and any(all(c in _normalizar(t) for c in celdas) for t in textos_por_doc.get(doc, []))


def verificar(cita: Cita, indice: dict[str, Clausula], textos_por_doc: dict[str, list[str]], parte: str) -> bool:
    if cita.tipo == TipoClausula.DOCUMENTO or (cita.tipo == TipoClausula.ESTANDAR and cita.clausula_id not in indice):
        return verificar_en_documento(cita, textos_por_doc)
    return verificar_cita(cita, indice) and parte_correcta(cita, indice, parte)


def cobertura(hallazgos: list[Hallazgo], clausulas: list[Clausula]) -> list[str]:
    """IDs de normas (no AMC/GM) que no cita ningún hallazgo."""
    indice = {c.id: c for c in clausulas}
    encontradas = [cl for h in hallazgos for c in h.citas if (cl := buscar_clausula(c.clausula_id, indice))]
    citadas = {cl.id for cl in encontradas} | {cl.padre for cl in encontradas}
    return sorted(cl.id for cl in clausulas if cl.tipo == TipoClausula.NORMA and cl.id not in citadas)


def nodo(estado: dict) -> dict:
    clausulas = estado.get("clausulas")
    if not clausulas:
        if not estado.get("demo"):
            raise ValueError("No hay normativa con la que verificar las citas: genera datos/normativa.json con "
                             "`python -m src.normativa.cargar <xml>`")
        clausulas = cargar_fixture("clausulas_ejemplo", Clausula)
    indice = {c.id: c for c in clausulas}
    parte = estado.get("parte") or PARTE_POR_DEFECTO
    textos: dict[str, list[str]] = {}
    for r in estado.get("requisitos", []):
        textos.setdefault(r.documento or "", []).append(r.texto)
    hallazgos = []
    for h in estado.get("hallazgos", []):
        h = h.model_copy(deep=True)
        for cita in h.citas:
            cita.verificada = verificar(cita, indice, textos, parte)
        verificadas = sum(c.verificada for c in h.citas)
        if h.citas and not verificadas and h.veredicto != Veredicto.REVISAR:
            h.veredicto = Veredicto.REVISAR
            h.traza.append("trazabilidad: ninguna cita verificada → Requiere revisión")
        else:
            h.traza.append(f"trazabilidad: {verificadas} de {len(h.citas)} citas verificadas")
        hallazgos.append(h)
    return {
        "hallazgos": hallazgos,
        "clausulas": clausulas,
        "clausulas_sin_cubrir": cobertura(hallazgos, [c for c in clausulas if aplica(c, parte)]),
        "trazabilidad_hecha": True,
    }
