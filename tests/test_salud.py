"""Semáforo de salud de la extracción (issue-12). Sin red ni Azure; los PDF no se leen."""

from pathlib import Path

import pytest

from src.agentes import extractor as ex
from src.agentes import salud
from src.esquemas import Documento, Requisito

SINTETICOS = Path(__file__).resolve().parents[1] / "cache" / "escaneados_sinteticos"


def _ocr(confianzas: list[float], texto: str = "Tabla 1. Cuentas privilegiadas adm1014 E-1014 revisadas") -> dict:
    """Resultado mínimo con la forma de Document Intelligence (una página)."""
    return {"pages": [{"pageNumber": 1, "words": [{"content": "x", "confidence": c} for c in confianzas],
                       "lines": [{"content": texto}]}]}


def test_verde_sin_motivos():
    r = salud.estado_documento("a.pdf", "SRS-SEC-C2L", 40, [900, 1200, 800], [], escaneado=True,
                               ocr=_ocr([0.95] * 50))
    assert r == {"archivo": "a.pdf", "codigo": "SRS-SEC-C2L", "estado": "verde", "motivos": [], "confianza_ocr": 0.95}


def test_ambar_por_ocr_degradado_con_cifras():
    r = salud.estado_documento("b.pdf", "SUP-SEC-HAL", 20, [1200, 1100], [], escaneado=True,
                               ocr=_ocr([0.4] * 30 + [0.9] * 20, texto="Tab¦a 1 ~~ ¬¬ ^^ adm1014"))
    assert r["estado"] == "ambar"
    assert any("confianza media del OCR 60 %" in m for m in r["motivos"])
    assert any("60 % de palabras con confianza < 50 %" in m for m in r["motivos"])
    assert any("caracteres basura" in m for m in r["motivos"])


def test_basura_y_confianza_solo_en_escaneados():
    """Un nativo con flechas, ≥, ✓ y viñetas (o confianza baja, que no tiene) no pasa a ámbar."""
    r = salud.estado_documento("c.pdf", "POL-SEC-001", 30, [900, 900], [], escaneado=False,
                               ocr=_ocr([0.1] * 10, texto="¦¦¦¦¦¦"))
    assert r["estado"] == "verde"
    assert salud.proporcion_basura("Plazo → ≥ 24 h ✓ • revisión ▪ «IS.I.OR.230» § 4.2 ñandú") == 0.0
    assert salud.proporcion_basura("¦¬^~|¦") == 1.0


@pytest.mark.parametrize("kw, texto", [
    ({"legible": False, "avisos": ["x.pdf: no se puede leer, no se audita (PDF cifrado con contraseña)"]},
     "no se puede leer (PDF cifrado con contraseña)"),
    ({"codigo": "", "n_requisitos": 12}, "sin código en la portada"),
    ({"codigo": "DEC-1", "n_requisitos": 0}, "0 requisitos extraídos"),
])
def test_rojo(kw, texto):
    r = salud.estado_documento("x.pdf", **kw)
    assert r["estado"] == "rojo" and r["motivos"][0] == texto


def test_ambar_por_paginas_sin_texto_pocos_requisitos_y_avisos():
    r = salud.estado_documento("d.pdf", "REG-EXC", 2, [900, 10, 0, 900],
                               ["REG-EXC: página 2: tablas no legibles (x); se pierden las de esa página"])
    assert r["estado"] == "ambar"
    assert r["motivos"] == ["2 requisitos extraídos (< 3)", "2 de 4 páginas sin texto (50 %)",
                            "1 aviso del extractor: REG-EXC: página 2: tablas no legibles (x); se pierden las de esa "
                            "página"]
    largo = salud.estado_documento("d.pdf", "REG-EXC", 9, avisos=["REG-EXC: " + "x" * 200])["motivos"][0]
    assert largo.endswith("…") and len(largo) < 130


