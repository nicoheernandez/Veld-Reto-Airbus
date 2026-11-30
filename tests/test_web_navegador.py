"""Veld en un navegador de verdad (Playwright) · puesto 4. Se salta si Playwright no está instalado.

Cada test tiene su propia copia de fixtures/veld/salida_demo, su servidor y su navegador: no tocan datos/ ni salidas/
y no dependen del orden. Navegador: Chromium de Playwright por defecto; VELD_NAVEGADOR=msedge (o chrome) usa el canal
instalado en el equipo, y VELD_NAVEGADOR=firefox o webkit, esos motores.
Selectores por rol y nombre accesible o por id; se espera a elementos concretos, nunca a «networkidle» ni con sleep.
Si el navegador no está instalado (Chromium sin descargar, Edge ausente), los tests se saltan con el motivo y la
solución; cualquier otro error al lanzarlo hace fallar el test con el mensaje original.
Antes de pulsar un aviso se comprueba que su justificación sale una sola vez en la lista (en el corpus real se repiten).
"""

import json
import os
import re
import shutil
import threading
from pathlib import Path
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

pytest.importorskip("playwright")
from playwright.sync_api import Error as ErrorPlaywright  # noqa: E402
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from src.config import FIXTURES  # noqa: E402
from src.esquemas import InformeAuditoria, Veredicto  # noqa: E402
from src.informe import donde, indexar  # noqa: E402
from src.informe.revision import ARCHIVO, clave  # noqa: E402
from tests.test_criba import _sin_servicios, pdf_con_clave, pdf_sin_codigo  # noqa: E402,F401 - la fixture se usa sola
from tests.test_extractor import pdf_con_texto  # noqa: E402
from tests.test_web_analisis import Lanzador  # noqa: E402
from web.analisis import Analisis  # noqa: E402
from web.servidor import crear_manejador  # noqa: E402

REVISOR = "Revisora de prueba"
# Lo que dice Playwright cuando falta el navegador: Chromium sin descargar ("Executable doesn't exist at …") o un canal
# del sistema ausente ("Chromium distribution 'msedge' is not found at …"). Cualquier otro error al lanzar es un fallo.
NO_INSTALADO = ("Executable doesn't exist", "is not found")


def no_instalado(error):
    """True si el error al lanzar el navegador se debe a que no está instalado (y entonces el test se salta)."""
    return any(texto in str(error) for texto in NO_INSTALADO)


def no_arranca(nombre, error):
    """Motivo del skip cuando el navegador no se puede lanzar: qué ha pasado y cómo arreglarlo."""
    motivo = (str(error).strip().splitlines() or [type(error).__name__])[0]
    if nombre == "chromium":
        solucion = ("python -m playwright install chromium (la descarga ocupa unos 750 MB) o VELD_NAVEGADOR=msedge, "
                    "que usa el Edge instalado y no necesita descargar nada")
    elif nombre in ("firefox", "webkit"):
        solucion = f"python -m playwright install {nombre}"
    else:
        solucion = (f"instala {nombre} en el equipo o usa el Chromium de Playwright "
                    "(quita VELD_NAVEGADOR y ejecuta python -m playwright install chromium)")
    return f"No se puede lanzar el navegador {nombre!r}: {motivo}. Solución: {solucion}"


@pytest.fixture
def veld(tmp_path):
    """Servidor en un puerto libre de 127.0.0.1 sobre una copia de la demo, una página nueva y el aviso a decidir."""
    yield from _veld(tmp_path)


@pytest.fixture
def veld_lotes(tmp_path):
    """Como `veld`, con lotes y ejecuciones en tmp_path y el lanzador falso de tests/test_web_analisis.py: la criba es
    la de verdad (sin Azure: `_sin_servicios`) y el grafo, de mentira, sigue en marcha hasta que el test lo acaba."""
    lanzador = Lanzador()
    a = Analisis(tmp_path / "salidas", entradas=tmp_path / "entradas", ejecuciones=tmp_path / "ejecuciones",
                 lanzar=lanzador, faltan=lambda servicio: [])
    try:
        for v in _veld(tmp_path, a):
            v.analisis, v.lanzador, v.ejecuciones = a, lanzador, tmp_path / "ejecuciones"
            yield v
    finally:
        for p in lanzador.procesos:
            p.terminate()


