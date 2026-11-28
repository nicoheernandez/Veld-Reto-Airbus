"""Auditar desde Veld (web/analisis.py y sus rutas en web/servidor.py). Servidor real en un hilo, lotes y ejecuciones
en tmp_path, PDF generados con PyMuPDF y un lanzador falso en lugar del subproceso: sin Azure ni el grafo real."""

from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from src import grafo
from src.esquemas import Criba, InformeAuditoria
from tests.test_criba import _sin_servicios, pdf_con_clave, pdf_sin_codigo  # noqa: F401 - la fixture se usa sola
from tests.test_extractor import pdf_con_texto
from web import analisis
from web.analisis import Analisis, ErrorAnalisis, limpiar_ruta, sin_rutas_maquina
from web.servidor import crear_manejador

INFORME = InformeAuditoria(documento="DOC-A", sha256_documento="x", normativa="n", requisitos=[], hallazgos=[])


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

    def acabar(self, codigo=0, estado="terminado", informe=True):
        if informe:
            (self.carpeta / "informe.json").write_text(INFORME.model_dump_json(), encoding="utf-8")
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


def test_limpiar_ruta_conserva_las_subcarpetas():
    assert limpiar_ruta("01_politicas\\sub/Doc 1.PDF") == "01_politicas/sub/Doc 1.PDF"
    assert limpiar_ruta("a//b.pdf") == "a/b.pdf"


def test_sin_rutas_maquina():
    raiz = analisis.RAIZ
    linea = (f"PDF: {raiz / 'datos' / 'entradas' / 'x.pdf'} · {Path.home() / 'otra' / 'y.pdf'} · "
             r"D:\\cosas\\z.pdf · /home/alguien/w.pdf")
    limpia = sin_rutas_maquina(linea)
    assert str(raiz) not in limpia and str(Path.home()) not in limpia and "cosas" not in limpia
    assert "alguien" not in limpia and "datos" in limpia and "z.pdf" in limpia and "w.pdf" in limpia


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
                        "02_otros/cifrado.pdf": ("descartar", False), "guia.pdf": ("descartar", True)}
    familias = {e.archivo: e.familia for e in c.entradas}
    assert familias["Doc_001_SRS-SEC-ABC_espec.pdf"] == "01_especificaciones" and familias["guia.pdf"] is None
    texto = json.dumps(r)
    assert str(tmp_path) not in texto and str(tmp_path).replace("\\", "\\\\") not in texto
    assert (tmp_path / "entradas" / lote / "criba.json").is_file()


# ---------------------------------------------------------------- Auditar, progreso y final

def test_auditar_lanza_el_grafo_y_al_acabar_sirve_la_ejecucion(veld, pdfs, tmp_path):
    url, a, lanzador = veld
    lote = _lote_con(url, pdfs)
    elegidos = ["01_especificaciones/Doc_001_SRS-SEC-ABC_espec.pdf", "guia.pdf"]  # el sin código, forzado
    codigo, r = _post(url, f"/api/lotes/{lote}/auditar", {"archivos": elegidos, "auditor": False, "figuras": True})
    assert codigo == 200 and r["estado"] == "en_curso" and r["auditor"] is False and r["figuras"] is True
    p = lanzador.procesos[0]
    salida = tmp_path / "ejecuciones" / lote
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
    assert (r["estado"], r["etapa"], r["codigo"], r["sirviendo"]) == ("terminado", "informe", 0, lote)
    assert _pedir(url, "/api/estado")[1]["hallazgos"] == 0  # lee el informe de la ejecución


def test_auditar_sin_servicio_apaga_auditor_y_figuras(veld, pdfs):
    url, a, lanzador = veld
    a._faltan = lambda s: ["X"] if s in ("chat", "visión") else []
    lote = _lote_con(url, pdfs)
    codigo, r = _post(url, f"/api/lotes/{lote}/auditar",
                      {"archivos": ["guia.pdf"], "auditor": True, "figuras": True})
    assert codigo == 200 and r["auditor"] is False and r["figuras"] is False and len(r["avisos"]) == 2
    assert {"--sin-auditor", "--sin-figuras"} <= set(lanzador.procesos[0].orden)


