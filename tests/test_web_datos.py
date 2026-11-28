"""API de datos de Veld (web/datos.py y sus rutas en web/servidor.py) · puesto 5. Contrato v1.1, sección 7.

Servidor real en un hilo sobre una copia de `fixtures/veld/salida_demo/` (la salida de `python -m src.grafo --demo`,
hecha solo con `fixtures/`): nunca `datos/` ni `salidas/`.
"""

import json
import os
import shutil
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import web.datos as datos
from src.config import FIXTURES
from src.esquemas import InformeAuditoria, SaludDocumento
from src.informe import a_filas, indexar, validar_csv
from src.informe.revision import clave, leer
from tests.test_web import con_ejecucion
from web.servidor import crear_manejador

DEMO = FIXTURES / "veld" / "salida_demo"
DOC = "SRS-SEC-DEMO"
GRAFO_CSV = b"documento,ubicacion,tipo,clausula,justificacion\nX,Y,No cumple,IS.I.OR.210,salida del grafo\n"


def _servidor(carpeta):
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(carpeta))
    servidor.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return servidor


@pytest.fixture
def api(tmp_path):
    """URL base y carpeta de salidas con el informe de la demo y dos CSV «del grafo» que la API no debe tocar."""
    for f in DEMO.iterdir():
        shutil.copy(f, tmp_path / f.name)
    (tmp_path / "respuestas.csv").write_bytes(GRAFO_CSV)
    (tmp_path / "respuestas_entrega.csv").write_bytes(GRAFO_CSV)
    servidor = _servidor(tmp_path)
    yield f"http://127.0.0.1:{servidor.server_address[1]}", tmp_path
    servidor.shutdown()
    servidor.server_close()


def _get(url, ruta, **params):
    q = urllib.parse.urlencode(params, doseq=True)
    try:
        with urllib.request.urlopen(url + ruta + (f"?{q}" if q else "")) as r:
            cuerpo = r.read()
            return r.status, (json.loads(cuerpo) if "json" in r.headers["Content-Type"] else cuerpo.decode()), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), e.headers


