"""Tests del extractor (puesto 1). Sin red y sin el corpus: los PDF se generan con PyMuPDF en tmp_path."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from src.agentes import extractor as ex
from src.esquemas import Documento, Parametro, Requisito

# ---------------------------------------------------------------- Utilidades para fabricar PDF


def _tabla(page: pymupdf.Page, x0: float, y0: float, anchos: list[float], filas: list[list[str]], alto: float = 18) -> float:
    """Dibuja una tabla con bordes (como las de Chromium) y devuelve la y final."""
    x1 = x0 + sum(anchos)
    for i, fila in enumerate(filas):
        y = y0 + i * alto
        x = x0
        for ancho, texto in zip(anchos, fila):
            page.insert_textbox(pymupdf.Rect(x + 2, y + 3, x + ancho - 2, y + alto), texto, fontsize=8)
            x += ancho
    yf = y0 + len(filas) * alto
    for i in range(len(filas) + 1):
        page.draw_line((x0, y0 + i * alto), (x1, y0 + i * alto))
    x = x0
    for ancho in [0, *anchos]:
        x += ancho
        page.draw_line((x, y0), (x, yf))
    return yf


def _portada(page: pymupdf.Page, codigo: str, version: str, tipo: str | None = None, titulo: str = "Documento de prueba") -> float:
    y = 50
    for linea in [titulo, "NIMBUS Aerospace"]:
        page.insert_text((50, y), linea, fontsize=12)
        y += 18
    pares = [["Documento", codigo], ["Versión", version], ["Clasificación", "UNCLASSIFIED"]]
    if tipo:
        pares.append(["Tipo de documento", tipo])
    y = _tabla(page, 50, y, [120, 300], pares)
    page.insert_text((50, y + 20), "Documento de ejemplo generado para el reto.", fontsize=8)
    return y + 40


def pdf_con_texto(ruta: Path, codigo="SRS-SEC-ABC", version="2.0", tipo="Especificación de requisitos de seguridad (SRS)",
                  historial=(("1.0", "2026-01-10"), ("2.0", "2026-03-15"))) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    page = doc.new_page()
    y = _portada(page, codigo, version, tipo)
    page.insert_text((50, y), "Historial de revisiones", fontsize=10)
    _tabla(page, 50, y + 10, [60, 90, 120, 150], [["Versión", "Fecha", "Autor", "Cambios"],
                                                  *[[v, f, "A. Autor", "Cambio"] for v, f in historial]])
    doc.save(ruta)
    return ruta


def pdf_escaneado(ruta: Path, paginas: int = 2) -> Path:
    """Solo imágenes, sin capa de texto (como las declaraciones de proveedor y las auditorías)."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), False)
    pix.clear_with(200)
    for _ in range(paginas):
        page = doc.new_page()
        page.insert_image(page.rect, pixmap=pix)
    doc.save(ruta)
    return ruta


# ---------------------------------------------------------------- Modo demo


def test_demo_devuelve_fixtures():
    assert all(isinstance(r, Requisito) for r in ex.extraer(None, demo=True))
    assert all(isinstance(d, Documento) for d in ex.documentos(None, demo=True))
    assert all(isinstance(p, Parametro) for p in ex.parametros(None, demo=True))


def test_nodo_demo():
    salida = ex.nodo({"demo": True})
    assert set(salida) == {"requisitos"} and salida["requisitos"]


# ---------------------------------------------------------------- Paso 1 · cabecera → Documento


def test_cabecera_desde_texto_sin_bordes():
    """Portada de LibreOffice: tabla sin bordes, valores partidos en varias líneas y guion de fin de línea."""
    texto = (
        "Declaración de Seguridad\nCuestionario de seguridad — respuesta\nDocumento\nSUP-SEC-XYZ\nVersión\n1.0\n"
        "Clasificación\nUNCLASSIFIED — DOCUMENTO \n(uso interno)\nProveedor\nACME (ficticio)\n"
        "Marco de referencia\nRequisitos (Part-\nIS.I.OR.235 y asociados)\nDocumento de ejemplo generado.\n1. Objeto\n"
    )
    titulo, cab = ex.cabecera(texto)
    assert titulo == "Declaración de Seguridad Cuestionario de seguridad — respuesta"
    assert cab["documento"] == "SUP-SEC-XYZ"
    assert cab["version"] == "1.0"
    assert cab["clasificacion"] == "UNCLASSIFIED — DOCUMENTO (uso interno)"
    assert cab["marco de referencia"] == "Requisitos (Part-IS.I.OR.235 y asociados)"