def test_asignar_avisos_por_archivo_o_codigo_y_no_los_generales(tmp_path):
    a, b = tmp_path / "Doc_1_A.pdf", tmp_path / "Doc_2_B.pdf"
    av = [f"{a.name}: no se puede leer, no se audita (dañado)", "SRS-B: código tomado del nombre del archivo (x)",
          f"{tmp_path / 'Doc_2_B.pdf'}: sin código de documento, no se audita",
          "ESTÁNDAR CORPORATIVO NO LEGIBLE: ningún estándar se ha podido leer", "aviso sin dueño"]
    out = salud.asignar_avisos(av, [a, b], {b: "SRS-B"})
    assert out[a] == [av[0]] and out[b] == [av[1], av[2]]


def test_evaluar_con_argumentos_sin_leer_los_pdf(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "_calcular", lambda *_: pytest.fail("salud no debe extraer ni leer los PDF"))
    monkeypatch.setattr(ex, "leer", lambda *_: pytest.fail("salud no debe leer los PDF"))
    pdfs = [tmp_path / n for n in ("Doc_1_A.pdf", "Doc_2_B.pdf", "Doc_3_C.pdf")]
    for p in pdfs:
        p.write_bytes(b"%PDF-1.4 no es un pdf de verdad " + p.name.encode())
    docs = [Documento(codigo="SRS-A", ruta=str(pdfs[0])), Documento(codigo="DEC-B", ruta=str(pdfs[1]))]
    reqs = [Requisito(id=f"R-{i}", texto="x", documento="SRS-A") for i in range(5)]
    av = [f"{pdfs[2].name}: no se puede leer, no se audita (PDF sin páginas)", "LISTA MAESTRA NO LEGIBLE: ninguna"]
    r = salud.evaluar(tmp_path, docs, reqs, av)
    assert [x["archivo"] for x in r] == [p.name for p in pdfs]  # en orden
    assert [x["estado"] for x in r] == ["verde", "rojo", "rojo"]
    assert r[1]["motivos"] == ["0 requisitos extraídos"]
    assert r[2]["motivos"] == ["no se puede leer (PDF sin páginas)"]


def test_evaluar_nunca_lanza(monkeypatch):
    assert salud.evaluar(None) == [] or isinstance(salud.evaluar(None), list)
    monkeypatch.setattr(ex, "rutas_pdf", lambda *_: (_ for _ in ()).throw(RuntimeError("x")))
    assert salud.evaluar("datos/corpus") == []


def test_extraccion_en_cache_no_extrae(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "_calcular", lambda *_: pytest.fail("no debe extraer"))
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF-1.4 vacio")
    assert ex.extraccion_en_cache(p) is None
    assert ex.extraccion_en_cache(tmp_path / "no_existe.pdf") is None


def test_cache_guarda_caracteres_por_pagina(tmp_path):
    e = ex.Extraccion(Documento(codigo="SRS-A"), [Requisito(id="R-1", texto="x", documento="SRS-A")], [], ["a"],
                      [120, 0, 845])
    f = tmp_path / "x.json"
    ex._guardar_cache(f, e)
    assert ex._cargar_cache(f, tmp_path / "x.pdf").caracteres_pagina == [120, 0, 845]


@pytest.mark.skipif(not SINTETICOS.exists(), reason="sin escaneados sintéticos en cache/ (local)")
def test_escaneados_sinteticos_degradados():
    """Los escaneados sintéticos (issue-9) con su OCR en caché: el limpio no da ámbar por OCR; el más degradado sí."""
    def estados(nivel: str) -> list[str]:
        out = []
        for p in ex.rutas_pdf(SINTETICOS / nivel):
            if (o := salud._ocr_de_cache(p)) is not None:
                out.append(salud.estado_documento(p.name, "X", 10, None, [], escaneado=True, ocr=o)["estado"])
        return out

    limpio, degradado = estados("170ppp"), estados("100ppp_rot3_ruido15_blur1_jpeg25_sello")
    if not (limpio and degradado):
        pytest.skip("sin OCR en caché de los sintéticos")
    assert set(limpio) == {"verde"}
    assert "ambar" in degradado


