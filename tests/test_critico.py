"""Crítico · puesto 5: salvaguarda de OCR dudoso (los hallazgos de un escaneado mal leído van a Requiere revisión)."""

import pytest

from src.agentes import critico
from src.esquemas import Cita, Documento, Hallazgo, Requisito, SaludDocumento, Veredicto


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


# ---------------------------------------------------------------- Salvaguarda de ráfaga


TABLA = "Tabla 2 (§3)"


def _filas(n, documento="REG-BKP", tabla=TABLA):
    return [Requisito(id=f"F{i}", texto="t", documento=documento, ubicacion=f"{tabla}, F{i}") for i in range(n)]


def _marca(i, regla="regla prueba_restauracion", documento="REG-BKP", tabla=TABLA, origen="regla", **kw):
    return _h(f"R-{i}", documento=documento, ubicacion=f"{tabla}, F{i}", origen=origen, traza=[regla], **kw)


def _nodo(hallazgos, requisitos):
    return critico.nodo({"hallazgos": hallazgos, "requisitos": requisitos})["hallazgos"]


def test_una_regla_que_marca_la_mitad_de_una_tabla_pasa_a_revision_con_el_motivo():
    res = _nodo([_marca(i) for i in range(6)], _filas(12))
    assert {h.veredicto for h in res} == {Veredicto.REVISAR}
    assert res[0].traza[-1] == ("crítico: ráfaga: «regla prueba_restauracion» marca 6 de 12 filas de Tabla 2 (§3); "
                                "parece una tabla mal leída, no defectos → Requiere revisión")


@pytest.mark.parametrize("marcadas, filas", [(5, 12), (9, 9), (3, 8)])  # menos de la mitad, o tabla de menos de 10
def test_por_debajo_de_la_mitad_o_en_tablas_pequenas_no_cambia(marcadas, filas):
    hs = [_marca(i) for i in range(marcadas)]
    assert _nodo(hs, _filas(filas)) == hs


def test_cada_regla_y_cada_tabla_se_cuentan_por_separado():
    hs = ([_marca(i) for i in range(3)] + [_marca(i, regla="regla plazo") for i in range(3, 6)]
          + [_marca(i, tabla="Tabla 3 (§4)") for i in range(3)])
    reqs = _filas(12) + _filas(12, tabla="Tabla 3 (§4)")
    assert {h.veredicto for h in _nodo(hs, reqs)} == {Veredicto.NO_CUMPLE}  # 3 + 3 de 12, y 3 de 12 en otra tabla


def test_solo_reglas_en_codigo_y_solo_la_regla_de_la_rafaga():
    auditor = [_marca(i, origen="auditor", regla="auditor: No cumple propuesto por el LLM") for i in range(12)]
    assert {h.veredicto for h in _nodo(auditor, _filas(12))} == {Veredicto.NO_CUMPLE}
    otra = _marca(0, regla="regla plazo")  # misma fila que la ráfaga, otra regla: se queda
    res = _nodo([_marca(i) for i in range(6)] + [otra], _filas(12))
    assert res[-1].veredicto == Veredicto.NO_CUMPLE and res[0].veredicto == Veredicto.REVISAR


# ---------------------------------------------------------------- ID no encontrado en un escaneado poco fiable


def _id_roto(regla="regla referencia", documento="SRS-X", documentos=(), tipo="Trazabilidad incorrecta"):
    return _h("R-1", documento=documento, documentos=list(documentos), tipo=tipo, traza=[regla])


def _nodo_salud(hallazgos, salud):
    return critico.nodo({"hallazgos": hallazgos, "requisitos": [], "salud": salud})["hallazgos"]


def test_referencia_rota_en_un_escaneado_poco_fiable_pasa_a_revision():
    [h] = _nodo_salud([_id_roto()], [_s(0.82, codigo="SRS-X")])
    assert h.veredicto == Veredicto.REVISAR
    assert h.traza[-1] == ("crítico: ID no encontrado en un escaneado con OCR poco fiable (SRS-X: confianza 82 % < 85 %); "
                           "puede estar mal leído → Requiere revisión")


def test_cruce_que_no_encuentra_el_id_en_el_documento_citado_escaneado():
    h = _id_roto("cruces: matriz", documento="IVS-X", documentos=["SRS-X"])
    assert _nodo_salud([h], [_s(0.82, codigo="SRS-X")])[0].veredicto == Veredicto.REVISAR
    assert _nodo_salud([h], [_s(0.87, codigo="SRS-X")])[0].veredicto == Veredicto.NO_CUMPLE  # como los del corpus real


@pytest.mark.parametrize("h", [
    _id_roto("regla plazo"),  # otra regla
    _id_roto("cruces: matriz", tipo="Inconsistencia"),  # método distinto, no ID no encontrado
    _id_roto(documento="NATIVO"),  # sin confianza: no es escaneado
])
def test_otras_reglas_otros_tipos_o_nativos_no_cambian(h):
    assert _nodo_salud([h], [_s(0.82, codigo="SRS-X")]) == [h]


def test_cruces_y_proveedores_cuentan_por_su_patron():
    hs = [_marca(i, regla="cruces: matriz") for i in range(5)] + [_marca(i, regla="cruces: evidencia") for i in range(5, 10)]
    assert {h.veredicto for h in _nodo(hs, _filas(12))} == {Veredicto.NO_CUMPLE}  # 5 y 5 de 12: no es ráfaga
    hs = [_marca(i, regla="cruces: matriz") for i in range(6)]
    assert {h.veredicto for h in _nodo(hs, _filas(12))} == {Veredicto.REVISAR}
