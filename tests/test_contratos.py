"""Tests de contrato: los fixtures cumplen los esquemas y las reglas básicas se respetan."""

import pytest
from pydantic import ValidationError

from src.agentes.comun import cargar_fixture
from src.esquemas import Clausula, Hallazgo, Requisito


def test_fixtures_validan_contra_esquemas():
    assert cargar_fixture("requisitos_ejemplo", Requisito)
    assert cargar_fixture("clausulas_ejemplo", Clausula)
    assert cargar_fixture("hallazgos_ejemplo", Hallazgo)


def test_sin_cita_no_hay_veredicto():
    with pytest.raises(ValidationError):
        Hallazgo(id="H-X", tipo="cumplimiento", requisito_ids=["REQ-1"], veredicto="No cumple",
                 justificacion="sin evidencia", confianza=0.9)


def test_revisar_sin_cita_es_valido():
    h = Hallazgo(id="H-X", tipo="cumplimiento", requisito_ids=["REQ-1"], veredicto="Requiere revisión",
                 justificacion="no se encontró cláusula aplicable", confianza=0.3)
    assert h.veredicto == "Requiere revisión"


def test_ids_de_requisitos_unicos():
    ids = [r.id for r in cargar_fixture("requisitos_ejemplo", Requisito)]
    assert len(ids) == len(set(ids))