def test_confianza_ocr_none_en_nativo_y_valor_en_escaneado():
    ocr = _ocr([0.9, 0.8, 0.8333])
    assert salud.estado_documento("n.pdf", "A", 10, [900], [], escaneado=False, ocr=ocr)["confianza_ocr"] is None
    assert salud.estado_documento("e.pdf", "A", 10, [900], [], escaneado=True, ocr=ocr)["confianza_ocr"] == 0.844
    assert salud.estado_documento("e.pdf", "A", 10, [900], [], escaneado=True, ocr=None)["confianza_ocr"] is None
    assert salud.estado_documento("e.pdf", "A", 10, [900], [], escaneado=True, ocr=_ocr([]))["confianza_ocr"] is None
    assert salud.estado_documento("r.pdf", "A", None, avisos=["r.pdf: no se puede leer"], escaneado=True,
                                  ocr=ocr)["confianza_ocr"] == 0.844


def test_avisos_por_archivo_con_el_mismo_codigo(tmp_path, monkeypatch):
    """Versión antigua y nueva con el mismo código: cada PDF recibe sus avisos y su recuento de requisitos."""
    vieja, nueva = tmp_path / "Doc_1_POL_v1.pdf", tmp_path / "Doc_2_POL_v2.pdf"
    for p in (vieja, nueva):
        p.write_bytes(b"%PDF-1.4 " + p.name.encode())
    reqs = lambda n: [Requisito(id=f"R-{i}", texto="x", documento="POL-SEC-001") for i in range(n)]  # noqa: E731
    exts = {vieja: ex.Extraccion(Documento(codigo="POL-SEC-001"), reqs(10), [], ["POL-SEC-001: página 2: tablas no legibles (x)"], [900]),
            nueva: ex.Extraccion(Documento(codigo="POL-SEC-001"), reqs(20), [], [], [900])}
    monkeypatch.setattr(ex, "extraccion_en_cache", lambda p: exts[Path(p)])
    docs = [Documento(codigo="POL-SEC-001", ruta=str(p)) for p in (vieja, nueva)]
    todos = reqs(30)
    # El del grafo lleva solo el código (compartido): no va a ninguno nuevo; el que lleva el archivo, a su PDF.
    av = ["POL-SEC-001: página 2: tablas no legibles (x)", "POL-SEC-001: aviso ambiguo",
          f"{nueva.name}: código tomado del nombre del archivo (x)"]
    r = salud.evaluar(tmp_path, docs, todos, av)
    assert [x["archivo"] for x in r] == [vieja.name, nueva.name]
    assert r[0]["estado"] == "ambar" and "1 aviso del extractor: POL-SEC-001: página 2" in r[0]["motivos"][0]
    assert r[1]["estado"] == "ambar" and "1 aviso del extractor: " + nueva.name in r[1]["motivos"][0]
    assert all("ambiguo" not in m for x in r for m in x["motivos"])
    # Recuento por archivo: con 3 requisitos o menos sería ámbar; 10 y 20 no dan motivo de recuento.
    assert not any("requisitos extraídos" in m for x in r for m in x["motivos"])


def test_aviso_solo_con_codigo_va_al_pdf_si_el_codigo_es_unico(tmp_path):
    a, b = tmp_path / "Doc_1_A.pdf", tmp_path / "Doc_2_B.pdf"
    out = salud.asignar_avisos(["SRS-A: x", "SRS-B: y"], [a, b], {a: "SRS-A", b: "SRS-A"})
    # SRS-A lo comparten los dos PDF: a ninguno. SRS-B no lo lleva nadie.
    assert out == {a: [], b: []}
    assert salud.asignar_avisos(["SRS-A: x"], [a, b], {a: "SRS-A", b: "SRS-B"})[a] == ["SRS-A: x"]


