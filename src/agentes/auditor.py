"""Agente Auditor · puesto 2.

Para cada requisito recupera lo aplicable (Part-IS + STD-SEC-001) y decide si hay defecto,
de qué tipo (No cumple, Cobertura faltante, Trazabilidad incorrecta, No verificable) y con
qué cláusula IS.I.OR. Si la recuperación es pobre, reformula la consulta y vuelve a buscar.

Jerarquía (enunciado): Part-IS → STD-SEC-001 (valores corporativos; no tiene defectos) →
LISTA-DOC (versión en vigor) → políticas/procedimientos/especificaciones → registros.
Un documento **más exigente** que el estándar no incumple. Señalar de más penaliza.

Plan de la versión real:
0. Índice con Part-IS (filtro IS.I.OR: `config.filtro_busqueda()`) y STD-SEC-001 troceado por
   apartado (`Clausula` tipo estandar). Los `Parametro` del estándar van en el prompt.
1. Búsqueda híbrida + reordenación semántica (top-k). Consulta = texto + `clausula_declarada`
   como pista: si el contenido no corresponde a la cláusula declarada → Trazabilidad incorrecta
   (la clausula del CSV es la que corresponde, no la declarada).
2. LLM con salida estructurada (`Hallazgo`): veredicto, tipo, ubicación, cláusula, justificación
   en una frase con la evidencia, citas literales y confianza. Sin evidencia → Requiere revisión.
3. Cobertura faltante por documento: para cada cláusula que el tipo de documento debe cubrir
   (p. ej. una SRS: detección, respuesta **y recuperación** de IS.I.OR.220), comprobar que algún
   requisito la cubre; si no, hallazgo con ubicación 'Capítulo N (documento completo)' o 'Documento'.
4. En reevaluación (pedida por el crítico) recibe los argumentos del crítico.
Lo numérico (plazos, fechas, P × I) NO va aquí: lo hace `reglas.py` con código.
"""


from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from src.agentes.comun import cargar_fixture
from src.config import DATOS
from src.esquemas import Clausula, Hallazgo, TipoClausula, Veredicto

UMBRAL_CONFIANZA = 0.6
RUTA_NORMATIVA = DATOS / "normativa.json"
RE_PUNTO_ISIOR = re.compile(r"^IS\.I\.OR\.2\d\d$")


# ---------------------------------------------------------------- Normativa


@lru_cache
def _normas_isior(ruta: str) -> tuple[Clausula, ...]:
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    clausulas = [Clausula.model_validate(c) for c in datos]
    normas = [c for c in clausulas if c.tipo == TipoClausula.NORMA and RE_PUNTO_ISIOR.match(c.id)]
    return tuple(sorted(normas, key=lambda c: c.id))


def normas_isior(ruta: str | Path = RUTA_NORMATIVA) -> list[Clausula]:
    """Los puntos IS.I.OR.200-260 (tipo norma) de `datos/normativa.json`, ordenados por ID.

    Es el marco con el que se juzga cada requisito: va entero en el prompt (unos 7 000 tokens).
    Lo genera `python -m src.normativa.cargar datos/part-is.xml` (puesto 1).
    """
    ruta = Path(ruta)
    if not ruta.exists():
        raise FileNotFoundError(f"No está {ruta}: ejecuta `python -m src.normativa.cargar datos/part-is.xml`")
    return list(_normas_isior(str(ruta.resolve())))


def auditar(requisitos, demo: bool = False) -> list[Hallazgo]:
    if demo:
        return cargar_fixture("hallazgos_ejemplo", Hallazgo)
    raise NotImplementedError("Auditor real: se implementa en el hackathon (ver docstring)")


def reevaluar(hallazgo: Hallazgo, argumentos_critico: str, demo: bool = False) -> Hallazgo:
    """Vuelve a juzgar un hallazgo cuestionado por el crítico."""
    if demo:
        nuevo = hallazgo.model_copy(deep=True)
        nuevo.rondas_reflexion += 1
        nuevo.traza.append(f"auditor: reevaluado tras crítica ({argumentos_critico})")
        if nuevo.confianza < UMBRAL_CONFIANZA:
            nuevo.veredicto = Veredicto.REVISAR
            nuevo.traza.append("auditor: confianza baja tras reevaluar → Requiere revisión")
        return nuevo
    raise NotImplementedError("Reevaluación real: se implementa en el hackathon")


def nodo(estado: dict) -> dict:
    demo = estado.get("demo", False)
    pendientes = estado.get("reevaluar", [])
    if pendientes:
        hallazgos = [
            reevaluar(h, estado.get("argumentos_critico", {}).get(h.id, ""), demo) if h.id in pendientes else h
            for h in estado["hallazgos"]
        ]
        return {"hallazgos": hallazgos, "reevaluar": [], "trazabilidad_hecha": False, "critica_hecha": False}
    hallazgos = auditar(estado["requisitos"], demo=demo)
    for h in hallazgos:
        h.traza.append("auditor: veredicto inicial")
    return {"hallazgos": hallazgos, "auditor_hecho": True}
