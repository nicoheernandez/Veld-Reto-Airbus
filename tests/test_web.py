"""Interfaz web (web/servidor.py y web/index.html) · puesto 4. Servidor real en un hilo, sin red externa ni salidas/."""

import json
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from src.config import FIXTURES
from src.esquemas import Cita, Hallazgo, InformeAuditoria, Requisito
from src.informe import indexar
from src.informe.revision import clave, leer
from web import demo
from web.servidor import ESCRITURAS, PAGINA, crear_manejador

REQ = [Requisito(id="R-1", texto="t", documento="DOC-A", ubicacion="R-1 (§6.4)"),
       Requisito(id="R-2", texto="t", documento="DOC-A", ubicacion="R-2 (§6.5)")]
CITA = [Cita(clausula_id="IS.I.OR.210", texto_literal="x", verificada=True)]
HALLAZGOS = [Hallazgo(id=f"H-00{n}", tipo="No cumple", requisito_ids=[r], veredicto="No cumple", justificacion="j",
                      confianza=0.9, documento="DOC-A", citas=CITA) for n, r in ((1, "R-1"), (2, "R-2"))]


@pytest.fixture
def web(tmp_path):
    """URL base de un servidor sobre una carpeta de salidas temporal con un informe de dos hallazgos."""
    informe = InformeAuditoria(documento="DOC-A", sha256_documento="x", normativa="n", requisitos=REQ, hallazgos=HALLAZGOS)
    (tmp_path / "informe.json").write_text(informe.model_dump_json(), encoding="utf-8")
    (tmp_path / "respuestas.csv").write_text("no se sirve", encoding="utf-8")
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(tmp_path))
    servidor.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{servidor.server_address[1]}", tmp_path
    servidor.shutdown()
    servidor.server_close()


def _get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def con_ejecucion(url, ruta, cuerpo):
    """Como la página: las peticiones que escriben llevan la ejecución que se sirve (si el test no pone otra)."""
    if isinstance(cuerpo, dict) and ruta in ESCRITURAS and "ejecucion" not in cuerpo:
        with urllib.request.urlopen(url + "/api/estado") as r:
            cuerpo = {**cuerpo, "ejecucion": json.loads(r.read())["ejecucion"]}
    return cuerpo


