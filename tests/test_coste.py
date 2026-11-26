"""Coste de Azure: recuento de tokens y euros, sin red."""

from collections import Counter
from types import SimpleNamespace

from evaluacion import coste


def respuesta(entrada, salida, cacheada=0, razonamiento=0):
    return SimpleNamespace(usage=SimpleNamespace(
        prompt_tokens=entrada, completion_tokens=salida,
        prompt_tokens_details=SimpleNamespace(cached_tokens=cacheada),
        completion_tokens_details=SimpleNamespace(reasoning_tokens=razonamiento)))


def test_apunta_tokens_por_pieza(monkeypatch):
    monkeypatch.setattr(coste, "uso", coste.defaultdict(Counter))
    coste.apuntar("auditor", respuesta(1000, 100, cacheada=800, razonamiento=40))
    coste.apuntar("auditor", respuesta(500, 50))
    coste.apuntar("figuras", SimpleNamespace(usage=None))  # sin usage: cuenta la llamada, no inventa tokens
    coste.apuntar_ocr(4)
    assert coste.uso["auditor"] == Counter(llamadas=2, entrada=1500, salida=150, cacheada=800, razonamiento=40)
    assert coste.uso["figuras"]["llamadas"] == 1 and coste.uso["figuras"]["entrada"] == 0
    assert coste.uso["ocr"] == Counter(llamadas=1, paginas=4)


def test_quien_es_el_modulo_de_src_que_llama():
    espacio = {"__name__": "src.agentes.auditor", "coste": coste}
    exec("def llamar():\n    return envoltura()\ndef envoltura():\n    return coste.quien()", espacio)
    assert espacio["llamar"]() == "auditor"


def test_euros_con_cacheados_y_ocr():
    datos = {"auditor": Counter(entrada=2_000_000, cacheada=1_000_000, salida=100_000), "ocr": Counter(paginas=500)}
    precios = {"entrada": 1.0, "cacheada": 0.25, "salida": 4.0, "ocr": 10.0}
    # 1 M sin cachear · 1 € + 1 M cacheados · 0,25 € + 0,1 M salida · 4 € + 500 páginas · 10 €/1000
    assert coste.euros(datos, precios) == 1.0 + 0.25 + 0.4 + 5.0
    assert coste.euros(datos, {**precios, "salida": None}) is None  # sin precios, no se inventan euros
    assert coste.euros(datos, {**precios, "ocr": None}) is None