def _veld(tmp_path, analisis=None):
    carpeta = tmp_path / "salidas"
    shutil.copytree(FIXTURES / "veld" / "salida_demo", carpeta)
    informe = InformeAuditoria.model_validate_json((carpeta / "informe.json").read_bytes())
    indice = indexar(informe.requisitos)
    h = next(x for x in informe.hallazgos if x.veredicto != Veredicto.CUMPLE)
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(carpeta, analisis=analisis))
    servidor.RequestHandlerClass.log_message = lambda *a: None
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    try:
        with sync_playwright() as p:
            nombre = os.environ.get("VELD_NAVEGADOR", "").strip().lower() or "chromium"
            motor = getattr(p, nombre) if nombre in ("firefox", "webkit") else p.chromium
            try:
                navegador = motor.launch(channel=None if nombre in ("chromium", "firefox", "webkit") else nombre)
            except ErrorPlaywright as e:
                if no_instalado(e):
                    pytest.skip(no_arranca(nombre, e))
                pytest.fail(f"No se puede lanzar el navegador {nombre!r} y no es por falta de instalación: {e}",
                            pytrace=False)
            page = navegador.new_page()
            page.set_default_timeout(15_000)
            errores = []
            page.on("pageerror", lambda e: errores.append(f"pageerror: {e}"))
            # revision.json da 404 mientras no hay decisiones y la página usa {}: es lo esperado, no un error
            page.on("console", lambda m: errores.append(f"console: {m.text} ({m.location.get('url')})")
                    if m.type == "error" and not (m.text.startswith("Failed to load resource")
                                                  and m.location.get("url", "").endswith(f"/salidas/{ARCHIVO}"))
                    else None)
            yield SimpleNamespace(url=f"http://127.0.0.1:{servidor.server_address[1]}/", carpeta=carpeta, page=page,
                                  errores=errores, justificacion=h.justificacion, ubicacion=donde(h, indice)[1],
                                  clave=clave(h, indice), informe=informe, hallazgo=h)
            navegador.close()
    finally:
        servidor.shutdown()
        servidor.server_close()
        hilo.join(5)


def abrir(v):
    """Carga la página con los datos del servidor y deja la vista Avisos con el filtro «Todos»."""
    page = v.page
    page.goto(v.url)
    expect(page.get_by_role("main").get_by_role("heading", level=1),
           "La página no ha pintado el resumen: no ha cargado informe.json").to_be_visible()
    expect(page.locator("#demo-note"), "La página enseña la demo incrustada en vez de los datos del servidor").to_be_hidden()
    page.get_by_role("navigation", name="Secciones").get_by_role("button", name=re.compile(r"^Avisos")).click()
    page.get_by_role("group", name="Estado").get_by_role("button", name="Todos", exact=True).click()
    aviso(v)


def aviso(v):
    """El botón del aviso en la lista, tras comprobar que su justificación sale exactamente una vez.

    Se cuenta antes de actuar para que un duplicado falle con un mensaje claro y no con el error de modo estricto de
    Playwright. En el corpus real hay justificaciones repetidas y data-clave tampoco es única.
    """
    botones = v.page.get_by_role("button", name=v.justificacion)
    expect(botones.first, "El aviso no sale en la lista de avisos").to_be_visible()
    n = botones.count()
    texto = v.justificacion if len(v.justificacion) <= 80 else v.justificacion[:79] + "…"
    assert n == 1, (f'La justificación "{texto}" sale {n} veces en la lista: el test no sabe qué aviso pulsar. '
                    "Elige en la fixture un aviso con justificación única")
    return botones


def decidir(v, boton):
    """Selecciona el aviso, pulsa «Aprobar», «Rechazar» o «Deshacer» y espera a que el servidor conteste."""
    page = v.page
    aviso(v).click()
    expect(page.get_by_role("heading", level=1, name=v.ubicacion, exact=True),
           f"Al pulsar el aviso, el detalle no enseña {v.ubicacion}").to_be_visible()
    with page.expect_response(lambda r: r.url.endswith("/api/revision") and r.request.method == "POST") as r:
        page.get_by_role("button", name=re.compile(rf"^{boton}\b")).click()
    assert r.value.ok, f"Al pulsar {boton}, POST /api/revision respondió {r.value.status}: {r.value.text()}"


def test_la_pagina_carga_sin_errores_de_javascript(veld):
    page = veld.page
    abrir(veld)
    aviso(veld).click()
    expect(page.get_by_role("button", name=re.compile(r"^Aprobar\b")),
           "El detalle de un aviso pendiente no ofrece Aprobar").to_be_visible()
    page.get_by_role("navigation", name="Secciones").get_by_role("button", name="Cobertura").click()
    expect(page.get_by_role("heading", level=1, name="Cobertura de Part-IS"), "La vista Cobertura no se pinta").to_be_visible()
    assert veld.errores == [], f"Errores de JavaScript al recorrer la página: {veld.errores}"