def test_cabecera_no_sigue_en_el_historial():
    texto = "T\nDocumento\nX-1\nVersión\n3.0\nHistorial de revisiones\nVersión\nFecha\n0.9\n"
    assert ex.cabecera(texto)[1] == {"documento": "X-1", "version": "3.0"}


@pytest.mark.parametrize("tipo, titulo, nivel", [
    ("Estándar corporativo (documento de referencia)", "", "estandar"),
    ("Estándar corporativo — versión sustituida, sin validez", "", "estandar"),
    ("Lista maestra (documento de referencia)", "", "lista_maestra"),
    ("Registro operativo", "", "registro"),
    ("Documento de control de interfaz (ICD)", "", "especificacion"),
    ("Manual del ISMS (ISMM)", "", "politica"),
    ("", "Procedimiento de Respuesta a Incidentes", "procedimiento"),
    ("", "Declaración de Seguridad del Proveedor", "registro"),
    ("", "Algo sin pistas", "otro"),
])
def test_nivel(tipo, titulo, nivel):
    assert ex._nivel(tipo, titulo) == nivel


def test_documento_con_texto(tmp_path):
    ruta = pdf_con_texto(tmp_path / "01_especificaciones" / "Doc_099_SRS-SEC-ABC_especificacion.pdf")
    d = ex.documento(ruta)
    assert d.codigo == "SRS-SEC-ABC"
    assert d.version == "2.0"
    assert d.fecha == "2026-03-15"  # la fila del historial de la versión actual, no la última fecha cualquiera
    assert d.familia == "01_especificaciones"
    assert d.nivel == "especificacion"
    assert d.escaneado is False and d.vigente is None
    assert d.titulo.startswith("Documento de prueba")


def test_fecha_es_la_de_la_version_actual(tmp_path):
    ruta = pdf_con_texto(tmp_path / "a.pdf", version="1.0", historial=(("1.0", "2026-01-10"), ("2.0", "2026-03-15")))
    assert ex.documento(ruta).fecha == "2026-01-10"


def _pdf_lineas(ruta: Path, lineas: list[str]) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    page = doc.new_page()
    for i, linea in enumerate(lineas):
        page.insert_text((50, 50 + 14 * i), linea, fontsize=9)
    doc.save(ruta)
    return ruta


def test_fecha_de_corte_manda_sobre_el_historial(tmp_path):
    ruta = pdf_con_texto(tmp_path / "r.pdf", tipo="Registro operativo")
    doc = pymupdf.open(ruta)
    doc[0].insert_text((50, 700), "Registro del ISMS. Fecha de corte del", fontsize=9)
    doc[0].insert_text((50, 712), "registro: 2027-01-31.", fontsize=9)
    doc.saveIncr()
    doc.close()
    assert ex.documento(ruta).fecha == "2027-01-31"


@pytest.mark.parametrize("lineas, esperada", [
    (["Registro de altas", "Documento", "REG-X-1", "Versión", "1.0", "Fecha de emisión: 2027-02-03"], "2027-02-03"),
    (["Registro de altas", "Documento", "REG-X-1", "Versión", "1.0", "1. Objeto",
      "Cubre el periodo del 2027-01-01 al 2027-03-31."], "2027-03-31"),
    (["Registro de altas", "Documento", "REG-X-1", "Versión", "1.0", "ID-1 2027-01-05", "ID-2 2027-04-09", "ID-3 2027-02-01"],
     "2027-04-09"),  # última entrada de un registro
    (["Procedimiento de algo", "Documento", "PR-X-1", "Versión", "1.0", "Se revisa cada 2027-04-09."], None),  # no es registro
    (["Registro de altas", "Documento", "REG-X-1", "Versión", "1.0", "Sin fechas."], None),
])
def test_fecha_sin_historial(tmp_path, lineas, esperada):
    assert ex.documento(_pdf_lineas(tmp_path / "x.pdf", lineas)).fecha == esperada