# ---------------------------------------------------------------- issue-15: confianza por página
def _ocr_paginas(medias: list[float]) -> dict:
    return {"pages": [{"pageNumber": i, "words": [{"content": "x", "confidence": c}] * 20,
                       "lines": [{"content": "Tabla 1. Cuentas privilegiadas revisadas"}]}
                      for i, c in enumerate(medias, 1)]}


def test_una_pagina_mala_pasa_a_ambar_con_su_motivo():
    r = salud.estado_documento("a.pdf", "REG-ACC-2026", 40, [900] * 4, [], escaneado=True,
                               ocr=_ocr_paginas([0.97, 0.95, 0.62, 0.96]))
    assert r["estado"] == "ambar"
    assert r["motivos"] == ["página 3: confianza 0,62"]  # la media del documento (0,875) no baja del umbral


def test_todas_las_paginas_buenas_sin_cambio():
    r = salud.estado_documento("a.pdf", "REG-ACC-2026", 40, [900] * 4, [], escaneado=True,
                               ocr=_ocr_paginas([0.97, 0.95, 0.80, 0.96]))
    assert r["estado"] == "verde" and r["motivos"] == []


def test_pagina_mala_no_baja_rojo_a_ambar():
    r = salud.estado_documento("a.pdf", "", 40, None, [], escaneado=True, ocr=_ocr_paginas([0.5, 0.95]))
    assert r["estado"] == "rojo" and "página 1: confianza 0,50" in r["motivos"]


def test_numero_de_pagina_y_truncado():
    o = {"pages": [{"words": [{"confidence": 0.799}]}, {"pageNumber": 7, "words": [{"confidence": 0.3}]},
                   {"words": []}, {"words": [{"confidence": True}, {"confidence": "0.1"}]}, "basura", None]}
    assert salud.confianzas_pagina(o) == [(1, 0.799), (7, 0.3)]
    assert salud._coma(0.799) == "0,79"


@pytest.mark.parametrize("res", [None, {}, [], "x", {"pages": None}, {"pages": "x"}, {"pages": [{"words": None}]},
                                 {"pages": [{"words": [{"confidence": None}, 3]}]}])
def test_ocr_ausente_o_roto_no_falla(res):
    assert salud.confianzas_pagina(res) == []
    assert salud.estado_documento("a.pdf", "X", 10, None, [], escaneado=True, ocr=res)["estado"] == "verde"


def test_cache_ocr_ausente_o_corrupta_no_falla(tmp_path, monkeypatch):
    pdf = tmp_path / "Doc_1_A.pdf"
    pdf.write_bytes(b"%PDF-1.4 falso")
    cache = tmp_path / "cache.json"
    monkeypatch.setattr(ex, "_cache_ocr", lambda *_: cache)
    assert salud._ocr_de_cache(pdf) is None  # ausente
    cache.write_text("{roto", encoding="utf-8")
    assert salud._ocr_de_cache(pdf) is None  # JSON roto
    cache.write_text('{"resultado": {"pages": [{"words": "x"}]}}', encoding="utf-8")
    o = salud._ocr_de_cache(pdf)
    assert salud.estado_documento(pdf.name, "X", 10, None, [], escaneado=True, ocr=o)["estado"] == "verde"


def test_mas_de_tres_paginas_malas_un_solo_motivo():
    r = salud.estado_documento("a.pdf", "X", 40, None, [], escaneado=True,
                               ocr=_ocr_paginas([0.7, 0.6, 0.5, 0.65, 0.99, 0.99, 0.99, 0.99, 0.99, 0.99]))
    assert r["motivos"] == ["4 páginas con confianza < 0,80 (peor: página 3, 0,50)"]
    r = salud.estado_documento("a.pdf", "X", 40, None, [], escaneado=True, ocr=_ocr_paginas([0.7, 0.6, 0.5] + [0.99] * 9))
    assert r["motivos"] == ["página 1: confianza 0,70", "página 2: confianza 0,60", "página 3: confianza 0,50"]
