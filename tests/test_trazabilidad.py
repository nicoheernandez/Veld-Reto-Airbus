from src.agentes.comun import cargar_fixture
from src.agentes.trazabilidad import cobertura, verificar_cita
from src.esquemas import Cita, Clausula, Hallazgo

CLAUSULAS = {c.id: c for c in cargar_fixture("clausulas_ejemplo", Clausula)}


def test_cita_literal_existente_se_verifica():
    cita = Cita(clausula_id="IS.I.OR.245", texto_literal="durante un periodo   de retención definido")
    assert verificar_cita(cita, CLAUSULAS)


def test_cita_inventada_no_se_verifica():
    cita = Cita(clausula_id="IS.I.OR.245", texto_literal="durante 10 años como mínimo")
    assert not verificar_cita(cita, CLAUSULAS)


def test_clausula_inexistente_no_se_verifica():
    cita = Cita(clausula_id="IS.I.OR.999", texto_literal="cualquier cosa")
    assert not verificar_cita(cita, CLAUSULAS)


def test_cobertura_detecta_normas_sin_citar():
    hallazgos = cargar_fixture("hallazgos_ejemplo", Hallazgo)
    assert cobertura(hallazgos, list(CLAUSULAS.values())) == ["IS.I.OR.200"]