def test_documento_escaneado_usa_el_nombre_de_fichero(tmp_path):
    ruta = pdf_escaneado(tmp_path / "04_proveedores" / "Doc_037_SUP-SEC-HAL_declaracion_de_seguridad.pdf")
    d = ex.documento(ruta)
    assert d.escaneado is True
    assert d.codigo == "SUP-SEC-HAL"
    assert d.familia == "04_proveedores"


def test_documentos_expande_carpetas_y_no_duplica(tmp_path):
    a = pdf_con_texto(tmp_path / "00_x" / "a.pdf", codigo="AAA-SEC-1")
    pdf_con_texto(tmp_path / "01_y" / "b.pdf", codigo="BBB-SEC-2")
    (tmp_path / "notas.md").write_text("no es un pdf", encoding="utf-8")
    docs = ex.documentos([tmp_path, a])
    assert [d.codigo for d in docs] == ["AAA-SEC-1", "BBB-SEC-2"]


def test_codigo_fichero():
    assert ex._codigo_fichero(Path("Doc_016_STD-SEC-001_estandar_corporativo.pdf")) == "STD-SEC-001"
    assert ex._codigo_fichero(Path("Doc_051_LOG-INC-2025-S2_registro.pdf")) == "LOG-INC-2025-S2"
    assert ex._codigo_fichero(Path("Doc_1_Especificacion_Requisitos.pdf")) is None


def test_limpiar():
    assert ex.limpiar("ISMS-POL-\nNIMBUS") == "ISMS-POL-NIMBUS"
    assert ex.limpiar("  a \n  b\tc ") == "a b c"
    assert ex.limpiar(None) == ""


def test_interruptor_de_layout_de_pymupdf_existe():
    """El extractor apaga el modelo de layout con este atributo interno; si PyMuPDF lo quita, hay que revisarlo."""
    assert isinstance(getattr(pymupdf, "_layout_enabled", None), bool)


# ---------------------------------------------------------------- Paso 2 · prosa → Requisito


class _Escritor:
    """Escribe líneas con estilo (negrita/tamaño) en páginas A4, con cabecera y pie repetidos como la plantilla."""

    def __init__(self, cabecera: str = "QRX-DOC-77 v9.1 — copia controlada"):
        self.doc = pymupdf.open()
        self.cabecera = cabecera
        self.y = 0.0
        self._pagina()

    def _pagina(self):
        self.page = self.doc.new_page(width=595, height=842)
        self._html(self.page, 40, 18, self.cabecera, 6)
        self.y = 60.0

    @staticmethod
    def _html(page, x, y, html, tam):
        # insert_htmlbox usa fuentes Unicode internas (la Helvetica base no tiene la raya «—»).
        page.insert_htmlbox(pymupdf.Rect(x, y, 560, y + tam * 2), f'<p style="font-size:{tam}pt;margin:0">{html}</p>')

    def linea(self, texto: str, tam: float = 10, negrita: bool = False, salto: float = 13.5):
        if self.y > 780:
            self._pagina()
        self._html(self.page, 45, self.y, f"<b>{texto}</b>" if negrita else texto, tam)
        self.y += salto

    def req(self, ident: str, *resto: str):
        """Primera línea con el ID en negrita y el texto normal, como en los SRS."""
        self.linea(f"<b>{ident} —</b> {resto[0]}")
        for r in resto[1:]:
            if r:
                self.linea(r)
        self.y += 11  # separación entre párrafos

    def guardar(self, ruta: Path) -> Path:
        n = self.doc.page_count
        for i, page in enumerate(self.doc, start=1):
            self._html(page, 280, 822, f"Página {i} de {n}", 6)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save(ruta)
        return ruta