def test_aprobar_con_revisor_lo_guarda_en_revision_json(veld):
    page = veld.page
    abrir(veld)
    page.locator("#revisor").fill(REVISOR)
    decidir(veld, "Aprobar")
    ruta = veld.carpeta / ARCHIVO
    assert ruta.is_file(), "Tras aprobar no se ha creado revision.json en la carpeta de salidas"
    decisiones = json.loads(ruta.read_text(encoding="utf-8"))
    assert veld.clave in decisiones, f"revision.json no tiene la clave {veld.clave!r}; tiene {list(decisiones)}"
    d = decisiones[veld.clave]
    assert d["estado"] == "aprobado", f"Se guardó con estado {d['estado']!r} en vez de 'aprobado'"
    assert d["revisor"] == REVISOR, f"Se guardó con revisor {d['revisor']!r} en vez de {REVISOR!r}"
    expect(aviso(veld), "En la lista, el aviso no aparece como Aprobado").to_have_accessible_name(re.compile("Aprobado"))
    assert veld.errores == [], f"Errores de JavaScript al aprobar: {veld.errores}"


def test_deshacer_quita_la_decision(veld):
    page = veld.page
    abrir(veld)
    page.locator("#revisor").fill(REVISOR)
    decidir(veld, "Aprobar")
    ruta = veld.carpeta / ARCHIVO
    assert veld.clave in json.loads(ruta.read_text(encoding="utf-8")), "Aprobar no dejó la decisión en revision.json"
    decidir(veld, "Deshacer")
    decisiones = json.loads(ruta.read_text(encoding="utf-8"))
    assert veld.clave not in decisiones, f"Tras deshacer, revision.json sigue teniendo {veld.clave!r}: {decisiones}"
    expect(aviso(veld), "En la lista, el aviso no vuelve a Por revisar").to_have_accessible_name(re.compile("Por revisar"))
    expect(page.get_by_role("button", name=re.compile(r"^Aprobar\b")),
           "Tras deshacer, el detalle no vuelve a ofrecer Aprobar").to_be_visible()
    assert veld.errores == [], f"Errores de JavaScript al deshacer: {veld.errores}"


# ---------------------------------------------------------------- Nueva auditoría desde la página (contrato v1.4, §10)

ETAPAS_GRAFO = ["extractor", "salud", "auditor", "figuras", "reglas", "trazabilidad", "critico", "revision_humana", "informe"]


def _carpeta_pdf(base):
    """Lo que elegiría alguien: dos PDF con código en una subcarpeta, uno sin código, uno cifrado (sin casilla) y lo
    que se ignora sin subirlo: un .txt, un oculto y la basura de __MACOSX. 7 archivos, 4 PDF."""
    raiz = base / "paquete"
    pdf_con_texto(raiz / "01_especificaciones" / "Doc_001_SRS-SEC-ABC_espec.pdf", codigo="SRS-SEC-ABC")
    pdf_con_texto(raiz / "01_especificaciones" / "Doc_002_SRS-SEC-XYZ_espec.pdf", codigo="SRS-SEC-XYZ")
    pdf_sin_codigo(raiz / "guia.pdf")
    pdf_con_clave(raiz / "02_otros" / "cifrado.pdf")
    (raiz / "notas.txt").write_text("notas", encoding="utf-8")
    (raiz / ".oculto.pdf").write_bytes(b"%PDF-1.7 oculto")
    (raiz / "__MACOSX").mkdir()
    (raiz / "__MACOSX" / "._guia.pdf").write_bytes(b"\x00\x05")
    return raiz


def _nav(page, nombre):
    page.get_by_role("navigation", name="Secciones").get_by_role("button", name=re.compile(rf"^{nombre}")).click()


def _hasta_la_criba(v, tmp_path):
    """Elegir la carpeta con «Elegir carpeta…», comprobar lo que se ignora, subir y esperar a la criba."""
    page = v.page
    if not page.url.startswith(v.url):
        page.goto(v.url)
        expect(page.get_by_role("main").get_by_role("heading", level=1)).to_be_visible()
    _nav(page, "Nueva auditoría")
    expect(page.get_by_role("heading", level=1, name="Nueva auditoría")).to_be_visible()
    page.locator("#in-carpeta").set_input_files(_carpeta_pdf(tmp_path))
    expect(page.locator(".eleccion .cuenta"), "La cuenta de lo elegido no es la esperada").to_have_text(
        "7 archivos, 4 PDF; el resto se ignora.")
    expect(page.locator(".eleccion summary")).to_contain_text("2 oculto o de sistema · 1 no es .pdf")
    page.get_by_role("button", name=re.compile(r"^Subir y cribar 4 PDF")).click()
    expect(page.get_by_role("heading", level=1, name="Qué se audita"), "Tras subir no aparece la criba").to_be_visible()
    lotes = [p for p in (tmp_path / "entradas").iterdir() if p.is_dir()]
    assert len(lotes) == 1, f"Se esperaba un lote y hay {len(lotes)}"
    subidos = sorted(p.relative_to(lotes[0]).as_posix() for p in lotes[0].rglob("*.pdf"))
    assert subidos == ["paquete/01_especificaciones/Doc_001_SRS-SEC-ABC_espec.pdf",
                       "paquete/01_especificaciones/Doc_002_SRS-SEC-XYZ_espec.pdf",
                       "paquete/02_otros/cifrado.pdf", "paquete/guia.pdf"], f"El lote no tiene lo esperado: {subidos}"
    return lotes[0].name


