"""Conversor de la normativa sobre un extracto real del XML de la EASA (fixtures/normativa_extracto.xml)."""

import copy

import pytest
from lxml import etree

from src.config import FIXTURES
from src.esquemas import TipoClausula
from src.normativa.cargar import ER, W, calcular_parte, cargar, guardar, parsear_id

EXTRACTO = FIXTURES / "normativa_extracto.xml"

ESPERADO = {  # id → (tipo, padre)
    "Article 5 (2023/203)": (TipoClausula.NORMA, None),
    "GM1 Article 5(1) (2023/203)": (TipoClausula.GM, "Article 5 (2023/203)"),
    "IS.I.OR.205": (TipoClausula.NORMA, None),
    "AMC1 IS.I.OR.205(a)": (TipoClausula.AMC, "IS.I.OR.205"),
    "GM1 IS.I.OR.205": (TipoClausula.GM, "IS.I.OR.205"),
    "IS.D.OR.215": (TipoClausula.NORMA, None),
    "GM3 IS.D.OR.215(a)&(b)": (TipoClausula.GM, "IS.D.OR.215"),
    "IS.D.OR.225": (TipoClausula.NORMA, None),
    "AMC1 IS.D.OR.225": (TipoClausula.AMC, "IS.D.OR.225"),
}


@pytest.fixture(scope="module")
def resultado():
    return cargar(EXTRACTO)


@pytest.fixture(scope="module")
def clausulas(resultado):
    return {c.id: c for c in resultado.clausulas}


def test_ids_oficiales(clausulas):
    assert set(clausulas) == set(ESPERADO)


def test_tipos_y_padres(clausulas):
    for id_, (tipo, padre) in ESPERADO.items():
        assert clausulas[id_].tipo == tipo, id_
        assert clausulas[id_].padre == padre, id_


def test_parte_para_filtrar(clausulas):
    for id_, c in clausulas.items():
        esperado = "2023/203" if "Article" in id_ else ("IS.I.OR" if "IS.I.OR" in id_ else "IS.D.OR")
        assert c.parte == esperado, id_


@pytest.mark.parametrize("titulo, reglamento, parte_anexo, parte, avisa", [
    ("AMC1 IS.AR.205(a) Information security risk assessment", "2023/203", "IS.AR", "IS.AR", False),
    ("Appendix I — Examples", "2023/203", "IS.I.OR", "IS.I.OR", False),
    ("GM1 Article 3 — Definitions", "2022/1645", None, "2022/1645", False),
    ("IS.I.OR.205 Information security risk assessment", "2023/203", "IS.AR", "IS.I.OR", True),  # anexo equivocado
    ("Appendix I — Examples", "2023/203", "IS.X", "IS.X", True),  # parte fuera de la lista
])
def test_calcular_parte(titulo, reglamento, parte_anexo, parte, avisa):
    oficial = parsear_id(titulo, reglamento, parte_anexo)
    obtenida, aviso = calcular_parte(oficial, reglamento, parte_anexo)
    assert obtenida == parte
    assert (aviso is not None) == avisa


def test_ningun_texto_vacio(clausulas):
    for c in clausulas.values():
        assert c.texto.strip(), c.id
        assert c.titulo.strip(), c.id


def test_texto_limpio(clausulas):
    texto = clausulas["IS.I.OR.205"].texto
    # El tabulador tras la letra del apartado pasa a espacio; el encabezado y la fuente no entran.
    assert texto.startswith("(a) The organisation shall identify all its elements")
    assert "IS.I.OR.205 Information security risk assessment" not in texto
    assert "Regulation (EU) 2023/203" not in texto.splitlines()[0]
    for c in clausulas.values():
        assert " " not in c.texto and "  " not in c.texto, c.id


def test_titulo_sin_id(clausulas):
    assert clausulas["IS.I.OR.205"].titulo == "Information security risk assessment"
    assert clausulas["AMC1 IS.I.OR.205(a)"].titulo == "Information security risk assessment"


def test_fuente_con_revision_y_origen(clausulas):
    fuente = clausulas["AMC1 IS.I.OR.205(a)"].fuente
    assert fuente.startswith("Easy Access Rules for Information Security · Revision from December 2025")
    assert fuente.endswith("ED Decision 2023/009/R")


def test_descarta_lo_que_no_es_normativa(resultado):
    assert resultado.descartados == ["Disclaimer"]


def test_errata_de_tipo_en_el_indice_manda_el_id(resultado, clausulas):
    # El índice marca AMC1 IS.D.OR.225 como GM: se usa el tipo del ID y se avisa.
    assert clausulas["AMC1 IS.D.OR.225"].tipo == TipoClausula.AMC
    assert any("AMC1 IS.D.OR.225" in a for a in resultado.avisos)


def test_avisa_de_ids_repetidos(tmp_path):
    raiz = etree.parse(str(EXTRACTO)).getroot()
    tema = next(t for t in raiz.iter(f"{{{ER}}}topic") if t.get("source-title").startswith("IS.D.OR.225"))
    sdt = next(s for s in raiz.iter(f"{{{W}}}sdt")
               if s.find(f"{{{W}}}sdtPr/{{{W}}}id").get(f"{{{W}}}val") == tema.get("sdt-id"))
    copia_tema, copia_sdt = copy.deepcopy(tema), copy.deepcopy(sdt)
    copia_tema.set("sdt-id", "999")
    copia_sdt.find(f"{{{W}}}sdtPr/{{{W}}}id").set(f"{{{W}}}val", "999")
    tema.addnext(copia_tema)
    sdt.addnext(copia_sdt)
    ruta = tmp_path / "repetido.xml"
    etree.ElementTree(raiz).write(str(ruta), xml_declaration=True, encoding="utf-8")

    res = cargar(ruta)
    assert any(a.startswith("ID repetido: IS.D.OR.225") for a in res.avisos)


@pytest.mark.parametrize("titulo, reglamento, parte, id_", [
    ("AMC1 IS.AR.230(a)(1)(iv)&(a)(4) Record-keeping", None, None, "AMC1 IS.AR.230(a)(1)(iv)&(a)(4)"),
    ("GM1 IS.AR.215(b)&(c) Information security incidents", None, None, "GM1 IS.AR.215(b)&(c)"),
    ("5378459906000GM1 IS.AR.215(c) Information security incidents", None, None, "GM1 IS.AR.215(c)"),
    ("AMC1 IS.I.OR.205(a) Information security risk assessment", None, None, "AMC1 IS.I.OR.205(a)"),
    ("Article 3 – Definitions", "2022/1645", None, "Article 3 (2022/1645)"),
    ("Appendix I — Examples of threat scenarios", "2023/203", "IS.AR", "Appendix I (Part-IS.AR)"),
])
def test_parsear_id(titulo, reglamento, parte, id_):
    assert parsear_id(titulo, reglamento, parte).id == id_


def test_guardar_json_valido(tmp_path, resultado):
    import json

    from src.esquemas import Clausula

    ruta = tmp_path / "normativa.json"
    guardar(resultado.clausulas, ruta)
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    assert [Clausula.model_validate(d).id for d in datos] == [c.id for c in resultado.clausulas]
