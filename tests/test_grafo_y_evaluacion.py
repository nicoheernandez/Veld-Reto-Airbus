"""El grafo corre de principio a fin en modo demo y la evaluación funciona."""

import json
from pathlib import Path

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
    # El crítico cruza documentos
    assert hallazgos["H-103"].documentos == ["SRS-EJEMPLO", "POL-EJEMPLO"]
    # Bucle de reflexión: el hallazgo de confianza baja se reevalúa y pasa a Requiere revisión
    assert hallazgos["H-003"].rondas_reflexion == 1
    assert hallazgos["H-003"].veredicto == "Requiere revisión"
    # Sale la entrega en formato oficial
    assert (SALIDAS / "entrega.json").exists()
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
    # Se cuenta por requisito: la contradicción REQ-047 + REQ-052 son 2 de los 5 defectos
    assert r["recall"] == 0.8 and r["no_detectados"]


def test_evaluacion_formato_oficial_exige_clausula_correcta():
    gold = [
        {"requisito_id": "SEC-REQ-025", "veredicto": "No cumple", "clausula": "IS.I.OR.245", "justificacion": ""},
        {"requisito_id": "P-04", "veredicto": "No cumple", "clausula": "IS.I.OR.235", "justificacion": ""},
        {"requisito_id": "SEC-REQ-001", "veredicto": "Cumple", "clausula": "IS.I.OR.200", "justificacion": ""},
    ]
    pred = [
        {"requisito_id": "sec-req-025", "veredicto": "No cumple", "clausula": "AMC1 IS.I.OR.245(a)", "justificacion": ""},
        {"requisito_id": "P-04", "veredicto": "No cumple", "clausula": "IS.I.OR.200", "justificacion": ""},
        {"requisito_id": "SEC-REQ-001", "veredicto": "No cumple", "clausula": "IS.I.OR.200", "justificacion": ""},
    ]
    r = evaluar(pred, gold)
    assert r["verdaderos_positivos"] == 1  # P-04 detectado pero mal enlazado: no cuenta
    assert r["f1_deteccion"] > r["f1"]
    assert r["falsos_positivos"] == ["SEC-REQ-001"]
    assert r["enlazado_correcto"] == 0.5


def test_gold_practica_valido():
    from src.esquemas import FilaSalida

    gold = json.loads((Path(__file__).parent.parent / "evaluacion" / "gold_practica.json").read_text(encoding="utf-8"))
    filas = [FilaSalida.model_validate(g) for g in gold]
    assert all(f.clausula and f.clausula.startswith("IS.I.OR.") for f in filas)
    assert len({(f.requisito_id, f.clausula) for f in filas}) == len(filas)