def _api(url, ruta, cuerpo=None, cabeceras=None):
    """GET sin cuerpo; con cuerpo, POST en JSON (los bytes van tal cual). Devuelve (código, JSON de la respuesta)."""
    cuerpo = con_ejecucion(url, ruta, cuerpo)
    datos = None if cuerpo is None else cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode()
    req = urllib.request.Request(url + ruta, data=datos, headers={"Content-Type": "application/json", **(cabeceras or {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _post(url, cuerpo):
    return _api(url, "/api/revision", cuerpo)


# ---------------------------------------------------------------- Lo que se sirve


def test_sirve_la_pagina_y_el_informe(web):
    url, _ = web
    estado, html = _get(url + "/")
    assert estado == 200 and b"<title>Veld</title>" in html
    estado, cuerpo = _get(url + "/salidas/informe.json")
    assert estado == 200 and len(json.loads(cuerpo)["hallazgos"]) == 2


@pytest.mark.parametrize("ruta", ["/salidas/respuestas.csv", "/salidas/../.env", "/salidas/..%2Finforme.json",
                                  "/salidas/revision.json", "/web/servidor.py", "/api/ayuda"])
def test_solo_sirve_los_json_de_la_lista(web, ruta):
    url, _ = web
    assert _get(url + ruta)[0] == 404  # revision.json: 404 mientras no exista (la página usa {})


def test_estado_sin_asistente(web):
    url, _ = web
    estado, cuerpo = _get(url + "/api/estado")
    r = json.loads(cuerpo)
    servicios = r.pop("servicios")  # solo sí o no por servicio: depende de lo que tenga .env en esta máquina
    ejecucion = r.pop("ejecucion")  # «salidas:» y la huella de informe.json (la de la cabecera X-Veld-Ejecucion)
    assert estado == 200 and r == {"asistente": False, "hallazgos": 2} and re.fullmatch(r"salidas:[0-9a-f]{24}", ejecucion)
    assert set(servicios) == {"chat", "vision", "ocr"} and all(isinstance(v, bool) for v in servicios.values())


# ---------------------------------------------------------------- Decisiones en revision.json


def test_aprobar_y_deshacer_con_la_misma_clave_que_el_panel(web):
    url, carpeta = web
    indice = indexar(REQ)
    k1, k2 = (clave(h, indice) for h in HALLAZGOS)
    assert _post(url, {"id": "H-001", "documento": "DOC-A", "estado": "aprobado", "revisor": "Ana", "comentario": "ok"})[0] == 200
    assert _post(url, {"id": "H-002", "estado": "rechazado", "revisor": "Ana"})[0] == 200
    decisiones = leer(carpeta)
    assert decisiones[k1].estado == "aprobado" and decisiones[k1].comentario == "ok" and decisiones[k1].revisor == "Ana"
    assert decisiones[k2].estado == "rechazado"
    assert _get(url + "/salidas/revision.json")[0] == 200  # ya existe: la página la carga al recargar
    assert _post(url, {"id": "H-001", "estado": "pendiente"})[0] == 200  # deshacer
    assert set(leer(carpeta)) == {k2}  # quita solo esa


@pytest.mark.parametrize("cuerpo, codigo", [
    ({"id": "H-999", "estado": "aprobado", "revisor": "Ana"}, 409),        # informe nuevo: H-xxx distintos
    ({"id": "H-001", "documento": "DOC-B", "estado": "aprobado", "revisor": "Ana"}, 409),
    ({"id": "H-001", "estado": "aprobado", "revisor": "  "}, 400),         # sin firma no hay decisión
    ({"id": "H-001", "estado": "corregido", "revisor": "Ana"}, 400),       # «corregido» sin la corrección
    (b"no es json", 400),
    (b"[1, 2]", 400),
])
def test_decisiones_no_validas_no_tocan_revision_json(web, cuerpo, codigo):
    url, carpeta = web
    estado, respuesta = _post(url, cuerpo)
    assert estado == codigo and respuesta["error"]
    assert not (carpeta / "revision.json").exists()


@pytest.mark.parametrize("estado", ["aprobado", "pendiente"])
def test_un_revision_json_bloqueado_da_409_con_su_frase(web, monkeypatch, estado):
    """Windows no deja sustituir un archivo abierto en otro programa: el servidor contesta 409 en JSON (antes cortaba
    la conexión y la página decía «Sin conexión»), sin rutas en la frase, y revision.json no cambia."""
    import os

    url, carpeta = web
    assert _post(url, {"id": "H-001", "estado": "aprobado", "revisor": "Ana"})[0] == 200  # hay algo que deshacer
    antes = (carpeta / "revision.json").read_bytes()

    def bloqueado(origen, destino):
        raise PermissionError(13, "Permission denied", str(destino))

    monkeypatch.setattr(os, "replace", bloqueado)
    codigo, r = _post(url, {"id": "H-001", "estado": estado, "revisor": "Ana"})
    assert codigo == 409 and r["error"] == "revision.json está abierto en otro programa: ciérralo y repite"
    assert (carpeta / "revision.json").read_bytes() == antes


def test_sin_informe_la_revision_da_404_con_la_frase_de_siempre(tmp_path):
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(tmp_path))
    servidor.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        codigo, r = _post(f"http://127.0.0.1:{servidor.server_address[1]}", {"id": "H-001", "estado": "aprobado", "revisor": "Ana"})
    finally:
        servidor.shutdown()
        servidor.server_close()
    assert codigo == 404 and r == {"error": "No hay informe.json en la carpeta de salidas"}


def test_un_revision_json_roto_no_se_sobrescribe(web):
    url, carpeta = web
    (carpeta / "revision.json").write_text("{roto", encoding="utf-8")
    assert _post(url, {"id": "H-001", "estado": "aprobado", "revisor": "Ana"})[0] == 400
    assert (carpeta / "revision.json").read_text(encoding="utf-8") == "{roto"


# ---------------------------------------------------------------- Datos de demostración de la página


def test_la_demo_de_la_pagina_sale_solo_de_fixtures():
    html = PAGINA.read_text(encoding="utf-8")
    datos = json.loads(demo.BLOQUE.search(html).group(2))
    fixtures = {r["documento"] for r in json.loads((FIXTURES / "requisitos_ejemplo.json").read_text(encoding="utf-8"))}
    documentos = {h["documento"] for h in datos["informe"]["hallazgos"] if h.get("documento")}
    assert documentos and documentos <= fixtures, "la demo de index.html no viene de fixtures/: python -m web.demo"
    assert datos["revision"] == {}


def test_incrustar_no_cierra_el_script_antes_de_tiempo():
    html = '<p></p><script id="demo" type="application/json">{}</script><script>x</script>'
    nuevo = demo.incrustar(html, {"texto": "</script><b>"})
    assert json.loads(demo.BLOQUE.search(nuevo).group(2)) == {"texto": "</script><b>"}
    assert nuevo.endswith("<script>x</script>")


def test_la_pagina_guarda_en_el_servidor_solo_si_lo_hay():
    html = PAGINA.read_text(encoding="utf-8")
    assert re.search(r"S\.servidor = true", html) and 'fetch("api/revision"' in html


def test_con_una_carpeta_abierta_a_mano_las_decisiones_no_van_al_servidor():
    """«Abrir carpeta» con el servidor encendido: los avisos son de otro informe; sus decisiones se quedan en el
    navegador y no llegan al revision.json del servidor (podrían caer en otro hallazgo con el mismo id)."""
    html = PAGINA.read_text(encoding="utf-8")
    assert "if (!conServidor()) return false;" in _funcion(html, "sincronizar")
    # S.servidor solo se pone al cargar y solo se consulta dentro de conServidor
    assert sorted(re.findall(r"S\.servidor\b[^\n]*", html)) == sorted(
        ["S.servidor = true;", 'S.servidor) && S.fuente !== "demo" && S.fuente !== "carpeta";'])
    # la carpeta abierta a mano se marca como tal, con su propia ejecución (sus decisiones van aparte)
    assert re.search(r'preparar\(informe, [^;]*"carpeta", "carpeta:" \+ await huella\(texto\)\);', html)


# ---------------------------------------------------------------- Entrega revisada desde la página (POST /api/entrega)


def _funcion(html, nombre):
    """Cuerpo de una función de nivel superior del <script> de la página (hasta la siguiente)."""
    m = re.search(rf"\n(?:async )?function {nombre}\(.*?(?=\n(?:async )?function |\n// -{{10}})", html, re.S)
    assert m, f"index.html ya no tiene la función {nombre}"
    return m.group(0)


def test_la_pagina_entrega_solo_con_servidor_y_tras_confirmar():
    html = PAGINA.read_text(encoding="utf-8")
    # una sola llamada, dentro de generarEntrega, que solo se enlaza al botón del <dialog> y se bloquea si hay
    # decisiones que están solo en el navegador
    assert html.count('fetch("api/entrega"') == 1 and 'fetch("api/entrega"' in _funcion(html, "generarEntrega")
    assert "ENTREGA.faltan.length" in _funcion(html, "generarEntrega")
    assert re.findall(r"addEventListener\(\"click\", generarEntrega\)", html) == ['addEventListener("click", generarEntrega)']
    assert not re.search(r"[^\w]generarEntrega\(\)(?! \{)", html)  # nadie la llama directamente
    assert 'data-dlg="generar"' in _funcion(html, "pintarEntrega") and '<dialog class="dlg" id="entrega"' in html
    # el botón de la barra lateral nace oculto y solo se enseña con el servidor y sus salidas
    assert re.search(r'<button[^>]*id="entregar"[^>]*\bhidden\b', html)
    assert re.search(r"conServidor = \(\) => Boolean\(S\.servidor\) && S\.fuente !== \"demo\" && S\.fuente !== \"carpeta\"", html)
    assert re.search(r'\$\("#entregar"\)\.hidden = [^;]*!conServidor\(\);', html) and "if (!conServidor()) return;" in _funcion(html, "abrirEntrega")
    # las filas de cada opción salen de GET /api/resumen
    assert 'fetch("api/resumen"' in _funcion(html, "abrirEntrega") and "c.filas_csv" in _funcion(html, "abrirEntrega")


def test_la_pagina_usa_los_alcances_del_contrato_y_no_nombra_la_salida_del_grafo():
    from web import datos

    html = PAGINA.read_text(encoding="utf-8")
    bloque = re.search(r"const ALCANCES = \{(.*?)\n\};", html, re.S).group(1)
    assert tuple(re.findall(r"^  (\w+): \{", bloque, re.M)) == datos.ALCANCES
    assert "escritura({ alcance: ENTREGA.alcance })" in _funcion(html, "generarEntrega")
    # fuera de los comentarios, la página solo nombra los CSV revisados
    codigo = "\n".join(linea for linea in html.splitlines() if not linea.lstrip().startswith("//"))
    assert set(re.findall(r"respuestas[\w]*\.csv", codigo)) == {datos.REVISADO, datos.ENTREGA_REVISADO}


def test_lo_que_dice_el_dialogo_de_cada_alcance_es_lo_que_entrega_el_servidor(web):
    """«Todo menos lo rechazado» y «Solo lo aprobado»: el número del diálogo (resumen) es el que escribe la entrega."""
    url, carpeta = web
    assert _api(url, "/api/resumen")[1]["filas_csv"] == {"todo": 2, "aprobados": 0}  # lo pendiente entra en «todo»
    assert _post(url, {"id": "H-001", "estado": "aprobado", "revisor": "Ana"})[0] == 200
    assert _post(url, {"id": "H-002", "estado": "rechazado", "revisor": "Ana"})[0] == 200
    filas = _api(url, "/api/resumen")[1]["filas_csv"]
    assert filas == {"todo": 1, "aprobados": 1}  # el rechazado no sale en ninguno
    for alcance, n in filas.items():
        estado, r = _api(url, "/api/entrega", {"alcance": alcance})
        assert estado == 200 and r["alcance"] == alcance and r["filas"] == n
        assert r["ficheros"] == ["respuestas_revisado.csv", "respuestas_entrega_revisado.csv"]
    assert (carpeta / "respuestas.csv").read_text(encoding="utf-8") == "no se sirve"  # la salida del grafo, intacta


def test_un_alcance_no_valido_trae_la_frase_que_ensena_la_pagina(web):
    url, carpeta = web
    estado, r = _api(url, "/api/entrega", {"alcance": "aprobado"})
    assert estado == 400 and "todo o aprobados" in r["error"]
    assert not (carpeta / "respuestas_revisado.csv").exists()


# ---------------------------------------------------------------- Corregir un aviso desde la página («corregido»)


def _js_objeto(html, nombre):
    """Claves de un `const NOMBRE = {...}` (o elementos de un `[...]`) del <script> de la página, en orden."""
    m = re.search(rf"\nconst {nombre} = ([{{\[])(.*?)[}}\]];", html, re.S)
    assert m, f"index.html ya no tiene const {nombre}"
    if m.group(1) == "[":
        return re.findall(r'"([^"]+)"', m.group(2))
    return re.findall(r'^\s*"?([\w.]+|[^":]+)"?: ', m.group(2), re.M) if "\n" in m.group(2) else \
        re.findall(r'(?:^|, )"?(\w+)"?: ', m.group(2).strip())


def test_las_listas_de_la_pagina_son_las_del_contrato():
    from typing import get_args

    from src.esquemas import RE_CLAUSULA, EstadoRevision, TipoHallazgo, Veredicto
    from src.informe.revision import Correccion

    html = PAGINA.read_text(encoding="utf-8")
    assert _js_objeto(html, "TIPOS") == [t.value for t in TipoHallazgo]
    assert sorted(_js_objeto(html, "VEREDICTOS")) == sorted(v.value for v in Veredicto)
    assert set(_js_objeto(html, "CAMPOS")) == set(Correccion.model_fields)
    assert set(get_args(EstadoRevision)) <= set(_js_objeto(html, "ESTADO"))
    clausulas = _js_objeto(html, "CLAUSULAS")
    assert clausulas == [f"IS.I.OR.{n}" for n in range(200, 261, 5)] and all(RE_CLAUSULA.fullmatch(c) for c in clausulas)
    try:  # con la normativa descargada, los mismos puntos que ve el auditor
        from src.agentes.auditor import normas_isior

        assert clausulas == [c.id for c in normas_isior()]
    except FileNotFoundError:
        pass


def test_la_correccion_solo_viaja_con_corregido_y_solo_con_servidor():
    html = PAGINA.read_text(encoding="utf-8")
    assert html.count('fetch("api/revision"') == 2  # sincronizar (aprobar, rechazar, deshacer) y guardarCorreccion
    assert "correccion" not in _funcion(html, "sincronizar")
    guardar = _funcion(html, "guardarCorreccion")
    assert re.search(r'escritura\(\{[^}]*estado: "corregido"[^}]*correccion \}\)', guardar)
    # en el navegador solo se guarda lo que el servidor ha aceptado (después de comprobar r.ok)
    assert guardar.index("if (!r.ok) throw") < guardar.index("S.local[it.clave] = d")
    assert "if (!conServidor()" in _funcion(html, "abrirCorreccion")
    assert re.search(r'\$\{conServidor\(\) \? `<button class="btn" id="corregir"', html)
    # la tecla C no puede llegar al desplegable de tipo recién enfocado (lo cambiaría a «Cobertura faltante»)
    assert re.search(r'e\.key === "C"\)[^\n]*\{ e\.preventDefault\(\); abrirCorreccion\(', html)


def test_corregir_queda_en_revision_json_y_la_entrega_aprobados_sale_corregida(web):
    import csv

    url, carpeta = web
    original = clave(HALLAZGOS[0], indexar(REQ))
    correccion = {"tipo": "Inconsistencia", "clausula": "IS.I.OR.205", "justificacion": "Otra justificación"}
    estado, r = _post(url, {"id": "H-001", "documento": "DOC-A", "estado": "corregido", "revisor": "Ana", "comentario": "",
                            "correccion": correccion})
    assert estado == 200 and r["estado"] == "corregido" and r["correccion"] == correccion
    assert r["clave"] == original  # la clave sigue saliendo del tipo original
    d = leer(carpeta)[original]
    assert d.estado == "corregido" and d.correccion.tipo == "Inconsistencia" and d.correccion.clausula == "IS.I.OR.205"
    estado, e = _api(url, "/api/entrega", {"alcance": "aprobados"})
    assert estado == 200 and e["filas"] == 1
    [fila] = csv.DictReader(open(carpeta / "respuestas_revisado.csv", encoding="utf-8-sig"))
    assert (fila["documento"], fila["tipo"], fila["clausula"], fila["justificacion"]) == \
        ("DOC-A", "Inconsistencia", "IS.I.OR.205", "Otra justificación")
    assert _post(url, {"id": "H-001", "estado": "pendiente"})[0] == 200  # deshacer
    assert original not in leer(carpeta)


def test_el_enlace_al_informe_solo_con_servidor_y_en_otra_pestana():
    html = PAGINA.read_text(encoding="utf-8")
    enlaces = re.findall(r'<a [^>]*href="api/informe\.html"[^>]*>', html)
    assert len(enlaces) == 2  # barra lateral y Resumen
    for a in enlaces:
        assert 'target="_blank"' in a and 'rel="noopener"' in a
    # el de la barra lateral nace oculto; los dos solo se enseñan con el servidor y sus salidas
    assert re.search(r'<a [^>]*id="informe"[^>]*\bhidden\b', html)
    assert '$("#entregar").hidden = $("#informe").hidden = !conServidor();' in html
    assert re.search(r"const entrega = avisos\.length && conServidor\(\) \?[^;]*data-go=\"informe\"", html, re.S)
    assert re.search(r'const TITULO_INFORME = "[^"]*guardado en el servidor', html)
    assert re.search(r"a\.btn \{[^}]*color: var\(--text\)", html)  # como los botones, no azul de enlace


def test_el_informe_refleja_la_correccion_guardada(web):
    url, _ = web
    nueva = "Justificación corregida por la revisora"
    assert _post(url, {"id": "H-001", "estado": "corregido", "revisor": "Ana",
                       "correccion": {"clausula": "IS.I.OR.245", "justificacion": nueva}})[0] == 200
    with urllib.request.urlopen(url + "/api/informe.html") as r:
        assert r.status == 200 and r.headers["Content-Type"].startswith("text/html")
        html = r.read().decode("utf-8")
    assert nueva in html and "IS.I.OR.245" in html and "corregido" in html
    assert _post(url, {"id": "H-001", "estado": "pendiente"})[0] == 200
    with urllib.request.urlopen(url + "/api/informe.html") as r:
        assert nueva not in r.read().decode("utf-8")  # deshecho: el informe vuelve a lo de Veld


def test_el_orden_por_gravedad_es_el_acordado_y_solo_ordena():
    from src.esquemas import TipoHallazgo

    html = PAGINA.read_text(encoding="utf-8")
    gravedad = _js_objeto(html, "GRAVEDAD")
    assert gravedad == ["No cumple", "Inconsistencia", "Trazabilidad incorrecta", "Cobertura faltante", "No verificable"]
    assert sorted(gravedad) == sorted(t.value for t in TipoHallazgo)
    assert _js_objeto(html, "ORDENES") == ["documento", "gravedad", "clausula"]
    assert 'orden: "documento"' in html  # por defecto, como antes
    ordenar = _funcion(html, "ordenar")
    # solo ordena una copia: devuelve los mismos avisos y no escribe en ellos
    assert ".sort(cmp).map((x) => x.it)" in ordenar and not re.search(r"\b(it|h)\.\w+ = ", ordenar)
    assert "b.it.h.confianza - a.it.h.confianza" in ordenar  # dentro de cada tipo, de mayor a menor confianza
    assert "rota(a) - rota(b)" in ordenar  # por cláusula, «—» al final
    assert "S.f.orden)" in _funcion(html, "filtrados")


@pytest.mark.parametrize("correccion, frase", [
    ({"clausula": "IS.I.OR.21"}, "clausula"),             # mal escrita: no se guarda nada
    ({"veredicto": "Quizá"}, "veredicto"),
])
def test_una_correccion_no_valida_trae_la_frase_y_no_guarda(web, correccion, frase):
    url, carpeta = web
    estado, r = _post(url, {"id": "H-001", "estado": "corregido", "revisor": "Ana", "correccion": correccion})
    assert estado == 400 and frase in r["error"]
    assert not (carpeta / "revision.json").exists()


# ---------------------------------------------------------------- Accesibilidad (selectores del test de navegador)

@pytest.mark.parametrize("boton, tecla, nombre", [("aprobar", "A", "Aprobar"), ("rechazar", "R", "Rechazar"),
                                                   ("corregir", "C", "Corregir…"), ("deshacer", "U", "Deshacer")])
def test_los_botones_de_decision_anuncian_su_tecla_fuera_del_nombre(boton, tecla, nombre):
    html = PAGINA.read_text(encoding="utf-8")
    m = re.search(rf'<button [^>]*id="{boton}"[^>]*>(.*?)</button>', html)
    assert m, f"index.html ya no tiene el botón #{boton}"
    assert f'aria-keyshortcuts="{tecla}"' in m.group(0), f"#{boton} no anuncia la tecla {tecla} (aria-keyshortcuts)"
    texto = re.sub(r"\$\{ICO\.\w+\}", "", m.group(1))
    assert texto == f'{nombre} <kbd aria-hidden="true">{tecla}</kbd>', f"#{boton}: la tecla entra en el nombre accesible"


def test_la_decision_y_los_avisos_tienen_un_ancla_estable():
    html = PAGINA.read_text(encoding="utf-8")
    assert "<kbd>" not in html, "hay teclas sin aria-hidden: entran en el nombre accesible"
    assert '<div class="decided" id="decision" role="status">' in _funcion(html, "detalleHTML")
    # la clave documento | ubicación | tipo de revision.json, no el H-xxx, que cambia en cada ejecución
    assert 'data-clave="${esc(it.clave)}"' in _funcion(html, "listaHTML")
    # el contador de «Avisos» no entra en el nombre: va como descripción
    assert re.search(r'<button class="navi" data-view="avisos" aria-describedby="npend">[^\n]*'
                     r'Avisos<span class="n num" id="npend" aria-hidden="true"></span></button>', html)


# ---------------------------------------------------------------- Solo su propia página (Host, Origin, Content-Type)

APROBAR = {"id": "H-001", "documento": "DOC-A", "estado": "aprobado", "revisor": "Ana"}


@pytest.mark.parametrize("ruta, cuerpo", [("/api/revision", APROBAR), ("/api/entrega", {"alcance": "todo"})])
def test_un_post_desde_otra_web_da_403_y_no_escribe_nada(web, ruta, cuerpo):
    url, carpeta = web
    estado, r = _api(url, ruta, cuerpo, {"Origin": "http://otra-web.example"})
    assert estado == 403 and "otra web" in r["error"], f"POST {ruta} con Origin ajeno respondió {estado}: {r}"
    assert sorted(p.name for p in carpeta.iterdir()) == ["informe.json", "respuestas.csv"], "se ha escrito algo"


@pytest.mark.parametrize("tipo", ["text/plain", "text/plain;charset=UTF-8", "application/x-www-form-urlencoded"])
def test_un_post_que_no_es_json_da_415_y_no_escribe_nada(web, tipo):
    """Un fetch no-cors con text/plain desde otra web es una petición simple: el navegador no pregunta antes."""
    url, carpeta = web
    req = urllib.request.Request(url + "/api/revision", data=json.dumps(APROBAR).encode(), headers={"Content-Type": tipo})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 415 and "JSON" in json.loads(e.value.read())["error"]
    assert not (carpeta / "revision.json").exists()


@pytest.mark.parametrize("metodo", ["GET", "POST"])
@pytest.mark.parametrize("host", ["otra-web.example:{p}", "127.0.0.1:1", "localhost.otra-web.example:{p}"])
def test_un_host_ajeno_da_403_contra_el_dns_rebinding(web, metodo, host):
    url, carpeta = web
    puerto = url.rsplit(":", 1)[1]
    for ruta in (("/", "/salidas/informe.json", "/api/resumen") if metodo == "GET" else ("/api/revision",)):
        req = urllib.request.Request(url + ruta, data=json.dumps(APROBAR).encode() if metodo == "POST" else None,
                                     headers={"Host": host.format(p=puerto), "Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 403 and "propia página" in json.loads(e.value.read())["error"], f"{metodo} {ruta}"
    assert not (carpeta / "revision.json").exists()


@pytest.mark.parametrize("nombre", ["127.0.0.1", "localhost", "LOCALHOST"])
def test_la_propia_pagina_si_puede(web, nombre):
    """El Host y el Origin del navegador que abrió la página (127.0.0.1 o localhost con su puerto) sí valen."""
    url, carpeta = web
    puerto = url.rsplit(":", 1)[1]
    propio = {"Host": f"{nombre}:{puerto}", "Origin": f"http://{nombre.lower()}:{puerto}"}
    assert _api(url, "/api/revision", APROBAR, propio)[0] == 200
    assert _api(url, "/api/resumen", None, {"Host": f"{nombre}:{puerto}"})[0] == 200
    assert APROBAR["documento"] in (carpeta / "revision.json").read_text(encoding="utf-8")


def test_el_host_de_arranque_tambien_vale(tmp_path):
    """--host: si el servidor se arranca con otro nombre, ese nombre con su puerto también se acepta."""
    informe = InformeAuditoria(documento="DOC-A", sha256_documento="x", normativa="n", requisitos=REQ, hallazgos=HALLAZGOS)
    (tmp_path / "informe.json").write_text(informe.model_dump_json(), encoding="utf-8")
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(tmp_path, host="veld.local"))
    servidor.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{servidor.server_address[1]}"
        puerto = servidor.server_address[1]
        assert _api(url, "/api/resumen", None, {"Host": f"veld.local:{puerto}"})[0] == 200
        assert _api(url, "/api/revision", APROBAR, {"Host": f"veld.local:{puerto}", "Origin": f"http://veld.local:{puerto}"})[0] == 200
        assert _api(url, "/api/resumen", None, {"Host": f"otro.local:{puerto}"})[0] == 403
    finally:
        servidor.shutdown()
        servidor.server_close()


# ---------------------------------------------------------------- Nueva auditoría desde la página (contrato v1.4, §10)


def _js_claves(html, nombre):
    """Claves de un `const NOMBRE = { clave: "texto", … }` de una o varias líneas, en orden."""
    m = re.search(rf"\nconst {nombre} = \{{(.*?)\}};", html, re.S)
    assert m, f"index.html ya no tiene const {nombre}"
    return re.findall(r'(\w+): "', m.group(1))


def test_la_vista_nueva_usa_los_limites_las_etapas_y_los_niveles_del_backend():
    """Lo que la página comprueba antes de subir y lo que pinta sale de web/analisis.py, src/grafo.py y src/esquemas.py:
    si cambian allí, este test lo dice (la página no puede importarlos)."""
    from typing import get_args

    from src import grafo
    from src.esquemas import Nivel
    from web import analisis

    html = PAGINA.read_text(encoding="utf-8")
    m = re.search(r"\nconst LIMITES = \{ archivo: (\d+) \* 1024 \* 1024, lote: (\d+) \* 1024 \* 1024, archivos: (\d+), ruta: (\d+), "
                  r"niveles: (\d+) \};", html)
    assert m, "index.html ya no tiene const LIMITES con la forma de siempre"
    archivo, lote, archivos, ruta, niveles = map(int, m.groups())
    assert (archivo * 1024 * 1024, lote * 1024 * 1024, archivos, ruta, niveles) == (
        analisis.MAX_ARCHIVO, analisis.MAX_LOTE, analisis.MAX_ARCHIVOS, analisis.MAX_RUTA, analisis.MAX_NIVELES)
    assert _js_claves(html, "ETAPA") == [grafo.CRIBA, *grafo.ETAPAS]
    assert _js_claves(html, "NIVEL") == list(get_args(Nivel))
    m = re.search(r'const RESERVADOS = new Set\(\[((?:"[^"]+",\s*)+)\.\.\.\[\.\.\."([^"]+)"\]\.flatMap\(\(i\) => \["com" \+ i, "lpt" \+ i\]\)\]\);', html)
    assert m, "index.html ya no tiene const RESERVADOS con la forma de siempre"
    js = {*re.findall(r'"([^"]+)"', m.group(1)), *(f"{x}{i}" for x in ("com", "lpt") for i in m.group(2).encode().decode("unicode_escape"))}
    assert js == analisis.RESERVADOS
    bidi = re.search(r"const BIDI = /\[([^\]]+)\]/;", html).group(1).encode().decode("unicode_escape")
    hechos = set()
    for a, b in re.findall(r"(.)(?:-(.))?", bidi):
        hechos |= {chr(c) for c in range(ord(a), ord(b or a) + 1)}
    assert hechos == analisis.BIDI


def test_la_vista_nueva_solo_habla_con_su_servidor():
    """Cada ruta de §10 se llama desde un solo sitio, y la vista sin S.api enseña cómo arrancar el servidor."""
    html = PAGINA.read_text(encoding="utf-8")
    assert '<button class="navi" data-view="auditar"' in html and "auditar: vAuditar" in html
    assert 'pedir("api/lotes")' in _funcion(html, "subir")
    assert "api/lotes/${encodeURIComponent(A.lote)}/archivos?ruta=${encodeURIComponent(x.ruta)}" in _funcion(html, "subirUno")
    assert 'setRequestHeader("Content-Type", "application/pdf")' in _funcion(html, "subirUno")
    assert "/criba`" in _funcion(html, "cribar") and "/auditar`" in _funcion(html, "lanzar")
    assert 'pedir("api/ejecucion/cancelar")' in _funcion(html, "cancelar")
    assert 'fetch("api/ejecucion"' in _funcion(html, "sondear") and "SONDEO_MS" in _funcion(html, "sondear")
    vista = _funcion(html, "vAuditar")
    assert "if (!S.api)" in vista and "python -m web.servidor" in vista
    assert 'accept=".pdf,application/pdf"' in vista and "webkitdirectory" in vista
    assert "webkitGetAsEntry" in _funcion(html, "soltar") and "readEntries" in _funcion(html, "leerEntradas")


def test_abrir_resultados_sustituye_a_abrir_carpeta():
    html = PAGINA.read_text(encoding="utf-8")
    assert re.search(r'<button [^>]*id="abrir"[^>]*>.*?Abrir resultados…(<small>[^<]*</small>)?</button>', html)
    assert "Abrir carpeta…" not in html


def test_las_decisiones_del_navegador_van_por_ejecucion():
    """La clave de localStorage lleva la ejecución (carpeta servida + huella de informe.json), no sha256_documento,
    que es igual entre ejecuciones de los mismos PDF; las antiguas solo se adoptan si su revision.json las tiene."""
    html = PAGINA.read_text(encoding="utf-8")
    prep = _funcion(html, "preparar")
    assert 'S.claveLocal = "veld:decisiones:" + ejecucion;' in prep and "adoptarAntiguas(informe);" in prep
    assert "sha256_documento" not in prep.split("adoptarAntiguas")[0]
    adoptar = _funcion(html, "adoptarAntiguas")
    assert "S.base[c]" in adoptar and "120000" in adoptar
    cargar = html.split("\nasync function cargar()", 1)[1]  # la última función: _funcion no ve dónde acaba
    assert re.search(r"\(ejecucion && ejecucion\.sirviendo\) \|\| \"salidas\"\}:\$\{await huella\(real\.texto\)\}", cargar)


def test_la_casilla_de_la_lista_maestra_dice_por_que_no_hay_si_ni_no():
    """src/criba.py deja en_lista = None en la propia lista maestra: la tabla pone «—» con «Es la lista maestra»."""
    html = PAGINA.read_text(encoding="utf-8")
    por_que = _funcion(html, "porQueSinLista")
    assert '"Es la lista maestra"' in por_que and 'e.nivel === "lista_maestra"' in por_que and "A.criba.lista_maestra" in por_que
    assert '<span title="${esc(porQueSinLista(e))}">—</span>' in _funcion(html, "filaCriba")


def test_la_barra_cuenta_la_criba_como_la_lista_de_etapas():
    """Si progreso.json no trae la criba, la barra es (orden + 1) / (total + 1): en la captura salía 2/9 con 10 etapas."""
    cuenta = _funcion(PAGINA.read_text(encoding="utf-8"), "cuentaEtapas")
    assert '(r.etapas || []).includes("criba")' in cuenta
    assert "{ orden: (r.orden || 0) + 1, total: r.total + 1 }" in cuenta