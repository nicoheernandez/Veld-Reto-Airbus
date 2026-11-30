"""Informe HTML exportable · puesto 5."""

import csv

import pytest
from lxml import html as lxml_html

from src.esquemas import Cita, Documento, Hallazgo, InformeAuditoria, Requisito
from src.informe import a_filas, a_html, elegir, generar, lote


def _h(**kw):
    base = dict(id="H-1", tipo="No cumple", requisito_ids=["R-1"], veredicto="No cumple", justificacion="Motivo",
                confianza=0.9, documento="DOC-A", clausula="IS.I.OR.210",
                citas=[Cita(clausula_id="DOC-A R-1", texto_literal="30 días", tipo="documento", verificada=True)])
    return Hallazgo(**{**base, **kw})


REQ = [
    Requisito(id="R-1", texto="Se revoca en 30 días <script>alert(1)</script>", documento="DOC-A", ubicacion="R-1 (§6.4)", pagina=4),
    Requisito(id="R-2", texto="Se recomienda cifrar", documento="DOC-A", ubicacion="R-2 (§6.5)"),
    Requisito(id="R-1", texto="Otro texto", documento="DOC-B", ubicacion="R-1 (§2)"),
]
HALLAZGOS = [
    _h(id="H-5", requisito_ids=["R-2"], veredicto="Requiere revisión", justificacion="Dudoso"),
    _h(id="H-1", texto_resaltado="30 días"),
    _h(id="H-2", requisito_ids=["R-2"], tipo="Trazabilidad incorrecta", clausula="—",
       citas=[Cita(clausula_id="DOC-A R-2", texto_literal="no está", tipo="documento")]),
    _h(id="H-3", documento="DOC-B", tipo="Inconsistencia", revision_humana="aprobado", comentario_revisor="De acuerdo <b>",
       traza=["revisión humana: aprobado por Ana (2026-11-25)"]),
    _h(id="H-4", confianza=0.5, justificacion="Repetido de H-1"),
    _h(id="H-6", documento="DOC-B", veredicto="Cumple", justificacion="Todo en orden"),
    _h(id="H-7", documento="DOC-B", ubicacion="Tabla 9, fila X", revision_humana="rechazado", justificacion="Descartado"),
]
DOCS = [Documento(codigo="DOC-A", familia="01_especificaciones", titulo="Especificación & alcance", version="2.0"),
        Documento(codigo="DOC-B", familia="05_registros"), Documento(codigo="DOC-C", familia="09_auditorias")]
INF = InformeAuditoria(documento="C:/ruta/larga.pdf · C:/otra.pdf", sha256_documento="abc123", normativa="Part-IS <2023>",
                       documentos=["DOC-A", "DOC-B"], requisitos=REQ, hallazgos=HALLAZGOS, clausulas_sin_cubrir=["IS.I.OR.255"])


@pytest.fixture(scope="module")
def pagina():
    return lxml_html.document_fromstring(a_html(INF, DOCS))


def texto(nodo):
    return " ".join(nodo.text_content().split())


def tabla(pagina, titulo):
    """Filas de la tabla de una sección, sin la cabecera."""
    return [[texto(c) for c in tr.xpath("th|td")] for tr in pagina.xpath(f"//section[h2='{titulo}']//tbody/tr")]


def articulo(pagina, id_):
    return next((a for a in pagina.xpath("//article") if id_ in [texto(s) for s in a.xpath("div/span")]), None)


def test_un_defecto_del_informe_es_una_fila_del_csv():
    assert list(elegir(HALLAZGOS, REQ)) == [1, 2, 3]  # el repetido, el rechazado, el dudoso y el conforme no salen
    assert list(elegir(HALLAZGOS, REQ).values()) == a_filas(HALLAZGOS, REQ)


def test_cifras_de_cabecera(pagina):
    cifras = {texto(d.xpath("small")[0]): texto(d.xpath("b")[0]) for d in pagina.xpath("//*[@class='cifras']/div")}
    assert cifras == {"defectos (filas del CSV)": "3", "documentos con defectos": "2 de 3",
                      "hallazgos que requieren revisión": "1", "comprobaciones conformes": "1",
                      "citas verificadas en la fuente": "5 de 6", "defectos aprobados por un revisor": "1 de 3"}


def test_familias_por_tipo(pagina):
    # documentos, sin auditar, No cumple, Inconsistencia, Cobertura, Trazabilidad, No verificable, total
    assert tabla(pagina, "Defectos por familia y tipo") == [
        ["01_especificaciones", "1", "0", "1", "0", "0", "1", "0", "2"],
        ["05_registros", "1", "0", "0", "1", "0", "0", "0", "1"],
        ["09_auditorias", "1", "1", "0", "0", "0", "0", "0", "0"]]


def test_tipos_y_clausulas_de_mas_a_menos(pagina):
    assert [f[1] for f in tabla(pagina, "Tipos de defecto")] == ["1", "1", "1", "0", "0"]
    assert tabla(pagina, "Cláusulas más incumplidas") == [["IS.I.OR.210", "2"], ["—referencia rota", "1"]]


def test_por_documento_y_enlace_a_su_detalle(pagina):
    assert tabla(pagina, "Por documento") == [
        ["DOC-A", "01_especificaciones", "2", "2", "1", "0"], ["DOC-B", "05_registros", "1", "1", "0", "1"],
        ["DOC-C", "09_auditorias", "⚠ sin auditar"]]
    ids = pagina.xpath("//@id")
    assert len(ids) == len(set(ids)) and {a[1:] for a in pagina.xpath("//a/@href")} == set(ids)
    assert [texto(t) for t in pagina.xpath("//h3")] == ["DOC-A · Especificación & alcance · v2.0", "DOC-B"]


