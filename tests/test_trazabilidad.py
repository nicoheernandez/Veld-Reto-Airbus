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
    assert cobertura(hallazgos, list(CLAUSULAS.values())) == ["IS.I.OR.200", "IS.I.OR.210"]


def test_cita_de_otra_part_no_se_verifica():
    from src.agentes.trazabilidad import parte_correcta
    from src.esquemas import Cita, Clausula

    cl = {c.id: c for c in [
        Clausula(id="IS.D.OR.245", titulo="t", texto="registros", tipo="norma", parte="IS.D.OR", fuente="f"),
        Clausula(id="IS.I.OR.245", titulo="t", texto="registros", tipo="norma", parte="IS.I.OR", fuente="f"),
    ]}
    assert not parte_correcta(Cita(clausula_id="IS.D.OR.245", texto_literal="registros"), cl)
    assert parte_correcta(Cita(clausula_id="IS.I.OR.245", texto_literal="registros"), cl)


def test_cita_de_documento_se_verifica_contra_sus_requisitos():
    from src.agentes.trazabilidad import verificar_en_documento

    textos = {"SRS-SEC-DEMO": ["El sistema deberá ser adecuadamente seguro frente a amenazas."]}
    ok = Cita(clausula_id="SRS-SEC-DEMO DEM-SEC-006", texto_literal="adecuadamente  seguro", tipo="documento")
    otro_doc = Cita(clausula_id="SRS-SEC-OTRO DEM-SEC-006", texto_literal="adecuadamente seguro", tipo="documento")
    assert verificar_en_documento(ok, textos)
    assert not verificar_en_documento(otro_doc, textos)