def test_que_se_ignora_dice_que_la_linea_de_comandos_auditaria_las_carpetas_ocultas(veld_lotes, tmp_path):
    """Un PDF dentro de «.copia/» no se sube, pero `python -m src.grafo` sí lo auditaría: la página lo dice. Con solo
    archivos que empiezan por punto (que la CLI tampoco audita), no."""
    page = veld_lotes.page
    page.goto(veld_lotes.url)
    expect(page.get_by_role("main").get_by_role("heading", level=1)).to_be_visible()
    _nav(page, "Nueva auditoría")
    raiz = _carpeta_pdf(tmp_path)
    page.locator("#in-carpeta").set_input_files(raiz)
    resumen = page.locator(".eleccion details")
    expect(resumen.locator("summary")).to_contain_text("2 oculto o de sistema")
    expect(resumen.locator(".cli")).to_have_count(0)  # .oculto.pdf y __MACOSX/._guia.pdf: la CLI tampoco los audita
    pdf_con_texto(raiz / ".copia" / "Doc_003_SRS-SEC-QQQ_espec.pdf", codigo="SRS-SEC-QQQ")
    page.get_by_role("button", name="Quitar todo").click()
    page.locator("#in-carpeta").set_input_files(raiz)
    expect(resumen.locator("summary")).to_contain_text("3 oculto o de sistema")
    expect(resumen.locator(".cli")).to_have_text(re.compile(r"la línea de comandos \(python -m src\.grafo\) sí los "
                                                            r"auditaría"))
    assert veld_lotes.errores == []


def _casilla(page, archivo):
    return page.get_by_role("checkbox", name=f"Auditar {archivo}", exact=True)


def _acabar(v, informe: InformeAuditoria):
    """El grafo de mentira acaba bien con este informe (y los documentos de la demo)."""
    p = v.lanzador.procesos[-1]
    (p.carpeta / "informe.json").write_text(informe.model_dump_json(), encoding="utf-8")
    shutil.copyfile(v.carpeta / "documentos_info.json", p.carpeta / "documentos_info.json")
    p.acabar(0, "terminado", informe=False)


