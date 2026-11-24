"""Agente Crítico / consistencia · puesto 3.

Dos tareas:
1. Reflexión: cuestiona los veredictos con confianza baja y pide al auditor que
   los reevalúe (máximo MAX_RONDAS vueltas; después quedan en Revisar).
2. Consistencia: contradicciones entre requisitos relacionados, ambigüedad y
   nivel de detalle desigual.

Plan de la versión real: agrupar requisitos por tema (embeddings o tipo) y
comparar solo pares relacionados con el LLM; reglas en código para plazos y
valores que chocan; prompt crítico con argumentos concretos para el auditor.
"""

from __future__ import annotations

from src.agentes.comun import cargar_fixture
from src.esquemas import Hallazgo, TipoHallazgo

UMBRAL_CONFIANZA = 0.6
MAX_RONDAS = 2


def consistencia(requisitos, demo: bool = False) -> list[Hallazgo]:
    if demo:
        return [
            Hallazgo(
                id="H-101",
                tipo=TipoHallazgo.CONTRADICCION,
                requisito_ids=["REQ-047", "REQ-052"],
                veredicto="No cumple",
                justificacion="REQ-047 fija 72 h para notificar incidentes y REQ-052 fija menos de 24 h.",
                confianza=0.9,
                texto_resaltado="72 horas / 24 horas",
                traza=["crítico: contradicción de plazos"],
            ),
            Hallazgo(
                id="H-102",
                tipo=TipoHallazgo.AMBIGUEDAD,
                requisito_ids=["REQ-060"],
                veredicto="No cumple",
                justificacion="'Adecuadamente seguro' no es verificable: no define amenazas ni criterio de aceptación.",
                confianza=0.85,
                recomendacion="Concretar amenazas, controles y criterio de verificación.",
                texto_resaltado="adecuadamente seguro",
                traza=["crítico: requisito no verificable"],
            ),
        ]
    raise NotImplementedError("Consistencia real: se implementa en el hackathon (ver docstring)")


def nodo(estado: dict) -> dict:
    demo = estado.get("demo", False)
    hallazgos = list(estado["hallazgos"])
    dudosos = [
        h for h in hallazgos
        if h.tipo == TipoHallazgo.CUMPLIMIENTO and h.confianza < UMBRAL_CONFIANZA and h.rondas_reflexion < MAX_RONDAS
        and h.veredicto != "Revisar"
    ]
    if dudosos:
        argumentos = {h.id: "confianza baja: justifica con la cláusula exacta o pasa a Revisar" for h in dudosos}
        return {"reevaluar": [h.id for h in dudosos], "argumentos_critico": argumentos, "critica_hecha": True}
    ya = {h.id for h in hallazgos}
    nuevos = [h for h in consistencia(estado["requisitos"], demo) if h.id not in ya]
    return {"hallazgos": hallazgos + nuevos, "critica_hecha": True}