@pytest.mark.parametrize("archivos", [["no_esta.pdf"], ["../01_especificaciones/x.pdf"], ["02_otros/cifrado.pdf"],
                                      [], "guia.pdf", [3]])
def test_auditar_solo_archivos_del_lote_y_auditables(veld, pdfs, archivos):
    url, _, lanzador = veld
    lote = _lote_con(url, pdfs)
    codigo, r = _post(url, f"/api/lotes/{lote}/auditar", {"archivos": archivos})
    assert codigo == 400 and r["error"] and not lanzador.procesos


def test_auditar_opciones_tienen_que_ser_bool(veld, pdfs):
    url, _, _ = veld
    lote = _lote_con(url, pdfs)
    assert _post(url, f"/api/lotes/{lote}/auditar", {"archivos": ["guia.pdf"], "auditor": "no"})[0] == 400


def test_otro_lote_tambien_espera(veld, pdfs):
    url, _, lanzador = veld
    uno, otro = _lote_con(url, pdfs), _lote_con(url, pdfs)
    assert _post(url, f"/api/lotes/{uno}/auditar", {"archivos": ["guia.pdf"]})[0] == 200
    codigo, r = _post(url, f"/api/lotes/{otro}/auditar", {"archivos": ["guia.pdf"]})
    assert codigo == 409 and "en marcha" in r["error"] and len(lanzador.procesos) == 1


def test_cancelar(veld, pdfs, tmp_path):
    url, a, lanzador = veld
    assert _post(url, "/api/ejecucion/cancelar")[0] == 409
    lote = _lote_con(url, pdfs)
    _post(url, f"/api/lotes/{lote}/auditar", {"archivos": ["guia.pdf"]})
    codigo, r = _post(url, "/api/ejecucion/cancelar")
    assert codigo == 200 and r["estado"] == "cancelado" and lanzador.procesos[0].returncode is not None
    progreso = json.loads((tmp_path / "ejecuciones" / lote / "progreso.json").read_text(encoding="utf-8"))
    assert progreso["estado"] == "cancelado" and progreso["etapa"] == "extractor"
    assert progreso["segundos"] >= 1.5  # nunca menos de lo que ya llevaba la última etapa
    assert a.carpeta == tmp_path / "salidas"  # sigue la de antes
    assert _post(url, "/api/ejecucion/cancelar")[0] == 409
    assert _post(url, f"/api/lotes/{lote}/auditar", {"archivos": ["guia.pdf"]})[0] == 200  # ya se puede otra


@pytest.mark.parametrize("codigo, estado, informe", [(1, "error", True), (1, "terminado", True), (0, "en_curso", False)])
def test_si_falla_sigue_la_carpeta_de_antes(veld, pdfs, tmp_path, codigo, estado, informe):
    url, a, lanzador = veld
    lote = _lote_con(url, pdfs)
    _post(url, f"/api/lotes/{lote}/auditar", {"archivos": ["guia.pdf"]})
    lanzador.procesos[0].acabar(codigo, estado, informe)
    _esperar(a)
    assert a.carpeta == tmp_path / "salidas"
    r = _pedir(url, "/api/ejecucion")[1]
    assert r["estado"] == "error" and r["sirviendo"] is None and r["error"]


def test_vuelve_a_auditar_sin_leer_el_progreso_viejo(veld, pdfs):
    url, a, lanzador = veld
    lote = _lote_con(url, pdfs)
    _post(url, f"/api/lotes/{lote}/auditar", {"archivos": ["guia.pdf"]})
    lanzador.procesos[0].acabar(0)
    _esperar(a)
    _post(url, f"/api/lotes/{lote}/auditar", {"archivos": ["guia.pdf"]})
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
    _post(url, f"/api/lotes/{lote}/auditar", {"archivos": ["guia.pdf"]})
    hace = (datetime.now() - timedelta(seconds=30)).isoformat(timespec="seconds")
    (lanzador.procesos[0].carpeta / "progreso.json").write_text(json.dumps(
        {"estado": "en_curso", "etapa": "salud", "orden": 2, "total": 9, "segundos": 4.4, "inicio": hace}), encoding="utf-8")
    assert _post(url, "/api/ejecucion/cancelar")[0] == 200
    progreso = json.loads((tmp_path / "ejecuciones" / lote / "progreso.json").read_text(encoding="utf-8"))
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