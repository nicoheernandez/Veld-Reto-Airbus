"""Tests de contrato: los fixtures cumplen los esquemas y las reglas básicas se respetan."""

import pytest
from pydantic import ValidationError

from src.agentes.comun import cargar_fixture
from src.esquemas import Clausula, Documento, FilaSalida, Hallazgo, Parametro, Requisito, TipoHallazgo


def test_fixtures_validan_contra_esquemas():
    assert cargar_fixture("requisitos_ejemplo", Requisito)
    assert cargar_fixture("clausulas_ejemplo", Clausula)
    assert cargar_fixture("hallazgos_ejemplo", Hallazgo)
    assert cargar_fixture("parametros_ejemplo", Parametro)
    assert cargar_fixture("documentos_ejemplo", Documento)


def test_sin_cita_no_hay_veredicto():
    with pytest.raises(ValidationError):
        Hallazgo(id="H-X", tipo="No cumple", requisito_ids=["REQ-1"], veredicto="No cumple",
                 justificacion="sin evidencia", confianza=0.9)


def test_revisar_sin_cita_es_valido():
    h = Hallazgo(id="H-X", tipo="No cumple", requisito_ids=["REQ-1"], veredicto="Requiere revisión",
                 justificacion="no se encontró cláusula aplicable", confianza=0.3)
    assert h.veredicto == "Requiere revisión"


def test_tipos_son_los_cinco_del_enunciado():
    assert {t.value for t in TipoHallazgo} == {
        "No cumple", "Inconsistencia", "Cobertura faltante", "Trazabilidad incorrecta", "No verificable"}


def test_fila_salida_tiene_las_columnas_del_csv():
    assert list(FilaSalida.model_fields)[:5] == ["documento", "ubicacion", "tipo", "clausula", "justificacion"]


def test_ids_de_requisitos_unicos():
    ids = [r.id for r in cargar_fixture("requisitos_ejemplo", Requisito)]
    assert len(ids) == len(set(ids))