def pdf_prosa(ruta: Path) -> Path:
    w = _Escritor()
    w.linea("Especificación sintética", 16, True, 20)
    for k, v in (("Documento", "QRX-DOC-77"), ("Versión", "9.1")):
        w.linea(k, 9)
        w.linea(v, 9)
    w.linea("1. Objeto", 13, True, 20)
    w.linea("Este documento sirve para probar el extractor con una maqueta distinta.")
    w.y += 11
    w.linea("3. Requisitos de la plataforma", 13, True, 20)
    w.linea("3.1 Accesos (IS.I.OR.210)", 11.5, True, 18)
    w.linea("Los accesos se gestionan de forma centralizada.")
    w.y += 11
    w.req("QRX-REQ-101", "Toda cuenta deberá revocarse en un máximo de 8 horas tras la baja,",
          "según el procedimiento ZZ-PROC-04 v2.0. Tipo: Tratamiento · IS.I.OR.210 · Verif.: Inspección.")
    w.req("QRX-REQ-102", "El sistema deberá aplicar, en este orden, los pasos siguientes:")
    w.y -= 11
    w.linea("1. bloquear la cuenta;")
    w.y += 6
    w.linea("2. registrar el motivo. Tipo: Tratamiento · IS.I.OR.205 / .210 · Verif.: Prueba.")
    w.y += 11
    w.linea("3.1.2 Revocación urgente", 11.5, True, 18)
    while w.y < 770:
        w.linea("Texto de relleno para llevar el siguiente requisito al final de la página.")
    w.req("QRX-REQ-103", "Las revocaciones urgentes deberán ejecutarse sin demora y registrarse con su hora y su")
    w.y = 900  # fuerza salto de página: la continuación va arriba de la siguiente
    w.linea("autor. Tipo: Registros · IS.I.OR.245 · Verif.: Revisión.")
    w.y += 11
    w.linea("4. Procedimiento", 13, True, 20)
    w.linea("Los pasos del procedimiento son:")
    w.y += 11
    w.linea("1. Recibir la solicitud", 10, True)  # lista en negrita: no es un apartado (retrocede de 4 a 1)
    w.linea("2. Aprobarla", 10, True)
    w.y += 11
    w.req("PAU-07", "La directiva se aplica a todo el personal. Tipo: Personal · IS.I.OR.240 · Verif.: Revisión.")
    w.req("QRX-REQ-101", "Identificador repetido a propósito. Tipo: Riesgo · IS.I.OR.205 · Verif.: Análisis.")
    w.linea("Fin del documento QRX-DOC-77 v9.1.")
    return w.guardar(ruta)


@pytest.fixture(scope="module")
def reqs_prosa(tmp_path_factory):
    ruta = pdf_prosa(tmp_path_factory.mktemp("prosa") / "01_especificaciones" / "Doc_900_QRX-DOC-77_sintetico.pdf")
    todos = ex.extraer([ruta])
    return {r.ubicacion: r for r in todos}, todos


def test_prosa_un_requisito_por_id_con_su_apartado(reqs_prosa):
    _, todos = reqs_prosa
    ids = [r.ubicacion for r in todos if not r.id.startswith("§")]
    assert ids == ["QRX-REQ-101 (§3.1)", "QRX-REQ-102 (§3.1)", "QRX-REQ-103 (§3.1.2)", "PAU-07 (§4)", "QRX-REQ-101 (§4)"]


def test_prosa_ids_duplicados_se_conservan(reqs_prosa):
    _, todos = reqs_prosa
    assert sum(r.id == "QRX-REQ-101" and r.canal == "prosa" for r in todos) == 2


