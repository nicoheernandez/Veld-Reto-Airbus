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
