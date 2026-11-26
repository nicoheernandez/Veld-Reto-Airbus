"""Crítico · puesto 5: salvaguarda de OCR dudoso (los hallazgos de un escaneado mal leído van a Requiere revisión)."""

import pytest

from src.agentes import critico
from src.esquemas import Cita, Documento, Hallazgo, SaludDocumento, Veredicto


def _h(id="H-1", documento="REG-X", origen="regla", **kw):
    base = dict(id=id, tipo="No cumple", requisito_ids=["R-1"], veredicto="No cumple", justificacion="j",
                confianza=0.9, documento=documento, ubicacion=f"{id} (§2)", origen=origen,
                citas=[Cita(clausula_id="IS.I.OR.210", texto_literal="x", verificada=True)])
    return Hallazgo(**{**base, **kw})


def _s(confianza, codigo="REG-X", archivo="REG-X.pdf", estado="ambar"):
    return SaludDocumento(archivo=archivo, codigo=codigo, estado=estado, confianza_ocr=confianza)


@pytest.mark.parametrize("confianza, dudoso", [(0.56, True), (0.649, True), (0.65, False), (0.92, False), (None, False)])
def test_solo_por_debajo_del_umbral(confianza, dudoso):
    assert ("REG-X" in critico.ocr_dudoso([_s(confianza)])) is dudoso


def test_el_motivo_lleva_las_cifras():
    assert critico.ocr_dudoso([_s(0.56)]) == {
        "REG-X": "OCR dudoso: confianza media 56 % (< 65 %); el texto leído puede estar mal"}


def test_sin_codigo_se_busca_por_el_pdf_en_las_fichas():
    fichas = [Documento(codigo="REG-ACC-2026", ruta="corpus/05/Doc_046_REG-ACC-2026_ESCANEADO.pdf")]
    salud = [_s(0.5, codigo="", archivo="Doc_046_REG-ACC-2026_ESCANEADO.pdf")]
    assert list(critico.ocr_dudoso(salud, fichas)) == ["REG-ACC-2026"]
    assert critico.ocr_dudoso([_s(0.5, codigo="", archivo="otro.pdf")], fichas) == {}  # sin código no se adivina


def test_todos_los_hallazgos_del_documento_pasan_a_revision_con_el_motivo():
    hs = [_h("H-1"), _h("H-2", origen="auditor"), _h("H-3", documento="OTRO")]
    res = critico.nodo({"hallazgos": hs, "requisitos": [], "salud": [_s(0.56)]})["hallazgos"]
    assert [(h.id, h.veredicto) for h in res] == [
        ("H-1", Veredicto.REVISAR), ("H-2", Veredicto.REVISAR), ("H-3", Veredicto.NO_CUMPLE)]
    assert res[0].traza[-1].startswith("crítico: OCR dudoso: confianza media 56 %")
    assert hs[0].veredicto == Veredicto.NO_CUMPLE  # no toca los objetos del estado


def test_lo_de_un_ocr_dudoso_no_se_manda_a_reevaluar():
    poco_seguro = _h("H-1", origen="auditor", confianza=0.3)
    res = critico.nodo({"hallazgos": [poco_seguro], "requisitos": [], "salud": [_s(0.5)]})
    assert "reevaluar" not in res and res["hallazgos"][0].veredicto == Veredicto.REVISAR


def test_sin_salud_o_sin_confianza_no_cambia_nada():
    hs = [_h("H-1"), _h("H-2", origen="auditor")]
    for salud in (None, [], [_s(None, estado="verde")]):
        assert critico.nodo({"hallazgos": hs, "requisitos": [], "salud": salud})["hallazgos"] == hs


def test_lo_que_ya_estaba_en_revision_no_se_toca():
    h = _h("H-1", veredicto="Requiere revisión", traza=["auditor: sin cláusula"])
    [res] = critico.nodo({"hallazgos": [h], "requisitos": [], "salud": [_s(0.5)]})["hallazgos"]
    assert res.traza == ["auditor: sin cláusula"]
