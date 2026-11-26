"""Tests de contrato: los fixtures cumplen los esquemas y las reglas básicas se respetan."""

import pytest
from pydantic import ValidationError

from src.agentes.comun import cargar_fixture
from src.esquemas import (Clausula, Documento, FilaSalida, Hallazgo, InformeAuditoria, Parametro, Requisito,
                          SaludDocumento, TipoHallazgo)


def test_fixtures_validan_contra_esquemas():
    assert cargar_fixture("requisitos_ejemplo", Requisito)
    assert cargar_fixture("clausulas_ejemplo", Clausula)
    assert cargar_fixture("hallazgos_ejemplo", Hallazgo)
    assert cargar_fixture("parametros_ejemplo", Parametro)
    assert cargar_fixture("documentos_ejemplo", Documento)
    assert cargar_fixture("salud_ejemplo", SaludDocumento)


@pytest.mark.parametrize("escrito", ["ambar", "Ámbar", "ÁMBAR", " ámbar "])
def test_salud_ambar_con_o_sin_tilde(escrito):
    assert SaludDocumento(archivo="a.pdf", estado=escrito).estado == "ambar"


@pytest.mark.parametrize("campos", [{"archivo": "a.pdf", "estado": "morado"}, {"archivo": "a.pdf"}, {"estado": "verde"}])
def test_salud_sin_archivo_o_con_un_estado_que_no_es_del_semaforo_no_vale(campos):
    with pytest.raises(ValidationError):
        SaludDocumento(**campos)


def test_salud_codigo_y_motivos_son_opcionales():
    s = SaludDocumento(archivo="a.pdf", estado="rojo")
    assert (s.codigo, s.motivos, s.confianza_ocr) == ("", [], None)


def test_un_campo_nuevo_de_salud_se_ignora_y_no_tumba_el_semaforo():
    """salud.py puede añadir campos antes de que el contrato los conozca: el semáforo sigue valiendo."""
    s = SaludDocumento.model_validate({"archivo": "a.pdf", "estado": "verde", "paginas_sin_texto": 0})
    assert s.estado == "verde" and "paginas_sin_texto" not in s.model_dump()


@pytest.mark.parametrize("confianza", [-0.1, 1.5])
def test_la_confianza_del_ocr_va_de_0_a_1(confianza):
    with pytest.raises(ValidationError):
        SaludDocumento(archivo="a.pdf", estado="ambar", confianza_ocr=confianza)


def test_un_informe_sin_salud_sigue_valiendo():
    """Los informe.json de antes de la salud se abren igual en el panel."""
    inf = InformeAuditoria.model_validate({"documento": "d", "sha256_documento": "", "normativa": "n",
                                          "requisitos": [], "hallazgos": []})
    assert inf.salud == []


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


def test_celdas_dudosas_es_opcional_y_no_rompe_informes_antiguos():
    """issue-16: `Requisito.celdas_dudosas` es opcional ({} por defecto) y un informe.json de antes se sigue abriendo."""
    sin = Requisito(id="R-1", texto="t", documento="DOC")
    assert sin.celdas_dudosas == {}
    con = Requisito(id="R-2", texto="t", documento="DOC", celdas_dudosas={"Fecha": "fecha fuera de rango"})
    assert Requisito.model_validate_json(con.model_dump_json()).celdas_dudosas == {"Fecha": "fecha fuera de rango"}
    antiguo = {"documento": "d", "sha256_documento": "", "normativa": "n",
               "requisitos": [{"id": "R-1", "texto": "t", "documento": "DOC"}], "hallazgos": []}
    assert InformeAuditoria.model_validate(antiguo).requisitos[0].celdas_dudosas == {}
    with pytest.raises(ValidationError):
        Requisito(id="R-3", texto="t", documento="DOC", celdas_dudosas=["Fecha"])
