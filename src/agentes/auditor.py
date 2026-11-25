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

from src.agentes.comun import cargar_fixture
from src.esquemas import Hallazgo, Veredicto

UMBRAL_CONFIANZA = 0.6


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
