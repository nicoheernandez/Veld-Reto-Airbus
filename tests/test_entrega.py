"""CSV de entrega (documento, ubicacion, tipo, clausula, justificacion) · puesto 5."""

import csv
import os

import pytest

import src.informe as informe
from src.esquemas import Cita, FilaSalida, Hallazgo, InformeAuditoria, Requisito
from src.informe import a_filas, a_html, entregar, escribir_csv, validar_csv


def _h(**kw):
    base = dict(id="H", tipo="No cumple", requisito_ids=["C2L-SEC-025"], veredicto="No cumple", justificacion="j",
                confianza=0.9, citas=[Cita(clausula_id="IS.I.OR.210", texto_literal="x")])
    return Hallazgo(**{**base, **kw})


REQ = [Requisito(id="C2L-SEC-025", texto="t", documento="SRS-SEC-C2L", ubicacion="C2L-SEC-025 (§6.4)")]


def test_solo_salen_defectos_y_con_ubicacion_del_requisito():
    filas = a_filas([_h(id="H-1"), _h(id="H-2", veredicto="Cumple"), _h(id="H-3", veredicto="Requiere revisión")], REQ)
    assert len(filas) == 1
    assert (filas[0].documento, filas[0].ubicacion, filas[0].clausula) == ("SRS-SEC-C2L", "C2L-SEC-025 (§6.4)", "IS.I.OR.210")


MISMO_ID = [Requisito(id="§3", texto="Texto de A", documento="DOC-A", ubicacion="§3 (A)", pagina=1),
            Requisito(id="§3", texto="Texto de B", documento="DOC-B", ubicacion="§3 (B)", pagina=2)]


def test_el_mismo_id_en_dos_documentos_no_se_mezcla():
    hs = [_h(id="H-1", documento="DOC-A", requisito_ids=["§3"]), _h(id="H-2", documento="DOC-B", requisito_ids=["§3"])]
    filas = a_filas(hs, MISMO_ID)
    assert [(f.documento, f.ubicacion, f.pagina) for f in filas] == [("DOC-A", "§3 (A)", 1), ("DOC-B", "§3 (B)", 2)]


def test_el_html_enseña_el_texto_de_su_documento_y_el_de_los_cruces():
    cruzado = Requisito(id="T-01", texto="Fila cruzada", documento="DOC-B")
    inf = InformeAuditoria(documento="d", sha256_documento="", normativa="n", requisitos=[*MISMO_ID, cruzado], hallazgos=[
        _h(id="H-1", documento="DOC-A", requisito_ids=["§3", "T-01"], documentos=["DOC-B"])])
    html = a_html(inf)
    assert "Texto de A" in html and "Fila cruzada" in html and "Texto de B" not in html


def test_lo_rechazado_por_el_revisor_no_sale():
    assert a_filas([_h(revision_humana="rechazado")], REQ) == []
    assert len(a_filas([_h(revision_humana="pendiente")], REQ)) == 1


def test_duplicados_se_quedan_con_el_de_mas_confianza():
    filas = a_filas([_h(id="H-1", confianza=0.6, justificacion="a"), _h(id="H-2", confianza=0.95, justificacion="b")], REQ)
    assert [f.justificacion for f in filas] == ["b"]


def test_la_misma_ubicacion_con_dos_tipos_es_una_fila():
    hs = [_h(id="H-1", tipo="Inconsistencia", confianza=0.7), _h(id="H-2", tipo="No cumple", confianza=0.8)]
    assert [f.tipo.value for f in a_filas(hs, REQ)] == ["No cumple"]


def _filas(*ubicaciones, requisitos=(), ids=None):
    """Un hallazgo por ubicación, con confianza decreciente, en el mismo documento."""
    hs = [_h(id=f"H-{n}", documento="DOC", ubicacion=u, requisito_ids=[ids[n] if ids else "SIN-REQUISITO"], confianza=0.9 - n / 100)
          for n, u in enumerate(ubicaciones)]
    return [f.ubicacion for f in a_filas(hs, list(requisitos))]


@pytest.mark.parametrize("a, b", [
    ("Tabla 3 (§5), R-17", "R-17 (§5)"),  # la regla y el auditor la escriben distinto
    ("Tabla 3 (§5), R-17", "tabla 3 (§ 5), R–17."),  # guiones, espacios, mayúsculas
    ("Tabla 1, cuenta u1005", "u1005"),
    ("VUL-2026-071 ↔ RFC-2026-014", "Tabla 1, VUL-2026-071"),
    ("Figura 1 (§2.3)", "Figura 1"),
    ("Tabla 1, IS.I.OR.205(a)", "IS.I.OR.205(a) (§4)"),
])
def test_lo_que_senala_lo_mismo_es_una_fila(a, b):
    assert _filas(a, b) == [a]