def test_auditar_desde_la_pagina_de_principio_a_fin(veld_lotes, tmp_path):
    v, page = veld_lotes, veld_lotes.page
    lote = _hasta_la_criba(v, tmp_path)
    # la criba: marcados los que se auditan; sin casilla el que no se abre y el que no tiene código (solo se fuerzan
    # los dudosos)
    expect(_casilla(page, "Doc_001_SRS-SEC-ABC_espec.pdf")).to_be_checked()
    expect(_casilla(page, "Doc_002_SRS-SEC-XYZ_espec.pdf")).to_be_checked()
    expect(page.get_by_role("row").filter(has_text="guia.pdf").get_by_role("checkbox")).to_have_count(0)
    expect(page.get_by_role("row").filter(has_text="cifrado.pdf").get_by_role("checkbox")).to_have_count(0)
    expect(page.locator("#cuentas")).to_contain_text("2 documentos")
    _casilla(page, "Doc_002_SRS-SEC-XYZ_espec.pdf").uncheck()
    expect(page.locator("#cuentas"), "El resumen no se actualiza al desmarcar").to_contain_text("1 documento ·")
    expect(page.locator("#cuentas")).to_contain_text("3 PDF ·")
    page.get_by_role("checkbox", name="Auditor IA", exact=True).uncheck()
    page.get_by_role("button", name="Auditar 1 documento", exact=True).click()

    expect(page.get_by_role("heading", level=1, name="Auditando 1 documento")).to_be_visible()
    p = v.lanzador.procesos[0]
    assert "--sin-auditor" in p.orden and "--sin-figuras" not in p.orden, f"Opciones mal pasadas al grafo: {p.orden}"
    lista = Path(p.orden[p.orden.index("--lista") + 1]).read_text(encoding="utf-8").splitlines()
    assert [Path(x).name for x in lista] == ["Doc_001_SRS-SEC-ABC_espec.pdf"], f"Se audita lo que no se ha marcado: {lista}"
    # progreso: la criba cuenta como hecha y se resalta la etapa del progreso.json
    expect(page.locator(".etapas li[aria-current=step]")).to_contain_text("Lectura de los PDF")
    expect(page.locator(".etapas li.hecha")).to_have_text([re.compile("Criba")])
    # sin la criba en progreso.json (extractor 1 de 7), la barra la cuenta delante como hecha: 2/8, igual que la lista
    expect(page.locator("#ej-cuenta")).to_have_text("2/8")
    (p.carpeta / "progreso.json").write_text(json.dumps({"estado": "en_curso", "etapa": "reglas", "orden": 5, "total": 9,
                                                          "etapas": ETAPAS_GRAFO, "segundos": 12.0}), encoding="utf-8")
    expect(page.locator(".etapas li[aria-current=step]"), "El progreso no sigue a progreso.json").to_contain_text("Reglas en código")
    expect(page.locator(".etapas li.hecha")).to_have_count(5)
    expect(page.locator("#ej-cuenta"), "La barra no cuenta la criba como hecha").to_have_text("6/10")
    expect(page.get_by_role("progressbar", name="Progreso de la auditoría")).to_have_attribute("aria-valuenow", "60")
    expect(page.locator(".etapas li").filter(has_text="Auditor IA")).to_contain_text("desactivado")

    # termina bien: la página carga esa ejecución y lleva a Inicio
    _acabar(v, v.informe.model_copy(update={"hallazgos": [v.hallazgo]}))
    expect(page.get_by_role("main").get_by_role("heading", level=1), "Al terminar no se ve Inicio con la ejecución nueva") \
        .to_have_text("Queda 1 aviso por revisar")
    expect(page.get_by_role("navigation", name="Secciones").get_by_role("button", name="Inicio")).to_have_attribute(
        "aria-current", "page")
    assert v.analisis.carpeta == p.carpeta and p.carpeta.parent == v.ejecuciones / lote  # su propia carpeta
    assert v.errores == [], f"Errores de JavaScript al auditar: {v.errores}"


def test_cancelar_desde_la_pagina(veld_lotes, tmp_path):
    v, page = veld_lotes, veld_lotes.page
    lote = _hasta_la_criba(v, tmp_path)
    page.get_by_role("button", name="Auditar 2 documentos", exact=True).click()
    expect(page.get_by_role("heading", level=1, name="Auditando 2 documentos")).to_be_visible()
    page.get_by_role("button", name="Cancelar", exact=True).click()
    expect(page.get_by_role("heading", level=1, name="Auditoría cancelada")).to_be_visible()
    expect(page.get_by_role("alert").filter(has_text="Cancelada desde Veld")).to_be_visible()
    log = page.get_by_label("Últimas líneas del registro")
    expect(log).to_contain_text("2 PDF encontrados")
    assert str(Path.home()) not in log.inner_text(), "El registro enseña rutas de la máquina"
    carpeta = v.lanzador.procesos[-1].carpeta
    assert carpeta.parent == v.ejecuciones / lote
    progreso = json.loads((carpeta / "progreso.json").read_text(encoding="utf-8"))
    assert progreso["estado"] == "cancelado", f"progreso.json queda en {progreso['estado']!r}"
    assert v.analisis.carpeta == v.carpeta, "Tras cancelar, el servidor ya no sirve la carpeta de antes"
    page.get_by_role("button", name="Volver a la criba").click()
    expect(_casilla(page, "Doc_001_SRS-SEC-ABC_espec.pdf"), "Volver a la criba no conserva lo marcado").to_be_checked()
    assert v.errores == [], f"Errores de JavaScript al cancelar: {v.errores}"


def _claves_locales(page):
    return page.evaluate("Object.fromEntries(Object.keys(localStorage).filter((k) => k.startsWith('veld:decisiones:'))"
                         ".map((k) => [k, JSON.parse(localStorage.getItem(k))]))")