def _post(url, ruta, cuerpo):
    cuerpo = con_ejecucion(url, ruta, cuerpo)
    req = urllib.request.Request(url + ruta, data=json.dumps(cuerpo).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _informe(carpeta) -> InformeAuditoria:
    return InformeAuditoria.model_validate_json((carpeta / "informe.json").read_bytes())


def _con_salud(carpeta, *salud: SaludDocumento):
    inf = _informe(carpeta)
    (carpeta / "informe.json").write_text(inf.model_copy(update={"salud": list(salud)}).model_dump_json(), encoding="utf-8")


def _aprobar(url, id_, **extra):
    return _post(url, "/api/revision", {"id": id_, "documento": DOC, "estado": "aprobado", "revisor": "Auditora", **extra})


# ---------------------------------------------------------------- /api/resumen


def test_resumen_con_totales_y_filas_del_csv(api):
    url, carpeta = api
    estado, r, cab = _get(url, "/api/resumen")
    inf = _informe(carpeta)
    assert estado == 200 and cab["Cache-Control"] == "no-store"
    assert r["hallazgos"] == len(inf.hallazgos) and r["ejecucion"] == inf.sha256_documento
    assert sum(r["por_veredicto"].values()) == len(inf.hallazgos)
    assert r["filas_csv"] == {"todo": len(a_filas(inf.hallazgos, inf.requisitos)), "aprobados": 0}
    assert r["salud"] is None and r["revision"]["pendiente"] > 0 and "aviso" not in r


def test_resumen_cuenta_lo_aprobado(api):
    url, _ = api
    assert _aprobar(url, "H-002")[0] == 200
    r = _get(url, "/api/resumen")[1]
    assert r["revision"]["aprobado"] == 1 and r["filas_csv"]["aprobados"] == 1


# ---------------------------------------------------------------- /api/hallazgos


def test_hallazgos_sin_filtros_oculta_lo_que_cumple(api):
    url, carpeta = api
    r = _get(url, "/api/hallazgos")[1]
    inf = _informe(carpeta)
    assert r["total"] == sum(h.veredicto.value != "Cumple" for h in inf.hallazgos) == len(r["hallazgos"])
    h = r["hallazgos"][0]
    assert {"id", "clave", "documento", "familia", "ubicacion", "tipo", "veredicto", "clausula", "origen", "confianza",
            "justificacion", "salud", "estado_revision", "en_csv"} <= set(h)
    assert h["salud"] is None and h["familia"] == "01_especificaciones"
    indice = indexar(inf.requisitos)
    assert {x["clave"] for x in r["hallazgos"]} <= {clave(y, indice) for y in inf.hallazgos}
    assert sum(x["en_csv"] for x in r["hallazgos"]) == len(a_filas(inf.hallazgos, inf.requisitos))


def test_hallazgos_filtros_y_o(api):
    url, _ = api
    reglas = _get(url, "/api/hallazgos", origen="regla")[1]
    assert reglas["total"] == 3 and all(h["origen"] == "regla" for h in reglas["hallazgos"])
    dos = _get(url, "/api/hallazgos", tipo=["Inconsistencia", "Trazabilidad incorrecta"])[1]
    assert {h["tipo"] for h in dos["hallazgos"]} == {"Inconsistencia", "Trazabilidad incorrecta"}
    y = _get(url, "/api/hallazgos", origen="regla", tipo="Inconsistencia")[1]
    assert y["total"] == 1
    cumple = _get(url, "/api/hallazgos", veredicto="Cumple")[1]
    assert cumple["total"] == 2 and all(h["veredicto"] == "Cumple" for h in cumple["hallazgos"])
    assert _get(url, "/api/hallazgos", clausula="—")[0] == 200


def test_hallazgos_texto_sin_tildes_ni_mayusculas(api):
    url, carpeta = api
    h = next(x for x in _informe(carpeta).hallazgos if x.origen == "regla")
    palabra = max(h.justificacion.split(), key=len)
    r = _get(url, "/api/hallazgos", texto=palabra.upper())[1]
    assert r["total"] >= 1 and any(x["id"] == h.id for x in r["hallazgos"])
    assert _get(url, "/api/hallazgos", texto="zzz-no-esta")[1]["total"] == 0


def test_hallazgos_paginacion(api):
    url, _ = api
    todo = _get(url, "/api/hallazgos")[1]
    pagina = _get(url, "/api/hallazgos", limite=2, desde=1)[1]
    assert pagina["total"] == todo["total"] and pagina["limite"] == 2 and pagina["desde"] == 1
    assert [h["id"] for h in pagina["hallazgos"]] == [h["id"] for h in todo["hallazgos"][1:3]]


@pytest.mark.parametrize("params", [{"tipo": "Defecto"}, {"origen": "llm"}, {"salud": "naranja"},
                                    {"estado_revision": "visto"}, {"limite": "0"}, {"limite": "abc"},
                                    {"desde": "-1"}, {"color": "rojo"}])
def test_hallazgos_filtro_invalido_400(api, params):
    url, _ = api
    estado, r, _ = _get(url, "/api/hallazgos", **params)
    assert estado == 400 and set(r) == {"error"} and "Traceback" not in r["error"]


def test_hallazgos_filtra_por_salud_y_estado_revision(api):
    url, carpeta = api
    _con_salud(carpeta, SaludDocumento(archivo="x.pdf", codigo=DOC, estado="ambar", motivos=["OCR 72 %"],
                                       confianza_ocr=0.72))
    assert _get(url, "/api/hallazgos", salud="ambar")[1]["total"] > 0
    assert _get(url, "/api/hallazgos", salud="verde")[1]["total"] == 0
    _aprobar(url, "H-002")
    r = _get(url, "/api/hallazgos", estado_revision="aprobado")[1]
    assert [h["id"] for h in r["hallazgos"]] == ["H-002"]


# ---------------------------------------------------------------- /api/hallazgos/{id}


def test_detalle_con_requisito_citas_y_revision(api):
    url, carpeta = api
    _aprobar(url, "H-002", comentario="visto")
    estado, d, _ = _get(url, "/api/hallazgos/H-002", documento=DOC)
    inf = _informe(carpeta)
    h = next(x for x in inf.hallazgos if x.id == "H-002")
    assert estado == 200 and d["clave"] == clave(h, indexar(inf.requisitos))
    assert d["requisito"]["id"] == h.requisito_ids[0] and d["requisito"]["texto"]
    assert d["citas"] and all("verificada" in c for c in d["citas"])
    assert d["revision"]["estado"] == "aprobado" and d["revision"]["comentario"] == "visto"
    assert d["estado_revision"] == "aprobado" and d["salud"] is None and "traza" in d and "revision_humana" not in d


def test_detalle_id_con_caracteres_raros(api):
    url, _ = api
    estado, d, _ = _get(url, "/api/hallazgos/" + urllib.parse.quote("R-pxi-001"), documento=DOC)
    assert estado == 200 and d["origen"] == "regla" and d["ubicacion"].startswith("Tabla 8")


def test_detalle_errores(api):
    url, _ = api
    assert _get(url, "/api/hallazgos/H-002")[0] == 400  # sin ?documento=
    estado, r, _ = _get(url, "/api/hallazgos/H-999", documento=DOC)
    assert estado == 409 and "recarga" in r["error"]  # un id que no existe: informe viejo en la página
    assert _get(url, "/api/hallazgos/H-002", documento="OTRO-DOC")[0] == 409


def test_detalle_con_salud(api):
    url, carpeta = api
    _con_salud(carpeta, SaludDocumento(archivo="x.pdf", codigo=DOC, estado="rojo", motivos=["ilegible"],
                                       confianza_ocr=0.4))
    d = _get(url, "/api/hallazgos/H-002", documento=DOC)[1]
    assert d["salud"] == {"estado": "rojo", "motivos": ["ilegible"], "confianza_ocr": 0.4}


# ---------------------------------------------------------------- /api/documentos


def test_documentos_con_recuentos_y_salud_null(api):
    url, carpeta = api
    r = _get(url, "/api/documentos")[1]
    por = {d["codigo"]: d for d in r["documentos"]}
    inf = _informe(carpeta)
    demo = por[DOC]
    assert demo["auditado"] and demo["requisitos"] == sum(q.documento == DOC for q in inf.requisitos)
    assert demo["no_cumple"] == sum(h.veredicto.value == "No cumple" for h in inf.hallazgos)
    assert demo["familia"] == "01_especificaciones" and demo["salud"] is None
    assert por["STD-DEMO"]["salud"] is None


def test_documentos_salud_por_nombre_de_pdf_y_filtro(api):
    url, carpeta = api
    info = json.loads((carpeta / "documentos_info.json").read_text(encoding="utf-8"))
    for d in info:
        if d["codigo"] == DOC:
            d["ruta"] = "corpus/01/SRS_DEMO.pdf"
    (carpeta / "documentos_info.json").write_text(json.dumps(info), encoding="utf-8")
    _con_salud(carpeta, SaludDocumento(archivo="SRS_DEMO.pdf", codigo="", estado="ambar", confianza_ocr=0.7))
    r = _get(url, "/api/documentos", salud="ambar")[1]
    assert [d["codigo"] for d in r["documentos"]] == [DOC] and r["documentos"][0]["salud"]["confianza_ocr"] == 0.7
    assert _get(url, "/api/documentos", salud="morado")[0] == 400
    assert _get(url, "/api/documentos", familia="02_politicas_y_estandares")[1]["documentos"][0]["codigo"] == "STD-DEMO"


# ---------------------------------------------------------------- /api/informe.html


def test_informe_html_regenerado_con_las_decisiones(api):
    url, _ = api
    antes = _get(url, "/api/informe.html")
    _post(url, "/api/revision", {"id": "H-002", "documento": DOC, "estado": "rechazado", "revisor": "Revisora Única"})
    estado, html, cab = _get(url, "/api/informe.html")
    assert estado == 200 and cab["Content-Type"].startswith("text/html") and cab["Cache-Control"] == "no-store"
    assert html != antes[1] and "Revisora Única" in html


# ---------------------------------------------------------------- POST /api/revision (corregido)


def test_revision_corregida_se_guarda_con_su_correccion(api):
    url, carpeta = api
    estado, r = _post(url, "/api/revision", {"id": "H-002", "documento": DOC, "estado": "corregido", "revisor": "A",
                                             "correccion": {"clausula": "IS.I.OR.205", "tipo": "Inconsistencia"}})
    assert estado == 200 and r["estado"] == "corregido"
    assert r["correccion"]["clausula"] == "IS.I.OR.205" and r["correccion"]["tipo"] == "Inconsistencia"
    assert list(leer(carpeta).values())[0].correccion.clausula == "IS.I.OR.205"
    d = _get(url, "/api/hallazgos/H-002", documento=DOC)[1]
    assert d["tipo"] == "Inconsistencia" and d["clausula"] == "IS.I.OR.205" and d["estado_revision"] == "corregido"


@pytest.mark.parametrize("cuerpo", [
    {"estado": "aprobado", "correccion": {"clausula": "IS.I.OR.205"}},  # corrección sin «corregido»
    {"estado": "corregido"},  # «corregido» sin corrección
    {"estado": "corregido", "correccion": {"clausula": "IS.I.OR.205(a)"}},
    {"estado": "corregido", "correccion": {"tipo": "Defecto"}},
    {"estado": "corregido", "correccion": "IS.I.OR.205"},
    {"estado": "visto"},
])
def test_revision_correccion_invalida_400(api, cuerpo):
    url, carpeta = api
    estado, r = _post(url, "/api/revision", {"id": "H-002", "documento": DOC, "revisor": "A", **cuerpo})
    assert estado == 400 and set(r) == {"error"} and not (carpeta / "revision.json").exists()


def test_revision_id_que_no_existe_409(api):
    url, _ = api
    estado, r = _post(url, "/api/revision", {"id": "H-999", "documento": DOC, "estado": "corregido", "revisor": "A",
                                             "correccion": {"clausula": "IS.I.OR.205"}})
    assert estado == 409 and "recarga" in r["error"]


# ---------------------------------------------------------------- POST /api/entrega


def _intactos(carpeta):
    assert (carpeta / "respuestas.csv").read_bytes() == GRAFO_CSV
    assert (carpeta / "respuestas_entrega.csv").read_bytes() == GRAFO_CSV


def test_entrega_escribe_los_revisados_y_nunca_toca_la_salida_del_grafo(api):
    url, carpeta = api
    antes = {n: os.stat(carpeta / n).st_mtime_ns for n in ("respuestas.csv", "respuestas_entrega.csv")}
    _post(url, "/api/revision", {"id": "H-002", "documento": DOC, "estado": "rechazado", "revisor": "A"})
    estado, r = _post(url, "/api/entrega", {"alcance": "todo"})
    assert estado == 200 and r["problemas"] == [] and r["ficheros"] == [datos.REVISADO, datos.ENTREGA_REVISADO]
    _intactos(carpeta)
    assert {n: os.stat(carpeta / n).st_mtime_ns for n in antes} == antes
    inf = _informe(carpeta)
    esperado = len(a_filas(inf.hallazgos, inf.requisitos)) - 1  # H-002 rechazado no sale
    assert r["filas"] == esperado
    for nombre in r["ficheros"]:
        assert validar_csv(carpeta / nombre) == []
    limpio = (carpeta / datos.ENTREGA_REVISADO).read_bytes()
    assert b"\r" not in limpio and limpio.count(b"\n") == 1 + esperado
    assert not any(p.name.startswith(".veld-entrega-") for p in carpeta.iterdir())  # sin temporales
    assert str(carpeta) not in json.dumps(r)  # ni contenido ni rutas absolutas


def test_entrega_solo_lo_aprobado(api):
    url, carpeta = api
    assert _post(url, "/api/entrega", {"alcance": "aprobados"})[1]["filas"] == 0
    _aprobar(url, "R-pxi-001")
    estado, r = _post(url, "/api/entrega", {"alcance": "aprobados"})
    assert estado == 200 and r["filas"] == 1
    assert "R-pxi-001" not in (carpeta / datos.REVISADO).read_text(encoding="utf-8")  # el id no va en el CSV
    assert "Tabla 8" in (carpeta / datos.REVISADO).read_text(encoding="utf-8")
    _intactos(carpeta)


def test_entrega_errores(api, monkeypatch):
    url, carpeta = api
    assert _post(url, "/api/entrega", {"alcance": "algo"})[0] == 400
    (carpeta / "revision.json").write_text("{roto", encoding="utf-8")
    assert _post(url, "/api/entrega", {"alcance": "todo"})[0] == 400  # no se entrega perdiendo decisiones
    (carpeta / "revision.json").unlink()
    original = os.replace

    def abierto(origen, destino):
        if str(destino).endswith(datos.ENTREGA_REVISADO):
            raise PermissionError(13, "abierto")
        return original(origen, destino)

    monkeypatch.setattr(datos.os, "replace", abierto)
    estado, r = _post(url, "/api/entrega", {"alcance": "todo"})
    assert estado == 409 and "abierto en otro programa" in r["error"]
    _intactos(carpeta)


# ---------------------------------------------------------------- Comunes


@pytest.mark.parametrize("ruta", ["/api/resumen", "/api/hallazgos", "/api/hallazgos/H-002?documento=SRS-SEC-DEMO",
                                  "/api/documentos", "/api/informe.html"])
def test_sin_informe_404(tmp_path, ruta):
    servidor = _servidor(tmp_path)
    try:
        url = f"http://127.0.0.1:{servidor.server_address[1]}"
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(url + ruta)
        assert e.value.code == 404 and set(json.loads(e.value.read())) == {"error"}
        req = urllib.request.Request(url + "/api/entrega", data=b'{"alcance": "todo"}',
                                     headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 404
    finally:
        servidor.shutdown()
        servidor.server_close()


@pytest.mark.parametrize("ruta", ["/salidas/respuestas_revisado.csv", "/salidas/respuestas_entrega_revisado.csv",
                                  "/api/hallazgos/", "/api/entrega"])
def test_lista_cerrada_sigue_cerrada(api, ruta):
    url, _ = api
    _post(url, "/api/entrega", {"alcance": "todo"})
    assert _get(url, ruta)[0] == 404


def test_revision_json_danado_no_rompe_las_lecturas(api):
    url, carpeta = api
    (carpeta / "revision.json").write_text("{roto", encoding="utf-8")
    estado, r, _ = _get(url, "/api/hallazgos")
    assert estado == 200 and "aviso" in r and r["total"] > 0


def test_el_contexto_se_recarga_si_cambia_el_informe(api):
    url, carpeta = api
    n = _get(url, "/api/resumen")[1]["hallazgos"]
    inf = _informe(carpeta)
    (carpeta / "informe.json").write_text(inf.model_copy(update={"hallazgos": inf.hallazgos[:3]}).model_dump_json(),
                                          encoding="utf-8")
    assert _get(url, "/api/resumen")[1]["hallazgos"] == 3 != n


# ---------------------------------------------------------------- Ejemplos del contrato (7.4)


def test_los_ejemplos_de_fixtures_tienen_los_campos_del_servidor_real():
    """Los 15 ejemplos de `fixtures/veld/` frente a lo que devuelve hoy el servidor (`python -m web.ejemplos`)."""
    from web import ejemplos

    assert ejemplos.diferencias(ejemplos.generar(), ejemplos.guardados()) == []
    assert set(ejemplos.NOMBRES) <= set(ejemplos.guardados())


def test_forma_detecta_un_campo_de_mas_o_de_menos():
    from web.ejemplos import NOMBRES, diferencias

    base = {"codigo": 200, "respuesta": {"a": 1, "b": [{"c": 1}]}}
    otro = {"codigo": 200, "respuesta": {"a": 1, "b": [{"d": 1}]}}
    todos = dict.fromkeys(NOMBRES, base)
    assert diferencias(todos, todos) == []
    cambiado = diferencias(todos, {**todos, "resumen": otro})
    assert len(cambiado) == 1 and "b.[].c" in cambiado[0] and "b.[].d" in cambiado[0]
    assert diferencias(todos, {**todos, "resumen": {**base, "codigo": 404}})[0].startswith("resumen: código 200")

def test_corregir_un_no_cumple_sin_citas_da_400_y_no_se_guarda(api):
    """Regla del proyecto (7.3): un «No cumple» sin ninguna cita no llega al CSV; revision.decidir lo para antes."""
    url, carpeta = api
    inf = _informe(carpeta)
    hs = [h.model_copy(update={"citas": []}) if h.id == "H-002" else h for h in inf.hallazgos]
    (carpeta / "informe.json").write_text(inf.model_copy(update={"hallazgos": hs}).model_dump_json(), encoding="utf-8")
    estado, r = _post(url, "/api/revision", {"id": "H-002", "documento": DOC, "estado": "corregido", "revisor": "A",
                                             "correccion": {"tipo": "Inconsistencia"}})
    assert estado == 400 and "cita" in r["error"] and not (carpeta / "revision.json").exists()