import pytest

from src.agentes.comun import cargar_fixture
from src.agentes.trazabilidad import cobertura, nodo, verificar, verificar_cita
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


# ---------------------------------------------------------------- Citas tal y como llegan de los agentes


@pytest.mark.parametrize("id_citado", ["IS.I.OR.245", "IS.I.OR.245(a)", "IS.I.OR.245 (a)(1)", "IS.I.OR.245(a) y (b)", "is.i.or.245"])
def test_cita_con_apartado_se_verifica_contra_su_punto(id_citado):
    cita = Cita(clausula_id=id_citado, texto_literal="durante un periodo de retención definido")
    assert verificar(cita, CLAUSULAS, {}, "IS.I.OR")


def test_un_amc_no_se_sustituye_por_su_norma_pero_si_por_el_amc_que_lo_contiene():
    norma = Cita(clausula_id="AMC9 IS.I.OR.245(a)", texto_literal="durante un periodo de retención definido", tipo="amc")
    amc = Cita(clausula_id="AMC1 IS.I.OR.245(a)", texto_literal="deberían protegerse frente a modificaciones", tipo="amc")
    assert not verificar(norma, CLAUSULAS, {}, "IS.I.OR")
    assert verificar(amc, CLAUSULAS, {}, "IS.I.OR")


def test_la_tipografia_no_cambia_que_la_cita_sea_literal():
    cl = {"IS.I.OR.200": Clausula(id="IS.I.OR.200", titulo="t", texto="the organisation’s risk – based approach", tipo="norma",
                                  parte="IS.I.OR", fuente="f")}
    assert verificar_cita(Cita(clausula_id="IS.I.OR.200", texto_literal="«the organisation's risk - based approach.»"), cl)
    assert not verificar_cita(Cita(clausula_id="IS.I.OR.200", texto_literal="«»"), cl)


def test_cita_de_estandar_fuera_del_indice_se_verifica_contra_el_propio_estandar():
    textos = {"STD-SEC-001": ["Los accesos se revocarán en un máximo de 24 horas tras la baja."]}
    ok = Cita(clausula_id="STD-SEC-001 §4.2", texto_literal="en un máximo de 24 horas", tipo="estandar")
    inventada = Cita(clausula_id="STD-SEC-001 §4.2", texto_literal="en un máximo de 12 horas", tipo="estandar")
    otro = Cita(clausula_id="STD-SEC-999 §4.2", texto_literal="en un máximo de 24 horas", tipo="estandar")
    assert verificar(ok, CLAUSULAS, textos, "IS.I.OR")
    assert not verificar(inventada, CLAUSULAS, textos, "IS.I.OR")
    assert not verificar(otro, CLAUSULAS, textos, "IS.I.OR")


def test_cita_de_estandar_indexado_se_verifica_contra_el_indice():
    cita = Cita(clausula_id="STD-DEMO §4.1", texto_literal="se revisarán cada 6 meses", tipo="estandar")
    assert verificar(cita, CLAUSULAS, {}, "IS.I.OR")


def test_cita_de_varias_celdas_exige_que_esten_en_la_misma_fila():
    textos = {"REG-VUL": ["ID: V-01 · Detectada: 2026-01-01 · Severidad: Alta · Corregida: 2026-03-01",
                          "ID: V-02 · Detectada: 2026-02-02 · Severidad: Baja · Corregida: 2026-04-01"]}
    misma = Cita(clausula_id="REG-VUL V-01", texto_literal="Detectada: 2026-01-01 · Corregida: 2026-03-01", tipo="documento")
    mezcla = Cita(clausula_id="REG-VUL V-01", texto_literal="Detectada: 2026-01-01 · Corregida: 2026-04-01", tipo="documento")
    assert verificar(misma, {}, textos, "IS.I.OR")
    assert not verificar(mezcla, {}, textos, "IS.I.OR")


# ---------------------------------------------------------------- Nodo


def _normas(*partes):
    return [Clausula(id=f"{p}.245" if p.startswith("IS") else f"Article 1 ({p})", titulo="t", texto="registros", tipo="norma",
                     parte=p, fuente="f") for p in partes]


def test_cobertura_solo_cuenta_la_part_aplicable():
    estado = {"clausulas": _normas("IS.I.OR", "2023/203", "IS.D.OR", "IS.AR", "2022/1645"), "hallazgos": []}
    assert nodo(estado)["clausulas_sin_cubrir"] == ["Article 1 (2023/203)", "IS.I.OR.245"]


def test_cobertura_entiende_los_apartados():
    h = Hallazgo(id="H", tipo="No cumple", requisito_ids=["R"], veredicto="No cumple", justificacion="j", confianza=0.9,
                 citas=[Cita(clausula_id="IS.I.OR.245(a)", texto_literal="registros")])
    assert nodo({"clausulas": _normas("IS.I.OR"), "hallazgos": [h]})["clausulas_sin_cubrir"] == []


def test_sin_normativa_solo_hay_fixture_en_demo():
    assert nodo({"demo": True, "hallazgos": []})["clausulas"]
    with pytest.raises(ValueError, match="src.normativa.cargar"):
        nodo({"hallazgos": []})
