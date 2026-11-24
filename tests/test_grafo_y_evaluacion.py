"""El grafo corre de principio a fin en modo demo y la evaluación funciona."""

import json

from src.config import FIXTURES, SALIDAS
from src.grafo import construir, reanudar
from evaluacion.evaluar import evaluar


def test_grafo_demo_de_principio_a_fin():
    import uuid

    grafo = construir()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    final = grafo.invoke({"demo": True, "auto_aprobar": True}, config)

    assert final["informe"]["resumen"]
    assert (SALIDAS / "informe.html").exists()
    hallazgos = {h.id: h for h in final["hallazgos"]}
    # El crítico añade inconsistencias
    assert "H-101" in hallazgos and "H-102" in hallazgos
    # Bucle de reflexión: el hallazgo de confianza baja se reevalúa y pasa a Revisar
    assert hallazgos["H-003"].rondas_reflexion == 1
    assert hallazgos["H-003"].veredicto == "Revisar"
    # Todas las citas de cumplimiento verificadas
    assert all(c.verificada for h in final["hallazgos"] for c in h.citas)
    assert all(h.revision_humana == "aprobado" for h in final["hallazgos"])


def test_revision_humana_con_interrupt():
    import uuid

    grafo = construir()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    parcial = grafo.invoke({"demo": True, "auto_aprobar": False}, config)
    assert "__interrupt__" in parcial  # el grafo espera al humano

    final = reanudar(grafo, config, {"H-002": {"estado": "rechazado", "comentario": "falso positivo"}})
    h = {x.id: x for x in final["hallazgos"]}
    assert h["H-002"].revision_humana == "rechazado"
    assert h["H-002"].comentario_revisor == "falso positivo"


def test_evaluacion_perfecta_y_con_fallos():
    gold = json.loads((FIXTURES / "gold_ejemplo.json").read_text(encoding="utf-8"))
    perfecta = [{**g, "citas": [{"clausula_id": g["clausula_id"]}] if g["clausula_id"] else []} for g in gold]
    r = evaluar(perfecta, gold)
    assert r["f1"] == 1.0 and r["enlazado_correcto"] == 1.0

    r = evaluar(perfecta[1:], gold)
    assert r["recall"] == 0.75 and r["no_detectados"]
