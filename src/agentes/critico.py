"""Agente Crítico / consistencia · puesto 3.

Dos tareas:
1. Reflexión: cuestiona los veredictos con confianza baja y pide al auditor que
   los reevalúe (máximo MAX_RONDAS vueltas; después quedan en Requiere revisión).
2. Consistencia: contradicciones entre requisitos relacionados, ambigüedad y
   nivel de detalle desigual, **dentro de un documento y entre documentos**.

Plan de la versión real: agrupar requisitos por tema (embeddings o tipo) y
comparar solo pares relacionados con el LLM; reglas en código para plazos y
valores que chocan; prompt crítico con argumentos concretos para el auditor.

Entre documentos (dataset oficial: 5 documentos de la misma organización):
- Agrupar por tema/cláusula los `Requisito` de todos los documentos (campo `documento`).
- Reglas en código para valores comparables: plazos (h, días, meses), retenciones,
  periodicidades y roles. Ejemplos de lo que pide el README: plazos del registro de
  incidentes contra la tabla de severidad de la política; roles del procedimiento
  contra la matriz RACI de la política; retención del SRS contra la de la política.
- Remisiones (`Requisito.referencias`): si apuntan a un ID o tabla que no existe →
  `referencia_rota`.
- Hallazgo con `documentos` = los implicados y `requisito_ids` de ambos lados.
- Las inconsistencias también llevan cita a su punto IS.I.OR (p. ej. retención → IS.I.OR.245):
  el jurado solo cuenta un acierto si la cláusula es correcta, también en las contradicciones.
"""

from __future__ import annotations

from src.agentes.comun import cargar_fixture
from src.esquemas import Hallazgo, TipoHallazgo, Veredicto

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
            Hallazgo(
                id="H-103",
                tipo=TipoHallazgo.CONTRADICCION,
                requisito_ids=["REQ-047", "POL-EJEMPLO §8 Tabla 3 Media"],
                documentos=["SRS-EJEMPLO", "POL-EJEMPLO"],
                veredicto="No cumple",
                justificacion="El SRS fija 72 h para notificar y la tabla de severidad de la política fija 48 h.",
                confianza=0.8,
                texto_resaltado="72 horas",
                traza=["crítico: contradicción entre documentos (plazos)"],
            ),
        ]
    raise NotImplementedError("Consistencia real: se implementa en el hackathon (ver docstring)")


def nodo(estado: dict) -> dict:
    demo = estado.get("demo", False)
    hallazgos = list(estado["hallazgos"])
    dudosos = [
        h for h in hallazgos
        if h.tipo == TipoHallazgo.CUMPLIMIENTO and h.confianza < UMBRAL_CONFIANZA and h.rondas_reflexion < MAX_RONDAS
        and h.veredicto != Veredicto.REVISAR
    ]
    if dudosos:
        argumentos = {h.id: "confianza baja: justifica con la cláusula exacta o pasa a Requiere revisión" for h in dudosos}
        return {"reevaluar": [h.id for h in dudosos], "argumentos_critico": argumentos, "critica_hecha": True}
    ya = {h.id for h in hallazgos}
    nuevos = [h for h in consistencia(estado["requisitos"], demo) if h.id not in ya]
    return {"hallazgos": hallazgos + nuevos, "critica_hecha": True}