@pytest.mark.parametrize("a, b", [
    ("§5", "R-17 (§5)"),
    ("Tabla 3 (§5), R-17", "Tabla 3 (§5), R-18"),
    ("Capítulo 3 (documento completo)", "Capítulo 7 (documento completo)"),
    ("Tabla 1, u1005 (véase REG-FOR-2026)", "Tabla 1, u1007 (véase REG-FOR-2026)"),
    ("Tabla 1, IS.I.OR.205(a)", "Tabla 1, IS.I.OR.205(b)"),
    ("Tabla 2, IAM (2026-04-04 02:54)", "Tabla 3, IAM"),
    ("§1", "§13"),
])
def test_lo_que_senala_cosas_distintas_son_dos_filas(a, b):
    otro = Requisito(id="X-01", texto="t", documento="REG-FOR-2026")  # para que su código sea conocido
    assert _filas(a, b, requisitos=[otro]) == [a, b]


def test_manda_el_requisito_si_la_ubicacion_habla_de_el():
    turno = Requisito(id="adm-turno-a", texto="t", documento="DOC", ubicacion="Tabla 1, cuenta adm-turno-a")
    assert _filas("Tabla 1, cuenta adm-turno-a", "Cuenta adm-turno-a (Tabla 1)", requisitos=[turno],
                  ids=["adm-turno-a"] * 2) == ["Tabla 1, cuenta adm-turno-a"]
    parrafo = Requisito(id="§5", texto="t", documento="DOC", ubicacion="§5")
    assert len(_filas("DIR-04 (§5)", "DIR-05 (§5)", "§5", "Capítulo 7 (documento completo)", requisitos=[parrafo],
                      ids=["§5"] * 4)) == 4


def test_un_id_de_requisito_repetido_en_el_documento_no_identifica():
    filas = [Requisito(id="IAM", texto="t", documento="DOC", ubicacion=u) for u in ("Tabla 2, IAM", "Tabla 3, IAM")]
    assert _filas("Tabla 2, IAM", "Tabla 3, IAM", requisitos=filas, ids=["IAM"] * 2) == ["Tabla 2, IAM", "Tabla 3, IAM"]


def test_sin_documento_no_sale_y_se_apunta():
    errores = []
    assert a_filas([_h(requisito_ids=["NO-EXISTE"])], REQ, errores) == []
    assert errores == ["H no sale en el CSV: le falta el documento"]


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


@pytest.fixture
def excel(monkeypatch):
    """respuestas.csv abierto en Excel: Windows no deja sustituirlo (el CSV se escribe en un temporal y se cambia)."""
    original, intentos = os.replace, []

    def bloqueado(origen, destino):
        if str(destino).endswith("respuestas.csv"):
            intentos.append(destino)
            raise PermissionError(13, "abierto en Excel")
        return original(origen, destino)

    monkeypatch.setattr(informe.os, "replace", bloqueado)
    monkeypatch.setattr(informe, "ESPERAS_BLOQUEO", (0, 0))
    return intentos


def test_csv_abierto_en_otro_programa_va_a_otro_nombre(tmp_path, excel):
    res = entregar({"salida": str(tmp_path), "hallazgos": [_h()], "requisitos": REQ})
    assert "respuestas_" in res["entrega"] and res["filas"] == 1 and "abierto en otro programa" in res["errores"][0]
    assert validar_csv(res["entrega"]) == [] and len(excel) == 3  # antes de cambiar de nombre, se reintenta
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([os.path.basename(res["entrega"]),
                                                                  "respuestas_entrega.csv"])  # sin temporales


def test_el_csv_parcial_abierto_no_va_a_otro_nombre(tmp_path, excel):
    with pytest.raises(PermissionError):
        entregar({"salida": str(tmp_path), "hallazgos": [_h()], "requisitos": REQ}, parcial=True)
    assert list(tmp_path.iterdir()) == []  # ni uno por etapa ni temporales


def test_si_se_corta_a_mitad_queda_el_csv_anterior_entero(tmp_path, monkeypatch):
    ruta = escribir_csv(a_filas([_h()], REQ), tmp_path / "respuestas.csv")
    antes = ruta.read_bytes()
    filas = [FilaSalida(documento="D", ubicacion=f"R-{n}", tipo="No cumple", clausula="IS.I.OR.210", justificacion="j")
             for n in range(3)]
    original = FilaSalida.model_dump

    def corta(self, *args, **kw):
        if self.ubicacion == "R-2":
            raise KeyboardInterrupt  # p. ej. Ctrl+C o el límite de tiempo a mitad de escribir
        return original(self, *args, **kw)

    monkeypatch.setattr(FilaSalida, "model_dump", corta)
    with pytest.raises(KeyboardInterrupt):
        escribir_csv(filas, ruta)
    assert ruta.read_bytes() == antes and sorted(p.name for p in tmp_path.iterdir()) == ["respuestas.csv",
                                                                                         "respuestas_entrega.csv"]


