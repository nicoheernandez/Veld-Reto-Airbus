"""CSV de entrega (documento, ubicacion, tipo, clausula, justificacion) · puesto 5."""

import csv

from src.esquemas import Cita, Hallazgo, Requisito
from src.informe import a_filas, escribir_csv, validar_csv


def _h(**kw):
    base = dict(id="H", tipo="No cumple", requisito_ids=["C2L-SEC-025"], veredicto="No cumple", justificacion="j",
                confianza=0.9, citas=[Cita(clausula_id="IS.I.OR.210", texto_literal="x")])
    return Hallazgo(**{**base, **kw})


REQ = [Requisito(id="C2L-SEC-025", texto="t", documento="SRS-SEC-C2L", ubicacion="C2L-SEC-025 (§6.4)")]


def test_solo_salen_defectos_y_con_ubicacion_del_requisito():
    filas = a_filas([_h(id="H-1"), _h(id="H-2", veredicto="Cumple"), _h(id="H-3", veredicto="Requiere revisión")], REQ)
    assert len(filas) == 1
    assert (filas[0].documento, filas[0].ubicacion, filas[0].clausula) == ("SRS-SEC-C2L", "C2L-SEC-025 (§6.4)", "IS.I.OR.210")


def test_lo_rechazado_por_el_revisor_no_sale():
    assert a_filas([_h(revision_humana="rechazado")], REQ) == []
    assert len(a_filas([_h(revision_humana="pendiente")], REQ)) == 1


def test_duplicados_se_quedan_con_el_de_mas_confianza():
    filas = a_filas([_h(id="H-1", confianza=0.6, justificacion="a"), _h(id="H-2", confianza=0.95, justificacion="b")], REQ)
    assert [f.justificacion for f in filas] == ["b"]


def test_clausula_explicita_y_guion_sin_norma():
    h = _h(id="H-1", tipo="Trazabilidad incorrecta", clausula=None,
           citas=[Cita(clausula_id="SRS-SEC-C2L C2L-SEC-025", texto_literal="t", tipo="documento")])
    assert a_filas([h], REQ)[0].clausula == "—"
    # Guía §4: un único punto, sin apartados
    assert a_filas([_h(clausula="IS.I.OR.205/.210")], REQ)[0].clausula == "IS.I.OR.205"
    assert a_filas([_h(clausula="IS.I.OR.245(a)")], REQ)[0].clausula == "IS.I.OR.245"


def test_csv_con_cabecera_oficial(tmp_path):
    ruta = tmp_path / "respuestas.csv"
    escribir_csv(a_filas([_h()], REQ), ruta)
    filas = list(csv.DictReader(open(ruta, encoding="utf-8")))
    assert list(filas[0])[:5] == ["documento", "ubicacion", "tipo", "clausula", "justificacion"]
    assert filas[0]["tipo"] == "No cumple"
    assert validar_csv(ruta) == []


def test_validador_detecta_errores_de_formato(tmp_path):
    ruta = tmp_path / "malo.csv"
    ruta.write_text("documento,ubicacion,tipo,clausula,justificacion\n"
                    "SRS-X,SEC-REQ-001,Defecto,210,j\nSRS-X,SEC-REQ-001,No cumple,IS.I.OR.210,j\n", encoding="utf-8")
    problemas = validar_csv(ruta)
    assert any("tipo" in p for p in problemas) and any("cláusula" in p for p in problemas)
    assert any("repetida" in p for p in problemas)
