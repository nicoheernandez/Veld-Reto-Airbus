"""Auditar desde Veld (web/analisis.py y sus rutas en web/servidor.py). Servidor real en un hilo, lotes y ejecuciones
en tmp_path, PDF generados con PyMuPDF y un lanzador falso en lugar del subproceso: sin Azure ni el grafo real."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from src import grafo
from src.esquemas import Criba, Hallazgo, InformeAuditoria
from tests.test_criba import _sin_servicios, pdf_con_clave, pdf_sin_codigo  # noqa: F401 - la fixture se usa sola
from tests.test_extractor import pdf_con_texto
from web import analisis
from web.analisis import Analisis, ErrorAnalisis, limpiar_ruta, sin_rutas_maquina
from web.servidor import crear_manejador

INFORME = InformeAuditoria(documento="DOC-A", sha256_documento="x", normativa="n", requisitos=[], hallazgos=[])
ABC = "01_especificaciones/Doc_001_SRS-SEC-ABC_espec.pdf"  # uno que se audita


class Proceso:
    """El subproceso del grafo, de mentira: sigue «en marcha» hasta que el test llama a `acabar` (o se cancela)."""

    def __init__(self, orden, cwd, env, salida):
        self.orden, self.cwd, self.env = orden, cwd, env
        self.carpeta = Path(orden[orden.index("--salida") + 1])
        self.returncode = None
        self._fin = threading.Event()
        (self.carpeta / "progreso.json").write_text(json.dumps(
            {"estado": "en_curso", "etapa": "extractor", "orden": 1, "total": 7, "segundos": 1.5}), encoding="utf-8")
        (self.carpeta / "ejecucion.log").write_text(
            f"10:00:00 INFO 2 PDF encontrados\n10:00:01 DEBUG PDF: {Path.home() / 'secreto' / 'a.pdf'}\n",
            encoding="utf-8")

    def acabar(self, codigo=0, estado="terminado", informe=True, contenido=None):
        if informe:
            (self.carpeta / "informe.json").write_text((contenido or INFORME).model_dump_json(), encoding="utf-8")
        (self.carpeta / "progreso.json").write_text(json.dumps(
            {"estado": estado, "etapa": "informe", "orden": 7, "total": 7, "segundos": 9.0}), encoding="utf-8")
        self.returncode = codigo
        self._fin.set()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self._fin.wait(timeout)
        return self.returncode

    def terminate(self):
        self.returncode = 1
        self._fin.set()

    kill = terminate


class Lanzador:
    def __init__(self):
        self.procesos: list[Proceso] = []

    def __call__(self, orden, cwd, env, salida):
        p = Proceso(orden, cwd, env, salida)
        self.procesos.append(p)
        return p


@pytest.fixture
def veld(tmp_path):
    """(url, Analisis, Lanzador) de un servidor con carpeta de salidas, lotes y ejecuciones en tmp_path."""
    salidas = tmp_path / "salidas"
    salidas.mkdir()
    (salidas / "informe.json").write_text(INFORME.model_dump_json(), encoding="utf-8")
    lanzador = Lanzador()
    a = Analisis(salidas, entradas=tmp_path / "entradas", ejecuciones=tmp_path / "ejecuciones", lanzar=lanzador,
                 faltan=lambda servicio: [])
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(salidas, analisis=a))
    servidor.RequestHandlerClass.log_message = lambda *x: None
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{servidor.server_address[1]}"
    yield url, a, lanzador
    for p in lanzador.procesos:
        p.terminate()
    servidor.shutdown()
    servidor.server_close()


def _pedir(url, ruta, metodo="GET", cuerpo=None, cabeceras=None):
    datos = None if cuerpo is None else cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode()
    req = urllib.request.Request(url + ruta, data=datos, method=metodo, headers=cabeceras or {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _post(url, ruta, cuerpo=None, origen=None):
    cab = {"Content-Type": "application/json", **({"Origin": origen} if origen else {})}
    return _pedir(url, ruta, "POST", cuerpo if cuerpo is not None else {}, cab)


def _subir(url, lote, ruta, datos: bytes, tipo="application/pdf", origen="propio"):
    cab = {"Content-Type": tipo}
    if origen:
        cab["Origin"] = url if origen == "propio" else origen
    return _pedir(url, f"/api/lotes/{lote}/archivos?ruta={urllib.request.quote(ruta)}", "PUT", datos, cab)


def _lote(url) -> str:
    codigo, r = _post(url, "/api/lotes")
    assert codigo == 200 and analisis.RE_LOTE.match(r["id"])
    return r["id"]


@pytest.fixture
def pdfs(tmp_path) -> dict[str, bytes]:
    base = tmp_path / "origen"
    return {
        "01_especificaciones/Doc_001_SRS-SEC-ABC_espec.pdf":
            pdf_con_texto(base / "a.pdf", codigo="SRS-SEC-ABC").read_bytes(),
        "01_especificaciones/Doc_002_SRS-SEC-XYZ_espec.pdf":
            pdf_con_texto(base / "b.pdf", codigo="SRS-SEC-XYZ").read_bytes(),
        "guia.pdf": pdf_sin_codigo(base / "guia.pdf").read_bytes(),
        "02_otros/cifrado.pdf": pdf_con_clave(base / "cifrado.pdf").read_bytes(),
    }


def _lote_con(url, pdfs) -> str:
    lote = _lote(url)
    for ruta, datos in pdfs.items():
        assert _subir(url, lote, ruta, datos)[0] == 200
    return lote


def _esperar(a: Analisis):
    e = a.ejecucion
    e.vigilante.join(10)
    assert not e.vigilante.is_alive()


# ---------------------------------------------------------------- Rutas

@pytest.mark.parametrize("ruta", ["../x.pdf", "a/../../x.pdf", "a/./x.pdf", "/x.pdf", "\\x.pdf", "C:/x.pdf",
                                  "C:x.pdf", "\\\\servidor\\x.pdf", "a\x00.pdf", "a\nb.pdf", "x.pdf:flujo", "nul.pdf",
                                  "a /x.pdf", "a./x.pdf", ".oculto/x.pdf", "__MACOSX/x.pdf", "x.txt", "", "a" * 500])
def test_limpiar_ruta_rechaza(ruta):
    with pytest.raises(ErrorAnalisis) as e:
        limpiar_ruta(ruta)
    assert e.value.codigo == 400


RUTAS_NUEVAS_MALAS = [
    "con .pdf", "NUL .x.pdf", "aux. .pdf", "conin$.pdf", "CONOUT$.pdf", "carpeta/conin$/x.pdf",  # reservados de Windows
    "com\u00b9.pdf", "LPT\u00b2.pdf", "lpt\u00b3/x.pdf", "com\u00b9 .pdf",  # COM y LPT con superíndices
    "a\u202eb.pdf", "x\u202a.pdf", "\u2066x.pdf", "x\u2069/y.pdf", "\u200fx.pdf",  # controles de dirección
]


@pytest.mark.parametrize("ruta", RUTAS_NUEVAS_MALAS)
def test_limpiar_ruta_rechaza_reservados_con_espacios_superindices_y_bidi(ruta):
    with pytest.raises(ErrorAnalisis) as e:
        limpiar_ruta(ruta)
    assert e.value.codigo == 400


def test_limpiar_ruta_conserva_las_subcarpetas():
    assert limpiar_ruta("01_politicas\\sub/Doc 1.PDF") == "01_politicas/sub/Doc 1.PDF"
    assert limpiar_ruta("a//b.pdf") == "a/b.pdf"
    assert limpiar_ruta("consola.pdf") == "consola.pdf" and limpiar_ruta("com10.pdf") == "com10.pdf"  # no son reservados
    assert limpiar_ruta("árbol/ñandú.pdf") == "árbol/ñandú.pdf"


def test_sin_rutas_maquina():
    raiz = analisis.RAIZ
    linea = (f"PDF: {raiz / 'datos' / 'entradas' / 'x.pdf'} · {Path.home() / 'otra' / 'y.pdf'} · "
             r"D:\\cosas\\z.pdf · /home/alguien/w.pdf")
    limpia = sin_rutas_maquina(linea)
    assert str(raiz) not in limpia and str(Path.home()) not in limpia and "cosas" not in limpia
    assert "alguien" not in limpia and "datos" in limpia and "z.pdf" in limpia and "w.pdf" in limpia


@pytest.mark.parametrize("linea, queda, no_queda", [
    (r"PDF: D:\Mis documentos\x.pdf", "PDF: x.pdf", "Mis documentos"),
    (r"no se abre E:\Datos de Ana\Lote 3\mi archivo.pdf (dañado)", "mi archivo.pdf (dañado)", "Ana"),
    (r"en \\servidor\carpeta compartida\y.pdf", "en y.pdf", "compartida"),
    ("ver /home/ana lopez/docs/z.pdf ya", "ver z.pdf ya", "lopez"),
])
def test_sin_rutas_maquina_con_espacios_en_las_carpetas(linea, queda, no_queda):
    limpia = sin_rutas_maquina(linea)
    assert queda in limpia and no_queda not in limpia


# ---------------------------------------------------------------- Estado y servicios

def test_estado_dice_los_servicios_solo_si_o_no(veld):
    url, a, _ = veld
    a._faltan = lambda s: ["AZURE_OPENAI_DEPLOYMENT_VISION"] if s == "visión" else []
    codigo, r = _pedir(url, "/api/estado")
    assert codigo == 200 and r["servicios"] == {"chat": True, "vision": False, "ocr": True}
    assert "AZURE" not in json.dumps(r)


def test_ejecucion_sin_ninguna(veld):
    url, _, _ = veld
    assert _pedir(url, "/api/ejecucion") == (200, {"id": None, "estado": "ninguna", "sirviendo": None})


# ---------------------------------------------------------------- Subida

def test_subida_conserva_subcarpetas(veld, pdfs, tmp_path):
    url, _, _ = veld
    lote = _lote(url)
    ruta, datos = next(iter(pdfs.items()))
    codigo, r = _subir(url, lote, ruta, datos)
    assert codigo == 200 and r == {"ruta": ruta, "tamano": len(datos), "archivos": 1, "bytes": len(datos)}
    assert (tmp_path / "entradas" / lote / ruta).read_bytes() == datos
    codigo, r = _subir(url, lote, ruta, datos)  # otra vez: lo sustituye, no suma
    assert codigo == 200 and r["archivos"] == 1 and r["bytes"] == len(datos)


def test_subida_rechaza_ruta_con_puntos(veld, tmp_path):
    url, _, _ = veld
    lote = _lote(url)
    codigo, r = _subir(url, lote, "../../fuera.pdf", b"%PDF-1.7 x")
    assert codigo == 400 and "«..»" in r["error"]
    assert not list((tmp_path).rglob("fuera.pdf"))


def test_subida_rechaza_lo_que_no_es_pdf(veld, tmp_path):
    url, _, _ = veld
    lote = _lote(url)
    codigo, r = _subir(url, lote, "notas.pdf", b"esto es un .txt")
    assert codigo == 400 and "%PDF-" in r["error"]
    assert not [p for p in (tmp_path / "entradas" / lote).rglob("*") if p.is_file()]  # ni el temporal


def test_subida_rechaza_lo_demasiado_grande(veld, monkeypatch):
    url, _, _ = veld
    lote = _lote(url)
    monkeypatch.setattr(analisis, "MAX_ARCHIVO", 1000)
    codigo, r = _subir(url, lote, "a.pdf", b"%PDF-" + b"x" * 2000)
    assert codigo == 413 and "MB" in r["error"]
    monkeypatch.setattr(analisis, "MAX_ARCHIVO", 10_000)
    monkeypatch.setattr(analisis, "MAX_LOTE", 3000)
    assert _subir(url, lote, "a.pdf", b"%PDF-" + b"x" * 2000)[0] == 200
    codigo, r = _subir(url, lote, "b.pdf", b"%PDF-" + b"x" * 2000)
    assert codigo == 413 and "lote" in r["error"]


@pytest.mark.parametrize("origen", [None, "http://otra.web", "http://127.0.0.1:1"])
def test_subida_exige_origin_propio(veld, origen, tmp_path):
    url, _, _ = veld
    lote = _lote(url)
    codigo, r = _subir(url, lote, "a.pdf", b"%PDF-1.7", origen=origen)
    assert codigo == 403 and "Petición rechazada" in r["error"]
    assert not (tmp_path / "entradas" / lote / "a.pdf").exists()


def test_subida_exige_content_type_pdf(veld, tmp_path):
    url, _, _ = veld
    lote = _lote(url)
    for tipo in ("application/json", "text/plain", "application/octet-stream"):
        codigo, r = _subir(url, lote, "a.pdf", b"%PDF-1.7", tipo=tipo)
        assert codigo == 415 and "application/pdf" in r["error"]
    assert not (tmp_path / "entradas" / lote / "a.pdf").exists()


def test_subida_a_lote_que_no_existe(veld):
    url, _, _ = veld
    for lote in ("20260101-000000-abcdef", "..", "x"):
        assert _subir(url, lote, "a.pdf", b"%PDF-1.7")[0] == 404


def test_crear_lote_exige_json_y_origin_propio(veld):
    url, _, _ = veld
    assert _pedir(url, "/api/lotes", "POST", b"{}", {"Content-Type": "text/plain"})[0] == 415
    assert _post(url, "/api/lotes", origen="http://otra.web")[0] == 403
    assert _post(url, "/api/lotes", origen=url)[0] == 200


# ---------------------------------------------------------------- Criba

def test_criba_del_lote_sin_rutas_de_la_maquina(veld, pdfs, tmp_path):
    url, _, _ = veld
    lote = _lote_con(url, pdfs)
    codigo, r = _post(url, f"/api/lotes/{lote}/criba")
    assert codigo == 200
    c = Criba.model_validate(r)
    decision = {e.ruta: (e.decision, e.auditable) for e in c.entradas}
    assert decision == {"01_especificaciones/Doc_001_SRS-SEC-ABC_espec.pdf": ("auditar", True),
                        "01_especificaciones/Doc_002_SRS-SEC-XYZ_espec.pdf": ("auditar", True),
                        "02_otros/cifrado.pdf": ("descartar", False), "guia.pdf": ("descartar", False)}
    familias = {e.archivo: e.familia for e in c.entradas}
    assert familias["Doc_001_SRS-SEC-ABC_espec.pdf"] == "01_especificaciones" and familias["guia.pdf"] is None
    texto = json.dumps(r)
    assert str(tmp_path) not in texto and str(tmp_path).replace("\\", "\\\\") not in texto
    assert (tmp_path / "entradas" / lote / "criba.json").is_file()


# ---------------------------------------------------------------- Auditar, progreso y final

def test_auditar_lanza_el_grafo_y_al_acabar_sirve_la_ejecucion(veld, pdfs, tmp_path):
    url, a, lanzador = veld
    lote = _lote_con(url, pdfs)
    elegidos = [ABC, "01_especificaciones/Doc_002_SRS-SEC-XYZ_espec.pdf"]
    codigo, r = _post(url, f"/api/lotes/{lote}/auditar", {"archivos": elegidos, "auditor": False, "figuras": True})
    assert codigo == 200 and r["estado"] == "en_curso" and r["auditor"] is False and r["figuras"] is True
    assert r["lote"] == lote and analisis.RE_ID.match(r["id"]) and r["id"] != lote
    p = lanzador.procesos[0]
    salida = tmp_path / "ejecuciones" / lote / r["id"]  # una carpeta por ejecución, dentro de la del lote
    assert p.carpeta == salida and p.env["PYTHONHASHSEED"] == "0"
    o = p.orden
    assert o[1:3] == ["-m", "src.grafo"] and "--sin-criba" in o and "--sin-auditor" in o and "--sin-figuras" not in o
    assert o[o.index("--criba-previa") + 1] == str(salida / "criba.json")
    lista = Path(o[o.index("--lista") + 1]).read_text(encoding="utf-8").splitlines()
    assert [Path(x) for x in lista] == [tmp_path / "entradas" / lote / x for x in elegidos]
    assert (salida / "criba.json").read_bytes() == (tmp_path / "entradas" / lote / "criba.json").read_bytes()

    codigo, r = _pedir(url, "/api/ejecucion")  # progreso
    assert codigo == 200 and (r["estado"], r["etapa"], r["orden"], r["total"], r["segundos"]) == \
        ("en_curso", "extractor", 1, 7, 1.5)
    assert r["log"][0].endswith("2 PDF encontrados") and str(Path.home()) not in json.dumps(r)
    assert _post(url, f"/api/lotes/{lote}/auditar", {"archivos": elegidos})[0] == 409  # una sola a la vez
    assert _subir(url, lote, "guia.pdf", pdfs["guia.pdf"])[0] == 409  # el lote en uso no cambia
    assert a.carpeta == tmp_path / "salidas"

    p.acabar(0)
    _esperar(a)
    assert a.carpeta == salida
    codigo, r = _pedir(url, "/api/ejecucion")
    assert (r["estado"], r["etapa"], r["codigo"], r["sirviendo"]) == ("terminado", "informe", 0, f"{lote}/{r['id']}")
    assert _pedir(url, "/api/estado")[1]["hallazgos"] == 0  # lee el informe de la ejecución


def test_auditar_sin_servicio_apaga_auditor_y_figuras(veld, pdfs):
    url, a, lanzador = veld
    a._faltan = lambda s: ["X"] if s in ("chat", "visión") else []
    lote = _lote_con(url, pdfs)
    codigo, r = _post(url, f"/api/lotes/{lote}/auditar",
                      {"archivos": [ABC], "auditor": True, "figuras": True})
    assert codigo == 200 and r["auditor"] is False and r["figuras"] is False and len(r["avisos"]) == 2
    assert {"--sin-auditor", "--sin-figuras"} <= set(lanzador.procesos[0].orden)


@pytest.mark.parametrize("archivos", [["no_esta.pdf"], ["../01_especificaciones/x.pdf"], ["02_otros/cifrado.pdf"],
                                      ["guia.pdf"], [], ABC, [3]])
def test_auditar_solo_archivos_del_lote_y_auditables(veld, pdfs, archivos):
    url, _, lanzador = veld
    lote = _lote_con(url, pdfs)
    codigo, r = _post(url, f"/api/lotes/{lote}/auditar", {"archivos": archivos})
    assert codigo == 400 and r["error"] and not lanzador.procesos


def test_auditar_opciones_tienen_que_ser_bool(veld, pdfs):
    url, _, _ = veld
    lote = _lote_con(url, pdfs)
    assert _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC], "auditor": "no"})[0] == 400


def test_otro_lote_tambien_espera(veld, pdfs):
    url, _, lanzador = veld
    uno, otro = _lote_con(url, pdfs), _lote_con(url, pdfs)
    assert _post(url, f"/api/lotes/{uno}/auditar", {"archivos": [ABC]})[0] == 200
    codigo, r = _post(url, f"/api/lotes/{otro}/auditar", {"archivos": [ABC]})
    assert codigo == 409 and "en marcha" in r["error"] and len(lanzador.procesos) == 1


def test_cancelar(veld, pdfs, tmp_path):
    url, a, lanzador = veld
    assert _post(url, "/api/ejecucion/cancelar")[0] == 409
    lote = _lote_con(url, pdfs)
    _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC]})
    carpeta = a.ejecucion.carpeta
    codigo, r = _post(url, "/api/ejecucion/cancelar")
    assert codigo == 200 and r["estado"] == "cancelado" and lanzador.procesos[0].returncode is not None
    progreso = json.loads((carpeta / "progreso.json").read_text(encoding="utf-8"))
    assert progreso["estado"] == "cancelado" and progreso["etapa"] == "extractor"
    assert progreso["segundos"] >= 1.5  # nunca menos de lo que ya llevaba la última etapa
    assert a.carpeta == tmp_path / "salidas"  # sigue la de antes
    assert _post(url, "/api/ejecucion/cancelar")[0] == 409
    assert _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC]})[0] == 200  # ya se puede otra


@pytest.mark.parametrize("codigo, estado, informe", [(1, "error", True), (1, "terminado", True), (0, "en_curso", False)])
def test_si_falla_sigue_la_carpeta_de_antes(veld, pdfs, tmp_path, codigo, estado, informe):
    url, a, lanzador = veld
    lote = _lote_con(url, pdfs)
    _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC]})
    lanzador.procesos[0].acabar(codigo, estado, informe)
    _esperar(a)
    assert a.carpeta == tmp_path / "salidas"
    r = _pedir(url, "/api/ejecucion")[1]
    assert r["estado"] == "error" and r["sirviendo"] is None and r["error"]


def test_vuelve_a_auditar_sin_leer_el_progreso_viejo(veld, pdfs):
    url, a, lanzador = veld
    lote = _lote_con(url, pdfs)
    _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC]})
    lanzador.procesos[0].acabar(0)
    _esperar(a)
    _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC]})
    assert _pedir(url, "/api/ejecucion")[1]["estado"] == "en_curso"


# ---------------------------------------------------------------- El grafo con --criba-previa

def test_criba_previa_da_los_descartados_del_informe(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    pdf_con_texto(Path("lote/01_x/Doc_001_SRS-SEC-ABC_e.pdf"), codigo="SRS-SEC-ABC")
    pdf_con_texto(Path("lote/01_x/Doc_002_SRS-SEC-XYZ_e.pdf"), codigo="SRS-SEC-XYZ")
    pdf_sin_codigo(Path("lote/guia.pdf"))
    from src import criba

    criba.guardar(criba.cribar("lote"), "salida")
    res = grafo.usar_criba_previa("salida/criba.json", [os.path.join("lote", "01_x", "Doc_001_SRS-SEC-ABC_e.pdf")])
    motivos = {e.archivo: (e.decision, e.motivo) for e in res["descartados"]}
    assert motivos == {"Doc_002_SRS-SEC-XYZ_e.pdf": ("descartar", grafo.NO_ELEGIDO),
                       "guia.pdf": ("descartar", criba.SIN_CODIGO)}
    assert all(a.startswith("criba: ") for a in res["avisos"]) and len(res["avisos"]) == 2


def test_al_cancelar_los_segundos_son_desde_el_arranque_del_grafo(veld, pdfs, tmp_path):
    """No los de la última etapa que escribió el grafo (en la prueba real, 4,4 s de una ejecución de 14 s)."""
    from datetime import datetime, timedelta

    url, _, lanzador = veld
    lote = _lote_con(url, pdfs)
    _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC]})
    hace = (datetime.now() - timedelta(seconds=30)).isoformat(timespec="seconds")
    (lanzador.procesos[0].carpeta / "progreso.json").write_text(json.dumps(
        {"estado": "en_curso", "etapa": "salud", "orden": 2, "total": 9, "segundos": 4.4, "inicio": hace}), encoding="utf-8")
    assert _post(url, "/api/ejecucion/cancelar")[0] == 200
    progreso = json.loads((lanzador.procesos[0].carpeta / "progreso.json").read_text(encoding="utf-8"))
    assert progreso["estado"] == "cancelado" and progreso["inicio"] == hace and 29 <= progreso["segundos"] < 90

def test_subidas_a_la_vez_a_subcarpetas_nuevas(veld, pdfs):
    """Varias subidas a la vez que crean la misma subcarpeta: ninguna da «sale del lote». En Windows, resolver una
    ruta que otra subida está creando daba a veces otra forma de la ruta (1 de cada 6 subidas del corpus en Edge)."""
    from concurrent.futures import ThreadPoolExecutor

    url, _, _ = veld
    datos = pdfs["guia.pdf"]
    for vuelta in range(4):
        lote = _lote(url)
        rutas = [f"{c:02d}_familia/sub/doc_{i}.pdf" for c in range(6) for i in range(4)]
        with ThreadPoolExecutor(8) as hilos:
            res = list(hilos.map(lambda r: (r, *_subir(url, lote, r, datos)), rutas))
        mal = [(r, c, x) for r, c, x in res if c != 200]
        assert not mal, f"Vuelta {vuelta}: {mal[:3]}"


# ---------------------------------------------------------------- 1. Una carpeta por ejecución

def _informe(*hallazgos) -> InformeAuditoria:
    from tests.test_web import REQ

    return InformeAuditoria(documento="DOC-A", sha256_documento="x", normativa="n", requisitos=REQ, hallazgos=list(hallazgos))


def _hallazgo(id_, requisito, justificacion="j"):
    from tests.test_web import CITA

    return Hallazgo(id=id_, tipo="No cumple", requisito_ids=[requisito], veredicto="No cumple",
                    justificacion=justificacion, confianza=0.9, documento="DOC-A", citas=CITA)


def _auditar_y_acabar(url, a, lanzador, lote, informe) -> Path:
    codigo, r = _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC]})
    assert codigo == 200
    lanzador.procesos[-1].acabar(0, contenido=informe)
    _esperar(a)
    return a.ejecucion.carpeta


def test_cada_ejecucion_tiene_su_carpeta_y_la_que_se_sirve_no_se_toca(veld, pdfs, tmp_path):
    """Reauditar el mismo lote no escribe en la carpeta que se está sirviendo: ni su informe.json ni su revision.json
    cambian mientras corre la nueva, que empieza sin revision.json. La servida solo cambia al terminar bien."""
    url, a, lanzador = veld
    lote = _lote_con(url, pdfs)
    primera = _auditar_y_acabar(url, a, lanzador, lote, _informe(_hallazgo("H-001", "R-1")))
    assert a.carpeta == primera and primera.parent == tmp_path / "ejecuciones" / lote
    assert _post(url, "/api/revision", {"id": "H-001", "documento": "DOC-A", "estado": "aprobado", "revisor": "Ana",
                                        "ejecucion": _pedir(url, "/api/estado")[1]["ejecucion"]})[0] == 200
    antes = {f.name: f.read_bytes() for f in primera.iterdir()}
    assert "revision.json" in antes

    assert _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC]})[0] == 200
    segunda = a.ejecucion.carpeta
    assert segunda != primera and segunda.parent == primera.parent
    assert {f.name: f.read_bytes() for f in primera.iterdir()} == antes  # la servida, intacta
    assert a.carpeta == primera and not (segunda / "revision.json").exists()
    lanzador.procesos[-1].acabar(1, "error")  # la nueva falla: sigue la de antes
    _esperar(a)
    assert a.carpeta == primera and {f.name: f.read_bytes() for f in primera.iterdir()} == antes

    tercera = _auditar_y_acabar(url, a, lanzador, lote, _informe(_hallazgo("H-001", "R-2")))
    assert a.carpeta == tercera and len({primera, segunda, tercera}) == 3
    assert not (tercera / "revision.json").exists()  # la decisión de la primera no pasa a la nueva
    assert _pedir(url, "/api/ejecucion")[1]["sirviendo"] == f"{lote}/{tercera.name}"


# ---------------------------------------------------------------- 3. Una pestaña vieja no escribe en la nueva

def _informe_servido(url) -> tuple[dict, str]:
    with urllib.request.urlopen(url + "/salidas/informe.json") as r:
        return json.loads(r.read()), r.headers["X-Veld-Ejecucion"]


def test_una_pagina_con_la_ejecucion_vieja_recibe_409_y_no_escribe(veld, pdfs):
    """El mismo H-001 de DOC-A en dos ejecuciones, con otro requisito: la pestaña que cargó la primera no puede
    rechazar el hallazgo de la segunda (antes, 200 y decisión en el sitio equivocado)."""
    url, a, lanzador = veld
    lote = _lote_con(url, pdfs)
    _auditar_y_acabar(url, a, lanzador, lote, _informe(_hallazgo("H-001", "R-1")))
    _, vieja = _informe_servido(url)
    assert vieja == _pedir(url, "/api/estado")[1]["ejecucion"] and vieja.startswith(f"{lote}/")

    nueva_carpeta = _auditar_y_acabar(url, a, lanzador, lote, _informe(_hallazgo("H-001", "R-2", "otra")))
    informe, nueva = _informe_servido(url)
    assert nueva != vieja and informe["hallazgos"][0]["requisito_ids"] == ["R-2"]
    rechazo = {"id": "H-001", "documento": "DOC-A", "estado": "rechazado", "revisor": "Ana"}
    for ruta, cuerpo in (("/api/revision", rechazo), ("/api/entrega", {"alcance": "todo"})):
        for ejecucion in (vieja, None, "x"):
            codigo, r = _post(url, ruta, {**cuerpo, **({"ejecucion": ejecucion} if ejecucion else {})})
            assert (codigo, r) == (409, {"error": "La ejecución ha cambiado: recarga la página", "recargar": True})
    assert not (nueva_carpeta / "revision.json").exists() and not list(nueva_carpeta.glob("*revisado*"))
    assert _post(url, "/api/revision", {**rechazo, "ejecucion": nueva})[0] == 200  # la página recargada, sí


def test_la_ayuda_tambien_comprueba_la_ejecucion(tmp_path):
    salidas = tmp_path / "salidas"
    salidas.mkdir()
    (salidas / "informe.json").write_text(_informe(_hallazgo("H-001", "R-1")).model_dump_json(), encoding="utf-8")
    llamadas = []

    class Asistente:
        def responder(self, informe, cuerpo):
            llamadas.append(cuerpo["id"])
            return {"modo": "explicar", "texto": "t", "fuentes": []}

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(salidas, Asistente()))
    servidor.RequestHandlerClass.log_message = lambda *x: None
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{servidor.server_address[1]}"
    try:
        _, actual = _informe_servido(url)
        cuerpo = {"id": "H-001", "documento": "DOC-A", "modo": "explicar"}
        assert _post(url, "/api/ayuda", {**cuerpo, "ejecucion": "salidas:000"})[0] == 409 and not llamadas
        assert _post(url, "/api/ayuda", {**cuerpo, "ejecucion": actual})[0] == 200 and llamadas == ["H-001"]
    finally:
        servidor.shutdown()
        servidor.server_close()


def test_la_pagina_manda_la_ejecucion_y_avisa_si_ha_cambiado():
    from web.servidor import PAGINA

    html = PAGINA.read_text(encoding="utf-8")
    assert 'r.headers.get("X-Veld-Ejecucion")' in html
    assert "const escritura = (o) => JSON.stringify({ ...o, ejecucion: S.ejecucion });" in html
    for ruta in ("api/revision", "api/entrega", "api/ayuda"):  # toda escritura pasa por escritura() y por cambiada()
        for m in re.finditer(rf'fetch\("{ruta}"', html):
            trozo = html[m.start(): m.start() + 600]
            assert "body: escritura(" in trozo and "cambiada(r, " in trozo, ruta
    assert "location.reload()" in html


# ---------------------------------------------------------------- 4. Una subida a medias no bloquea el lote

def test_una_subida_a_medias_no_bloquea_el_lote_y_se_corta_por_timeout(tmp_path, pdfs):
    import socket
    import time

    salidas = tmp_path / "salidas"
    salidas.mkdir()
    a = Analisis(salidas, entradas=tmp_path / "entradas", ejecuciones=tmp_path / "ejecuciones", lanzar=Lanzador(),
                 faltan=lambda s: [])
    manejador = crear_manejador(salidas, analisis=a)
    assert 10 <= manejador.timeout <= 120  # el de verdad: razonable
    manejador.timeout = 1.5
    manejador.log_message = lambda *x: None
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), manejador)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    puerto = servidor.server_address[1]
    url = f"http://127.0.0.1:{puerto}"
    try:
        lote = _lote(url)
        lenta = socket.create_connection(("127.0.0.1", puerto))
        lenta.sendall((f"PUT /api/lotes/{lote}/archivos?ruta=lenta.pdf HTTP/1.1\r\nHost: 127.0.0.1:{puerto}\r\n"
                       f"Origin: {url}\r\nContent-Type: application/pdf\r\nContent-Length: 100000\r\n\r\n%PDF-1.7 ").encode())
        time.sleep(0.3)  # la lenta ya está leyendo su cuerpo
        t = time.monotonic()
        assert _subir(url, lote, ABC, pdfs[ABC])[0] == 200  # otra subida al mismo lote no espera a la lenta
        assert _post(url, f"/api/lotes/{lote}/criba")[0] == 200  # ni la criba
        assert time.monotonic() - t < 1.2
        lenta.settimeout(10)
        respuesta = b""
        while trozo := lenta.recv(4096):  # el servidor cierra la conexión después de responder
            respuesta += trozo
        respuesta = respuesta.decode("utf-8", errors="replace")
        lenta.close()
        assert " 400 " in respuesta.split("\r\n")[0] and "incompleto" in respuesta
        assert not (tmp_path / "entradas" / lote / "lenta.pdf").exists()
        assert not list((tmp_path / "entradas" / lote).glob(".subiendo-*"))  # ni el temporal
    finally:
        servidor.shutdown()
        servidor.server_close()


# ---------------------------------------------------------------- 5. El servidor muere con el grafo en marcha

def _huerfano(carpeta: Path, segundos=120):
    """Un subproceso que se hace pasar por `src.grafo` (lleva «src.grafo» en la línea de órdenes) y escribe en
    consola.log, como el de verdad, anotado en proceso.json como lo anota `auditar`."""
    carpeta.mkdir(parents=True)
    (carpeta / "progreso.json").write_text(json.dumps({"estado": "en_curso", "etapa": "extractor", "orden": 1,
                                                       "total": 9, "segundos": 2.0}), encoding="utf-8")
    consola = open(carpeta / analisis.CONSOLA, "wb")
    try:
        p = analisis.lanzar_proceso([sys.executable, "-c", f"import time; print('arranca', flush=True); time.sleep({segundos})",
                                     "src.grafo"], cwd=carpeta, env=dict(os.environ), salida=consola)
    finally:
        consola.close()
    analisis.anotar_proceso(carpeta, p)
    return p


def test_al_arrancar_termina_el_grafo_huerfano_y_lo_marca_interrumpida(tmp_path):
    carpeta = tmp_path / "ejecuciones" / "20261128-100000-aaaaaa" / "20261128-100001-bbbbbb"
    p = _huerfano(carpeta)
    try:
        a = Analisis(tmp_path / "salidas", entradas=tmp_path / "entradas", ejecuciones=tmp_path / "ejecuciones",
                     lanzar=Lanzador(), faltan=lambda s: [])
        assert a.recuperar() == ["20261128-100000-aaaaaa/20261128-100001-bbbbbb"]
        assert p.wait(10) is not None  # terminado
        progreso = json.loads((carpeta / "progreso.json").read_text(encoding="utf-8"))
        assert progreso["estado"] == "interrumpida" and progreso["etapa"] == "extractor"
        assert progreso["error"] == analisis.INTERRUMPIDA_FRASE + ": se ha terminado el proceso que seguía"
        e = a.estado()  # /api/ejecucion la enseña, sin que se pueda cancelar
        assert (e["estado"], e["id"], e["lote"]) == ("interrumpida", carpeta.name, carpeta.parent.name)
        assert e["error"] == progreso["error"]
        with pytest.raises(ErrorAnalisis):
            a.cancelar()
        assert a.recuperar() == []  # ya marcada: no se repite
    finally:
        p.kill()
        p.wait(10)


def test_al_arrancar_no_termina_otro_proceso_con_el_mismo_pid_ni_toca_las_acabadas(tmp_path):
    ejecuciones = tmp_path / "ejecuciones"
    ajena = ejecuciones / "20261128-100000-aaaaaa" / "20261128-100001-cccccc"
    ajena.mkdir(parents=True)
    # el pid de este mismo proceso (vivo), pero con otra hora de creación: no es el grafo que se lanzó
    (ajena / analisis.PROCESO).write_text(json.dumps({"pid": os.getpid(), "creado": 1}), encoding="utf-8")
    acabada = ejecuciones / "20261128-100000-aaaaaa" / "20261128-100002-dddddd"
    acabada.mkdir()
    (acabada / analisis.PROCESO).write_text(json.dumps({"pid": os.getpid(), "creado": analisis.creado(os.getpid())}),
                                            encoding="utf-8")
    terminado = json.dumps({"estado": "terminado", "etapa": "informe"})
    (acabada / "progreso.json").write_text(terminado, encoding="utf-8")
    a = Analisis(tmp_path / "salidas", entradas=tmp_path / "entradas", ejecuciones=ejecuciones, lanzar=Lanzador(),
                 faltan=lambda s: [])
    assert a.recuperar() == ["20261128-100000-aaaaaa/20261128-100001-cccccc"]  # y este test sigue vivo
    assert json.loads((ajena / "progreso.json").read_text(encoding="utf-8"))["error"] == analisis.INTERRUMPIDA_FRASE
    assert (acabada / "progreso.json").read_text(encoding="utf-8") == terminado


def test_con_un_grafo_huerfano_que_tiene_el_log_abierto_se_puede_volver_a_auditar(tmp_path, pdfs):
    """El huérfano tiene abierto consola.log (en Windows, no se puede borrar): volver a auditar el mismo lote no da
    500, porque la nueva ejecución va en su propia carpeta."""
    salidas = tmp_path / "salidas"
    salidas.mkdir()
    lanzador = Lanzador()
    a = Analisis(salidas, entradas=tmp_path / "entradas", ejecuciones=tmp_path / "ejecuciones", lanzar=lanzador,
                 faltan=lambda s: [])
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(salidas, analisis=a))
    servidor.RequestHandlerClass.log_message = lambda *x: None
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{servidor.server_address[1]}"
    lote = _lote_con(url, pdfs)
    p = None
    try:
        # la ejecución de un servidor anterior, que murió: su grafo sigue escribiendo en consola.log (en la carpeta del
        # lote, donde la dejaba la versión de una carpeta por lote)
        viejo = tmp_path / "ejecuciones" / lote
        p = _huerfano(viejo)
        codigo, r = _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC]})
        assert codigo == 200 and a.ejecucion.carpeta != viejo
        assert (viejo / analisis.CONSOLA).exists()
    finally:
        if p:
            p.kill()
            p.wait(10)
        for x in lanzador.procesos:
            x.terminate()
        servidor.shutdown()
        servidor.server_close()


@pytest.mark.skipif(os.name != "nt", reason="Job Object: solo Windows")
def test_en_windows_el_subproceso_muere_con_el_servidor(tmp_path):
    """Un «servidor» que ata su subproceso con `Atadura` y muere a la fuerza (TerminateProcess, como el
    administrador de tareas): el subproceso muere con él."""
    import subprocess
    import time

    codigo = ("import subprocess, sys, time\nfrom web.analisis import Atadura\na = Atadura()\n"
              "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
              "print(p.pid, a.atar(p), flush=True)\ntime.sleep(120)\n")
    servidor = subprocess.Popen([sys.executable, "-c", codigo], cwd=analisis.RAIZ, stdout=subprocess.PIPE, text=True)
    hijo = None
    try:
        pid, atado = servidor.stdout.readline().split()
        hijo = int(pid)
        assert atado == "True" and analisis.creado(hijo) is not None
        servidor.kill()
        servidor.wait(10)
        limite = time.monotonic() + 10
        while analisis.creado(hijo) is not None and time.monotonic() < limite:
            time.sleep(0.1)
        assert analisis.creado(hijo) is None
    finally:
        servidor.kill()
        if hijo and analisis.creado(hijo) is not None:
            analisis.terminar(hijo)


def test_el_servidor_recupera_al_arrancar():
    import inspect

    from web import servidor

    assert "analisis.recuperar()" in inspect.getsource(servidor.main)


# ---------------------------------------------------------------- 7. Rutas largas y Content-Type exacto

def test_una_ruta_demasiado_larga_para_windows_da_400_con_frase(veld, pdfs, monkeypatch, tmp_path):
    url, _, _ = veld
    monkeypatch.setattr(analisis, "WINDOWS", True)
    codigo, r = _post(url, "/api/lotes")
    lote, maximo = r["id"], r["max_ruta"]
    assert 0 < maximo < analisis.MAX_RUTA_WINDOWS
    partes = ["c" * 40] * (maximo // 41 + 1)  # unos caracteres más de los que caben
    larga = "/".join(partes) + ".pdf"
    assert len(larga) > maximo and limpiar_ruta(larga) == larga  # una ruta válida, solo que no cabe
    codigo, r = _subir(url, lote, larga, pdfs[ABC])
    assert (codigo, r["error"]) == (400, analisis.LARGA_WINDOWS)
    assert not [p for p in (tmp_path / "entradas" / lote).rglob("*") if p.is_file()]
    assert _subir(url, lote, "x.pdf", pdfs[ABC])[0] == 200


def test_la_pagina_no_manda_lo_que_no_cabe_en_windows():
    from web.servidor import PAGINA

    html = PAGINA.read_text(encoding="utf-8")
    assert f'const LARGA_WINDOWS = "{analisis.LARGA_WINDOWS}";' in html
    assert "A.maxRuta = l.max_ruta" in html and "x.ruta.length > A.maxRuta" in html


@pytest.mark.parametrize("tipo, codigo", [("application/pdfx", 415), ("application/pdf-falso", 415),
                                          ("application/pdf; charset=binary", 200), (" Application/PDF ", 200)])
def test_content_type_de_la_subida_exacto(veld, pdfs, tipo, codigo):
    url, _, _ = veld
    lote = _lote(url)
    assert _subir(url, lote, ABC, pdfs[ABC], tipo=tipo)[0] == codigo


@pytest.mark.parametrize("tipo, codigo", [("application/jsonp", 415), ("application/json-seq", 415),
                                          ("application/json; charset=utf-8", 200)])
def test_content_type_de_los_post_exacto(veld, tipo, codigo):
    url, _, _ = veld
    assert _pedir(url, "/api/lotes", "POST", b"{}", {"Content-Type": tipo})[0] == codigo


# ---------------------------------------------------------------- 8. Solo los dudosos se pueden forzar

def test_auditar_no_fuerza_duplicados_ni_sin_codigo(veld, pdfs):
    url, _, lanzador = veld
    lote = _lote_con(url, {**pdfs, "02_otros/copia.pdf": pdfs[ABC]})
    c = Criba.model_validate(_post(url, f"/api/lotes/{lote}/criba")[1])
    e = {x.ruta: x for x in c.entradas}
    assert e["02_otros/copia.pdf"].duplicado_de == ABC and not e["02_otros/copia.pdf"].auditable
    assert not e["guia.pdf"].auditable
    for ruta in ("02_otros/copia.pdf", "guia.pdf"):
        codigo, r = _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC, ruta]})
        assert codigo == 400 and ruta in r["error"] and not lanzador.procesos


# ---------------------------------------------------------------- 9. criba.json borrado a mitad de auditar

def test_auditar_no_da_500_si_criba_json_desaparece_tras_validarla(veld, pdfs, monkeypatch, tmp_path):
    """Una subida borra criba.json justo después de que auditar la valide: lo que se copia a la ejecución es lo que se
    ha validado (antes, FileNotFoundError al copiarla y 500)."""
    url, a, lanzador = veld
    lote = _lote_con(url, pdfs)
    assert _post(url, f"/api/lotes/{lote}/criba")[0] == 200
    guardada = (tmp_path / "entradas" / lote / "criba.json").read_bytes()

    class CribaQueSeBorra(Criba):
        @classmethod
        def model_validate_json(cls, datos, **kw):
            r = Criba.model_validate_json(datos, **kw)
            (tmp_path / "entradas" / lote / "criba.json").unlink(missing_ok=True)
            return r

    monkeypatch.setattr(analisis, "Criba", CribaQueSeBorra)
    codigo, r = _post(url, f"/api/lotes/{lote}/auditar", {"archivos": [ABC]})
    assert codigo == 200, r
    assert (a.ejecucion.carpeta / "criba.json").read_bytes() == guardada