def test_prosa_texto_literal_y_clausula(reqs_prosa):
    r = reqs_prosa[0]["QRX-REQ-101 (§3.1)"]
    assert r.texto == ("QRX-REQ-101 — Toda cuenta deberá revocarse en un máximo de 8 horas tras la baja, según el "
                       "procedimiento ZZ-PROC-04 v2.0. Tipo: Tratamiento · IS.I.OR.210 · Verif.: Inspección.")
    assert r.clausula_declarada == "IS.I.OR.210"
    assert r.tipo.value == "seguridad"
    assert "ZZ-PROC-04 v2.0" in r.referencias  # referencia a otro documento con su versión (para LISTA-DOC)


def test_prosa_lista_dentro_de_un_requisito(reqs_prosa):
    r = reqs_prosa[0]["QRX-REQ-102 (§3.1)"]
    assert r.texto.splitlines()[1:] == ["1. bloquear la cuenta;",
                                        "2. registrar el motivo. Tipo: Tratamiento · IS.I.OR.205 / .210 · Verif.: Prueba."]
    assert r.clausula_declarada == "IS.I.OR.205 / IS.I.OR.210"


def test_prosa_requisito_partido_entre_paginas_sin_cabeceras(reqs_prosa):
    r = reqs_prosa[0]["QRX-REQ-103 (§3.1.2)"]
    assert r.texto.endswith("registrarse con su hora y su autor. Tipo: Registros · IS.I.OR.245 · Verif.: Revisión.")
    assert r.pagina == 1
    assert all("copia controlada" not in x.texto and "Página" not in x.texto for x in reqs_prosa[1])


def test_prosa_apartados(reqs_prosa):
    por_ubic, todos = reqs_prosa
    assert [r.ubicacion for r in todos if r.id.startswith("§")] == ["§1", "Capítulo 3 (§3)", "§3.1", "§3.1.2", "§4"]
    assert por_ubic["§3.1"].clausula_declarada == "IS.I.OR.210"
    assert por_ubic["§3.1"].texto == "Los accesos se gestionan de forma centralizada."
    assert por_ubic["§3.1"].referencias[:2] == ["QRX-REQ-101", "QRX-REQ-102"]
    # La lista en negrita del §4 queda en el texto del apartado (no son apartados 1 y 2) y sin la marca final.
    assert por_ubic["§4"].texto == "Los pasos del procedimiento son:\n1. Recibir la solicitud\n2. Aprobarla"


def test_referencias_filtra_siglas_que_no_son_ids():
    assert ex.referencias("Cifrado AES-256 y SHA-1 según PR-SEC-025 (v3.0) y STD-SEC-001 versión 2.0.") == \
        ["AES-256", "SHA-1", "PR-SEC-025 v3.0", "STD-SEC-001 v2.0"]
    reqs = [Requisito(id="DIR-05", texto="x", referencias=["AES-256", "DIR-07", "PR-SEC-025 v3.0"])]
    ex._filtrar_referencias(reqs, set())
    assert reqs[0].referencias == ["DIR-07", "PR-SEC-025 v3.0"]


@pytest.mark.parametrize("texto, esperado", [
    ("X — algo. Tipo: Riesgo · IS.I.OR.205 / .210 · Verif.: A.", "IS.I.OR.205 / IS.I.OR.210"),
    ("Según IS.I.OR.230(a) se notifica. Tipo: Reporte · IS.I.OR.230 · Verif.: A.", "IS.I.OR.230"),
    ("Sin cláusula.", None),
])
def test_clausula_declarada(texto, esperado):
    assert ex.clausula_declarada(texto) == esperado


def test_quitar_cabeceras_y_pies():
    def L(p, y, t):
        return ex.Linea(pagina=p, y0=y, y1=y + 6, x0=40, texto=t, tam=6, negrita=False)

    lineas = [L(1, 20, "DOC-1 v1 — copia"), L(1, 400, "cuerpo"), L(1, 830, "Página 1 de 2"),
              L(2, 20, "DOC-1 v1 — copia"), L(2, 400, "más cuerpo"), L(2, 830, "Página 2 de 2"), L(2, 20, "Nota única")]
    assert [x.texto for x in ex.quitar_cabeceras_y_pies(lineas, 842, 2)] == ["cuerpo", "más cuerpo", "Nota única"]
