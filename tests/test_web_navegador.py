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
    carpeta = tmp_path / "salidas"
    shutil.copytree(FIXTURES / "veld" / "salida_demo", carpeta)
    informe = InformeAuditoria.model_validate_json((carpeta / "informe.json").read_bytes())
    indice = indexar(informe.requisitos)
    h = next(x for x in informe.hallazgos if x.veredicto != Veredicto.CUMPLE)
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(carpeta))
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
                                  clave=clave(h, indice))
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