def test_las_decisiones_de_una_ejecucion_no_pasan_a_otra(veld_lotes, tmp_path):
    """Misma clave documento | ubicación | tipo y mismo sha256_documento en las dos ejecuciones (el mismo informe):
    lo aprobado en la primera no se ve en la segunda ni llega a su revision.json."""
    v, page = veld_lotes, veld_lotes.page
    abrir(v)
    page.locator("#revisor").fill(REVISOR)
    decidir(v, "Aprobar")
    antes = _claves_locales(page)
    assert list(antes) and all(k.startswith("veld:decisiones:salidas:") for k in antes), f"Claves locales: {list(antes)}"
    assert v.clave in next(iter(antes.values()))

    lote = _hasta_la_criba(v, tmp_path)
    page.get_by_role("button", name="Auditar 2 documentos", exact=True).click()
    expect(page.get_by_role("heading", level=1, name="Auditando 2 documentos")).to_be_visible()
    _acabar(v, v.informe)
    expect(page.get_by_role("main").get_by_role("heading", level=1)).to_have_text("Quedan 6 avisos por revisar")
    _nav(page, "Avisos")
    page.get_by_role("group", name="Estado").get_by_role("button", name="Todos", exact=True).click()
    expect(aviso(v), "La decisión de la otra ejecución se ve en esta").to_have_accessible_name(re.compile("Por revisar"))
    page.locator("#menu > summary").click()  # en Avisos, la entrega está en el menú «Exportar» de la barra superior
    page.get_by_role("button", name=re.compile(r"^Generar entrega revisada")).first.click()
    dialogo = page.get_by_role("dialog")
    expect(dialogo.get_by_role("button", name="Generar entrega")).to_be_visible()
    expect(dialogo, "La entrega pide enviar decisiones de la otra ejecución").not_to_contain_text("solo en este navegador")
    page.keyboard.press("Escape")
    nueva = v.lanzador.procesos[-1].carpeta
    assert nueva.parent == v.ejecuciones / lote
    assert not (nueva / ARCHIVO).exists(), "La ejecución nueva tiene un revision.json que no ha hecho nadie"
    despues = _claves_locales(page)
    assert despues == antes, f"Las decisiones del navegador han cambiado: {despues}"
    assert v.errores == [], f"Errores de JavaScript: {v.errores}"


def test_las_decisiones_antiguas_quedan_en_su_ejecucion(veld):
    """Las guardadas antes de separarlas por ejecución (bajo sha256_documento): la que también está en el revision.json
    servido pasa a esta ejecución; la que no, se queda donde estaba y no se enseña."""
    from src.informe.revision import decidir as decidir_py, guardar

    v, page = veld, veld.page
    indice = indexar(v.informe.requisitos)
    otro = next(h for h in v.informe.hallazgos if h.veredicto == "No cumple" and h.id != v.hallazgo.id
                and sum(x.justificacion == h.justificacion for x in v.informe.hallazgos) == 1)
    d = decidir_py(v.hallazgo, indice, "aprobado", REVISOR, "")
    guardar(v.carpeta, v.clave, d)  # la que la página mandó al servidor en esta ejecución
    viejas = {v.clave: {**d.model_dump(mode="json", exclude_none=True)},
              clave(otro, indice): {"documento": otro.documento, "ubicacion": "x", "tipo": otro.tipo, "estado": "rechazado",
                                    "revisor": REVISOR, "fecha": d.fecha, "correccion": {}}}  # nunca llegó a este servidor
    k = f"veld:decisiones:{v.informe.sha256_documento}"
    page.add_init_script(f"try {{ if (location.protocol === 'http:' && !sessionStorage.getItem('sembrado')) {{"
                         f"sessionStorage.setItem('sembrado', '1'); localStorage.setItem({json.dumps(k)}, "
                         f"{json.dumps(json.dumps(viejas))}); }} }} catch (e) {{}}")
    abrir(v)
    expect(page.get_by_role("button", name=otro.justificacion), "Se enseña una decisión antigua de otra ejecución") \
        .to_have_accessible_name(re.compile("Por revisar"))
    expect(aviso(v)).to_have_accessible_name(re.compile("Aprobado"))
    locales = _claves_locales(page)
    nueva = next(x for x in locales if x.startswith("veld:decisiones:salidas:"))
    assert list(locales[nueva]) == [v.clave], f"La ejecución adopta {list(locales[nueva])}"
    assert list(locales[k]) == [clave(otro, indice)], f"Lo antiguo que no es de aquí ha cambiado: {locales[k]}"
    assert v.errores == [], f"Errores de JavaScript: {v.errores}"


