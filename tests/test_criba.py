"""Tests de la criba (`src/criba.py`). Sin red, sin Azure y sin el corpus: los PDF se generan con PyMuPDF en tmp_path."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pymupdf
import pytest

from src import criba
from src.agentes import extractor as ex
from src.esquemas import Criba
from tests.test_extractor import _pdf_doc, pdf_con_texto, pdf_escaneado


@pytest.fixture(autouse=True)
def _sin_servicios(monkeypatch, tmp_path):
    """Ni OCR ni visión ni la caché real: la criba no debe llamar a nada de eso."""
    monkeypatch.setattr(ex, "OCR_ACTIVO", False)
    monkeypatch.setattr(ex, "_analizar", lambda datos: pytest.fail("la criba llamó al OCR"))
    monkeypatch.setattr(ex, "_vision_png", lambda png: pytest.fail("la criba llamó a la visión"))
    monkeypatch.setattr(ex, "_cache_extraccion", lambda sha: tmp_path / "cache_ext" / f"{sha}.json")
    monkeypatch.setattr(ex, "_cache_ocr", lambda sha: tmp_path / "cache_ocr" / f"{sha}.json")
    ex._leer_cache.cache_clear()
    ex._memoria.clear()
    ex._ilegibles.clear()


def pdf_sin_codigo(ruta: Path) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "Guía de la plataforma del concurso", fontsize=14)
    page.insert_text((50, 90), "Este documento explica cómo entrar en la plataforma y subir la entrega.", fontsize=10)
    doc.save(ruta)
    return ruta


def pdf_con_clave(ruta: Path) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 60), "Documento\nABC-SEC-009", fontsize=12)
    doc.save(ruta, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secreta", owner_pw="otra")
    return ruta


@pytest.fixture
def lote(tmp_path) -> Path:
    """Los siete casos del enunciado, en dos subcarpetas."""
    base = tmp_path / "lote"
    pdf_con_texto(base / "01_especificaciones" / "Doc_001_SRS-SEC-ABC_espec.pdf", codigo="SRS-SEC-ABC")
    pdf_sin_codigo(base / "01_especificaciones" / "guia_plataforma.pdf")
    (base / "02_otros").mkdir(parents=True)
    shutil.copy(base / "01_especificaciones" / "Doc_001_SRS-SEC-ABC_espec.pdf", base / "02_otros" / "copia.pdf")
    (base / "02_otros" / "notas.pdf").write_text("esto es un .txt con otro nombre", encoding="utf-8")
    pdf_con_clave(base / "02_otros" / "cifrado.pdf")
    pdf_escaneado(base / "02_otros" / "escaneo_0001.pdf", paginas=3)
    pdf_escaneado(base / "02_otros" / "Doc_037_SUP-SEC-HAL_declaracion.pdf", paginas=4)
    return base


def _por_archivo(c: Criba) -> dict:
    return {e.archivo: e for e in c.entradas}


def test_los_siete_casos(lote):
    c = criba.cribar(lote)
    e = _por_archivo(c)
    assert len(c.entradas) == 7

    ok = e["Doc_001_SRS-SEC-ABC_espec.pdf"]
    assert (ok.decision, ok.motivo, ok.codigo, ok.codigo_de) == ("auditar", criba.SE_AUDITA, "SRS-SEC-ABC", "portada")
    assert (ok.version, ok.nivel, ok.paginas, ok.escaneado, ok.auditable) == ("2.0", "especificacion", 1, False, True)
    assert ok.carpeta == "01_especificaciones" and ok.familia == "01_especificaciones" and len(ok.sha256) == 64

    sin = e["guia_plataforma.pdf"]  # no se puede forzar: el extractor lo descartaría igualmente
    assert (sin.decision, sin.motivo, sin.codigo, sin.auditable) == ("descartar", criba.SIN_CODIGO, "", False)
    assert sin.nivel == "otro"  # el «nivel» de un PDF ajeno no se rellena

    dup = e["copia.pdf"]  # no se puede forzar: solo añadiría filas repetidas
    assert dup.decision == "descartar" and dup.motivo == "duplicado de 01_especificaciones/Doc_001_SRS-SEC-ABC_espec.pdf"
    assert dup.duplicado_de == "01_especificaciones/Doc_001_SRS-SEC-ABC_espec.pdf" and not dup.auditable

    txt = e["notas.pdf"]
    assert (txt.decision, txt.motivo, txt.auditable, txt.sha256) == ("descartar", criba.NO_ES_PDF, False, "")

    clave = e["cifrado.pdf"]
    assert clave.decision == "descartar" and clave.motivo.startswith("ilegible") and not clave.auditable
    assert "contraseña" in clave.motivo

    duda = e["escaneo_0001.pdf"]
    assert (duda.decision, duda.motivo, duda.escaneado, duda.paginas) == ("dudoso", criba.DUDOSO, True, 3)

    nom = e["Doc_037_SUP-SEC-HAL_declaracion.pdf"]
    assert (nom.decision, nom.motivo, nom.codigo, nom.codigo_de) == ("auditar", criba.SE_AUDITA_NOMBRE, "SUP-SEC-HAL", "nombre")
    assert nom.escaneado and nom.nivel == "registro"  # «declaración» en el nombre


def test_resumen_y_paginas(lote):
    r = criba.cribar(lote).resumen
    assert (r.archivos, r.auditar, r.dudosos, r.descartados) == (7, 2, 1, 4)
    assert r.paginas_auditar == 1 + 4 and r.paginas_ocr == 4  # el escaneado con código va al OCR
    assert r.paginas_dudosas == 3
    assert r.paginas_descartadas == 1 + 1  # sin código y duplicado (las del original); los ilegibles no tienen
    assert r.paginas == 1 + 1 + 1 + 3 + 4 and r.segundos >= 0


def test_rutas_a_auditar_en_orden(lote):
    c = criba.cribar(lote)
    nombres = [Path(r).name for r in criba.rutas_a_auditar(c)]
    assert nombres == ["Doc_001_SRS-SEC-ABC_espec.pdf", "Doc_037_SUP-SEC-HAL_declaracion.pdf", "escaneo_0001.pdf"]
    assert [Path(r).name for r in criba.rutas_a_auditar(c, con_dudosos=False)] == nombres[:2]


def test_el_primero_se_queda_y_el_orden_es_el_del_grafo(lote):
    """Mismo orden que `grafo.buscar_pdf` (el grafo audita en ese orden): el duplicado es el que va detrás."""
    from src import grafo

    assert [str(p) for p, _ in criba.archivos(lote)] == grafo.buscar_pdf(lote)
    assert [e.ruta for e in criba.cribar(lote).entradas] == grafo.buscar_pdf(lote)


def _con_ocultos(tmp_path) -> Path:
    base = tmp_path / "x"
    pdf_con_texto(base / "MAYUS.PDF", codigo="ABC-SEC-001")
    pdf_con_texto(base / ".oculto.pdf", codigo="ABC-SEC-002")
    pdf_con_texto(base / "__MACOSX" / "ABC.pdf", codigo="ABC-SEC-003")
    pdf_con_texto(base / ".git" / "dentro.pdf", codigo="ABC-SEC-004")
    pdf_con_texto(base / "atributo_oculto.pdf", codigo="ABC-SEC-005")
    (base / "leeme.txt").write_text("hola", encoding="utf-8")
    (base / "foto.png").write_bytes(b"\x89PNG")
    if os.name == "nt":  # atributo «oculto» de Windows
        import ctypes

        assert ctypes.windll.kernel32.SetFileAttributesW(str(base / "atributo_oculto.pdf"), 0x2)
    return base


def test_la_criba_ve_los_mismos_pdf_que_el_grafo_sin_criba(tmp_path):
    """Una sola lista (`src.rutas.listar_pdf`): lo que sin criba se audita (atributo oculto de Windows, carpetas que
    empiezan por punto, __MACOSX) también lo ve la criba; lo que empieza por punto no se audita en ninguno de los dos y
    la criba lo da como descartado, con su motivo y sin casilla."""
    from src import grafo
    from src.rutas import OCULTO

    base = _con_ocultos(tmp_path)
    sin_criba = grafo.buscar_pdf(base)
    assert sorted(Path(r).name for r in sin_criba) == ["ABC.pdf", "MAYUS.PDF", "atributo_oculto.pdf", "dentro.pdf"]
    c = criba.cribar(base)
    assert criba.rutas_a_auditar(c) == sin_criba
    oculto = _por_archivo(c)[".oculto.pdf"]
    assert (oculto.decision, oculto.motivo, oculto.auditable) == ("descartar", OCULTO, False)
    assert [p.name for p, _ in criba.archivos([base / "MAYUS.PDF", base / "MAYUS.PDF"])] == ["MAYUS.PDF"]  # sin repetir


def test_avisos_sin_lista_ni_estandar(lote):
    avisos = criba.cribar(lote).avisos
    assert criba.SIN_LISTA in avisos and criba.SIN_ESTANDAR in avisos
    assert all(e.en_lista is None for e in criba.cribar(lote).entradas)  # sin lista: no se sabe


def test_lista_maestra_y_estandar(tmp_path):
    base = tmp_path / "02_politicas"
    _pdf_doc(base / "Doc_950_LST-001_lista.pdf", "LST-001", "2.0", "Lista maestra (documento de referencia)",
             "1. Documentos", "Tabla 1. Lista maestra.",
             [["Código", "Título", "Versión", "Estado"], ["NRM-900", "Norma", "4.0", "Vigente"],
              ["POL-777", "Política", "2.0", "Vigente"]], [80, 120, 60, 200])
    _pdf_doc(base / "Doc_951_NRM-900_norma.pdf", "NRM-900", "4.0", "Estándar corporativo (documento de referencia)",
             "2. Parámetros", "Tabla 1. Parámetros.", [["Parámetro", "Valor"], ["Revocación", "Máximo 12 horas"]], [170, 170])
    pdf_con_texto(base / "Doc_952_POL-888_politica.pdf", codigo="POL-888", tipo="Política")
    c = criba.cribar(base)
    e = {x.codigo: x for x in c.entradas}
    assert (c.lista_maestra, c.estandar) == ("LST-001", "NRM-900")
    assert e["NRM-900"].en_lista is True and e["POL-888"].en_lista is False
    assert e["LST-001"].en_lista is None  # la propia lista maestra no se cruza consigo misma (la página pone «—»)
    assert criba.SIN_LISTA not in c.avisos and criba.SIN_ESTANDAR not in c.avisos
    assert any("no aparecen en la lista maestra: POL-888" in a for a in c.avisos)
    assert not any("LST-001" in a for a in c.avisos)  # la lista no se lista a sí misma: no es un aviso


def test_mismo_codigo_en_pdf_distintos(tmp_path):
    base = tmp_path / "y"
    pdf_con_texto(base / "a.pdf", codigo="POL-SEC-002", version="1.0")
    pdf_con_texto(base / "b.pdf", codigo="POL-SEC-002", version="2.0")
    c = criba.cribar(base)
    assert [e.decision for e in c.entradas] == ["auditar", "auditar"]  # es información: no descarta
    assert c.entradas[0].mismo_codigo == ["b.pdf"] and c.entradas[1].mismo_codigo == ["a.pdf"]
    assert any(a.startswith("POL-SEC-002: mismo código en 2 PDF distintos") for a in c.avisos)


def test_pdf_suelto_y_carpeta_juntos(lote):
    suelto = lote / "01_especificaciones" / "Doc_001_SRS-SEC-ABC_espec.pdf"
    c = criba.cribar([suelto, lote / "02_otros"])
    assert c.entradas[0].carpeta == "" and c.entradas[0].decision == "auditar"
    assert _por_archivo(c)["copia.pdf"].motivo == "duplicado de Doc_001_SRS-SEC-ABC_espec.pdf"


def test_misma_decision_que_la_extraccion_completa(lote):
    """El código de la criba es el `Documento.codigo` de la extracción completa (sin OCR) en los que se auditan."""
    c = criba.cribar(lote)
    rutas = criba.rutas_a_auditar(c, con_dudosos=False)
    docs = {Path(d.ruta).name: d.codigo for d in ex.documentos(rutas)}
    assert docs == {Path(e.ruta).name: e.codigo for e in c.entradas if e.decision == "auditar"}


def test_lo_que_la_criba_descarta_tampoco_lo_audita_la_extraccion_completa(lote):
    """La otra dirección: cada PDF que la criba deja fuera, la extracción completa (sin criba, con todos) tampoco lo
    audita (no lo abre o lo descarta por no tener código) o, si es un duplicado, no añade ningún documento que no
    estuviera ya: los mismos códigos que con lo que la criba manda auditar."""
    from src import grafo

    c = criba.cribar(lote)
    fuera = [e for e in c.entradas if e.decision == "descartar"]
    assert {e.archivo for e in fuera} == {"guia_plataforma.pdf", "copia.pdf", "notas.pdf", "cifrado.pdf"}
    todos = ex.documentos(grafo.buscar_pdf(lote))  # lo que haría --sin-criba
    por_ruta = {Path(d.ruta).name: d for d in todos}
    for e in fuera:
        d = por_ruta.get(e.archivo)
        if e.duplicado_de:
            assert d is not None and d.codigo == _por_archivo(c)[Path(e.duplicado_de).name].codigo
        else:
            assert d is None or not d.codigo, f"{e.archivo}: la extracción completa lo auditaría ({d.codigo})"
    auditados = {d.codigo for d in todos if d.codigo}
    assert auditados == {e.codigo for e in c.entradas if e.decision == "auditar"}


def test_cli_imprime_y_escribe_criba_json(lote, tmp_path, capsys):
    salida = tmp_path / "salida"
    assert criba.main([str(lote), "--salida", str(salida)]) == 0
    out = capsys.readouterr().out
    assert "SRS-SEC-ABC" in out and "7 PDF · 2 se auditan" in out and "AVISO:" in out
    # fuera de la carpeta del proyecto, solo el nombre: la carpeta de arriba podría ser la del usuario
    assert "→ criba.json" in out and str(tmp_path) not in out and "salida/" not in out
    texto = (salida / "criba.json").read_text(encoding="utf-8")
    assert Criba.model_validate(json.loads(texto)).resumen.auditar == 2
    assert not list(salida.glob("*.tmp"))
    # fuera de la carpeta de trabajo: solo carpeta/archivo, sin nada de la máquina (ni '../../AppData/…')
    rutas = {e["ruta"] for e in json.loads(texto)["entradas"]}
    assert "01_especificaciones/Doc_001_SRS-SEC-ABC_espec.pdf" in rutas and not any(".." in r for r in rutas)
    assert tmp_path.name not in texto
