"""Veld en un navegador de verdad (Playwright) · puesto 4. Se salta si Playwright no está instalado.

Servidor real en un hilo sobre una copia de fixtures/veld/salida_demo; nunca toca salidas/.
Navegador: Chromium de Playwright por defecto; VELD_NAVEGADOR=msedge (o chrome) usa el canal instalado en el equipo,
VELD_NAVEGADOR=firefox o webkit, esos motores. Se espera a elementos concretos, nunca a «networkidle».
"""

import json
import os
import shutil
import threading
from http.server import ThreadingHTTPServer

import pytest

pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright  # noqa: E402

from src.config import FIXTURES  # noqa: E402
from src.esquemas import InformeAuditoria  # noqa: E402
from src.informe import indexar  # noqa: E402
from src.informe.revision import ARCHIVO, clave  # noqa: E402
from web.servidor import crear_manejador  # noqa: E402

DEMO = FIXTURES / "veld" / "salida_demo"
ESPERA = 15_000  # ms


def _lanzar(p):
    nombre = os.environ.get("VELD_NAVEGADOR", "").strip().lower()
    if nombre in ("firefox", "webkit"):
        return getattr(p, nombre).launch()
    return p.chromium.launch(channel=nombre) if nombre and nombre != "chromium" else p.chromium.launch()


@pytest.fixture(scope="module")
def navegador():
    with sync_playwright() as p:
        b = _lanzar(p)
        yield b
        b.close()


@pytest.fixture
def veld(tmp_path):
    """(url, carpeta): servidor en un puerto libre de 127.0.0.1 sobre una copia de la salida de demo."""
    carpeta = tmp_path / "salidas"
    shutil.copytree(DEMO, carpeta)
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(carpeta))
    servidor.RequestHandlerClass.log_message = lambda *a: None
    hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
    hilo.start()
    yield f"http://127.0.0.1:{servidor.server_address[1]}", carpeta
    servidor.shutdown()
    servidor.server_close()
    hilo.join(5)


@pytest.fixture
def pagina(navegador):
    """Página nueva (localStorage vacío) que apunta los errores de JavaScript y los console.error."""
    contexto = navegador.new_context()
    page = contexto.new_page()
    page.set_default_timeout(ESPERA)
    page.errores = []
    page.on("pageerror", lambda e: page.errores.append(f"pageerror: {e}"))

    def consola(m):
        # revision.json da 404 mientras no hay decisiones y la página usa {}: es lo esperado, no un error
        if m.type == "error" and not (m.text.startswith("Failed to load resource")
                                       and m.location.get("url", "").endswith(f"/salidas/{ARCHIVO}")):
            page.errores.append(f"console: {m.text} ({m.location.get('url', '')})")
    page.on("console", consola)
    yield page
    contexto.close()


def _aviso(carpeta):
    """(índice en la lista, clave en revision.json) del primer hallazgo que no es «Cumple»."""
    informe = InformeAuditoria.model_validate_json((carpeta / "informe.json").read_bytes())
    i, h = next((i, h) for i, h in enumerate(informe.hallazgos) if h.veredicto.value != "Cumple")
    return i, clave(h, indexar(informe.requisitos))


def _decisiones(carpeta) -> dict:
    ruta = carpeta / ARCHIVO
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.is_file() else {}


def _abrir_aviso(page, i):
    """Vista Avisos, filtro «Todos» y el aviso i seleccionado (el detalle enseña Aprobar o Deshacer)."""
    page.locator('.nav [data-view="avisos"]').click()
    page.locator('[data-est="todos"]').click()
    page.locator(f'#items .item[data-i="{i}"]').click()
    page.locator(f'#items .item[data-i="{i}"][aria-current="true"]').wait_for()


def _enviar(page, boton):
    """Pulsa el botón y espera la respuesta del POST /api/revision; devuelve su JSON."""
    with page.expect_response(lambda r: r.url.endswith("/api/revision") and r.request.method == "POST") as r:
        page.locator(boton).click()
    assert r.value.ok, r.value.text()
    return r.value.json()


def test_la_pagina_carga_sin_errores_de_javascript(veld, pagina):
    url, carpeta = veld
    pagina.goto(url + "/")
    pagina.locator("#npend:not(:empty)").wait_for()  # contador de pendientes: el informe ya está pintado
    assert pagina.locator("#demo-note").is_hidden()  # datos del servidor, no la demo incrustada
    i, _ = _aviso(carpeta)
    _abrir_aviso(pagina, i)
    pagina.locator("#aprobar").wait_for()
    pagina.locator('.nav [data-view="cobertura"]').click()
    pagina.locator('.nav [data-view="cobertura"][aria-current="page"]').wait_for()
    assert pagina.errores == []


def test_aprobar_con_revisor_lo_guarda_en_revision_json(veld, pagina):
    url, carpeta = veld
    pagina.goto(url + "/")
    i, k = _aviso(carpeta)
    pagina.locator("#revisor").fill("Revisora de prueba")
    _abrir_aviso(pagina, i)
    respuesta = _enviar(pagina, "#aprobar")
    assert respuesta["clave"] == k
    d = _decisiones(carpeta)[k]
    assert d["estado"] == "aprobado" and d["revisor"] == "Revisora de prueba"
    assert pagina.errores == []


def test_deshacer_quita_la_decision(veld, pagina):
    url, carpeta = veld
    pagina.goto(url + "/")
    i, k = _aviso(carpeta)
    pagina.locator("#revisor").fill("Revisora de prueba")
    _abrir_aviso(pagina, i)
    _enviar(pagina, "#aprobar")
    assert k in _decisiones(carpeta)
    _abrir_aviso(pagina, i)  # tras aprobar, la selección salta al siguiente pendiente
    assert _enviar(pagina, "#deshacer") == {"clave": k, "estado": "pendiente"}
    assert k not in _decisiones(carpeta)
    pagina.locator(f'#items .item[data-i="{i}"]').click()
    pagina.locator("#aprobar").wait_for()  # vuelve a estar por revisar
    assert pagina.errores == []
