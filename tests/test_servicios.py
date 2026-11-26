"""Servicios de Azure al empezar: configuración y conexión, sin escribir ningún valor · puesto 5.

Sin red: las sondas y los clientes son de mentira.
"""

from types import SimpleNamespace

import pytest

import src.config as config
import src.grafo as grafo
import src.informe as informe
from src import servicios

SECRETO = "valor-que-no-debe-salir-123"


class ErrorHttp(Exception):
    def __init__(self, estado: int, texto: str = ""):
        super().__init__(texto)
        self.status_code = estado


def configurar(monkeypatch, sin=()):
    """Todas las variables con un valor reconocible, menos las de `sin`."""
    for variables in servicios.VARIABLES.values():
        for v in variables:
            monkeypatch.setenv(v, f"{SECRETO}-{v}")
    for v in sin:
        monkeypatch.delenv(v)


def bien():
    return None


def test_dice_que_falta_y_si_conecta_sin_escribir_ningun_valor(monkeypatch):
    configurar(monkeypatch, sin=["AZURE_DOCINTEL_KEY"])
    lineas = []

    def clave_rechazada():
        raise ErrorHttp(401, f"Access denied: {SECRETO}")

    def ocr():
        raise AssertionError("un servicio sin configurar no se prueba")

    res = servicios.informar(lineas.append, {"chat": bien, "visión": clave_rechazada, "OCR": ocr})

    assert res == {"chat": True, "visión": False, "OCR": None}
    assert lineas[0] == ("Servicios de Azure: chat configurado · visión configurado · "
                         "OCR SIN CONFIGURAR (falta AZURE_DOCINTEL_KEY)")
    assert lineas[1].startswith("  chat: conecta (")
    assert lineas[2] == "  visión: NO CONECTA: 401, clave o permisos"
    assert "Revisa .env" in lineas[-1]
    assert SECRETO not in "\n".join(lineas)


def test_todo_bien_no_pide_revisar_el_env(monkeypatch):
    configurar(monkeypatch)
    lineas = []
    assert servicios.informar(lineas.append, dict.fromkeys(servicios.VARIABLES, bien)) == dict.fromkeys(
        servicios.VARIABLES, True)
    assert len(lineas) == 4 and not any("Revisa" in linea for linea in lineas)


@pytest.mark.parametrize("error, conecta, texto", [
    (ErrorHttp(403), False, "403, clave o permisos"),
    (ErrorHttp(404), False, "404, dirección del recurso"),
    (ErrorHttp(400), False, "400 (ErrorHttp)"),
    (ErrorHttp(429), True, "límite de peticiones (429)"),
    (type("APITimeoutError", (Exception,), {})(SECRETO), False, "no responde en"),
    (type("APIConnectionError", (Exception,), {})(SECRETO), False, "no llega al recurso"),
    (type("ServiceRequestError", (Exception,), {})(SECRETO), False, "no llega al recurso"),
    (ValueError(SECRETO), False, "ValueError"),
])
def test_explica_por_que_no_conecta_sin_el_texto_del_error(error, conecta, texto):
    def sonda():
        raise error

    ok, linea = servicios.comprobar(sonda)
    assert ok is conecta and texto in linea and SECRETO not in linea


def test_las_sondas_no_fuerzan_parametros_y_la_de_vision_lleva_imagen(monkeypatch):
    """Sin temperature ni límite de tokens (hay modelos que solo admiten los de por defecto) y sin reintentos."""
    configurar(monkeypatch)
    llamadas, opciones = [], []

    class Llm:
        def with_options(self, **kw):
            opciones.append(kw)
            return self

        chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: llamadas.append(kw)))

    peticiones = []

    class Ocr:
        def send_request(self, peticion, **kw):
            peticiones.append((peticion, kw))
            return SimpleNamespace(raise_for_status=lambda: None)

    monkeypatch.setattr(config, "cliente_llm", Llm)
    monkeypatch.setattr(config, "cliente_ocr", Ocr)
    servicios.probar_chat()
    servicios.probar_vision()
    servicios.probar_ocr()

    assert [c["model"] for c in llamadas] == [f"{SECRETO}-AZURE_OPENAI_DEPLOYMENT_CHAT",
                                              f"{SECRETO}-AZURE_OPENAI_DEPLOYMENT_VISION"]
    assert all(set(c) == {"model", "messages"} for c in llamadas)
    assert any(p.get("type") == "image_url" for p in llamadas[1]["messages"][0]["content"])
    assert opciones == [{"timeout": servicios.ESPERA, "max_retries": 0}] * 2
    peticion, kw = peticiones[0]
    assert peticion.method == "GET" and peticion.url == f"/info?api-version={servicios.VERSION_OCR}"
    assert kw["retry_total"] == 0


def test_la_cli_lo_escribe_al_empezar_y_en_demo_no_llama_a_azure(tmp_path, monkeypatch, capsys):
    llamadas = []
    monkeypatch.setattr(servicios, "informar", lambda *a, **kw: llamadas.append(1) or {})
    monkeypatch.setattr(informe, "SALIDAS", tmp_path / "salidas")

    assert grafo.main([str(tmp_path / "no-existe")]) == 1  # se comprueba antes de buscar los PDF
    assert llamadas == [1]

    assert grafo.main(["--demo"]) == 0
    assert llamadas == [1] and "Servicios de Azure: no se usan (modo demo)" in capsys.readouterr().out


def test_si_la_comprobacion_falla_la_cli_sigue(tmp_path, monkeypatch, capsys):
    def rota(*args, **kw):
        raise RuntimeError(SECRETO)

    monkeypatch.setattr(servicios, "informar", rota)
    assert grafo.main([str(tmp_path / "no-existe")]) == 1  # 1 por los PDF que faltan, no por la comprobación
    salida = capsys.readouterr()
    assert "no se han podido comprobar (RuntimeError)" in salida.out and "No existe" in salida.err
    assert SECRETO not in salida.out + salida.err