def test_un_csv_parcial_invalido_no_sustituye_al_anterior(tmp_path):
    ruta = escribir_csv(a_filas([_h()], REQ), tmp_path / "respuestas.csv")
    antes = ruta.read_bytes()
    malas = [FilaSalida(documento="D", ubicacion="R-1", tipo="No cumple", clausula="IS.I.OR.210", justificacion="j")] * 2
    with pytest.raises(ValueError, match="fila repetida"):
        escribir_csv(malas, ruta, parcial=True)
    assert ruta.read_bytes() == antes and sorted(p.name for p in tmp_path.iterdir()) == ["respuestas.csv",
                                                                                         "respuestas_entrega.csv"]
    assert validar_csv(escribir_csv(malas, ruta)) != []  # el final se escribe igual: lo dice validar_csv y la CLI sale con 1


def test_respuestas_entrega_una_linea_por_fila_y_solo_5_columnas(tmp_path):
    hs = [_h(id="H-1", justificacion="Primera línea.\r\nSegunda\tlínea   y fin.\n",
             citas=[Cita(clausula_id="IS.I.OR.210", texto_literal="cita\ncon salto")]),  # evidencia con «\n»
          _h(id="H-2", documento="DOC-B", ubicacion="§2\n(Tabla 1)", requisito_ids=["NO-ESTA"], justificacion="b\n\nc")]
    filas = a_filas(hs, REQ)
    n = len(filas)
    ruta = escribir_csv(filas, tmp_path / "respuestas.csv")
    entrega = tmp_path / "respuestas_entrega.csv"
    datos = entrega.read_bytes()
    assert n == 2 and b"\r" not in datos and not datos.startswith(b"\xef\xbb\xbf")  # sin \r y sin BOM
    lineas = datos.decode("utf-8").split("\n")
    assert lineas[-1] == "" and len(lineas) - 1 == 1 + n  # termina en «\n»: 1 + n líneas
    assert lineas[0] == "documento,ubicacion,tipo,clausula,justificacion"
    leidas = list(csv.reader(lineas[1:-1]))
    assert all(len(f) == 5 for f in leidas)
    assert leidas[0][4] == "Primera línea. Segunda línea y fin." and leidas[1][1] == "§2 (Tabla 1)"
    assert validar_csv(entrega) == [] and validar_csv(ruta) == []
    assert informe.entrega_limpia(ruta) == entrega


def test_si_falla_respuestas_entrega_respuestas_csv_sale_igual(tmp_path, monkeypatch, caplog):
    filas = a_filas([_h()], REQ)
    (tmp_path / "antes").mkdir()
    antes = escribir_csv(filas, tmp_path / "antes" / "respuestas.csv")  # sin fallo, para comparar

    def falla(*args, **kw):
        raise OSError("disco lleno")

    monkeypatch.setattr(informe, "escribir_entrega", falla)
    ruta = escribir_csv(filas, tmp_path / "respuestas.csv")
    assert ruta == tmp_path / "respuestas.csv" and ruta.read_bytes() == antes.read_bytes()
    assert validar_csv(ruta) == [] and not (tmp_path / "respuestas_entrega.csv").exists()
    assert any("respuestas_entrega: OSError: disco lleno" in r.getMessage() for r in caplog.records)
    assert entregar({"salida": str(tmp_path / "x"), "hallazgos": [_h()], "requisitos": REQ})["filas"] == 1  # ni la ejecución


def test_un_caracter_que_no_existe_en_utf8_no_rompe_el_csv(tmp_path):
    ruta = escribir_csv(a_filas([_h(justificacion="texto \ud800 roto")], REQ), tmp_path / "r.csv")
    assert validar_csv(ruta) == []


def test_validador_detecta_errores_de_formato(tmp_path):
    ruta = tmp_path / "malo.csv"
    ruta.write_text("documento,ubicacion,tipo,clausula,justificacion\n"
                    "SRS-X,SEC-REQ-001,Defecto,210,j\nSRS-X,SEC-REQ-001,No cumple,IS.I.OR.210,j\n", encoding="utf-8")
    problemas = validar_csv(ruta)
    assert any("tipo" in p for p in problemas) and any("cláusula" in p for p in problemas)
    assert any("repetida" in p for p in problemas)
