"""Veld en un navegador de verdad (Playwright) · puesto 4. Se salta si Playwright no está instalado.

Cada test tiene su propia copia de fixtures/veld/salida_demo, su servidor y su navegador: no tocan datos/ ni salidas/
y no dependen del orden. Navegador: Chromium de Playwright por defecto; VELD_NAVEGADOR=msedge (o chrome) usa el canal
instalado en el equipo, y VELD_NAVEGADOR=firefox o webkit, esos motores.
Selectores por rol y nombre accesible o por id; se espera a elementos concretos, nunca a «networkidle» ni con sleep.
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
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from src.config import FIXTURES  # noqa: E402
from src.esquemas import InformeAuditoria, Veredicto  # noqa: E402
from src.informe import donde, indexar  # noqa: E402
from src.informe.revision import ARCHIVO, clave  # noqa: E402
from web.servidor import crear_manejador  # noqa: E402

REVISOR = "Revisora de prueba"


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
            navegador = motor.launch(channel=None if nombre in ("chromium", "firefox", "webkit") else nombre)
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
    expect(page.get_by_role("button", name=v.justificacion), "El aviso no sale en la lista de avisos").to_be_visible()


def decidir(v, boton):
    """Selecciona el aviso, pulsa «Aprobar», «Rechazar» o «Deshacer» y espera a que el servidor conteste."""
    page = v.page
    page.get_by_role("button", name=v.justificacion).click()
    expect(page.get_by_role("heading", level=1, name=v.ubicacion, exact=True),
           f"Al pulsar el aviso, el detalle no enseña {v.ubicacion}").to_be_visible()
    with page.expect_response(lambda r: r.url.endswith("/api/revision") and r.request.method == "POST") as r:
        page.get_by_role("button", name=re.compile(rf"^{boton}\b")).click()
    assert r.value.ok, f"Al pulsar {boton}, POST /api/revision respondió {r.value.status}: {r.value.text()}"


def test_la_pagina_carga_sin_errores_de_javascript(veld):
    page = veld.page
    abrir(veld)
    page.get_by_role("button", name=veld.justificacion).click()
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
    expect(page.get_by_role("button", name=veld.justificacion),
           "En la lista, el aviso no aparece como Aprobado").to_have_accessible_name(re.compile("Aprobado"))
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
    expect(page.get_by_role("button", name=veld.justificacion),
           "En la lista, el aviso no vuelve a Por revisar").to_have_accessible_name(re.compile("Por revisar"))
    expect(page.get_by_role("button", name=re.compile(r"^Aprobar\b")),
           "Tras deshacer, el detalle no vuelve a ofrecer Aprobar").to_be_visible()
    assert veld.errores == [], f"Errores de JavaScript al deshacer: {veld.errores}"
