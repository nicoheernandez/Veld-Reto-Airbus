"""El grafo corre de principio a fin en modo demo y la evaluación funciona."""

import csv
import json
import uuid

import pytest

from evaluacion.evaluar import KIT, evaluar, leer_salida
from src.config import FIXTURES, SALIDAS
from src.grafo import construir, reanudar


def _demo(auto=True):
    grafo = construir()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    return grafo, config, grafo.invoke({"demo": True, "auto_aprobar": auto}, config)


def test_grafo_demo_de_principio_a_fin():
    _, _, final = _demo()
    assert final["informe"]["resumen"]
    assert (SALIDAS / "informe.html").exists()
    hallazgos = {h.id: h for h in final["hallazgos"]}
    assert "H-101" in hallazgos  # crítico
    assert any(h.origen == "regla" for h in final["hallazgos"])  # reglas deterministas
    # Bucle de reflexión: el hallazgo de confianza baja se reevalúa y pasa a Requiere revisión
    assert hallazgos["H-003"].rondas_reflexion == 1
    assert hallazgos["H-003"].veredicto == "Requiere revisión"
    assert all(c.verificada for h in final["hallazgos"] for c in h.citas)
    assert all(h.revision_humana == "pendiente" for h in final["hallazgos"])
    filas = list(csv.DictReader(open(SALIDAS / "respuestas.csv", encoding="utf-8")))
    assert {f["ubicacion"] for f in filas} == {
        "DEM-SEC-002 (§6.5)", "DEM-SEC-005 (§6.3)", "DEM-SEC-006 (§6.13)", "DEM-SEC-007 (§6.4)", "Tabla 8 (§9), RSK-DEM-01"}


def test_revision_humana_con_interrupt():
    grafo, config, parcial = _demo(auto=False)
    assert "__interrupt__" in parcial  # el grafo espera al humano
    final = reanudar(grafo, config, {"H-002": {"estado": "rechazado", "comentario": "falso positivo"}})
    h = {x.id: x for x in final["hallazgos"]}
    assert h["H-002"].revision_humana == "rechazado"
    assert h["H-002"].comentario_revisor == "falso positivo"


def test_leer_salida_de_puntuar():
    texto = ("Hallazgos presentados: 10 | aciertos: 6 | defectos en la clave: 12\n"
             "Precisión 0.600 | Recall 0.500 | F1 0.545 | cláusula correcta en aciertos: 3/6\n"
             " Recall por canal: prosa 4/8 · tabla 2/4\n")
    r = leer_salida(texto)
    assert (r["precision"], r["recall"], r["f1"], r["clausula_correcta"]) == (0.6, 0.5, 0.545, 0.5)
    assert r["detalle"] == ["Recall por canal: prosa 4/8 · tabla 2/4"]


@pytest.mark.skipif(not (KIT / "puntuar.py").exists(), reason="puntuar.py oficial no está en datos/kit/")
def test_demo_contra_clave_de_ejemplo_con_puntuador_oficial(tmp_path):
    _demo()
    clave = json.loads((FIXTURES / "clave_ejemplo.json").read_text(encoding="utf-8"))
    ruta = tmp_path / "clave.csv"
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(clave[0]))
        w.writeheader()
        w.writerows(clave)
    r = evaluar(ruta, SALIDAS / "respuestas.csv")
    # 5 hallazgos: aciertan X01, X02, X03, X04 y X05; X06 (DEM-SEC-003) quedó en Requiere revisión
    assert (r["aciertos"], r["presentados"], r["defectos_clave"]) == (5, 5, 6)
    assert r["no_detectados"] and not r["falsos_positivos"]
