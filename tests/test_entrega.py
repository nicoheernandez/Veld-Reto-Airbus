"""Formato de entrega oficial (requisito_id | veredicto | clausula | justificacion) · puesto 5."""

from src.agentes.comun import cargar_fixture
from src.esquemas import Hallazgo, Requisito
from src.informe import a_filas


def _h(**kw):
    base = dict(id="H", tipo="cumplimiento", requisito_ids=["R-1"], justificacion="j", confianza=0.9)
    return Hallazgo(**{**base, **kw})


def test_contradiccion_da_una_fila_por_requisito_y_manda_el_peor():
    reqs = [Requisito(id="R-1", texto="a"), Requisito(id="R-2", texto="b")]
    hs = [
        _h(id="H-1", veredicto="Cumple", citas=[{"clausula_id": "IS.I.OR.210", "texto_literal": "x"}]),
        _h(id="H-2", tipo="contradiccion", requisito_ids=["R-1", "R-2"], veredicto="No cumple",
           citas=[{"clausula_id": "AMC1 IS.I.OR.245", "texto_literal": "x", "tipo": "amc"}]),
    ]
    filas = {f.requisito_id: f for f in a_filas(hs, reqs)}
    assert filas["R-1"].veredicto == "No cumple" and filas["R-1"].clausula == "IS.I.OR.245"
    assert filas["R-2"].veredicto == "No cumple"


def test_requisito_sin_auditar_sale_como_requiere_revision():
    filas = a_filas([], [Requisito(id="R-9", texto="z", documento="DOC")])
    assert filas[0].veredicto == "Requiere revisión" and filas[0].documento == "DOC"


def test_fixture_cubre_todos_los_requisitos():
    reqs = cargar_fixture("requisitos_ejemplo", Requisito)
    ids = {f.requisito_id for f in a_filas(cargar_fixture("hallazgos_ejemplo", Hallazgo), reqs)}
    assert {r.id for r in reqs} <= ids