def test_lo_que_no_se_ha_podido_leer_se_dice(pagina):
    assert lote(INF, DOCS) == (["DOC-A", "DOC-B", "DOC-C"], ["DOC-C"])
    aviso = texto(pagina.xpath("//header/p[@class='aviso']")[0])
    assert aviso.startswith("⚠ 1 documento sin auditar") and "DOC-C" in aviso
    assert not lxml_html.document_fromstring(a_html(INF, DOCS[:2])).xpath("//*[@class='aviso']")


def test_detalle_de_un_hallazgo(pagina):
    a = articulo(pagina, "H-1")
    assert [texto(m) for m in a.xpath(".//mark")] == ["30 días"]
    assert {"R-1 (§6.4)", "No cumple", "IS.I.OR.210", "confianza 90%", "revisión: pendiente"} <= {texto(e) for e in a.xpath("div/*")}
    assert "(documento, sin verificar): «no está»" in texto(articulo(pagina, "H-2"))
    assert "página 4" in texto(a) and "(documento, verificada): «30 días»" in texto(a) and "no sale" not in texto(a)


def test_la_decision_del_revisor_queda_en_el_informe(pagina):
    t = texto(articulo(pagina, "H-3"))
    assert "revisión: aprobado" in t and "De acuerdo <b>" in t and "aprobado por Ana (2026-11-25)" in t


def test_dice_por_que_un_no_cumple_no_sale_en_el_csv(pagina):
    assert "no sale en el CSV (otro hallazgo señala lo mismo" in texto(articulo(pagina, "H-4"))
    rechazado = texto(articulo(pagina, "H-7"))
    assert "no sale en el CSV" in rechazado and "otro hallazgo" not in rechazado
    assert "no sale" not in texto(articulo(pagina, "H-5"))  # un «Requiere revisión» no se espera en el CSV


def test_orden_del_detalle_y_conformes_fuera(pagina):
    ids = [next(h.id for h in HALLAZGOS if a is articulo(pagina, h.id)) for a in pagina.xpath("//article")]
    assert ids == ["H-1", "H-2", "H-5", "H-4", "H-3", "H-7"]  # por documento, y lo que sale en el CSV primero
    assert "Todo en orden" not in texto(pagina)  # los conformes solo se cuentan


def test_el_texto_de_los_documentos_no_se_interpreta_como_html(pagina):
    assert not pagina.xpath("//script") and "<script>alert(1)</script>" in texto(articulo(pagina, "H-1"))
    assert "Part-IS <2023>" in texto(pagina)


def test_es_un_solo_archivo_sin_recursos_externos_ni_rutas_del_equipo(pagina):
    crudo = a_html(INF, DOCS)
    assert "http" not in crudo and "url(" not in crudo and not pagina.xpath("//*[@src] | //link")
    assert "C:/ruta" not in crudo  # las rutas de los PDF son del equipo que audita


def test_sin_familias_no_se_enseña_su_tabla():
    crudo = a_html(INF)
    assert "Defectos por familia" not in crudo and "Por documento" in crudo


def test_informe_vacio():
    vacio = InformeAuditoria(documento="", sha256_documento="", normativa="n", requisitos=[], hallazgos=[])
    p = lxml_html.document_fromstring(a_html(vacio))
    assert texto(p.xpath("//*[@class='lider']/b")[0]) == "0" and "Ninguno" in texto(p)


def test_un_hallazgo_sin_documento_no_se_pierde():
    suelto = _h(documento=None, requisito_ids=["X-9"])
    p = lxml_html.document_fromstring(a_html(INF.model_copy(update={"hallazgos": [suelto]}), DOCS))
    assert texto(p.xpath("//h3")[0]) == "Sin documento" and "le falta el documento" in texto(p.xpath("//article")[0])


def test_generar_escribe_el_mismo_numero_de_defectos_que_el_csv(tmp_path):
    generar({"salida": str(tmp_path), "requisitos": REQ, "hallazgos": HALLAZGOS, "documentos_info": DOCS})
    p = lxml_html.document_fromstring((tmp_path / "informe.html").read_text(encoding="utf-8"))
    with open(tmp_path / "respuestas.csv", encoding="utf-8", newline="") as f:
        assert texto(p.xpath("//*[@class='lider']/b")[0]) == str(len(list(csv.DictReader(f))))
    assert "⚠ sin auditar" in texto(p)


def test_tema_claro_u_oscuro_y_secciones_plegables_sin_javascript(pagina):
    # Logotipo de Veld y botón de tema como el de la web (sistema → claro → oscuro); cada sección se pliega desde su
    # título. Todo con CSS
    assert pagina.xpath("//header//*[@class='logo'][@role='img']/@aria-label") == ["Veld"]
    assert pagina.xpath("//header//input[@name='tema']/@value") == ["sistema", "claro", "oscuro"]
    assert pagina.xpath("//header//input[@name='tema'][@checked]/@value") == ["sistema"]
    assert all(s.xpath("h2/label/input[@type='checkbox'][@checked]") for s in pagina.xpath("//section"))
    crudo = a_html(INF, DOCS)
    assert "prefers-color-scheme:dark" in crudo and "@media print" in crudo and not pagina.xpath("//script")
    # Mismo orden que el Inicio de la web: qué se ha encontrado, dónde y el detalle al final
    assert [texto(h) for h in pagina.xpath("//section/h2")] == [
        "Tipos de defecto", "Cláusulas más incumplidas", "Por documento", "Defectos por familia y tipo", "Hallazgos por documento"]