def test_una_pestana_con_la_ejecucion_vieja_avisa_y_no_escribe(veld_lotes, tmp_path):
    """Otra pestaña ha auditado y el servidor sirve ya otra ejecución (con el mismo H-xxx y documento): aprobar en
    esta da 409, la página lo avisa con un botón para recargar y la ejecución nueva no recibe la decisión."""
    v, page = veld_lotes, veld_lotes.page
    abrir(v)
    page.locator("#revisor").fill(REVISOR)
    nueva = v.ejecuciones / "20261128-120000-aaaaaa" / "20261128-120001-bbbbbb"
    shutil.copytree(v.carpeta, nueva)
    otra = v.informe.model_copy(update={"hallazgos": [h.model_copy(update={"justificacion": h.justificacion + " (otra)"})
                                                      for h in v.informe.hallazgos]})
    (nueva / "informe.json").write_text(otra.model_dump_json(), encoding="utf-8")
    v.analisis.carpeta = nueva  # lo que hace _vigilar al acabar bien la de la otra pestaña
    aviso(v).click()
    with page.expect_response(lambda r: r.url.endswith("/api/revision") and r.request.method == "POST") as r:
        page.get_by_role("button", name=re.compile(r"^Aprobar\b")).click()
    assert r.value.status == 409, f"POST /api/revision respondió {r.value.status}: {r.value.text()}"
    alerta = page.locator("#cambiada")
    expect(alerta, "La página no avisa de que la ejecución ha cambiado").to_contain_text("La ejecución ha cambiado")
    assert not (nueva / ARCHIVO).exists(), "La decisión de la pestaña vieja ha llegado a la ejecución nueva"
    alerta.get_by_role("button", name="Recargar").click()
    expect(page.get_by_role("main").get_by_role("heading", level=1)).to_be_visible()
    expect(page.locator("#cambiada"), "Tras recargar sigue el aviso").to_have_count(0)
    expect(page.locator("main")).not_to_contain_text("La ejecución ha cambiado")
    errores = [e for e in v.errores if not ("status of 409" in e and e.endswith("/api/revision)"))]  # el 409 esperado
    assert errores == [], f"Errores de JavaScript: {errores}"


def test_la_pagina_rechaza_las_mismas_rutas_que_el_servidor(veld):
    """`motivoRuta` (web/index.html) frente a `limpiar_ruta` (web/analisis.py), caso por caso."""
    from tests.test_web_analisis import RUTAS_NUEVAS_MALAS
    from web.analisis import ErrorAnalisis, limpiar_ruta

    casos = [*RUTAS_NUEVAS_MALAS, "../x.pdf", "a/./x.pdf", "C:/x.pdf", "x.pdf:flujo", "nul.pdf", "a /x.pdf", "a./x.pdf",
             ".oculto/x.pdf", "__MACOSX/x.pdf", "x.txt", "01_politicas\\sub/Doc 1.PDF", "consola.pdf", "com10.pdf",
             "árbol/ñandú.pdf", "a//b.pdf", "Doc_001_SRS-SEC-ABC_espec.pdf"]
    page = veld.page
    page.goto(veld.url)
    expect(page.get_by_role("main").get_by_role("heading", level=1)).to_be_visible()
    js = page.evaluate("(casos) => casos.map((c) => motivoRuta(c))", casos)
    aceptadas = [c for c, m in zip(casos, js) if c in RUTAS_NUEVAS_MALAS and m is None]
    assert not aceptadas, f"La página acepta rutas que Windows no admite: {aceptadas}"
    for caso, motivo in zip(casos, js):
        try:
            limpiar_ruta(caso)
            servidor = None
        except ErrorAnalisis as e:
            servidor = str(e)
        assert motivo == servidor, f"{caso!r}: la página dice {motivo!r} y el servidor {servidor!r}"


def test_sin_servidor_la_vista_dice_como_arrancarlo(veld):
    page = veld.page
    page.goto(veld.url + "?demo&vista=auditar")
    expect(page.get_by_role("heading", level=1, name="Nueva auditoría")).to_be_visible()
    expect(page.get_by_role("main")).to_contain_text("python -m web.servidor")
    expect(page.locator("#in-carpeta")).to_have_count(0)
    assert veld.errores == [], f"Errores de JavaScript: {veld.errores}"


def test_el_boton_de_tema_cambia_entre_sistema_claro_y_oscuro_y_lo_recuerda(veld):
    page = veld.page
    page.emulate_media(color_scheme="light")
    page.goto(veld.url)
    raiz, fondo = page.locator("html"), page.locator("body")
    boton = page.get_by_role("button", name=re.compile(r"^Tema: "))
    expect(boton, "Sin elegir nada, el tema debe ser el del sistema").to_have_accessible_name(re.compile(r"^Tema: sistema"))
    expect(raiz, "Con el sistema en claro, la página no sale clara").to_have_attribute("data-theme", "light")
    boton.click()
    expect(boton).to_have_accessible_name(re.compile(r"^Tema: claro"))
    expect(raiz).to_have_attribute("data-theme", "light")
    boton.click()
    expect(boton).to_have_accessible_name(re.compile(r"^Tema: oscuro"))
    expect(raiz, "Con el tema oscuro elegido, la página no se oscurece").to_have_attribute("data-theme", "dark")
    expect(fondo, "El tema oscuro no cambia el fondo").to_have_css("background-color", "rgb(9, 9, 11)")
    page.reload()
    expect(raiz, "El tema elegido no se recuerda al recargar").to_have_attribute("data-theme", "dark")
    boton.click()
    expect(boton).to_have_accessible_name(re.compile(r"^Tema: sistema"))
    expect(raiz, "De vuelta en «sistema», la página no vuelve al tema del sistema").to_have_attribute("data-theme", "light")
    page.emulate_media(color_scheme="dark")
    expect(raiz, "En «sistema», la página no sigue al sistema cuando cambia a oscuro").to_have_attribute("data-theme", "dark")
    expect(fondo).to_have_css("background-color", "rgb(9, 9, 11)")
    assert veld.errores == [], f"Errores de JavaScript al cambiar de tema: {veld.errores}"


