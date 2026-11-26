"""Tests del extractor (puesto 1). Sin red y sin el corpus: los PDF se generan con PyMuPDF en tmp_path."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from src.agentes import extractor as ex
from src.esquemas import Documento, Parametro, Requisito

# Cachés reales (antes de que el fixture las redirija a tmp_path): solo las usa el test de no regresión.
_ANALIZAR_REAL = ex._analizar  # el fixture lo sustituye por un pytest.fail
_CACHES_REALES = {"_cache_extraccion": ex._cache_extraccion, "_cache_ocr": ex._cache_ocr, "_cache_vision": ex._cache_vision}

@pytest.fixture(autouse=True)
def _sin_servicios(monkeypatch, tmp_path):
    """Ningún test llama a Document Intelligence ni escribe en la caché real."""
    monkeypatch.setattr(ex, "OCR_ACTIVO", False)
    monkeypatch.setattr(ex, "_cache_ocr", lambda sha: tmp_path / "cache_ocr" / f"{sha}.json")
    monkeypatch.setattr(ex, "_analizar", lambda datos: pytest.fail("un test intentó llamar al servicio de OCR"))
    monkeypatch.setattr(ex, "_cache_extraccion", lambda sha: tmp_path / "cache_ext" / f"{sha}.json")
    monkeypatch.setattr(ex, "_cache_vision", lambda sha: tmp_path / "cache_vision" / f"{sha}.json")
    monkeypatch.setattr(ex, "_vision_png", lambda png: pytest.fail("un test intentó llamar al modelo de visión"))
    monkeypatch.setattr(ex, "_ocr_estado", {"sin_credenciales": False, "vision_sin_credenciales": False})
    monkeypatch.setattr(ex, "_ocr_fallidos", set())
    monkeypatch.setattr(ex, "_ocr_motivo", {})
    monkeypatch.setattr(ex, "_ocr_fallos", {})
    ex._leer_cache.cache_clear()
    ex._memoria.clear()
    ex._ilegibles.clear()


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
    assert set(salida) == {"requisitos", "avisos"} and salida["requisitos"] and salida["avisos"] == []


def test_nodo_devuelve_avisos(tmp_path):
    ruta = pdf_escaneado(tmp_path / "04_proveedores" / "Doc_911_SUP-SEC-XYZ_declaracion.pdf")
    salida = ex.nodo({"documentos": [str(ruta)]})
    assert set(salida) == {"requisitos", "avisos"}  # documentos_info y parametros los pide el grafo aparte
    assert salida["avisos"] == ["SUP-SEC-XYZ: código tomado del nombre del archivo (OCR apagado)"]
    assert ex.nodo({"documentos": ["no_existe.pdf"]}) == {"requisitos": [], "avisos": []}
    # Estado.avisos acumula (operator.add): el nodo devuelve solo los que aún no están.
    otra = ex.nodo({"documentos": [str(ruta)], "avisos": ["del grafo", *salida["avisos"]]})
    assert otra["avisos"] == [] and otra["requisitos"] == salida["requisitos"]


def test_avisos_nuevos_sin_repetir_y_en_orden():
    assert ex.avisos_nuevos(["b", "a", "b", "c"], ["a"]) == ["b", "c"]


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


@pytest.mark.parametrize("portada, ocr, esperado", [
    # El OCR pega debajo del código lo que haya en la página (un sello de registro): vale el primer renglón.
    ("Título\nDocumento\nQRT-SEC-ABC\nSELLO DE ENTRADA\nREGISTRO\nVersión\n1.0", True, ("QRT-SEC-ABC", None)),
    # Código partido en dos renglones de una celda estrecha (PDF de texto).
    ("Título\nDocumento\nQRT-POL-\nZETA\nVersión\n1.0", False, ("QRT-POL-ZETA", None)),
    # El OCR lee ':' o '.' por '-': se corrige solo en escaneados y se dice qué se leyó.
    ("Título\nDocumento\nQRT:SEC-XY\nVersión\n2.0", True, ("QRT-SEC-XY", "QRT:SEC-XY")),
    ("Título\nDocumento\nQRT . SEC-0042\nVersión\n2.0", True, ("QRT-SEC-0042", "QRT . SEC-0042")),
    ("Título\nDocumento\nQRT:SEC-XY\nVersión\n2.0", False, ("", None)),  # en un PDF de texto no se adivina
    ("Título\nDocumento X-1 en revisión\nVersión\n2.0", True, ("", None)),
])
def test_codigo_portada(portada, ocr, esperado):
    _, cab = ex.cabecera(portada)
    assert ex.codigo_portada(portada, cab, ocr) == esperado


def test_escaneado_con_codigo_corregido_avisa(tmp_path, monkeypatch):
    res = respuesta_ocr()  # mismo largo: no cambian los offsets de los roles
    for p in res["pages"]:
        for l in p["lines"]:
            if l["content"] == "GZZ-SEC-QQ":
                l["content"] = "GZZ:SEC-QQ"
    monkeypatch.setattr(ex, "OCR_ACTIVO", True)
    monkeypatch.setattr(ex, "_analizar", lambda datos: res)
    ext = ex.extraer_pdf(pdf_escaneado(tmp_path / "Doc_1_escaneado.pdf"))
    assert ext.documento.codigo == "GZZ-SEC-QQ"
    assert "GZZ-SEC-QQ: código de la portada corregido del OCR ('GZZ:SEC-QQ')" in ext.avisos


def test_escaneado_con_codigo_mal_leido_manda_el_del_nombre(tmp_path, monkeypatch):
    """Un carácter mal leído en la portada ('GZZ-SEC-QO') no cambia de documento: manda el código del nombre."""
    res = respuesta_ocr()
    for p in res["pages"]:
        for l in p["lines"]:
            if l["content"] == "GZZ-SEC-QQ":
                l["content"] = "GZZ-SEC-QO"
    monkeypatch.setattr(ex, "OCR_ACTIVO", True)
    monkeypatch.setattr(ex, "_analizar", lambda datos: res)
    ext = ex.extraer_pdf(pdf_escaneado(tmp_path / "Doc_1_GZZ-SEC-QQ_escaneado.pdf"))
    assert ext.documento.codigo == "GZZ-SEC-QQ"
    assert {r.documento for r in ext.requisitos} <= {"GZZ-SEC-QQ"}
    assert any("mal leído por el OCR ('GZZ-SEC-QO')" in a for a in ext.avisos)


@pytest.mark.parametrize("leido, conocidos, esperado", [
    ("SAS-SEC-MPS", ["SRS-SEC-MPS", "SRS-SEC-MDR"], "SRS-SEC-MPS"),
    ("REGFOR-2026", ["REG-FOR-2026", "REG-VUL-2026"], "REG-FOR-2026"),
    ("EVI-IAM", ["EVR-IAM", "EVR-C2L"], "EVR-IAM"),
    ("SRS-SEC-MPS", ["SRS-SEC-MPS"], None),          # ya es válido
    ("EVX-QQQ", ["EVR-IAM"], None),                   # demasiado lejos: es otro documento
    ("SRS-SEC-MXS", ["SRS-SEC-MPS", "SRS-SEC-MDS"], None),  # empate: no se adivina
])
def test_codigo_mas_parecido(leido, conocidos, esperado):
    assert ex.codigo_mas_parecido(leido, conocidos) == esperado


def test_lista_doc_corrige_el_codigo_de_un_escaneado():
    """Sin código en el nombre del archivo, el árbitro es LISTA-DOC: el código más parecido que nadie tenga ya."""
    def ext(codigo, ruta, escaneado=True):
        d = Documento(codigo=codigo, ruta=ruta, escaneado=escaneado)
        return ex.Extraccion(d, [Requisito(id="P-01", texto="x", documento=codigo)], [({"documento": codigo}, b"")])
    mal, otro, confirmado = (ext("SUPSEC-HAL", "Doc_1_declaracion.pdf"), ext("SUP-SEC-AER", "a.pdf"),
                             ext("AUD-2026-03", "Doc_9_AUD-2026-03_x.pdf"))
    lista = {"SUP-SEC-HAL": [{}], "SUP-SEC-AER": [{}], "AUD-2026-02": [{}]}
    ex.corregir_codigos_con_lista([mal, otro, confirmado], lista)
    assert mal.documento.codigo == "SUP-SEC-HAL" and mal.requisitos[0].documento == "SUP-SEC-HAL"
    assert mal.figuras[0][0]["documento"] == "SUP-SEC-HAL" and "LISTA-DOC" in mal.avisos[-1]
    assert confirmado.documento.codigo == "AUD-2026-03"  # lo confirma el nombre del archivo: no se toca


@pytest.mark.parametrize("nombre, codigo", [
    ("Doc_016_STD-SEC-001_estandar_corporativo.pdf", "STD-SEC-001"),
    ("Doc_051_LOG-INC-2025-S2_registro.pdf", "LOG-INC-2025-S2"),
    ("informe QRX-AUD-07 final.pdf", "QRX-AUD-07"),  # patrón genérico: no depende del prefijo 'Doc_NNN_'
    ("Doc_1_Especificacion_Requisitos.pdf", None),
    ("acta-de-revision.pdf", None),  # minúsculas con guiones: no es un código
])
def test_codigo_fichero(nombre, codigo):
    assert ex._codigo_fichero(Path(nombre)) == codigo


def test_pdf_de_texto_sin_codigo_en_portada(tmp_path):
    """Acordado con el puesto 5: codigo="" (el grafo lo descarta), ruta rellena y aviso; nunca el nombre del archivo."""
    ruta = _pdf_lineas(tmp_path / "Doc_912_ZZZ-SEC-9_x.pdf", ["Un documento", "1. Objeto", "Texto sin cabecera."])
    ext = ex.extraer_pdf(ruta)
    assert ext.documento.codigo == "" and ext.documento.ruta == str(ruta)
    assert ext.avisos == ["Doc_912_ZZZ-SEC-9_x.pdf: sin código en la portada (codigo vacío; el grafo lo descarta)"]


def test_escaneado_sin_codigo_legible_toma_el_del_nombre_con_aviso(tmp_path):
    ruta = pdf_escaneado(tmp_path / "Doc_913_ACT-QQ-2027_acta.pdf")
    ext = ex.extraer_pdf(ruta)
    assert ext.documento.codigo == "ACT-QQ-2027" and ext.documento.escaneado
    assert ext.avisos == ["ACT-QQ-2027: código tomado del nombre del archivo (OCR apagado)"]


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
    # Cola sin cláusula: vale la del título del apartado. Cita otro ID del documento.
    w.req("QRX-REQ-104", "Las claves se rotarán cada año, como exige QRX-REQ-101. Tipo: Tratamiento · Verif.: Prueba.")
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
    assert ids == ["QRX-REQ-101 (§3.1)", "QRX-REQ-102 (§3.1)", "QRX-REQ-104 (§3.1)", "QRX-REQ-103 (§3.1.2)",
                   "PAU-07 (§4)", "QRX-REQ-101 (§4)"]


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
    """La lista entra en el texto del requisito, en una sola línea (saltos de línea → espacio)."""
    r = reqs_prosa[0]["QRX-REQ-102 (§3.1)"]
    assert r.texto == ("QRX-REQ-102 — El sistema deberá aplicar, en este orden, los pasos siguientes: 1. bloquear la "
                       "cuenta; 2. registrar el motivo. Tipo: Tratamiento · IS.I.OR.205 / .210 · Verif.: Prueba.")
    assert r.clausula_declarada == "IS.I.OR.205 / IS.I.OR.210"


# Campo por campo, lo que necesita el auditor (puesto 2) de cada Requisito de prosa.

def _prosa_con_id(reqs_prosa):
    return [r for r in reqs_prosa[1] if r.canal == "prosa" and not r.id.startswith("§")]


def test_prosa_campo_id_literal(reqs_prosa):
    assert [r.id for r in _prosa_con_id(reqs_prosa)] == ["QRX-REQ-101", "QRX-REQ-102", "QRX-REQ-104", "QRX-REQ-103",
                                                         "PAU-07", "QRX-REQ-101"]  # el duplicado, dos veces


def test_prosa_campo_documento_es_el_codigo_de_la_portada(reqs_prosa):
    assert {r.documento for r in reqs_prosa[1]} == {"QRX-DOC-77"}  # el nombre del archivo dice otra cosa: no cuenta


def test_prosa_campo_texto_en_una_linea_con_la_cola(reqs_prosa):
    for r in _prosa_con_id(reqs_prosa):
        assert "\n" not in r.texto and r.texto.startswith(f"{r.id} — ")
        assert "Tipo:" in r.texto and "Verif.:" in r.texto  # la cola «Tipo · cláusula · Verif.» se conserva
        assert "Página" not in r.texto and "copia controlada" not in r.texto


def test_prosa_campo_seccion_es_la_linea_del_titulo(reqs_prosa):
    por_ubic = reqs_prosa[0]
    assert por_ubic["QRX-REQ-101 (§3.1)"].seccion == "3.1 Accesos (IS.I.OR.210)"
    assert por_ubic["QRX-REQ-103 (§3.1.2)"].seccion == "3.1.2 Revocación urgente"
    assert por_ubic["PAU-07 (§4)"].seccion == "4. Procedimiento"
    assert por_ubic["§3.1"].seccion == "3.1 Accesos (IS.I.OR.210)"  # también en el Requisito del apartado


def test_prosa_campo_clausula_de_la_cola_o_del_titulo(reqs_prosa):
    por_ubic = reqs_prosa[0]
    assert por_ubic["QRX-REQ-101 (§3.1)"].clausula_declarada == "IS.I.OR.210"  # de la cola
    assert por_ubic["QRX-REQ-101 (§4)"].clausula_declarada == "IS.I.OR.205"  # de la cola, aunque el título no tenga
    assert por_ubic["QRX-REQ-104 (§3.1)"].clausula_declarada == "IS.I.OR.210"  # cola sin cláusula → título
    assert por_ubic["QRX-REQ-103 (§3.1.2)"].clausula_declarada == "IS.I.OR.245"


def test_clausula_declarada_manda_la_cola_sobre_el_titulo():
    assert ex.clausula_declarada("X-1 — Según IS.I.OR.230. Tipo: Riesgo · IS.I.OR.205 · Verif.: Prueba.",
                                 "6.4 Accesos (IS.I.OR.210)") == "IS.I.OR.205"
    assert ex.clausula_declarada("X-1 — Algo. Tipo: Riesgo · Verif.: Prueba.", "6.4 Accesos (IS.I.OR.210)") == "IS.I.OR.210"
    assert ex.clausula_declarada("X-1 — Algo. Tipo: Riesgo · Verif.: Prueba.", "6.4 Accesos") is None


def test_prosa_campos_canal_y_pagina(reqs_prosa):
    por_ubic = reqs_prosa[0]
    assert {r.canal for r in _prosa_con_id(reqs_prosa)} == {"prosa"}
    assert por_ubic["QRX-REQ-101 (§3.1)"].pagina == 1
    assert por_ubic["QRX-REQ-103 (§3.1.2)"].pagina == 1  # empieza en la 1 aunque siga en la 2
    assert por_ubic["PAU-07 (§4)"].pagina == 2


def test_prosa_campo_referencias(reqs_prosa):
    por_ubic = reqs_prosa[0]
    assert por_ubic["QRX-REQ-104 (§3.1)"].referencias == ["QRX-REQ-101"]  # otro ID del documento
    assert "ZZ-PROC-04 v2.0" in por_ubic["QRX-REQ-101 (§3.1)"].referencias  # otro documento, con su versión
    assert all(r.id not in r.referencias for r in _prosa_con_id(reqs_prosa))  # nunca a sí mismo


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


# ---------------------------------------------------------------- Paso 3 · tablas → Requisito


def _rejilla_pdf(page, x0, y0, anchos, filas, alto=18, unir: tuple[int, int] | None = None):
    """Tabla con bordes. `unir=(fila, col)`: esa celda ocupa también la fila siguiente (celda unida en vertical)."""
    for i, fila in enumerate(filas):
        x = x0
        for j, (ancho, texto) in enumerate(zip(anchos, fila)):
            if texto:
                page.insert_textbox(pymupdf.Rect(x + 2, y0 + i * alto + 3, x + ancho - 2, y0 + (i + 1) * alto), texto,
                                    fontsize=8)
            x += ancho
    x1 = x0 + sum(anchos)
    for i in range(len(filas) + 1):
        y = y0 + i * alto
        if unir and i == unir[0] + 1:  # sin línea bajo la celda unida, en su columna
            xa = x0 + sum(anchos[:unir[1]])
            page.draw_line((x0, y), (xa, y))
            page.draw_line((xa + anchos[unir[1]], y), (x1, y))
        else:
            page.draw_line((x0, y), (x1, y))
    x = x0
    for ancho in [0, *anchos]:
        x += ancho
        page.draw_line((x, y0), (x, y0 + len(filas) * alto))
    return y0 + len(filas) * alto


def pdf_tablas(ruta: Path) -> Path:
    doc = pymupdf.open()
    p1 = doc.new_page(width=595, height=842)
    _Escritor._html(p1, 45, 60, "<b>2. Inventario de equipos</b>", 13)
    _Escritor._html(p1, 45, 90, "El inventario de la planta se recoge en la tabla siguiente.", 10)
    _Escritor._html(p1, 45, 115, "<b>Tabla 7. Inventario de equipos.</b>", 10)
    cab = ["Código", "Equipo", "Ubicación", "Alta"]
    filas = [cab] + [[f"EQ-{i:03d}", f"Equipo {i}", "Sala A" if i % 2 else "Sala B", f"2027-01-{i:02d}"] for i in range(1, 30)]
    filas[-1] = ["EQ-029", "Equipo con", "Sala A", "2027-01-29"]  # su celda «Equipo» sigue en la página siguiente
    _rejilla_pdf(p1, 45, 135, [90, 160, 120, 100], filas)
    p2 = doc.new_page(width=595, height=842)
    _rejilla_pdf(p2, 45, 60, [90, 160, 120, 100], [cab, ["", "nombre largo", "", ""], ["EQ-030", "Equipo 30", "Sala B", "2027-01-30"]])
    _Escritor._html(p2, 45, 140, "<b>3. Mantenimiento</b>", 13)
    _Escritor._html(p2, 45, 165, "<b>Tabla 8. Revisiones.</b>", 10)
    _rejilla_pdf(p2, 45, 185, [90, 160, 120], [["Sistema", "Revisión anterior", "Revisión"],
                                              ["ALFA", "2026-01-01", "2026-06-01"],
                                              ["ALFA", "2026-06-01", "2026-12-01"],
                                              ["BETA", "2026-02-01", "2026-08-01"]])
    _Escritor._html(p2, 45, 280, "<b>Tabla 9. Responsables.</b>", 10)
    _rejilla_pdf(p2, 45, 300, [120, 200], [["Rol", "Persona"], ["Dirección", "A. Uno"], ["", "B. Dos"]], unir=(1, 0))
    ruta.parent.mkdir(parents=True, exist_ok=True)
    doc.save(ruta)
    return ruta


@pytest.fixture(scope="module")
def reqs_tablas(tmp_path_factory):
    ruta = pdf_tablas(tmp_path_factory.mktemp("tablas") / "Doc_901_REG-TST-2027_registro.pdf")
    return [r for r in ex.extraer([ruta]) if r.canal == "tabla"]


def test_tabla_una_fila_un_requisito_con_columnas(reqs_tablas):
    filas = [r for r in reqs_tablas if r.tabla == "Tabla 7" and r.columnas]
    assert len(filas) == 30  # 29 de la página 1 + la continuación unida + 1 nueva; sin la cabecera repetida
    r = filas[0]
    assert r.ubicacion == "Tabla 7 (§2), EQ-001" and r.id == "EQ-001" and r.seccion == "2"
    assert r.columnas == {"Código": "EQ-001", "Equipo": "Equipo 1", "Ubicación": "Sala A", "Alta": "2027-01-01"}
    assert r.texto == "Código: EQ-001 · Equipo: Equipo 1 · Ubicación: Sala A · Alta: 2027-01-01"


def test_tabla_partida_entre_paginas_une_el_resto_de_fila(reqs_tablas):
    por_id = {r.id: r for r in reqs_tablas if r.tabla == "Tabla 7"}
    assert por_id["EQ-029"].columnas["Equipo"] == "Equipo con nombre largo"
    assert por_id["EQ-030"].ubicacion == "Tabla 7 (§2), EQ-030"


def test_tabla_entera_tambien_es_un_requisito(reqs_tablas):
    t = next(r for r in reqs_tablas if r.ubicacion == "Tabla 7 (§2)")
    assert not t.columnas and t.texto.startswith("Tabla 7. Inventario de equipos.\nCódigo · Equipo · Ubicación · Alta")


def test_tabla_clave_compuesta_con_la_fecha_de_la_fila(reqs_tablas):
    """'Sistema' se repite: se desempata con la fecha propia ('Revisión'), no con la 'Revisión anterior'."""
    ubic = [r.ubicacion for r in reqs_tablas if r.tabla == "Tabla 8" and r.columnas]
    assert ubic == ["Tabla 8 (§3), ALFA (2026-06-01)", "Tabla 8 (§3), ALFA (2026-12-01)", "Tabla 8 (§3), BETA (2026-08-01)"]


def test_tabla_celda_unida_hereda_el_valor(reqs_tablas):
    filas = [r for r in reqs_tablas if r.tabla == "Tabla 9" and r.columnas]
    assert [r.columnas["Rol"] for r in filas] == ["Dirección", "Dirección"]
    assert [r.ubicacion for r in filas] == ["Tabla 9 (§3), «A. Uno»", "Tabla 9 (§3), «B. Dos»"]


@pytest.mark.parametrize("bruto, ef, esperado", [
    ("INC-2027-\n009", False, "INC-2027-009"),
    ("Descripció\nn del fallo", True, "Descripción del fallo"),
    ("Tratamiento \ninmediato", True, "Tratamiento inmediato"),
    ("de la\ninformación", False, "de la información"),  # sin espacio final (Chromium): salto normal
])
def test_texto_celda(bruto, ef, esperado):
    assert ex.texto_celda(bruto, ef) == esperado


@pytest.mark.parametrize("anterior, fila, esperado", [
    (["Q-1", "texto", "Sí"], ["", "sigue", ""], True),
    (["INC-2027-", "2027-01-01", "Alta"], ["009", "", ""], True),
    (["Q-1", "a", "b", "c"], ["Q-2", "d", "e", "f"], False),
])
def test_es_resto_de_fila(anterior, fila, esperado):
    assert ex.es_resto_de_fila(anterior, fila) is esperado


def test_claves_categoria_usa_otra_columna_unica():
    t = ex.TablaLogica(numero=1, pie="", seccion="4", pagina=1, cabecera=["Tipo", "Elemento"],
                       filas=[["Entrada", "Solicitud «X»"], ["Entrada", "Plazos"], ["Salida", "Informe"]])
    assert [u for _, u in ex.claves_de_fila(t)] == ["«Solicitud X»", "«Plazos»", "«Informe»"]


def test_claves_codigo_repetido_se_desempata_con_otra_columna():
    t = ex.TablaLogica(numero=1, pie="", seccion=None, pagina=1, cabecera=["ID", "Campo"],
                       filas=[["MS-01", "firma"], ["MS-01", "origen"], ["MS-02", "firma"]])
    assert [u for _, u in ex.claves_de_fila(t)] == ["MS-01 (firma)", "MS-01 (origen)", "MS-02 (firma)"]


def _hay_layout() -> bool:
    import importlib.util

    return importlib.util.find_spec("pymupdf.layout") is not None


@pytest.mark.skipif(not _hay_layout(), reason="Las tablas sin bordes necesitan pymupdf_layout")
def test_tabla_sin_bordes_filas_por_separacion(tmp_path):
    """Sin bordes (como LibreOffice): celdas de varios renglones a interlineado normal, filas separadas por relleno."""
    doc = pymupdf.open()
    p = doc.new_page(width=612, height=792)
    _Escritor._html(p, 72, 60, "<b>1. Datos</b>", 14)
    _Escritor._html(p, 72, 90, "<b>Tabla 1. Equipos de la sala.</b>", 12)
    y = 120.0
    filas = [("Código", ["Descripción"], "Estado"), ("ZK-01", ["Servidor de", "copias de", "seguridad"], "Activo"),
             ("ZK-02", ["Cortafuegos"], "Baja"), ("ZK-03", ["Consola de", "operación"], "Activo")]
    for cod, desc, est in filas:
        for k, linea in enumerate(desc):
            _Escritor._html(p, 150, y + 14 * k, linea, 12)
        _Escritor._html(p, 78, y, cod, 12)
        _Escritor._html(p, 300, y, est, 12)
        y += 14 * len(desc) + 4  # relleno de celda entre filas
    p.draw_line((72, 136), (540, 136))  # LibreOffice solo dibuja la línea bajo la cabecera
    ruta = tmp_path / "Doc_902_TST-SB_x.pdf"
    doc.save(ruta)
    filas_req = [r for r in ex.extraer([ruta]) if r.columnas]
    assert [r.columnas.get("Descripción") for r in filas_req] == \
        ["Servidor de copias de seguridad", "Cortafuegos", "Consola de operación"]
    assert [r.ubicacion for r in filas_req] == ["Tabla 1 (§1), ZK-01", "Tabla 1 (§1), ZK-02", "Tabla 1 (§1), ZK-03"]


# ---------------------------------------------------------------- Paso 4 · estándar → Parametro, LISTA-DOC → vigente


def _pdf_doc(ruta: Path, codigo: str, version: str, tipo: str, apartado: str, pie: str, filas: list[list[str]],
             anchos: list[float]) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = _portada(page, codigo, version, tipo, titulo=f"Documento {codigo}")
    _Escritor._html(page, 45, y, f"<b>{apartado}</b>", 13)
    _Escritor._html(page, 45, y + 25, f"<b>{pie}</b>", 10)
    _rejilla_pdf(page, 45, y + 45, anchos, filas)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    doc.save(ruta)
    return ruta


@pytest.fixture(scope="module")
def corpus_estandar(tmp_path_factory):
    base = tmp_path_factory.mktemp("std") / "02_politicas"
    _pdf_doc(base / "Doc_950_LST-001_lista.pdf", "LST-001", "2.0", "Lista maestra (documento de referencia)",
             "1. Documentos", "Tabla 1. Lista maestra.",
             [["Código", "Título", "Versión", "Estado"], ["NRM-900", "Norma", "4.0", "Vigente"],
              ["NRM-900", "Norma", "1.0", "Sustituido por la versión 4.0"], ["POL-777", "Política", "2.0", "Vigente"]],
             [80, 120, 60, 200])
    _pdf_doc(base / "Doc_951_NRM-900_norma.pdf", "NRM-900", "4.0", "Estándar corporativo (documento de referencia)",
             "2. Parámetros de acceso", "Tabla 1. Parámetros de acceso.",
             [["Parámetro", "Valor", "Origen"], ["Revocación de accesos", "Máximo 12 horas", "Corporativo"],
              ["Longitud mínima de clave", "16 caracteres", "Corporativo"],
              ["Conservación de registros", "Al menos 36 meses", "Part-IS IS.I.OR.245"],
              ["Plazo de acciones", "Mayor: 20 días; menor: 60 días", "Corporativo"]], [170, 170, 120])
    _pdf_doc(base / "Doc_952_NRM-900-V1_norma.pdf", "NRM-900-V1", "1.0", "Estándar corporativo — versión sustituida",
             "2. Parámetros de acceso", "Tabla 1. Parámetros de acceso.",
             [["Parámetro", "Valor", "Origen"], ["Revocación de accesos", "Máximo 72 horas", "Corporativo"]], [170, 170, 120])
    _pdf_doc(base / "Doc_953_POL-777_politica.pdf", "POL-777", "1.0", "Política temática", "1. Objeto",
             "Tabla 1. Nada.", [["A", "B"], ["x", "y"]], [100, 100])
    return base


def test_lista_doc_marca_vigentes_por_codigo_y_version(corpus_estandar):
    docs = {d.codigo: d for d in ex.documentos(corpus_estandar)}
    assert docs["NRM-900"].vigente is True
    assert docs["NRM-900-V1"].vigente is False  # sufijo de versión en el código; v1.0 sustituida
    assert docs["POL-777"].vigente is False  # la lista dice que la vigente es la 2.0
    assert docs["LST-001"].vigente is None  # no se lista a sí misma
    lista = ex.lista_maestra(list(docs.values()))
    assert ex.version_vigente(lista, "NRM-900") == "4.0" and ex.version_vigente(lista, "NRM-900-V1") == "4.0"
    sin_version = Documento(codigo="POL-777", version=None)
    ex.marcar_vigentes([sin_version], lista)
    assert sin_version.vigente is None  # escaneado sin OCR: no se sabe


def test_parametros_del_estandar_vigente(corpus_estandar):
    ps = {p.clave: p for p in ex.parametros(corpus_estandar)}
    assert set(ps) == {"revocacion_de_accesos", "longitud_minima_de_clave", "conservacion_de_registros",
                       "plazo_de_acciones_mayor", "plazo_de_acciones_menor"}
    r = ps["revocacion_de_accesos"]
    assert (r.valor, r.unidad, r.comparacion, r.clausula) == (12, "horas", "max", "IS.I.OR.210")  # no las 72 h de la V1
    assert r.fuente == "NRM-900 v4.0 §2" and r.texto == "Revocación de accesos: Máximo 12 horas"
    assert (ps["longitud_minima_de_clave"].comparacion, ps["longitud_minima_de_clave"].unidad) == ("min", "caracteres")
    assert (ps["conservacion_de_registros"].comparacion, ps["conservacion_de_registros"].clausula) == ("min", "IS.I.OR.245")
    assert (ps["plazo_de_acciones_menor"].valor, ps["plazo_de_acciones_menor"].unidad) == (60, "dias")


def test_clausulas_del_estandar_por_apartado(corpus_estandar):
    cl = ex.clausulas_estandar(corpus_estandar)
    assert [c.id for c in cl] == ["NRM-900 §2"]
    assert cl[0].tipo.value == "estandar" and cl[0].parte == "STD" and "Máximo 12 horas" in cl[0].texto


@pytest.mark.parametrize("texto, nombre, esperado", [
    ("Máximo 24 horas", "", [("", 24, "horas", "max")]),
    ("Al menos cada 6 meses", "", [("", 6, "meses", "max")]),
    ("Al menos 24 meses", "Conservación", [("", 24, "meses", "min")]),
    ("Por el RSI, máximo 5 días laborables", "", [("", 5, "dias", "max")]),
    ("Deriva máxima de 30 segundos", "", [("", 0.5, "minutos", "max")]),
    ("TLS 1.3 o superior", "", [("tls", 1.3, "version", "min")]),
    ("Puntuación mínima del 75 %", "", [("", 75, "porcentaje", "min")]),
    ("Frecuencia semanal; una copia fuera de línea", "", [("", 7, "dias", "max")]),
    ("P (1–5) × I (1–5): ≥12 Alto; 6–11 Medio; <6 Bajo", "", [("alto", 12, "otro", "min"), ("medio", 6, "otro", "min")]),
    ("Obligatoria en todo acceso remoto", "", []),
])
def test_valores(texto, nombre, esperado):
    assert ex.valores(texto, nombre) == esperado


# ---------------------------------------------------------------- Paso 6 · figuras


def pdf_figuras(ruta: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = _portada(page, "FIG-TST-1", "1.0", "Especificación", titulo="Documento con figuras")
    _Escritor._html(page, 45, y, "<b>4. Arquitectura</b>", 13)
    _Escritor._html(page, 45, y + 25, "<b>4.2 Zonas</b>", 11.5)
    _Escritor._html(page, 45, y + 50, "Las zonas se muestran en la figura siguiente.", 10)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 60), False)
    pix.clear_with(120)
    page.insert_image(pymupdf.Rect(80, y + 75, 480, y + 175), pixmap=pix, keep_proportion=False)
    _Escritor._html(page, 45, y + 180, "<i>Figura 3. Zonas de confianza de la planta y sus pasarelas de</i>", 10)
    _Escritor._html(page, 45, y + 193, "<i>acceso remoto</i>", 10)
    _Escritor._html(page, 45, y + 230, "<b>5. Flujo</b>", 13)
    _Escritor._html(page, 45, y + 255, "El flujo es el siguiente.", 10)
    page.draw_rect(pymupdf.Rect(100, y + 280, 200, y + 320))  # figura vectorial, sin imagen
    page.draw_line((200, y + 300), (300, y + 300))
    page.draw_rect(pymupdf.Rect(300, y + 280, 400, y + 320))
    _Escritor._html(page, 45, y + 330, "<i>Figura 4. Flujo de altas.</i>", 10)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    doc.save(ruta)
    return ruta


def test_figuras_requisito_por_pie_con_su_apartado(tmp_path):
    ruta = pdf_figuras(tmp_path / "Doc_903_FIG-TST-1_x.pdf")
    figs = [r for r in ex.extraer([ruta]) if r.canal == "figura"]
    assert [r.ubicacion for r in figs] == ["Figura 3 (§4.2)", "Figura 4 (§5)"]
    assert figs[0].texto == "Figura 3. Zonas de confianza de la planta y sus pasarelas de acceso remoto"  # pie en 2 renglones
    assert figs[0].tabla == "Figura 3" and figs[0].documento == "FIG-TST-1"


def test_exportar_figuras_png_y_json(tmp_path):
    import hashlib
    import json

    ruta = pdf_figuras(tmp_path / "Doc_903_FIG-TST-1_x.pdf")
    salida = tmp_path / "figuras"
    figs = ex.exportar_figuras(ex.documentos([ruta]), salida)
    assert json.loads((salida / "figuras.json").read_text(encoding="utf-8")) == figs
    f3, f4 = figs
    assert {k: f3[k] for k in ("documento", "pagina", "apartado", "ubicacion")} == \
        {"documento": "FIG-TST-1", "pagina": 1, "apartado": "§4.2", "ubicacion": "Figura 3 (§4.2)"}
    assert f3["pie"].startswith("Figura 3. Zonas de confianza")
    png = (salida / f3["archivo"]).read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and hashlib.sha256(png).hexdigest() == f3["sha256"]
    x0, y0, x1, y1 = f3["bbox"]
    assert (round(x0), round(x1), round(y1 - y0)) == (80, 480, 100)  # la imagen, no la página
    _, fy0, _, fy1 = f4["bbox"]  # vectorial: franja entre el texto anterior y el pie
    assert fy0 < f4["bbox"][3] and 30 < fy1 - fy0 < 80


# ---------------------------------------------------------------- Paso 5 · OCR (respuesta simulada, sin red)


def test_tablas_html_celdas_unidas_y_saltos():
    html = ("<table><tr><th>#</th><th>Pregunta</th><th>Respuesta</th></tr>"
            "<tr><td rowspan=\"2\">G-1</td><td>¿Cifra?</td><td>Sí,<br>TLS 1.3</td></tr>"
            "<tr><td>¿MFA?</td><td>:selected: No</td></tr>"
            "<tr><td colspan=\"3\">Nota común</td></tr></table>")
    assert ex.tablas_html(html) == [[["#", "Pregunta", "Respuesta"], ["G-1", "¿Cifra?", "Sí, TLS 1.3"],
                                     ["G-1", "¿MFA?", "No"], ["Nota común", "Nota común", "Nota común"]]]


HTML_OCR = ("<table><tr><th>#</th><th>Pregunta</th><th>Respuesta</th></tr>"
            "<tr><td>P-01</td><td>¿Cifra en tránsito?</td><td>No</td></tr>"
            "<tr><td>P-02</td><td>¿Notifica incidentes?</td><td>Solo a petición</td></tr></table>")


def respuesta_ocr(html: str = HTML_OCR, celdas: tuple[str, ...] = ("P-01", "¿Cifra en tránsito?")) -> dict:
    """Respuesta de 'prebuilt-layout' (as_dict) para un escaneado de 2 páginas, con coordenadas en pulgadas. `html` es
    la Tabla 5 y `celdas`, los renglones de sus celdas que DI devuelve también como líneas (dentro de la tabla)."""
    contenido, lineas, parrafos = [], {1: [], 2: []}, []

    def renglon(pag: int, texto: str, y: float, rol: str | None = None, x: float = 1.0):
        off = sum(len(c) for c in contenido)
        contenido.append(texto + "\n")
        lineas[pag].append({"content": texto, "polygon": [x, y, x + 5, y, x + 5, y + 0.15, x, y + 0.15],
                            "spans": [{"offset": off, "length": len(texto)}]})
        parrafos.append({"content": texto, "spans": [{"offset": off, "length": len(texto)}], **({"role": rol} if rol else {})})

    for pag in (1, 2):
        renglon(pag, "GZZ-SEC-QQ v2.0 — copia escaneada", 0.3, "pageHeader")
    for i, t in enumerate(["Declaración de seguridad del proveedor", "Documento", "GZZ-SEC-QQ", "Versión", "2.0",
                           "Documento de ejemplo."]):
        renglon(1, t, 1.0 + 0.25 * i, "title" if i == 0 else None)
    renglon(1, "3. Respuestas al cuestionario", 3.0, "sectionHeading")
    renglon(1, "Las respuestas del proveedor se recogen en la tabla siguiente.", 3.3)
    renglon(1, "Tabla 5. Respuestas del proveedor.", 3.6)
    off = sum(len(c) for c in contenido)
    contenido.append(html + "\n")
    for k, celda in enumerate(celdas):  # renglones de las celdas: dentro de la tabla
        lineas[1].append({"content": celda, "polygon": [1 + 2 * k, 4.2, 2.5 + 2 * k, 4.2, 2.5 + 2 * k, 4.35, 1 + 2 * k, 4.35],
                          "spans": [{"offset": off + 10, "length": 4}]})
    tabla = {"rowCount": html.count("<tr>"), "columnCount": 3, "spans": [{"offset": off, "length": len(html)}], "cells": [],
             "boundingRegions": [{"pageNumber": 1, "polygon": [1, 3.9, 7, 3.9, 7, 4.8, 1, 4.8]}]}
    renglon(2, "4. Declaración", 1.0, "sectionHeading")
    renglon(2, "El proveedor declara que la información es veraz.", 1.3)
    return {"content": "".join(contenido), "tables": [tabla], "paragraphs": parrafos,
            "pages": [{"pageNumber": n, "unit": "inch", "width": 8.5, "height": 11, "lines": lineas[n]} for n in (1, 2)]}


def test_ocr_escaneado_pasa_por_el_mismo_codigo(tmp_path, monkeypatch):
    llamadas = []
    monkeypatch.setattr(ex, "OCR_ACTIVO", True)
    monkeypatch.setattr(ex, "_analizar", lambda datos: llamadas.append(len(datos)) or respuesta_ocr())
    ruta = pdf_escaneado(tmp_path / "04_proveedores" / "Doc_904_GZZ-SEC-QQ_declaracion.pdf")
    d = ex.documentos([ruta])[0]
    assert (d.codigo, d.version, d.escaneado, d.familia) == ("GZZ-SEC-QQ", "2.0", True, "04_proveedores")
    assert d.titulo == "Declaración de seguridad del proveedor"
    reqs = {r.ubicacion: r for r in ex.extraer([ruta])}
    assert reqs["Tabla 5 (§3), P-02"].columnas == {"#": "P-02", "Pregunta": "¿Notifica incidentes?", "Respuesta": "Solo a petición"}
    assert reqs["§3"].texto == "Las respuestas del proveedor se recogen en la tabla siguiente."  # sin celdas ni pie
    assert reqs["§4"].texto == "El proveedor declara que la información es veraz."
    assert all("copia escaneada" not in r.texto for r in reqs.values())  # cabecera de página (rol pageHeader)
    assert len(llamadas) == 1  # una sola llamada: lo demás sale de la caché


def test_ocr_cache_por_hash_no_repite_la_llamada(tmp_path, monkeypatch):
    llamadas = []
    monkeypatch.setattr(ex, "OCR_ACTIVO", True)
    monkeypatch.setattr(ex, "_analizar", lambda datos: llamadas.append(1) or respuesta_ocr())
    ruta = pdf_escaneado(tmp_path / "Doc_905_GZZ-SEC-QQ_x.pdf")
    assert ex.ocr(ruta) == respuesta_ocr() and ex.ocr(ruta) == respuesta_ocr()
    assert len(llamadas) == 1
    assert ex._cache_ocr(ex.sha256_archivo(ruta)).exists()
    monkeypatch.setattr(ex, "OCR_ACTIVO", False)  # con la caché ya no hace falta el servicio
    assert ex.ocr(ruta) == respuesta_ocr()


def test_ocr_si_falla_el_servicio_sigue_sin_texto(tmp_path, monkeypatch):
    def falla(datos):
        raise RuntimeError("Falta la variable AZURE_DOCINTEL_ENDPOINT en .env")

    monkeypatch.setattr(ex, "OCR_ACTIVO", True)
    monkeypatch.setattr(ex, "_analizar", falla)
    monkeypatch.setattr(ex, "_vision_png", lambda png: (_ for _ in ()).throw(RuntimeError("Falta la variable X")))
    ruta = pdf_escaneado(tmp_path / "04_proveedores" / "Doc_906_GZZ-SEC-RR_x.pdf")
    d = ex.documentos([ruta])[0]
    assert d.escaneado and d.codigo == "GZZ-SEC-RR" and ex.extraer([ruta]) == []
    assert ex.extraer_pdf(ruta).avisos == [
        "GZZ-SEC-RR: código tomado del nombre del archivo (OCR no disponible; Document Intelligence: Falta la variable "
        "AZURE_DOCINTEL_ENDPOINT en .env; visión: Falta la variable X)"]


# ---------------------------------------------------------------- Paso 7 · caché por hash del PDF


def test_cache_no_reextrae_si_el_hash_no_cambia(tmp_path, monkeypatch):
    import shutil

    ruta = pdf_figuras(tmp_path / "a" / "05_registros" / "Doc_907_FIG-TST-1_x.pdf")
    primera = ex.extraer_pdf(ruta)
    assert primera.figuras and ex._cache_extraccion(ex.sha256_archivo(ruta)).exists()
    ex._memoria.clear()
    monkeypatch.setattr(ex, "_calcular", lambda r: pytest.fail("se reextrajo un PDF que no había cambiado"))
    otra = tmp_path / "b" / "06_otra_familia" / "copia.pdf"  # mismo contenido en otra carpeta
    otra.parent.mkdir(parents=True)
    shutil.copy(ruta, otra)
    segunda = ex.extraer_pdf(otra)
    assert [r.model_dump() for r in segunda.requisitos] == [r.model_dump() for r in primera.requisitos]
    assert segunda.figuras == primera.figuras
    assert (segunda.documento.ruta, segunda.documento.familia) == (str(otra), "06_otra_familia")  # según dónde está


def test_cache_reextrae_si_cambia_el_contenido(tmp_path):
    ruta = pdf_con_texto(tmp_path / "Doc_908_AAA-SEC-1_x.pdf", codigo="AAA-SEC-1")
    assert ex.extraer_pdf(ruta).documento.codigo == "AAA-SEC-1"
    ex._memoria.clear()
    pdf_con_texto(ruta, codigo="AAA-SEC-2")  # mismo nombre, contenido distinto
    assert ex.extraer_pdf(ruta).documento.codigo == "AAA-SEC-2"


def test_cache_no_guarda_escaneados_sin_ocr(tmp_path):
    ruta = pdf_escaneado(tmp_path / "Doc_909_SUP-SEC-ZZ_x.pdf")
    ex.extraer_pdf(ruta)
    assert not ex._cache_extraccion(ex.sha256_archivo(ruta)).exists()  # se reextraerá cuando haya OCR


def test_requisitos_documento_devuelve_copias(tmp_path):
    ruta = pdf_con_texto(tmp_path / "Doc_910_AAA-SEC-1_x.pdf")
    pdf_prosa(ruta)
    reqs = ex.requisitos_documento(ruta)
    reqs[0].referencias.append("CAMBIADO")
    assert "CAMBIADO" not in ex.requisitos_documento(ruta)[0].referencias


def test_quitar_cabeceras_y_pies():
    def L(p, y, t):
        return ex.Linea(pagina=p, y0=y, y1=y + 6, x0=40, texto=t, tam=6, negrita=False)

    lineas = [L(1, 20, "DOC-1 v1 — copia"), L(1, 400, "cuerpo"), L(1, 830, "Página 1 de 2"),
              L(2, 20, "DOC-1 v1 — copia"), L(2, 400, "más cuerpo"), L(2, 830, "Página 2 de 2"), L(2, 20, "Nota única")]
    assert [x.texto for x in ex.quitar_cabeceras_y_pies(lineas, 842, 2)] == ["cuerpo", "más cuerpo", "Nota única"]


# ---------------------------------------------------------------- Robustez: un PDF dañado no tumba la extracción


_PROSA: list[bytes] = []


def prosa_copia(ruta: Path) -> Path:
    """`pdf_prosa` fabricado una sola vez (componer el HTML cuesta ~0,7 s) y copiado a `ruta`."""
    if not _PROSA:
        import tempfile

        _PROSA.append(pdf_prosa(Path(tempfile.mkdtemp()) / "prosa.pdf").read_bytes())
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(_PROSA[0])
    return ruta


def _danado(ruta: Path, caso: str, bueno: Path | None = None) -> Path:
    """Fabrica un PDF dañado de cada tipo."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    if caso == "no_es_pdf":
        ruta.write_text("Esto no es un PDF: es el enunciado en texto plano.", encoding="utf-8")
    elif caso == "corrupto":
        ruta.write_bytes(b"%PDF-1.7\n" + bytes(range(256)) * 40)
    elif caso == "truncado":
        datos = bueno.read_bytes()
        ruta.write_bytes(datos[: len(datos) // 3])
    elif caso == "cifrado":
        doc = pymupdf.open(bueno)
        doc.save(ruta, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secreta", owner_pw="otra")
    elif caso == "sin_paginas":
        ruta.write_bytes(b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
                         b"2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n")
    elif caso == "vacio":
        ruta.write_bytes(b"")
    return ruta


@pytest.fixture
def corpus_con_danado(tmp_path):
    """Dos PDF buenos y, entre ellos (por orden de nombre), uno que no es un PDF."""
    base = tmp_path / "corpus" / "01_especificaciones"
    a = prosa_copia(base / "Doc_901_QRX-DOC-77_sintetico.pdf")
    _danado(base / "Doc_902_ROTO-SEC-1_danado.pdf", "no_es_pdf")
    b = _pdf_doc(base / "Doc_903_SRS-SEC-ABC_otro.pdf", "SRS-SEC-ABC", "1.0", "Especificación", "2. Inventario",
                 "Tabla 1. Inventario.", [["Código", "Equipo"], ["EQ-1", "Servidor"], ["EQ-2", "Router"]], [100, 200])
    return tmp_path / "corpus", a, b


def test_un_pdf_danado_entre_dos_buenos_extraer_sigue(corpus_con_danado):
    carpeta, _, _ = corpus_con_danado
    reqs = ex.extraer([carpeta])
    assert {r.documento for r in reqs} == {"QRX-DOC-77", "SRS-SEC-ABC"}
    assert "QRX-REQ-101 (§3.1)" in {r.ubicacion for r in reqs}


def test_un_pdf_danado_entre_dos_buenos_documentos_sigue(corpus_con_danado):
    carpeta, _, _ = corpus_con_danado
    assert [d.codigo for d in ex.documentos([carpeta])] == ["QRX-DOC-77", "SRS-SEC-ABC"]


def test_un_pdf_danado_da_un_aviso_sin_rutas(corpus_con_danado, tmp_path):
    carpeta, _, _ = corpus_con_danado
    salida = ex.nodo({"documentos": [str(carpeta)]})
    rotos = [a for a in salida["avisos"] if a.startswith("Doc_902_ROTO-SEC-1_danado.pdf: no se puede leer, no se audita (")]
    assert len(rotos) == 1 and "no es un PDF válido o está dañado" in rotos[0]
    assert str(tmp_path) not in rotos[0] and "corpus" not in rotos[0]  # sin rutas internas
    assert {r.documento for r in salida["requisitos"]} == {"QRX-DOC-77", "SRS-SEC-ABC"}
    # Como espera el Estado del grafo: el dañado sale de `documentos` y va a `ilegibles` (el informe lo enseña).
    assert [Path(r).name for r in salida["ilegibles"]] == ["Doc_902_ROTO-SEC-1_danado.pdf"]
    assert [Path(r).name for r in salida["documentos"]] == ["Doc_901_QRX-DOC-77_sintetico.pdf", "Doc_903_SRS-SEC-ABC_otro.pdf"]


@pytest.mark.parametrize("caso, motivo", [
    ("no_es_pdf", "no es un PDF válido o está dañado"),
    ("corrupto", "no es un PDF válido o está dañado"),
    ("vacio", "no es un PDF válido o está dañado"),
    ("cifrado", "PDF cifrado con contraseña"),
    ("sin_paginas", ""),  # según la versión de MuPDF: «sin páginas» o «no es un PDF válido»
    ("truncado", None),  # MuPDF a veces lo repara: o se lee lo que quede o se avisa; nunca se cae
])
def test_casos_de_pdf_danado(tmp_path, caso, motivo):
    bueno = prosa_copia(tmp_path / "buenos" / "Doc_904_QRX-DOC-77_sintetico.pdf")
    roto = _danado(tmp_path / "rotos" / "Doc_905_ROTO-SEC-2_x.pdf", caso, bueno)
    reqs = ex.extraer([bueno, roto])  # nunca lanza
    assert "QRX-REQ-101 (§3.1)" in {r.ubicacion for r in reqs if r.documento == "QRX-DOC-77"}
    avs = [a for a in ex.avisos([bueno, roto]) if a.startswith("Doc_905_ROTO-SEC-2_x.pdf: no se puede leer, no se audita (")]
    if motivo is None:
        assert len(avs) <= 1
    else:
        assert len(avs) == 1 and motivo in avs[0], avs
    if caso == "sin_paginas":
        assert "sin páginas" in avs[0] or "no es un PDF válido" in avs[0]
    assert "secreta" not in " ".join(ex.avisos([bueno, roto]))


def test_una_pagina_que_falla_en_find_tables_solo_pierde_esa_pagina(tmp_path, monkeypatch):
    original = pymupdf.Page.find_tables

    def falla_en_la_primera(self, *a, **k):
        if self.number == 0:
            raise RuntimeError("fallo simulado en find_tables")
        return original(self, *a, **k)

    monkeypatch.setattr(pymupdf.Page, "find_tables", falla_en_la_primera)
    ruta = pdf_tablas(tmp_path / "05_registros" / "Doc_906_TAB-SEC-1_x.pdf")
    ext = ex.extraer_pdf(ruta)
    assert any(a.endswith("página 1: tablas no legibles (RuntimeError: fallo simulado en find_tables); se pierden las "
                          "de esa página") for a in ext.avisos), ext.avisos
    assert any(r.canal == "prosa" for r in ext.requisitos)  # el documento sigue: su prosa sale
    assert any("EQ-030" in r.columnas.values() for r in ext.requisitos)  # y las tablas de la página 2


def test_una_pagina_que_falla_en_el_ocr_solo_pierde_esa_pagina(tmp_path, monkeypatch):
    res = respuesta_ocr()
    for p in res["pages"]:
        if p["pageNumber"] == 2:
            p["lines"][0]["polygon"] = None  # respuesta rota en la página 2
    monkeypatch.setattr(ex, "OCR_ACTIVO", True)
    monkeypatch.setattr(ex, "_analizar", lambda datos: res)
    ruta = pdf_escaneado(tmp_path / "04_proveedores" / "Doc_907_GZZ-SEC-QQ_x.pdf")
    ext = ex.extraer_pdf(ruta)
    assert ext.documento.codigo == "GZZ-SEC-QQ"  # la portada (página 1) se lee
    assert any("página 2: OCR no legible" in a for a in ext.avisos), ext.avisos


def test_una_parte_que_falla_no_tumba_el_documento(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "_tablas", lambda *a: (_ for _ in ()).throw(ValueError("tabla imposible")))
    ext = ex.extraer_pdf(prosa_copia(tmp_path / "Doc_908_QRX-DOC-77_x.pdf"))
    assert "QRX-REQ-101 (§3.1)" in {r.ubicacion for r in ext.requisitos}
    assert "QRX-DOC-77: fallo al extraer las tablas (ValueError: tabla imposible); el resto del documento sigue" in ext.avisos


def _corpus_estandar(base: Path, romper: str | None = None) -> list[Path]:
    lista = _pdf_doc(base / "Doc_950_LST-001_lista.pdf", "LST-001", "2.0", "Lista maestra (documento de referencia)",
                     "1. Documentos", "Tabla 1. Lista maestra.",
                     [["Código", "Título", "Versión", "Estado"], ["NRM-900", "Estándar de parámetros", "4.0", "Vigente"],
                      ["POL-777", "Política", "2.0", "Vigente"]], [80, 120, 60, 200])
    norma = _pdf_doc(base / "Doc_951_NRM-900_norma.pdf", "NRM-900", "4.0", "Estándar corporativo (documento de referencia)",
                     "2. Parámetros de acceso", "Tabla 1. Parámetros de acceso.",
                     [["Parámetro", "Valor", "Origen"], ["Revocación de accesos", "Máximo 12 horas", "Corporativo"]],
                     [170, 170, 120])
    otro = pdf_con_texto(base / "Doc_952_POL-777_politica.pdf", codigo="POL-777", tipo="Política")
    if romper == "estandar":
        _danado(norma, "no_es_pdf")
    if romper == "lista":
        _danado(lista, "no_es_pdf")
    return [lista, norma, otro]


def test_estandar_danado_parametros_vacios_y_aviso_claro(tmp_path):
    rutas = _corpus_estandar(tmp_path / "02_politicas", romper="estandar")
    assert ex.parametros(rutas) == [] and ex.clausulas_estandar(rutas) == []  # sin lanzar
    assert [d.codigo for d in ex.documentos(rutas)] == ["LST-001", "POL-777"]
    avs = ex.avisos(rutas)
    claro = [a for a in avs if a.startswith("ESTÁNDAR CORPORATIVO NO LEGIBLE")]
    assert len(claro) == 1 and "NRM-900 (Estándar de parámetros)" in claro[0] and "la ejecución sigue" in claro[0]
    assert not any(a.startswith("LISTA MAESTRA NO LEGIBLE") for a in avs)


def test_lista_maestra_danada_vigencia_sin_decidir_y_aviso_claro(tmp_path):
    rutas = _corpus_estandar(tmp_path / "02_politicas", romper="lista")
    docs = ex.documentos(rutas)
    assert [(d.codigo, d.vigente) for d in docs] == [("NRM-900", None), ("POL-777", None)]
    assert [p.clave for p in ex.parametros(rutas)] == ["revocacion_de_accesos"]  # el estándar se sigue leyendo
    avs = ex.avisos(rutas)
    assert sum(a.startswith("LISTA MAESTRA NO LEGIBLE") and "LST-001" in a for a in avs) == 1
    assert not any(a.startswith("ESTÁNDAR CORPORATIVO NO LEGIBLE") for a in avs)


def test_sin_pdf_danados_no_hay_avisos_de_referencia(tmp_path):
    rutas = _corpus_estandar(tmp_path / "02_politicas")
    assert not any("NO LEGIBLE" in a for a in ex.avisos(rutas[2:]))  # sin estándar entre las rutas, pero nada roto


def test_motivo_error_sin_rutas_ni_secretos(tmp_path, monkeypatch):
    monkeypatch.setenv("AZURE_DOCINTEL_KEY", "clave-super-secreta")
    ruta = tmp_path / "sub" / "x.pdf"
    e = RuntimeError(f"cannot open {ruta}: fallo con clave-super-secreta en C:\\Users\\alguien\\x.pdf y /home/a/b.pdf")
    m = ex.motivo_error(e, ruta)
    assert m.startswith("RuntimeError: cannot open") and "***" in m
    assert str(tmp_path) not in m and "Users" not in m and "/home" not in m and "secreta" not in m
    vacio = ex.motivo_error(RuntimeError(f"Failed to open file '{ruta}' as type pdf"), ruta)
    assert vacio == "RuntimeError: Failed to open file as type pdf"  # sin comillas vacías donde estaba la ruta

# ---------------------------------------------------------------- Cláusula de los Parametro del estándar


def test_clausula_parametro_manda_lo_mas_cercano():
    fila, sub, padre = ("la columna «Origen»", "Part-IS IS.I.OR.245"), ("el título de §7.2", "7.2 Continuidad (IS.I.OR.220)"), \
        ("el título de §7", "7. Operación (IS.I.OR.210)")
    tema = [("el nombre del parámetro", "Copias de seguridad")]
    assert ex.clausula_parametro([fila, sub, padre], tema) == ("IS.I.OR.245", "cita en la columna «Origen»")
    assert ex.clausula_parametro([sub, padre], tema) == ("IS.I.OR.220", "cita en el título de §7.2")
    assert ex.clausula_parametro([padre], tema) == ("IS.I.OR.210", "cita en el título de §7")
    assert ex.clausula_parametro([], tema)[0] == "IS.I.OR.210"  # sin citas: por tema («copia»)


@pytest.mark.parametrize("nombre, clausula", [
    ("Prueba de restauración", "IS.I.OR.220"),  # recuperación
    ("Toda prueba o copia fallida se corrige en un máximo de 24 horas", "IS.I.OR.220"),  # respuesta a un fallo
    ("Copias de seguridad", "IS.I.OR.210"),  # tener la copia: medida técnica
    ("Antigüedad máxima de la copia fuera de línea", "IS.I.OR.210"),
    ("Corrección de vulnerabilidades críticas", "IS.I.OR.210"),
])
def test_clausula_por_tema_copias_y_recuperacion(nombre, clausula):
    assert ex._clausula_tema([], nombre) == clausula


def test_parametros_del_estandar_cita_del_subapartado_frente_al_tema(tmp_path):
    base = tmp_path / "02_politicas"
    ruta = _pdf_doc(base / "Doc_960_NRM-901_norma.pdf", "NRM-901", "1.0", "Estándar corporativo (documento de referencia)",
                    "7.2 Continuidad del servicio (IS.I.OR.220)", "Tabla 3. Copias.",
                    [["Parámetro", "Valor", "Origen"], ["Copias de seguridad", "Al menos cada 2 días", "Corporativo"],
                     ["Conservación de copias", "Al menos 6 meses", "Part-IS IS.I.OR.245"]], [170, 170, 120])
    doc = ex.documentos([ruta])[0]
    por_clave = {p.clave: (p.clausula, o) for p, o in ex.parametros_con_origen(doc)}
    assert por_clave["copias_de_seguridad"] == ("IS.I.OR.220", "cita en el título de §7.2")  # el título cita: manda
    assert por_clave["conservacion_de_copias"] == ("IS.I.OR.245", "cita en la columna «Origen»")  # la fila manda
    assert [p.clausula for p in ex.parametros_documento(doc)] == ["IS.I.OR.220", "IS.I.OR.245"]

# ---------------------------------------------------------------- Cobertura sin clave (diagnóstico de generalización)


def _sin_clave(ruta: Path, quitar=lambda r: False):
    from src.agentes import diagnostico_extraccion as dg

    doc = ex.documentos([ruta])[0]
    reqs = [r for r in ex.requisitos_documento(ruta, doc) if not quitar(r)]
    return [c for c in dg.candidatos_documento(ex.leer(ruta), doc, reqs, {doc.codigo}) if not c.cubierto]


def test_sin_clave_todo_cubierto_en_prosa_y_tablas(tmp_path):
    assert _sin_clave(prosa_copia(tmp_path / "Doc_970_QRX-DOC-77_x.pdf")) == []
    assert _sin_clave(pdf_tablas(tmp_path / "05_registros" / "Doc_971_TAB-SEC-1_x.pdf")) == []


def test_sin_clave_detecta_un_requisito_de_prosa_perdido(tmp_path):
    falta = _sin_clave(prosa_copia(tmp_path / "Doc_972_QRX-DOC-77_x.pdf"), lambda r: r.id == "PAU-07")
    assert {(c.tipo, c.valor) for c in falta} >= {("id_prosa", "PAU-07"), ("id_texto", "PAU-07")}
    assert all(c.motivo for c in falta)


def test_sin_clave_detecta_filas_y_apartados_perdidos(tmp_path):
    ruta = pdf_tablas(tmp_path / "05_registros" / "Doc_973_TAB-SEC-1_x.pdf")
    falta = _sin_clave(ruta, lambda r: r.columnas.get("Código") == "EQ-007" or r.id == "§3")
    tipos = {(c.tipo, c.valor) for c in falta}
    assert ("id_tabla", "EQ-007") in tipos and any(t == "fila" and v.startswith("eq-007") for t, v in tipos)
    assert ("apartado", "§3") in tipos


def test_sin_clave_no_cuenta_portada_ni_referencias(tmp_path):
    """La cabecera y el historial (antes del primer apartado) no son ubicaciones, ni el código del propio documento."""
    falta = _sin_clave(pdf_con_texto(tmp_path / "Doc_974_SRS-SEC-ABC_x.pdf"))
    assert falta == []

# ---------------------------------------------------------------- Correcciones del OCR (escaneados sintéticos)


@pytest.mark.parametrize("leido, esperado", [
    ("AMN- 01", "AMN-01"), ("2026- 07-08", "2026-07-08"), ("SRS-SEC- NIMBUS-GCS", "SRS-SEC-NIMBUS-GCS"),
    ("MPS-SEC-001 - El subsistema deberá", "MPS-SEC-001 — El subsistema deberá"),  # la raya del requisito
    ("-", "—"), ("- (turno de operación)", "— (turno de operación)"),
    ("MPS-SEC-001 ... MPS-SEC-006", "MPS-SEC-001 … MPS-SEC-006"),
    ("pre- y post-proceso", "pre- y post-proceso"), ("Part-IS.I.OR", "Part-IS.I.OR"),  # esto no se toca
    ("IS.I.OR.210 · Verif .: Prueba técnica .", "IS.I.OR.210 · Verif.: Prueba técnica."),  # espacio antes del signo
    ("Sí , con reservas ; ver anexo", "Sí, con reservas; ver anexo"),
    ("IS.I.OR.200 / .230", "IS.I.OR.200 / .230"),  # la lista de cláusulas de los PDF de texto se queda
])
def test_normalizar_ocr(leido, esperado):
    assert ex.normalizar_ocr(leido) == esperado


def test_corregir_columna_letra_por_cifra():
    col = ["u1005", "u1006", "ul111", "u1112", "u1113", "u1114", "adm1000"]
    assert ex.corregir_columna(col) == ["u1005", "u1006", "u1111", "u1112", "u1113", "u1114", "adm1000"]
    texto = ["Alta", "Baja", "Media", "Alta", "Baja", "Alta"]
    assert ex.corregir_columna(texto) == texto  # columna sin cifras: no se toca
    mezcla = ["A1", "Bl", "C-3 x", "dd", "e5", "f"]
    assert ex.corregir_columna(mezcla) == mezcla  # sin forma dominante: no se arriesga


def test_unir_filas_partidas_por_document_intelligence():
    """Celda larga partida en filas ('IF-' / 'MPS-' / '01'), celda unida repetida y trozos ('AES-' + '256')."""
    filas = [["ID", "Extremo", "Cifrado"],
             ["IF-", "Pasarela de interfaces", "AES-"], ["MPS-", "externas (XIG)", "256"], ["01", "externas (XIG)", ""],
             ["IF-", "Servicio de identidad", "AES-"], ["MPS-04", "Servicio de identidad", "256"],
             ["MPS-04", "Servicio de identidad", ""],  # fragmento suelto: ya está en la fila de arriba
             ["IF-MPS-05", "Monitorización", "AES-"], ["IF-MPS-05", "Monitorización", "256"],  # misma clave, trozo
             ["IF-MPS-06", "Repetida", "AES-256"], ["IF-MPS-06", "Repetida", "AES-256"]]  # repetida exacta: se queda
    assert ex._unir_filas_partidas(filas) == [
        ["ID", "Extremo", "Cifrado"], ["IF-MPS-01", "Pasarela de interfaces externas (XIG)", "AES-256"],
        ["IF-MPS-04", "Servicio de identidad", "AES-256"], ["IF-MPS-05", "Monitorización", "AES-256"],
        ["IF-MPS-06", "Repetida", "AES-256"], ["IF-MPS-06", "Repetida", "AES-256"]]


def _linea(pagina, y, texto):
    return ex.Linea(pagina=pagina, y0=y, y1=y + 10, x0=40, x1=500, texto=texto, tam=10.0, negrita=False,
                    inicio_negrita="")


def test_cabecera_de_ocr_con_variantes_es_margen():
    lineas = [_linea(1, 20, "QRX-DOC-77 v1.0 — DOCUMENTO SINTÉTICO (IndesIAhack)"), _linea(1, 300, "Cuerpo uno"),
              _linea(2, 20, "QRX-DOC-77 v1.0 — DOCUMENTO SINTETICO (IndeslAhack)"), _linea(2, 300, "Cuerpo dos"),
              _linea(3, 20, "QRX-DOC-77 v1.0 - DOCUMENTO SINTÉTICO (IndesIAhac"), _linea(3, 300, "Cuerpo tres")]
    cuerpo = ["Cuerpo uno", "Cuerpo dos", "Cuerpo tres"]
    assert [l.texto for l in ex.quitar_cabeceras_y_pies(lineas, 842, 3)] != cuerpo  # sin difuso no se reconocen
    assert [l.texto for l in ex.quitar_cabeceras_y_pies(lineas, 842, 3, difuso=True)] == cuerpo
    # Una sola vez en el margen, pero parecida a la que Document Intelligence marcó como cabecera: también es margen.
    sola = [_linea(6, 20, "QRX-DOC-77 v1.0 — DOCUMENTO SINTÉTICO (IndesIAhac"), _linea(6, 300, "Fin")]
    conocidas = {"QRX-DOC-77 v1.0 — DOCUMENTO SINTÉTICO (IndesIAhack)"}
    assert [l.texto for l in ex.quitar_cabeceras_y_pies(sola, 842, 6, difuso=True, conocidos=conocidas)] == ["Fin"]


def test_ocr_un_renglon_que_empieza_por_numero_no_es_titulo(tmp_path, monkeypatch):
    res = respuesta_ocr()
    for p in res["pages"]:
        for l in p["lines"]:
            if l["content"] == "El proveedor declara que la información es veraz.":
                l["content"] = "12 meses. (IS.I.OR.210)"  # final de una frase partida, no el apartado 12
    monkeypatch.setattr(ex, "OCR_ACTIVO", True)
    monkeypatch.setattr(ex, "_analizar", lambda datos: res)
    ext = ex.extraer_pdf(pdf_escaneado(tmp_path / "04_proveedores" / "Doc_980_GZZ-SEC-QQ_x.pdf"))
    assert "§12" not in {r.id for r in ext.requisitos} and "§4" in {r.id for r in ext.requisitos}


def test_document_intelligence_que_no_termina_a_tiempo(monkeypatch):
    class Poller:
        def result(self, timeout=None):
            return None  # así responde el SDK cuando se agota la espera

    class Cliente:
        def begin_analyze_document(self, *a, **k):
            return Poller()

    import src.config

    monkeypatch.setattr(ex, "_sin_red_en_tests", lambda servicio: None)
    monkeypatch.setattr(src.config, "cliente_ocr", lambda: Cliente())
    with pytest.raises(TimeoutError, match="no terminó"):
        _ANALIZAR_REAL(b"%PDF")


def test_vision_sin_temperatura_si_el_despliegue_no_la_admite(monkeypatch):
    llamadas = []

    class Error400(Exception):
        status_code = 400

    class Completions:
        def create(self, **kw):
            llamadas.append(sorted(kw))
            if "temperature" in kw:
                raise Error400("Unsupported value: temperature does not support 0.0 with this model")
            return "ok"

    cliente = type("C", (), {"chat": type("Ch", (), {"completions": Completions()})()})()
    monkeypatch.setattr(ex, "_vision_sin", set())
    assert ex._crear_vision(cliente, "vision", []) == "ok" and ex._crear_vision(cliente, "vision", []) == "ok"
    assert llamadas == [["messages", "model", "response_format", "temperature"],
                        ["messages", "model", "response_format"],
                        ["messages", "model", "response_format"]]  # aprendido: la segunda vez ya no la manda


def test_vision_otro_error_400_no_se_oculta(monkeypatch):
    class Error400(Exception):
        status_code = 400

    class Completions:
        def create(self, **kw):
            raise Error400("content filter")

    cliente = type("C", (), {"chat": type("Ch", (), {"completions": Completions()})()})()
    monkeypatch.setattr(ex, "_vision_sin", set())
    with pytest.raises(Error400):
        ex._crear_vision(cliente, "vision", [])


def test_ultima_columna_estrecha_de_una_tabla_con_bordes(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    _Escritor._html(page, 45, 60, "<b>2. Trazabilidad</b>", 13)
    _Escritor._html(page, 45, 85, "<b>Tabla 4. Requisitos por área.</b>", 10)
    _rejilla_pdf(page, 45, 105, [200, 200, 36], [["Área", "Requisitos", "N.º"], ["Accesos", "R-1 … R-6", "6"],
                                                 ["Registros", "R-7 … R-9", "3"]])
    ruta = tmp_path / "Doc_981_ZZ-SEC-1_x.pdf"
    doc.save(ruta)
    filas = [r.columnas for r in ex.extraer_pdf(ruta).requisitos if r.columnas]
    assert [f.get("N.º") for f in filas] == ["6", "3"]


def test_rasterizar_y_comparar_extracciones(tmp_path):
    from src.agentes import diagnostico_extraccion as dg

    ruta = prosa_copia(tmp_path / "01_especificaciones" / "Doc_982_QRX-DOC-77_x.pdf")
    esc = dg.rasterizar(ruta, tmp_path / "esc" / "Doc_982_QRX-DOC-77_x_ESCANEADO.pdf", ppp=72)
    assert ex.es_escaneado(esc) and not ex.es_escaneado(ruta)
    assert dg.rasterizar(ruta, esc, ppp=72) == esc  # ya existe: se reutiliza (el hash no cambia)
    ref = ex.extraer_pdf(ruta)
    res = dg.comparar_extracciones(ref, ref)
    assert all(v[0] == v[1] and not v[2] for v in res.values())
    otra = ex.Extraccion(ref.documento, [r for r in ref.requisitos if r.id != "PAU-07"])
    assert "falta PAU-07" in dg.comparar_extracciones(ref, otra)["ids"][2]

# ---------------------------------------------------------------- Cláusula por similitud de texto (respaldo de los temas)

_NORMATIVA_JUGUETE = {
    "IS.I.OR.220": "Information security incidents detection response and recovery. Restore systems after an incident.",
    "IS.I.OR.240": "Personnel requirements. Training and competence of personnel.",
    "IS.I.OR.245": "Record-keeping. Retention of records and logs.",
}


def test_similitud_elige_el_punto_mas_parecido():
    sim = ex.SimilitudClausulas(_NORMATIVA_JUGUETE)
    assert sim.mejor("competence of the personnel") == "IS.I.OR.240"
    assert sim.mejor("retention of logs") == "IS.I.OR.245"
    assert sim.mejor("incidente: respuesta") == "IS.I.OR.220"  # n-gramas: 'incidente' ~ 'incidents'
    assert sim.mejor("zzzz qqqq") is None  # nada en común: no inventa
    assert sim.mejor("training", candidatos=["IS.I.OR.220", "IS.I.OR.245"]) in (None, "IS.I.OR.220", "IS.I.OR.245")


def test_clausula_parametro_modos():
    sim = ex.SimilitudClausulas(_NORMATIVA_JUGUETE)
    sin_tema = [("el nombre del parámetro", "Retention of logs")]  # ningún tema de CLAUSULA_POR_TEMA
    assert ex.clausula_parametro([], sin_tema, sim, "temas") == (None, "sin cláusula")
    assert ex.clausula_parametro([], sin_tema, sim, "respaldo") == ("IS.I.OR.245", "similitud con el texto de Part-IS (sin tema)")
    con_tema = [("el nombre del parámetro", "Formación del personal")]  # tema «formaci» → .240
    assert ex.clausula_parametro([], con_tema, sim, "respaldo")[0] == "IS.I.OR.240"  # el tema manda
    assert ex.clausula_parametro([], con_tema, None, "respaldo")[0] == "IS.I.OR.240"  # sin normativa, igual
    # Una cita explícita manda siempre, en cualquier modo.
    cita = [("la columna «Origen»", "Part-IS IS.I.OR.245")]
    for modo in ("temas", "respaldo", "mixto", "similitud"):
        assert ex.clausula_parametro(cita, con_tema, sim, modo)[0] == "IS.I.OR.245"


def test_clausula_parametro_mixto_desempata_entre_temas():
    sim = ex.SimilitudClausulas({**_NORMATIVA_JUGUETE, "IS.I.OR.210": "Risk treatment measures"})
    # «incidente» (.220) y «registro» (.245) casan: con desempate gana el más parecido al texto de la norma.
    tema = [("la frase", "Conservación del registro de cada incidente: retention of records and logs")]
    assert ex.clausula_parametro([], tema, sim, "respaldo")[0] == "IS.I.OR.220"  # primero de la lista de temas
    clausula, origen = ex.clausula_parametro([], tema, sim, "mixto")
    assert clausula == "IS.I.OR.245" and "desempate por similitud" in origen


def test_similitud_suma_los_titulos_de_la_tabla_de_correspondencia(monkeypatch):
    monkeypatch.setattr(ex, "_documentos_normativa", lambda ruta: dict(_NORMATIVA_JUGUETE))
    fila = Requisito(id="IS.I.OR.220", texto="", columnas={"Cláusula": "IS.I.OR.220",
                                                          "Título": "Incidentes: detección, respuesta y recuperación"})
    sin, con = ex.similitud_clausulas([]), ex.similitud_clausulas([fila])
    assert con.mejor("recuperación tras un incidente") == "IS.I.OR.220"
    assert con.puntuar("recuperación")[0][0] > sin.puntuar("recuperación")[0][0]


def test_modo_por_defecto_es_respaldo():
    assert ex.MODO_CLAUSULA == "respaldo"  # medido el 26/11: reproduce las 36 de STD-SEC-001 (la similitud sola, 12)

def test_normalizar_ids_columna_deformados_por_el_ocr():
    col = ["P. 01", "P-02", "P-03", "P. 04", "R 07", "P+ 16", "P 18", "p. 28", "P. 32.", "P .. 08", "P-09", ""]
    assert ex.normalizar_ids_columna(col) == ["P-01", "P-02", "P-03", "P-04", "P-07", "P-16", "P-18", "P-28", "P-32",
                                              "P-08", "P-09", ""]
    pocas = ["P. 01", "P-02", "P. 03"]  # menos de 3 canónicos: no se sabe la forma
    assert ex.normalizar_ids_columna(pocas) == pocas
    mezcla = ["P-02", "P-03", "P-04", "Alta", "Baja", "Media", "Nota 7", "Otro"]  # no es una columna de IDs
    assert ex.normalizar_ids_columna(mezcla) == mezcla
    certificaciones = ["ISO/IEC 27001", "ISO 9001", "ISO 22301"]
    assert ex.normalizar_ids_columna(certificaciones) == certificaciones


def test_unir_filas_partidas_prefijo_y_celda_de_dos_renglones():
    filas = [["Ref.", "Pregunta", "Respuesta"],
             ["P-20", "¿Uno?", "Sí"],
             ["P.", "¿Realiza copias", "Sí"], ["21", "diarias?", ""],  # la clave partida: 'P.' / '21'
             ["P-25", "¿Mantiene un inventario de", "Sí"], ["P-25", "componentes de terceros?", ""],  # dos renglones
             ["P-26", "¿Otra?", "No"], ["P-26", "Duplicado plantado", "Sí"]]  # misma clave, otra fila: se queda
    assert ex._unir_filas_partidas(filas) == [
        ["Ref.", "Pregunta", "Respuesta"], ["P-20", "¿Uno?", "Sí"], ["P. 21", "¿Realiza copias diarias?", "Sí"],
        ["P-25", "¿Mantiene un inventario de componentes de terceros?", "Sí"],
        ["P-26", "¿Otra?", "No"], ["P-26", "Duplicado plantado", "Sí"]]


def test_misma_cabecera_con_ocr_se_parece():
    a = ["Ref.", "Pregunta", "Respuesta del proveedor.", "Evidencia"]
    b = ["Ref.", "Pregunta", "Respuesta del proveedor", "Evidencia"]
    assert ex.misma_cabecera(a, b, difuso=True) and not ex.misma_cabecera(a, b)
    assert not ex.misma_cabecera(["Código", "Equipo"], ["Cuenta", "Empleado"], difuso=True)

# ---------------------------------------------------------------- No regresión de la cobertura (corpus real)


@pytest.mark.skipif(__import__("os").getenv("COBERTURA") != "1",
                    reason="opcional (corpus real, lento): COBERTURA=1 python -m pytest -q -k cobertura")
def test_cobertura_no_baja(monkeypatch):
    """Cobertura de la extracción contra la clave de desarrollo ≥ el umbral de tests/umbral_cobertura.json.

    Sin red: los escaneados se leen de la caché de OCR (`cache/ocr/`) y los servicios siguen bloqueados. Se salta si
    no están `datos/corpus` y `datos/kit` o si falta el OCR de algún escaneado en la caché. Usa y completa la caché
    de extracción real (`cache/extraccion/`, por hash del PDF y del código): la primera vez tras un cambio del
    extractor tarda lo que una extracción completa; después, segundos."""
    import json

    from src.agentes import diagnostico_extraccion as diag
    from src.config import DATOS

    corpus, kit = DATOS / "corpus", DATOS / "kit"
    if not (corpus.is_dir() and (kit / "clave_desarrollo.csv").is_file() and (kit / "puntuar.py").is_file()):
        pytest.skip("sin datos/corpus o datos/kit")
    for nombre, f in _CACHES_REALES.items():
        monkeypatch.setattr(ex, nombre, f)
    sin_red = lambda *a: (_ for _ in ()).throw(RuntimeError("sin red en los tests"))  # noqa: E731
    monkeypatch.setattr(ex, "_analizar", sin_red)
    monkeypatch.setattr(ex, "_vision_png", sin_red)
    monkeypatch.setattr(ex, "OCR_ACTIVO", True)  # solo desde la caché
    pdfs = ex.rutas_pdf(corpus)
    sin_ocr = [p.name for p in pdfs if ex.es_escaneado(p) and not ex._cache_ocr(ex.sha256_archivo(p)).exists()]
    if sin_ocr:
        pytest.skip(f"{len(sin_ocr)} escaneados sin OCR en cache/ocr (python -m src.agentes.extractor datos/corpus)")
    docs = ex.documentos(pdfs)
    reqs = ex.extraer([d.ruta for d in docs])
    umbral = json.loads((Path(__file__).parent / "umbral_cobertura.json").read_text(encoding="utf-8"))
    for clave, sin_nucleo in (("sin_nucleo", True), ("con_nucleo", False)):
        exactas, extraibles, fallos = diag.cobertura(reqs, docs, kit / "clave_desarrollo.csv", sin_nucleo)
        detalle = "\n".join(f"{r.gold['doc']} · {r.gold['ubicacion']} · {r.motivo}" for r in fallos if r.estado != "no_extraible")
        assert exactas >= umbral[clave]["exactas"], f"{clave}: {exactas}/{extraibles} < {umbral[clave]['exactas']}\n{detalle}"


# ---------------------------------------------------------------- Ruido del OCR en celdas, columnas y portada (issue-12)


@pytest.mark.parametrize("leido, esperado", [
    ("IS.I.OR 210", "IS.I.OR.210"), ("IS.I.OR:240", "IS.I.OR.240"), ("IS.LOR.220", "IS.I.OR.220"),
    ("15.1.OR.245", "IS.I.OR.245"), ("ISJ.OR.245", "IS.I.OR.245"), ("IS,I.OR.220", "IS.I.OR.220"),
    ("Part-IS.I.OR.235", "Part-IS.I.OR.235"), ("IS.D.OR.200", "IS.D.OR.200"),  # IS.D.OR no se toca
    ("Part-IS.I.OR", "Part-IS.I.OR"), ("¿Aplica MFA en todos los accesos à sistemas?", "¿Aplica MFA en todos los accesos a sistemas?"),
    ("Tipo®", "Tipo"),
    ("ISOAEC 27001", "ISO/IEC 27001"), ("ISO/1EC 27001", "ISO/IEC 27001"), ("ISO IEC 27001", "ISO/IEC 27001"),
    ("ISO/lEC 27001", "ISO/IEC 27001"), ("ISO|IEC 27002", "ISO/IEC 27002"), ("IS0/IEC 27001", "ISO/IEC 27001"),
    ("ISO/IEC 27001", "ISO/IEC 27001"), ("ISO 22301", "ISO 22301"), ("ISOLATED", "ISOLATED"),
])
def test_normalizar_ocr_clausulas_acentos_y_simbolos(leido, esperado):
    assert ex.normalizar_ocr(leido) == esperado


@pytest.mark.parametrize("leido, esperado", [
    ("R: Ferrer", "R. Ferrer"), ("K Vidal", "K. Vidal"), ("L, Garrido", "L. Garrido"), ("G. Rivas.", "G. Rivas"),
    ("No:", "No"), ("Observación,", "Observación"), ("EV-AUD-478.", "EV-AUD-478"), (".H-02-05", "H-02-05"),
    ("Si; se conservan 24 meses.", "Sí; se conservan 24 meses."), ("SI", "Sí"), ("Si.", "Sí."),
    ("Si puede suponer un riesgo", "Si puede suponer un riesgo"),  # el 'si' condicional no lleva tilde
    ("Sí; en todos los equipos y servidores.", "Sí; en todos los equipos y servidores."),  # frase: su punto se queda
    ("No.", "No."), ("—", "—"), ("", ""), ("Habitualmente sí; en urgencias", "Habitualmente sí; en urgencias"),
])
def test_limpiar_celda_ocr(leido, esperado):
    assert ex.limpiar_celda_ocr(leido) == esperado


def test_limpiar_celda_ocr_cabecera_conserva_abreviaturas():
    assert ex.limpiar_celda_ocr("Ref.", cabecera=True) == "Ref."
    assert ex.limpiar_celda_ocr("P res.", cabecera=True) == "P res."
    assert ex.limpiar_celda_ocr("Ref.,", cabecera=True) == "Ref."
    assert ex.limpiar_celda_ocr("Función:", cabecera=True) == "Función"


def test_normalizar_forma_columna_ids_de_varias_partes():
    col = ["H-01-01", "H-01-02", "Ho01-11", "H4-03-12", "H-03-01:", "H-01-14", "—", ""]
    assert ex.normalizar_forma_columna(col) == ["H-01-01", "H-01-02", "H-01-11", "H-03-12", "H-03-01", "H-01-14",
                                                "—", ""]
    assert ex.normalizar_forma_columna(["ARD-2025-01", "ARD-2025-02", "ARD-2025-03", "ARD-2025-09.", "ARD-2024:05"]) == [
        "ARD-2025-01", "ARD-2025-02", "ARD-2025-03", "ARD-2025-09", "ARD-2024-05"]
    assert ex.normalizar_forma_columna(["EV-AUD-654", "EV-AUD-708", "EV-AUD-129", "EVIAUD-836", "—"]) == [
        "EV-AUD-654", "EV-AUD-708", "EV-AUD-129", "EV-AUD-836", "—"]
    assert ex.normalizar_forma_columna(["P-13", "P-14", "p.2 15", "P-16"]) == ["P-13", "P-14", "P-15", "P-16"]


def test_normalizar_forma_columna_no_toca_lo_que_no_es_una_columna_de_ids():
    pocas = ["H-01-01", "Ho01-02", "H4-01-03"]  # menos de 3 con la forma buena
    assert ex.normalizar_forma_columna(pocas) == pocas
    texto = ["H-01-01", "H-01-02", "H-01-03", "Alta", "Baja", "Media", "Nota 7", "Otro"]
    assert ex.normalizar_forma_columna(texto) == texto
    otra_cifra = ["VUL-2026-001", "VUL-2026-002", "VUL-2026-003", "VUL-26-004"]  # otro número de cifras: se queda
    assert ex.normalizar_forma_columna(otra_cifra) == otra_cifra


def test_normalizar_fechas_columna():
    col = ["2026-04-26", "2026-03-25", "2026.03-12", "2026/04-13", "Abierto", "2026-02-12", "2026-01-05 09:48"]
    assert ex.normalizar_fechas_columna(col) == ["2026-04-26", "2026-03-25", "2026-03-12", "2026-04-13", "Abierto",
                                                 "2026-02-12", "2026-01-05 09:48"]
    pocas = ["2026.03-12", "2026/04-13", "2026-01-01"]  # menos de 3 ISO: no se sabe si la columna es ISO
    assert ex.normalizar_fechas_columna(pocas) == pocas


def test_normalizar_categorias_columna_solo_puntuacion():
    col = ["NC menor", "NC menor", "NC'menor", "NC mayor", "Observación", "Observación", "Observación,", "NC merior"]
    assert ex.normalizar_categorias_columna(col) == [
        "NC menor", "NC menor", "NC menor", "NC mayor", "Observación", "Observación", "Observación", "NC merior"]
    # 'NC mayor' (una vez) se parece a 'NC menor' pero tiene otras letras: es otra categoría y no se toca


@pytest.mark.parametrize("leido, esperado", [
    ("1.0 N.º 4179/2026", "1.0"), ("1:0", "1.0"), ("1.0 UNCLASSIFIED — DOCUMENTO SINTÉTICO", "1.0"),
    ("3.0", "3.0"), ("v2.1", "2.1"), ("3", "3"), ("", None), (None, None), ("Borrador", "Borrador"),
])
def test_version_portada(leido, esperado):
    assert ex.version_portada(leido) == esperado


def test_sin_clave_alineado_con_las_correcciones_por_columna_del_ocr(tmp_path, monkeypatch):
    """IDs de varias partes y categorías que el extractor corrige por columna ('H4-01-04' → 'H-01-04', "NC'menor" →
    'NC menor'): el detector sin clave los da por cubiertos por su forma corregida, en la fila y en el texto crudo."""
    from src.agentes import diagnostico_extraccion as dg

    filas = [("H-01-01", "NC menor"), ("H-01-02", "NC menor"), ("H-01-03", "Observación"), ("H4-01-04", "NC'menor"),
             ("H-01-05", "Observación")]
    html = ("<table><tr><th>ID</th><th>Tipo</th><th>Estado</th></tr>"
            + "".join(f"<tr><td>{i}</td><td>{t}</td><td>Cerrado</td></tr>" for i, t in filas) + "</table>")
    monkeypatch.setattr(ex, "OCR_ACTIVO", True)
    monkeypatch.setattr(ex, "_analizar", lambda datos: respuesta_ocr(html, ("H4-01-04", "NC'menor")))
    ruta = pdf_escaneado(tmp_path / "09_auditorias" / "Doc_905_GZZ-SEC-QR_informe.pdf")
    doc = ex.documentos([ruta])[0]
    reqs = ex.requisitos_documento(ruta, doc)
    fila = next(r for r in reqs if r.ubicacion == "Tabla 5 (§3), H-01-04")
    assert fila.columnas["Tipo"] == "NC menor"
    assert [c for c in dg.candidatos_documento(ex.leer(ruta), doc, reqs, {doc.codigo}) if not c.cubierto] == []


def test_quitar_filas_fragmento_que_repite_el_ocr():
    filas = [["P-21", "¿Copias?", "Sí", "Informe"],
             ["P-22", "¿Plan de continuidad?", "Sí; probado.", "Informe de la prueba"],
             ["P-22", "¿Plan de continuidad?", "", "Informe de la prueba"],  # fragmento detrás
             ["P-23", "", "", "Procedimiento"], ["P-23", "¿Avisa de cambios?", "Sí", "Procedimiento"],  # delante
             ["P-26", "¿Conserva?", "Sí", "Política"], ["P-26", "¿Conserva?", "Sí", "Política"],  # exacta: se queda
             ["P-27", "¿Devuelve?", "No", ""], ["P-27", "¿Devuelve?", "Sí", ""]]  # otra respuesta: se queda
    assert ex.quitar_filas_fragmento(filas) == [
        ["P-21", "¿Copias?", "Sí", "Informe"], ["P-22", "¿Plan de continuidad?", "Sí; probado.", "Informe de la prueba"],
        ["P-23", "¿Avisa de cambios?", "Sí", "Procedimiento"],
        ["P-26", "¿Conserva?", "Sí", "Política"], ["P-26", "¿Conserva?", "Sí", "Política"],
        ["P-27", "¿Devuelve?", "No", ""], ["P-27", "¿Devuelve?", "Sí", ""]]


# ---------------------------------------------------------------- Robustez: escaneados degradados y variantes (issue-9)


def test_degradacion_nombre_y_niveles():
    from src.agentes import diagnostico_extraccion as dg

    assert dg.Degradacion().nombre() == "170ppp" and dg.Degradacion().limpia  # la carpeta de siempre: caché válida
    d = dg.Degradacion(100, rotacion=3, ruido=15, desenfoque=1, jpeg=25, sello=True)
    assert d.nombre() == "100ppp_rot3_ruido15_blur1_jpeg25_sello" and not d.limpia
    assert list(dg.NIVELES) == ["limpio", "n1", "n2", "n3", "n4"]


def test_degradar_imagen_es_determinista_y_estropea():
    import io

    import numpy as np
    from PIL import Image, ImageDraw

    from src.agentes import diagnostico_extraccion as dg

    img = Image.new("L", (400, 300), 255)
    ImageDraw.Draw(img).text((40, 140), "Tabla 1. Cuentas adm1014 E-1014", fill=0)
    d = dg.NIVELES["n4"]
    a, ext = dg.degradar_imagen(img, d, 7)
    b, _ = dg.degradar_imagen(img, d, 7)
    assert ext == "jpeg" and a == b  # misma semilla, mismos bytes: el hash del PDF no cambia
    sucia = np.asarray(Image.open(io.BytesIO(a)).convert("L"), dtype=float)
    assert sucia.shape == (300, 400) and np.abs(sucia - np.asarray(img, dtype=float)).mean() > 2
    limpia, ext = dg.degradar_imagen(img, dg.Degradacion(), 7)
    assert ext == "png" and np.array_equal(np.asarray(Image.open(io.BytesIO(limpia))), np.asarray(img))


def test_renombrar_cambia_todos_los_textos_del_requisito():
    from src.agentes import diagnostico_extraccion as dg

    r = Requisito(id="P-07", texto="P-07 · ¿Accede?", documento="DEC-1", canal="tabla", tabla="Tabla 5",
                  ubicacion="Tabla 5 (§6), P-07", columnas={"Ref.": "P-07", "Respuesta": "Sí."}, referencias=["P-07"])
    c = dg.renombrar(r, [(r"\bTabla 5\b", "Tabla 18"), (r"\bP-(\d{2})\b", r"Q-\1"), (r"^Sí\.$", "SÍ")])
    assert (c.id, c.tabla, c.ubicacion, c.referencias) == ("Q-07", "Tabla 18", "Tabla 18 (§6), Q-07", ["Q-07"])
    assert c.columnas == {"Ref.": "Q-07", "Respuesta": "SÍ"} and r.id == "P-07"  # el original no cambia


def _girar(poligono, grados, ancho, alto):
    """Lo que hace el escáner: gira el polígono `grados` (positivo = baja hacia la derecha) alrededor del centro."""
    return ex.enderezar(poligono, -grados, ancho, alto)


def test_enderezar_deshace_el_giro_de_la_pagina():
    recto = [1.0, 4.0, 7.5, 4.0, 7.5, 5.0, 1.0, 5.0]
    girado = _girar(recto, 2.0, 8.5, 11.0)
    assert girado[3] > girado[1] + 0.2  # el borde de arriba baja hacia la derecha, como en el escaneado
    assert ex.enderezar(girado, 2.0, 8.5, 11.0) == pytest.approx(recto)


def test_caja_de_tabla_girada_no_se_come_el_pie_de_encima():
    """Página girada 2°: sin enderezar, la caja de la tabla sube por encima del pie «Tabla N.» y lo deja fuera."""
    tabla = _girar([0.6, 2.8, 7.6, 2.8, 7.6, 4.0, 0.6, 4.0], 2.0, 8.27, 11.69)
    pie = _girar([5.0, 2.62, 7.5, 2.62, 7.5, 2.76, 5.0, 2.76], 2.0, 8.27, 11.69)
    giro = (2.0, 8.27, 11.69)
    sin = ex._caja(tabla, 72.0), ex._caja(pie, 72.0)
    con = ex._caja(tabla, 72.0, giro), ex._caja(pie, 72.0, giro)
    assert ex._dentro(sin[1], [sin[0]])  # el fallo: el pie cae dentro de la caja agrandada
    assert not ex._dentro(con[1], [con[0]])
    assert con[0] == pytest.approx((0.6 * 72, 2.8 * 72, 7.6 * 72, 4.0 * 72))


@pytest.mark.parametrize("leido, esperado", [
    ("P-1O", "P-10"), ("IAM-SEC-O51", "IAM-SEC-051"), ("2O26-07-08", "2026-07-08"), ("en 3l días", "en 31 días"),
    ("SRS-SEC-C2L", "SRS-SEC-C2L"), ("IS.I.OR.210", "IS.I.OR.210"), ("LOG-INC-2025-S2", "LOG-INC-2025-S2"),
    ("Ol", "Ol"), ("lo de 10", "lo de 10"),  # sin cifra, o palabra con otras letras: no se toca
])
def test_normalizar_ocr_cifras_confundidas(leido, esperado):
    assert ex.normalizar_ocr(leido) == esperado


@pytest.mark.parametrize("leido, esperado", [
    ("S1; en todos los accesos", "Sí; en todos los accesos"), ("5í, probado", "Sí, probado"),
    ("Sl: con certificado", "Sí: con certificado"), ("Sú TLS 1.2", "Sí TLS 1.2"), ("Si¿ firmado", "Sí¿ firmado"),
    ("Se conservan 24 meses", "Se conservan 24 meses"), ("Si puede, lo hace", "Si puede, lo hace"),
    ("Su equipo", "Su equipo"), ("S1-B", "S1-B"),
])
def test_limpiar_celda_ocr_si_deformado(leido, esperado):
    assert ex.limpiar_celda_ocr(leido) == esperado


def test_normalizar_ids_columna_sin_mayoria_canonica():
    """Escaneado malo: casi ningún ID bien leído; la forma la da la mayoría de los deformados."""
    col = ["P. 01", "P 02", "P: 03", "P. 04", "P-05", "P 06"]
    assert ex.normalizar_ids_columna(col) == ["P-01", "P-02", "P-03", "P-04", "P-05", "P-06"]
    fases = ["Fase 1", "Fase 2", "Fase 3", "Fase 4", "Fase 5"]  # no es una columna de IDs
    assert ex.normalizar_ids_columna(fases) == fases
    sin_separador = ["N 1", "N 2", "N 3", "N 4", "N 5"]  # nada indica que sean IDs mal leídos
    assert ex.normalizar_ids_columna(sin_separador) == sin_separador
