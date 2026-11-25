"""Agente Auditor de cumplimiento · puesto 2.

Para cada requisito recupera las cláusulas aplicables en Azure AI Search y emite
un `Hallazgo` con veredicto, justificación, cita literal y confianza. Si la
recuperación es pobre, reformula la consulta y vuelve a buscar.

Plan de la versión real:
0. Filtro por defecto IS.I.OR: `config.filtro_busqueda()` → parte en (IS.I.OR, 2023/203).
   Los 5 documentos del reto declaran Reg. 2023/203 / Part-IS.I.OR; IS.D.OR no se usa.
1. Búsqueda híbrida + reordenación semántica en Azure AI Search (top-k cláusulas).
   Consulta = texto del requisito + `clausula_declarada` como pista (no como verdad:
   que el documento declare la cláusula equivocada es un defecto que hay que detectar).
2. Si la mejor puntuación es baja → el LLM reformula la consulta (máx. 2 intentos).
3. LLM con salida estructurada (`Hallazgo`): veredicto, justificación, citas literales,
   confianza. Regla: sin evidencia → Requiere revisión.
   Las filas de tabla (`origen == "tabla"`) llevan la cabecera en el texto ('col: valor · …'):
   el prompt debe juzgar valores vacíos o '—' (p. ej. riesgo Alto sin tratamiento, método N/A).
   Los requisitos sin defecto deben salir **Cumple** (el jurado penaliza falsos positivos).
4. En reevaluación (pedida por el crítico) recibe los argumentos del crítico.
"""

from __future__ import annotations

from src.agentes.comun import cargar_fixture
from src.esquemas import Hallazgo, TipoHallazgo, Veredicto

UMBRAL_CONFIANZA = 0.6


def auditar(requisitos, demo: bool = False) -> list[Hallazgo]:
    if demo:
        return [h for h in cargar_fixture("hallazgos_ejemplo", Hallazgo) if h.tipo == TipoHallazgo.CUMPLIMIENTO]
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
    return {"hallazgos": hallazgos}