def test_eslogan_en_la_cabecera_al_pasar_el_raton_y_tarjetas_de_inicio_plegables(veld):
    page = veld.page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(veld.url)
    main = page.get_by_role("main")
    expect(main.get_by_role("heading", level=1), "Inicio no dice cuántos avisos quedan por revisar").to_have_text(
        re.compile(r"^(Quedan [\d.]+ avisos por revisar|Queda 1 aviso por revisar|Todo revisado|Ningún aviso)$"))
    lema, secciones = page.locator("#lema"), page.get_by_role("navigation", name="Secciones")
    expect(lema).to_have_text("Veld coteja cada documento. El auditor, por fin, audita.")
    page.mouse.move(700, 600)
    expect(lema, "El eslogan se ve sin pasar el ratón por la cabecera").to_have_css("opacity", "0")
    x0 = secciones.bounding_box()["x"]
    page.get_by_role("banner").hover(position={"x": 30, "y": 20})
    expect(lema, "Al pasar el ratón por la cabecera no aparece el eslogan").to_have_css("opacity", "1")
    try:  # la transición dura menos de medio segundo; se espera a que las secciones se hayan movido
        page.wait_for_function("x => document.querySelector('nav.nav').getBoundingClientRect().x > x + 100", arg=x0, timeout=3000)
    except ErrorPlaywright:
        pytest.fail(f"Al aparecer el eslogan, las secciones no se desplazan hacia el centro (x={x0} → "
                    f"{secciones.bounding_box()['x']})", pytrace=False)
    cabecera = main.get_by_role("button", name=re.compile(r"^Qué ha encontrado"))
    filas = main.get_by_role("button", name=re.compile(r"^Ver \d+ avisos? de tipo "))
    expect(cabecera).to_have_attribute("aria-expanded", "true")
    expect(filas.first, "La tarjeta «Qué ha encontrado» no enseña los tipos").to_be_visible()
    cabecera.click()
    expect(cabecera, "Al pulsar la cabecera, la tarjeta no se pliega").to_have_attribute("aria-expanded", "false")
    expect(filas.first, "Plegada, la tarjeta sigue enseñando su contenido").to_be_hidden()
    page.reload()
    expect(cabecera, "La tarjeta plegada no se recuerda al recargar").to_have_attribute("aria-expanded", "false")
    expect(filas.first).to_be_hidden()
    cabecera.click()
    expect(cabecera).to_have_attribute("aria-expanded", "true")
    expect(filas.first, "Al desplegarla, la tarjeta no vuelve a enseñar su contenido").to_be_visible()
    assert veld.errores == [], f"Errores de JavaScript al plegar las tarjetas: {veld.errores}"


def test_columnas_de_avisos_plegables_y_logo_a_inicio(veld):
    page = veld.page
    page.set_viewport_size({"width": 1440, "height": 900})
    abrir(veld)
    plegar = page.get_by_role("button", name="Plegar la lista de avisos")
    desplegar = page.get_by_role("button", name="Desplegar la lista de avisos")
    expect(desplegar, "Con la lista abierta no debería verse el botón para desplegarla").to_be_hidden()
    plegar.click()
    expect(desplegar, "Al plegar la lista no aparece el raíl para volver a abrirla").to_be_visible()
    expect(page.get_by_role("searchbox"), "Plegada, la lista sigue enseñando la búsqueda").to_be_hidden()
    page.reload()
    page.get_by_role("navigation", name="Secciones").get_by_role("button", name=re.compile(r"^Avisos")).click()
    expect(desplegar, "La lista plegada no se recuerda al recargar").to_be_visible()
    desplegar.click()
    expect(page.get_by_role("searchbox"), "Al desplegar la lista no vuelve la búsqueda").to_be_visible()
    page.get_by_role("button", name="Veld: ir a Inicio").click()
    expect(page.get_by_role("navigation", name="Secciones").get_by_role("button", name="Inicio"),
           "El logotipo no lleva a Inicio").to_have_attribute("aria-current", "page")
    assert veld.errores == [], f"Errores de JavaScript al plegar columnas o pulsar el logotipo: {veld.errores}"
