"""Ayuda de Veld (web/ayuda.py y POST /api/ayuda) y semáforo de salud en la página. Sin red: el LLM es un doble."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from src.esquemas import Cita, Clausula, Hallazgo, InformeAuditoria, Requisito
from web.ayuda import Asistente, AyudaNoDisponible, RespuestaCorregir, RespuestaExplicar, componer, prueba, sin_fuente
from web.servidor import PAGINA, crear_manejador

TEXTO = "Los registros se conservarán durante 2 años."
REQ = [Requisito(id="R-1", texto=TEXTO, documento="DOC-A", ubicacion="R-1 (§4)"),
       Requisito(id="R-2", texto="Otro texto que el LLM no debe ver.", documento="DOC-A", ubicacion="R-2 (§5)")]
CITA = [Cita(clausula_id="IS.I.OR.245", texto_literal="un periodo mínimo de 5 años", verificada=True),
        Cita(clausula_id="IS.I.OR.200", texto_literal="cita sin comprobar", verificada=False)]
H1 = Hallazgo(id="H-001", tipo="No cumple", requisito_ids=["R-1"], veredicto="No cumple", confianza=0.9, documento="DOC-A",
              justificacion="Conserva 2 años; la norma exige 5.", citas=CITA, texto_resaltado="2 años",
              recomendacion="Ampliar a 5 años.")
H2 = Hallazgo(id="H-002", tipo="No cumple", requisito_ids=["R-2"], veredicto="No cumple", confianza=0.9, documento="DOC-A",
              justificacion="otra", citas=CITA[:1])
INFORME = InformeAuditoria(documento="DOC-A", sha256_documento="x", normativa="n", requisitos=REQ, hallazgos=[H1, H2])


@pytest.fixture(autouse=True)
def sin_normativa_local(monkeypatch, tmp_path):
    """Los tests no dependen de datos/normativa.json: por defecto el Asistente no encuentra normativa."""
    from web import ayuda

    monkeypatch.setattr(ayuda, "RUTA_NORMATIVA", tmp_path / "no-esta" / "normativa.json")


def test_el_prompt_lleva_el_texto_de_los_puntos_del_aviso_y_ninguno_mas(monkeypatch, tmp_path):
    from web import ayuda

    ruta = tmp_path / "normativa.json"
    otras = [Clausula(id="AMC1 IS.I.OR.245", titulo="AMC", texto="Material de apoyo.", tipo="amc", parte="IS.I.OR",
                      fuente="prueba")]
    ruta.write_text(json.dumps([c.model_dump(mode="json") for c in NORMATIVA + otras], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(ayuda, "RUTA_NORMATIVA", ruta)
    vistas = []
    a = Asistente(llamar=lambda modo, p: vistas.append(p) or RespuestaExplicar(texto="ok"))
    a.responder(INFORME, {"id": "H-001", "modo": "explicar"})
    [p] = vistas
    # H-001 no fija cláusula: el punto sale de su cita verificada (la de IS.I.OR.200 está sin verificar y no entra)
    assert p["normativa"] == [{"fuente": "IS.I.OR.245", "titulo": "Conservación",
                               "texto": "Los registros se conservarán un periodo mínimo de 5 años."}]
    texto = json.dumps(p, ensure_ascii=False)
    assert "Otro texto" not in texto and "autoridad competente" not in texto and "Material de apoyo" not in texto
    assert set(p) == {"documento", "ubicacion", "tipo_de_aviso", "que_significa_el_tipo", "texto_requisito",
                      "fragmento_senalado", "justificacion", "citas_comprobadas", "recomendacion", "normativa"}
    h = H2.model_copy(update={"clausula": "IS.I.OR.230", "citas": []})  # la cláusula del aviso también entra
    assert [n["fuente"] for n in prueba(h, INFORME, a.indice)["normativa"]] == ["IS.I.OR.230"]
    assert prueba(H1, INFORME)["normativa"] == []  # sin normativa.json la ayuda sigue, solo con las citas


def test_la_prueba_solo_lleva_la_evidencia_del_aviso():
    p = prueba(H1, INFORME)
    texto = json.dumps(p, ensure_ascii=False)
    assert p["texto_requisito"] == TEXTO and p["fragmento_senalado"] == "2 años"
    assert "Otro texto" not in texto and "otra" not in texto  # nada de otros avisos ni requisitos
    assert [c["fuente"] for c in p["citas_comprobadas"]] == ["IS.I.OR.245"]  # solo citas verificadas


def test_corregir_con_fragmento_literal_es_un_cambio_de_redaccion():
    p = prueba(H1, INFORME)
    r = componer("corregir", RespuestaCorregir(sustituye="2 años", por="5 años"), p)
    assert (r["antes"], r["sustituye"], r["por"], r["sin_fuente"]) == (TEXTO, "2 años", "5 años", [])
    assert r["fuentes"] == ["DOC-A, R-1 (§4)", "IS.I.OR.245"]


def test_corregir_sin_fragmento_literal_pasa_a_accion():
    p = prueba(H1, INFORME)
    r = componer("corregir", RespuestaCorregir(sustituye="algo que no está", por="5 años", accion="Ampliar la conservación."), p)
    assert "antes" not in r and r["accion"] == "Ampliar la conservación."


def test_los_numeros_que_no_salen_en_la_prueba_se_marcan():
    p = prueba(H1, INFORME)
    assert sin_fuente("durante 5 años y revisión cada 12 meses", p) == ["12"]
    assert sin_fuente("en un plazo de [7 días por definir]", p) == []  # lo que va entre corchetes ya es un hueco


NORMATIVA = [
    Clausula(id="IS.I.OR.245", titulo="Conservación", texto="Los registros se conservarán un periodo mínimo de 5 años.",
             tipo="norma", parte="IS.I.OR", fuente="prueba"),
    Clausula(id="IS.I.OR.230", titulo="Notificación", texto="Se notificará a la autoridad competente.", tipo="norma",
             parte="IS.I.OR", fuente="prueba"),
    Clausula(id="IS.D.OR.245", titulo="Otra Part", texto="Los registros se conservarán un periodo mínimo de 5 años.",
             tipo="norma", parte="IS.D.OR", fuente="prueba"),
    Clausula(id="STD-SEC-001 §5", titulo="Registros", texto="Los logs técnicos se conservan 24 meses.", tipo="estandar",
             parte="STD", fuente="prueba"),
]


def test_las_citas_del_modelo_se_verifican_y_las_que_no_se_quitan():
    from web.ayuda import CitaAyuda

    citas = [CitaAyuda(fuente="IS.I.OR.245(a)", texto="un periodo mínimo de 5 años"),  # buena (apartado → punto)
             CitaAyuda(fuente="STD-SEC-001 §5", texto="Los logs técnicos se conservan 24 meses"),  # buena (estándar)
             CitaAyuda(fuente="IS.I.OR.230", texto="en un plazo de 72 horas"),  # inventada: no está en la cláusula
             CitaAyuda(fuente="IS.I.OR.299", texto="un periodo mínimo de 5 años"),  # cláusula que no existe
             CitaAyuda(fuente="IS.D.OR.245", texto="un periodo mínimo de 5 años")]  # literal, pero de otra Part
    a = Asistente(llamar=lambda modo, p: RespuestaExplicar(texto="Hay que guardar 5 años.", citas=citas),
                  clausulas=NORMATIVA)
    r = a.responder(INFORME, {"id": "H-001", "modo": "explicar"})
    assert r["fuentes"] == ["DOC-A, R-1 (§4)", "IS.I.OR.245", "STD-SEC-001 §5"]
    assert set(r) == {"modo", "fuentes", "texto"}  # las citas no salen a la página: misma forma del contrato v1
    sin_indice = Asistente(llamar=lambda modo, p: RespuestaExplicar(texto="x", citas=citas[1:2]))
    assert sin_indice.responder(INFORME, {"id": "H-001", "modo": "explicar"})["fuentes"] == ["DOC-A, R-1 (§4)", "IS.I.OR.245"]


def test_el_asistente_recuerda_la_respuesta_y_valida_el_aviso():
    llamadas = []

    def doble(modo, p):
        llamadas.append(modo)
        return RespuestaExplicar(texto="Se guardan 2 años y la norma pide 5.")

    a = Asistente(llamar=doble)
    r1 = a.responder(INFORME, {"id": "H-001", "modo": "explicar", "documento": "DOC-A"})
    r2 = a.responder(INFORME, {"id": "H-001", "modo": "explicar"})
    assert r1 == r2 and r1["texto"].startswith("Se guardan") and llamadas == ["explicar"]
    with pytest.raises(LookupError):
        a.responder(INFORME, {"id": "H-001", "modo": "explicar", "documento": "OTRO"})
    with pytest.raises(ValueError):
        a.responder(INFORME, {"id": "H-001", "modo": "traducir"})


def test_si_el_aviso_cambia_con_el_mismo_id_se_vuelve_a_preguntar(monkeypatch):
    import time

    from web import ayuda

    llamadas = []

    def doble(modo, p):
        time.sleep(0.05)  # lo bastante para que las dos peticiones a la vez se solapen
        llamadas.append(p["justificacion"])
        return RespuestaExplicar(texto=p["justificacion"])

    a = Asistente(llamar=doble)
    hilos = [threading.Thread(target=a.responder, args=(INFORME, {"id": "H-001", "modo": "explicar"})) for _ in range(2)]
    [t.start() for t in hilos]
    [t.join() for t in hilos]
    assert len(llamadas) == 1  # dos clics a la vez: una sola llamada
    # otra ejecución del grafo: mismo id y mismo sha256 de los PDF, pero otro hallazgo detrás
    nuevo = INFORME.model_copy(update={"hallazgos": [H1.model_copy(update={"justificacion": "Ahora dice otra cosa."}), H2]})
    assert a.responder(nuevo, {"id": "H-001", "modo": "explicar"})["texto"] == "Ahora dice otra cosa."
    assert a.responder(INFORME, {"id": "H-001", "modo": "explicar"})["texto"] == H1.justificacion  # la vieja, recordada
    assert len(llamadas) == 2
    monkeypatch.setattr(ayuda, "MAX_MEMORIA", 1)  # memoria con límite: se olvida la más antigua
    a.responder(INFORME, {"id": "H-002", "modo": "explicar"})
    assert len(a._memoria) == 1 and len(llamadas) == 3


# ---------------------------------------------------------------- Servidor


@pytest.fixture
def servidor(tmp_path):
    def arrancar(asistente):
        (tmp_path / "informe.json").write_text(INFORME.model_dump_json(), encoding="utf-8")
        s = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(tmp_path, asistente))
        s.RequestHandlerClass.log_message = lambda *a: None
        threading.Thread(target=s.serve_forever, daemon=True).start()
        arrancados.append(s)
        return f"http://127.0.0.1:{s.server_address[1]}"

    arrancados = []
    yield arrancar
    for s in arrancados:
        s.shutdown()
        s.server_close()


def _post(url, cuerpo):
    from tests.test_web import con_ejecucion

    cuerpo = con_ejecucion(url, "/api/ayuda", cuerpo)
    req = urllib.request.Request(url + "/api/ayuda", data=json.dumps(cuerpo).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _estado(url):
    with urllib.request.urlopen(url + "/api/estado") as r:
        return json.loads(r.read())


def test_sin_asistente_no_hay_ruta_de_ayuda(servidor):
    url = servidor(None)
    assert _estado(url)["asistente"] is False
    assert _post(url, {"id": "H-001", "modo": "explicar"})[0] == 404


def test_con_asistente_responde_y_un_fallo_de_azure_da_503(servidor):
    url = servidor(Asistente(llamar=lambda modo, p: RespuestaCorregir(sustituye="2 años", por="5 años")))
    assert _estado(url)["asistente"] is True
    codigo, r = _post(url, {"id": "H-001", "modo": "corregir", "documento": "DOC-A"})
    assert codigo == 200 and r["por"] == "5 años"
    assert _post(url, {"id": "H-999", "modo": "corregir"})[0] == 409

    def falla(modo, p):
        raise AyudaNoDisponible("El asistente no ha podido responder ahora.")

    url = servidor(Asistente(llamar=falla))
    codigo, r = _post(url, {"id": "H-001", "modo": "explicar"})
    assert codigo == 503 and "asistente" in r["error"]


@pytest.mark.parametrize("error", [RuntimeError("caído"), ValueError("Respuesta sin objeto válido"), KeyError("x")])
def test_cualquier_fallo_de_la_ayuda_es_503_con_json_y_la_pagina_sigue(servidor, monkeypatch, error):
    def falla(modo, p):
        raise error

    url = servidor(Asistente(llamar=falla))
    codigo, r = _post(url, {"id": "H-001", "modo": "explicar"})
    assert codigo == 503 and "La revisión sigue funcionando" in r["error"] and type(error).__name__ in r["error"]
    assert _post(url, {"id": "H-001", "modo": "traducir"})[0] == 400  # el modo sigue siendo un 400
    import web.ayuda as ayuda  # un fallo después del LLM (al componer) tampoco corta la conexión
    monkeypatch.setattr(ayuda, "componer", lambda *a: {}["roto"])
    url = servidor(Asistente(llamar=lambda modo, p: RespuestaExplicar(texto="ok")))
    codigo, r = _post(url, {"id": "H-001", "modo": "explicar"})
    assert codigo == 503 and "KeyError" in r["error"]
    assert _estado(url)["asistente"] is True and urllib.request.urlopen(url + "/").status == 200


def test_el_servidor_responde_503_aunque_falle_el_propio_asistente(servidor):
    class Roto:
        def responder(self, informe, cuerpo):
            raise RuntimeError("sk-SECRETO")

    codigo, r = _post(servidor(Roto()), {"id": "H-001", "modo": "explicar"})
    assert codigo == 503 and "RuntimeError" in r["error"] and "SECRETO" not in r["error"]


# ---------------------------------------------------------------- Página


def test_la_pagina_ensena_el_semaforo_de_salud():
    html = PAGINA.read_text(encoding="utf-8")
    assert "S.salud = semaforos(informe.salud" in html and "Cómo se han leído los documentos" in html
    assert 'fetch("api/ayuda"' in html  # la página llama a la ayuda cuando api/estado dice asistente: true


class ClienteFalso:
    """Imita `AzureOpenAI`: lanza los errores de `errores` en orden y después responde `parsed` con su `usage`."""

    def __init__(self, parsed, errores=()):
        from types import SimpleNamespace

        self.parsed, self.errores, self.llamadas, self.vistos, self.opciones = parsed, list(errores), 0, {}, None
        self.chat = SimpleNamespace(completions=self)
        self._ns = SimpleNamespace

    def with_options(self, **kw):
        self.opciones = kw
        return self

    def parse(self, **kw):
        ns = self._ns
        self.llamadas += 1
        self.vistos = kw
        if self.errores:
            raise self.errores.pop(0)
        uso = ns(prompt_tokens=900, completion_tokens=60, prompt_tokens_details=ns(cached_tokens=0),
                 completion_tokens_details=ns(reasoning_tokens=10))
        return ns(choices=[ns(message=ns(parsed=self.parsed, refusal=None))], usage=uso)


@pytest.fixture
def azure(monkeypatch, tmp_path):
    """Instala un `ClienteFalso` en src.config; los costes van a tmp_path y las esperas no esperan."""
    from src import config
    from src.agentes import auditor
    from web import ayuda

    monkeypatch.setattr(ayuda, "RUTA_COSTES", tmp_path / "costes" / "ayuda.jsonl")
    monkeypatch.setattr(auditor, "RUTA_COSTES", tmp_path / "costes" / "auditor.jsonl")
    monkeypatch.setattr(auditor.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "despliegue", lambda tipo: "chat-dep")

    def instalar(parsed, errores=()):
        falso = ClienteFalso(parsed, errores)
        monkeypatch.setattr(config, "cliente_llm", lambda: falso)
        return falso

    return instalar


def test_llamar_llm_pide_salida_estructurada_y_solo_con_la_prueba(azure):
    from web import ayuda

    falso = azure(RespuestaExplicar(texto="ok"))
    r = ayuda.llamar_llm("explicar", prueba(H1, INFORME))
    vistos = falso.vistos
    assert r.texto == "ok" and vistos["model"] == "chat-dep" and vistos["response_format"] is RespuestaExplicar
    assert "temperature" not in vistos and "reasoning_effort" not in vistos
    assert "Otro texto" not in json.dumps(vistos["messages"], ensure_ascii=False)
    assert falso.opciones == {"max_retries": 0, "timeout": ayuda.ESPERA}  # reintentos y tiempo: los del auditor


def test_el_coste_se_anota_por_llamada_real_y_no_desde_la_memoria(azure):
    from web import ayuda

    azure(RespuestaExplicar(texto="Se guardan 2 años y la norma pide 5."))
    a = Asistente()
    a.responder(INFORME, {"id": "H-001", "modo": "explicar"})
    a.responder(INFORME, {"id": "H-001", "modo": "explicar"})  # misma pregunta: de la memoria, sin pagar
    [linea] = [json.loads(x) for x in ayuda.RUTA_COSTES.read_text(encoding="utf-8").splitlines()]
    assert linea["esquema"] == "RespuestaExplicar" and linea["modelo"] == "chat-dep"
    assert (linea["prompt_tokens"], linea["completion_tokens"]) == (900, 60)
    from src.agentes import auditor
    assert not auditor.RUTA_COSTES.exists()  # la ayuda no se mezcla con el coste de la auditoría


def test_un_reintento_si_azure_se_cuelga_y_despues_503(azure):
    import httpx
    import openai

    from web import ayuda

    def colgada():
        return openai.APITimeoutError(request=httpx.Request("POST", "https://recurso-secreto.openai.azure.com"))

    falso = azure(RespuestaExplicar(texto="ok"), [colgada()])
    assert ayuda.llamar_llm("explicar", prueba(H1, INFORME)).texto == "ok" and falso.llamadas == 2
    falso = azure(RespuestaExplicar(texto="ok"), [colgada() for _ in range(5)])
    with pytest.raises(AyudaNoDisponible) as e:
        ayuda.llamar_llm("explicar", prueba(H1, INFORME))
    assert falso.llamadas == 1 + ayuda.REINTENTOS
    assert "APITimeoutError" in str(e.value) and "recurso-secreto" not in str(e.value)
    # con 429 también: 1 reintento como mucho (el auditor haría 5)
    limitado = [openai.RateLimitError("429", response=httpx.Response(429, request=httpx.Request("POST", "https://x.invalid")),
                                      body=None) for _ in range(5)]
    falso = azure(RespuestaExplicar(texto="ok"), limitado)
    with pytest.raises(AyudaNoDisponible, match="RateLimitError"):
        ayuda.llamar_llm("explicar", prueba(H1, INFORME))
    assert falso.llamadas == 2 and ayuda.ESPERA <= 60 and ayuda.REINTENTOS <= 1


def _error_http(codigo, cabeceras=None):
    import httpx
    import openai

    clase = {429: openai.RateLimitError, 500: openai.InternalServerError}[codigo]
    respuesta = httpx.Response(codigo, headers=cabeceras or {}, request=httpx.Request("POST", "https://x.invalid"))
    return clase(str(codigo), response=respuesta, body=None)


@pytest.mark.parametrize("guion, llamadas, responde", [
    ([("429", 5), ("cuelga",)], 2, False),     # el peor caso: 30 s + 5 s de Retry-After + 30 s colgada = 65 s
    ([("429", 5), ("ok",)], 2, True),          # Retry-After de 5 s: se reintenta y contesta
    ([("cuelga",), ("cuelga",)], 2, False),    # sin Retry-After: espera exponencial de 1 s como mucho
    ([("500",), ("cuelga",)], 2, False),
    ([("429", 10), ("ok",)], 1, False),        # pide 10 s: no se reintenta, AyudaNoDisponible enseguida
    ([("429", 600), ("ok",)], 1, False),
])
def test_con_reloj_simulado_la_ayuda_nunca_pasa_de_65_segundos(azure, monkeypatch, guion, llamadas, responde):
    """Cada intento dura lo que el tiempo máximo (lo peor), y las esperas avanzan el mismo reloj."""
    import httpx
    import openai

    from src import config
    from src.agentes import auditor
    from web import ayuda

    reloj = {"t": 0.0}
    monkeypatch.setattr(auditor.time, "sleep", lambda s: reloj.__setitem__("t", reloj["t"] + s))
    falso = azure(RespuestaExplicar(texto="ok"))
    pendientes = list(guion)
    original = falso.parse

    def parse(**kw):
        reloj["t"] += falso.opciones["timeout"]  # el intento agota su tiempo antes de contestar o fallar
        paso = pendientes.pop(0)
        if paso[0] == "cuelga":
            falso.llamadas += 1
            raise openai.APITimeoutError(request=httpx.Request("POST", "https://x.invalid"))
        if paso[0] in ("429", "500"):
            falso.llamadas += 1
            raise _error_http(int(paso[0]), {"retry-after": str(paso[1])} if len(paso) > 1 else None)
        return original(**kw)

    falso.parse = parse
    monkeypatch.setattr(config, "cliente_llm", lambda: falso)
    if responde:
        assert ayuda.llamar_llm("explicar", prueba(H1, INFORME)).texto == "ok"
    else:
        with pytest.raises(AyudaNoDisponible):
            ayuda.llamar_llm("explicar", prueba(H1, INFORME))
    assert falso.opciones["timeout"] == ayuda.ESPERA == 30 and falso.llamadas == llamadas
    assert reloj["t"] <= 65, reloj["t"]
    if llamadas == 1:
        assert reloj["t"] == 30  # sin esperar el Retry-After largo


def test_la_linea_de_coste_solo_lleva_numeros_e_identificadores(azure, monkeypatch):
    from web import ayuda

    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "sk-CLAVE-QUE-NO-SALE")
    azure(RespuestaCorregir(sustituye="2 años", por="5 años y RESPUESTA-DEL-MODELO"))
    Asistente().responder(INFORME, {"id": "H-001", "modo": "corregir"})
    crudo = ayuda.RUTA_COSTES.read_text(encoding="utf-8")
    [linea] = [json.loads(x) for x in crudo.splitlines()]
    assert set(linea) == {"fecha", "ejecucion", "modelo", "esquema", "prompt_tokens", "cached_tokens", "completion_tokens",
                          "reasoning_tokens", "segundos", "reintentos", "n429", "modo", "id"}
    assert (linea["modo"], linea["id"], linea["esquema"]) == ("corregir", "H-001", "RespuestaCorregir")
    assert all(isinstance(v, (int, float)) or (isinstance(v, str) and len(v) <= 40 and " " not in v) for v in linea.values())
    for prohibido in ("RESPUESTA-DEL-MODELO", TEXTO, H1.justificacion, "Veld", "CLAVE-QUE-NO-SALE", "un periodo mínimo"):
        assert prohibido not in crudo


# ---------------------------------------------------------------- Contrato: ejemplos y claves


def test_los_ejemplos_del_contrato_tienen_lo_que_pinta_la_pagina():
    from src.config import FIXTURES

    ej = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (FIXTURES / "veld").glob("*.json")}
    assert ej["estado"]["respuesta"].keys() >= {"asistente", "hallazgos"}
    assert ej["ayuda_explicar"]["respuesta"].keys() >= {"texto", "fuentes"}
    redaccion = ej["ayuda_corregir_redaccion"]["respuesta"]
    assert redaccion.keys() >= {"antes", "sustituye", "por", "sin_fuente", "fuentes"} and redaccion["sustituye"] in redaccion["antes"]
    assert ej["ayuda_corregir_accion"]["respuesta"].keys() >= {"accion", "fuentes"}
    for nombre, e in ej.items():
        assert e["codigo"] == 200 or "error" in e["respuesta"], nombre


def test_un_error_de_azure_no_saca_la_clave(monkeypatch, capsys):
    from src import config
    from web import ayuda

    class Roto:
        def with_options(self, **kw):
            return self

        @property
        def chat(self):
            raise RuntimeError("401 api-key=sk-SECRETO en https://recurso-secreto.openai.azure.com")

    monkeypatch.setattr(config, "cliente_llm", lambda: Roto())
    monkeypatch.setattr(config, "despliegue", lambda tipo: "chat-dep")
    with pytest.raises(AyudaNoDisponible) as e:
        ayuda.llamar_llm("explicar", prueba(H1, INFORME))
    texto = str(e.value) + capsys.readouterr().out
    assert "SECRETO" not in texto and "recurso-secreto" not in texto and "RuntimeError" in texto


# ---------------------------------------------------------------- Contrato: respuestas reales contra fixtures/veld


def _ejemplo(nombre):
    from src.config import FIXTURES

    return json.loads((FIXTURES / "veld" / f"{nombre}.json").read_text(encoding="utf-8"))


def _informe_demo():
    """El informe de los fixtures (el que lleva la demo de la página): de él salen los ejemplos de fixtures/veld."""
    import re

    html = PAGINA.read_text(encoding="utf-8")
    datos = json.loads(re.search(r'<script id="demo" type="application/json">(.*?)</script>', html, re.S).group(1))
    return InformeAuditoria.model_validate(datos["informe"])


def _modelo_que_contesta(ej):
    """Un LLM simulado que dice lo mismo que el ejemplo (lo calculado en código lo pone el servidor)."""
    r = ej["respuesta"]
    if r["modo"] == "explicar":
        return RespuestaExplicar(texto=r["texto"])
    return RespuestaCorregir(sustituye=r.get("sustituye", ""), por=r.get("por", ""), accion=r.get("accion", ""))


@pytest.mark.parametrize("nombre", ["ayuda_explicar", "ayuda_corregir_redaccion", "ayuda_corregir_accion"])
def test_las_respuestas_coinciden_con_los_ejemplos_del_contrato(tmp_path, nombre):
    ej = _ejemplo(nombre)
    (tmp_path / "informe.json").write_text(_informe_demo().model_dump_json(), encoding="utf-8")
    s = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(tmp_path, Asistente(llamar=lambda m, p: _modelo_que_contesta(ej))))
    s.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        codigo, r = _post(f"http://127.0.0.1:{s.server_address[1]}", ej["peticion"]["cuerpo"])
    finally:
        s.shutdown()
        s.server_close()
    assert codigo == ej["codigo"] and r == ej["respuesta"]  # mismas claves y mismos valores (fuentes, sin_fuente…)


def test_los_errores_coinciden_con_los_ejemplos_del_contrato(tmp_path, azure):
    import httpx
    import openai

    (tmp_path / "informe.json").write_text(_informe_demo().model_dump_json(), encoding="utf-8")
    caido = openai.APIConnectionError(request=httpx.Request("POST", "https://recurso.invalid"))
    azure(RespuestaExplicar(texto="ok"), [caido, caido])
    for nombre, asistente in (("ayuda_azure_caido_503", Asistente()), ("ayuda_sin_asistente_404", None)):
        ej = _ejemplo(nombre)
        s = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(tmp_path, asistente))
        s.RequestHandlerClass.log_message = lambda *a: None
        threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            assert _post(f"http://127.0.0.1:{s.server_address[1]}", ej["peticion"]["cuerpo"]) == (ej["codigo"], ej["respuesta"])
        finally:
            s.shutdown()
            s.server_close()


def test_la_ayuda_no_cambia_nada_en_la_carpeta_de_salidas(servidor, tmp_path, azure):
    import hashlib

    from src.informe.revision import ARCHIVO

    url = servidor(Asistente(llamar=lambda modo, p: RespuestaCorregir(sustituye="2 años", por="5 años")))
    (tmp_path / ARCHIVO).write_text('{"x": {"estado": "aprobado"}}', encoding="utf-8")
    (tmp_path / "respuestas.csv").write_text("documento,ubicacion,tipo,clausula,justificacion\n", encoding="utf-8")
    antes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in tmp_path.iterdir() if f.is_file()}
    for cuerpo in ({"id": "H-001", "modo": "corregir"}, {"id": "H-001", "modo": "explicar"}, {"id": "H-999", "modo": "explicar"}):
        _post(url, cuerpo)
    despues = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in tmp_path.iterdir() if f.is_file()}
    assert despues == antes  # ni informe.json, ni revision.json, ni el CSV; y ningún archivo nuevo


def test_estan_los_15_ejemplos_de_la_api_de_datos_v1_1():
    from src.config import FIXTURES

    nombres = {"resumen", "hallazgos_filtro", "hallazgos_texto", "hallazgos_filtro_invalido_400", "hallazgo_detalle",
               "hallazgo_sin_documento_400", "hallazgo_no_existe_409", "hallazgo_otro_documento_409", "documentos",
               "revision_corregir", "revision_correccion_invalida_400", "entrega_todo", "entrega_aprobados",
               "entrega_alcance_invalido_400", "sin_informe_404"}
    ej = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (FIXTURES / "veld").glob("*.json")}
    assert nombres <= ej.keys()
    for n in nombres:  # el código del nombre manda (…_400, …_404, …_409)
        assert str(ej[n]["codigo"]) == (n.rsplit("_", 1)[1] if n[-3:].isdigit() else "200"), n
    for n in ("entrega_todo", "entrega_aprobados"):  # nunca toca la salida del grafo
        assert set(ej[n]["respuesta"]["ficheros"]) == {"respuestas_revisado.csv", "respuestas_entrega_revisado.csv"}


# ---------------------------------------------------------------- Menciones: nada de atribuir contenido sin verificar

REQ_PRV = Requisito(id="PRV-005", texto="El proveedor renovará la formación del personal cada 24 meses.",
                    documento="SUP-SEC-ABC", ubicacion="PRV-005 (§4)")
CITA_PRV = Cita(clausula_id="SUP-SEC-ABC PRV-005", texto_literal="cada 24 meses", tipo="documento", verificada=True)
H_PRV = Hallazgo(id="H-050", tipo="No cumple", requisito_ids=["PRV-005"], veredicto="No cumple", confianza=0.9,
                 documento="SUP-SEC-ABC", clausula="IS.I.OR.240", citas=[CITA_PRV],
                 justificacion="Renueva cada 24 meses; STD-SEC-001 exige renovación cada 12 meses.")
INFORME_PRV = InformeAuditoria(documento="SUP-SEC-ABC", sha256_documento="y", normativa="n", requisitos=[REQ_PRV],
                               hallazgos=[H_PRV])
EXPLICACION_PRV = "El proveedor renueva cada 24 meses, pero la renovación cada 12 meses indicada en STD-SEC-001 es más estricta."
COLETILLA = "(según el aviso, sin verificar)"


def _explicar(informe, texto, clausulas=(), citas=()):
    a = Asistente(llamar=lambda modo, p: RespuestaExplicar(texto=texto, citas=list(citas)), clausulas=list(clausulas))
    return a.responder(informe, {"id": informe.hallazgos[0].id, "modo": "explicar"})


def test_a_una_norma_que_solo_sale_en_la_justificacion_lleva_la_coletilla():
    r = _explicar(INFORME_PRV, EXPLICACION_PRV + " Según STD-SEC-001, hay que revisarlo.")
    assert r["texto"].startswith(EXPLICACION_PRV.replace("STD-SEC-001", f"STD-SEC-001 {COLETILLA}"))
    assert r["texto"].count(COLETILLA) == 1  # solo tras la primera mención
    assert r["texto"].replace(" " + COLETILLA, "") == EXPLICACION_PRV + " Según STD-SEC-001, hay que revisarlo."  # no borra
    assert r["fuentes"] == ["SUP-SEC-ABC, PRV-005 (§4)", "SUP-SEC-ABC PRV-005"] and set(r) == {"modo", "fuentes", "texto"}
    a = Asistente(llamar=lambda modo, p: RespuestaCorregir(accion="Renovar cada 12 meses, como pide STD-SEC-001-V2."),
                  clausulas=[])
    accion = a.responder(INFORME_PRV, {"id": "H-050", "modo": "corregir"})["accion"]
    assert accion == f"Renovar cada 12 meses, como pide STD-SEC-001-V2 {COLETILLA}."  # la versión sustituida, igual


def test_b_con_una_cita_verificada_del_estandar_no_lleva_la_coletilla():
    std = Cita(clausula_id="STD-SEC-001 §7", texto_literal="renovación cada 12 meses", tipo="estandar", verificada=True)
    informe = INFORME_PRV.model_copy(update={"hallazgos": [H_PRV.model_copy(update={"citas": [CITA_PRV, std]})]})
    assert _explicar(informe, EXPLICACION_PRV)["texto"] == EXPLICACION_PRV
    # también si la verifica el código a partir de una cita del propio modelo
    from web.ayuda import CitaAyuda

    apartado = Clausula(id="STD-SEC-001 §7", titulo="Formación", texto="La formación tiene una renovación cada 12 meses.",
                        tipo="estandar", parte="STD", fuente="prueba")
    r = _explicar(INFORME_PRV, EXPLICACION_PRV, [apartado], [CitaAyuda(fuente="STD-SEC-001 §7", texto="renovación cada 12 meses")])
    assert r["texto"] == EXPLICACION_PRV and "STD-SEC-001 §7" in r["fuentes"]
    # una cita del modelo que no se verifica no cuenta
    r = _explicar(INFORME_PRV, EXPLICACION_PRV, [apartado], [CitaAyuda(fuente="STD-SEC-001 §7", texto="cada 6 meses")])
    assert COLETILLA in r["texto"]


def test_c_el_documento_del_aviso_y_su_clausula_del_bloque_normativa_no_la_llevan():
    p240 = Clausula(id="IS.I.OR.240", titulo="Personal", texto="El personal tendrá la formación necesaria.", tipo="norma",
                    parte="IS.I.OR", fuente="prueba")
    texto = "SUP-SEC-ABC, en PRV-005, no cumple IS.I.OR.240, que pide formación."
    assert _explicar(INFORME_PRV, texto, [p240])["texto"] == texto
    otra = _explicar(INFORME_PRV, texto + " Y habría que avisar según IS.I.OR.230.", [p240])["texto"]
    assert otra == texto + f" Y habría que avisar según IS.I.OR.230 {COLETILLA}."  # no está en el bloque normativa
    # sin normativa.json la cláusula del aviso no está en el bloque: se marca (solo vale lo que el modelo ha visto)
    assert COLETILLA in _explicar(INFORME_PRV, texto)["texto"]


def test_d_el_prompt_lleva_la_regla_de_no_atribuir_contenido(azure):
    from web import ayuda

    regla = "Solo puedes nombrar una norma o un documento"
    assert regla in ayuda.SISTEMA and "«según el aviso»" in ayuda.SISTEMA
    falso = azure(RespuestaExplicar(texto="ok"))
    ayuda.llamar_llm("explicar", prueba(H_PRV, INFORME_PRV))
    assert regla in falso.vistos["messages"][0]["content"]


def test_revision_a_en_trazabilidad_incorrecta_la_clausula_declarada_en_el_texto_no_lleva_la_marca():
    p240 = Clausula(id="IS.I.OR.240", titulo="Personal", texto="El personal tendrá la formación necesaria.", tipo="norma",
                    parte="IS.I.OR", fuente="prueba")
    req = Requisito(id="PRV-007", texto="Formación del personal del proveedor (IS.I.OR.235): una vez al año.",
                    documento="SUP-SEC-ABC", ubicacion="PRV-007 (§4)")
    h = Hallazgo(id="H-051", tipo="Trazabilidad incorrecta", requisito_ids=["PRV-007"], veredicto="No cumple",
                 confianza=0.9, documento="SUP-SEC-ABC", clausula="IS.I.OR.240", justificacion="Declara la cláusula equivocada.",
                 citas=[Cita(clausula_id="SUP-SEC-ABC PRV-007", texto_literal="Formación del personal", tipo="documento",
                             verificada=True)])
    informe = InformeAuditoria(documento="SUP-SEC-ABC", sha256_documento="z", normativa="n", requisitos=[req], hallazgos=[h])
    texto = "El requisito declara IS.I.OR.235, pero la formación del personal corresponde a IS.I.OR.240."
    assert _explicar(informe, texto, [p240])["texto"] == texto
    # también si la cláusula solo está en el fragmento señalado
    req2 = req.model_copy(update={"texto": "Formación del personal del proveedor: una vez al año."})
    h2 = h.model_copy(update={"texto_resaltado": "IS.I.OR.235"})
    informe2 = informe.model_copy(update={"requisitos": [req2], "hallazgos": [h2]})
    assert _explicar(informe2, texto, [p240])["texto"] == texto
    # otra cláusula que no está en ningún sitio de la prueba sigue llevándola
    assert _explicar(informe, texto + " Ver IS.I.OR.230.", [p240])["texto"].endswith(f"IS.I.OR.230 {COLETILLA}.")


def test_revision_b_en_por_no_se_inserta_la_marca_y_el_codigo_va_a_sin_fuente():
    por = "5 años, según IS.I.OR.230 y STD-SEC-001; IS.I.OR.230 y IS.I.OR.245 lo exigen"
    a = Asistente(llamar=lambda modo, p: RespuestaCorregir(sustituye="2 años", por=por), clausulas=[])
    r = a.responder(INFORME, {"id": "H-001", "modo": "corregir"})
    assert r["por"] == por and COLETILLA not in json.dumps(r, ensure_ascii=False)  # el texto propuesto, intacto
    assert r["sin_fuente"] == ["IS.I.OR.230", "STD-SEC-001"]  # sin duplicados; IS.I.OR.245 está verificada; ni "230" suelto
    assert set(r) == {"modo", "fuentes", "antes", "sustituye", "por", "sin_fuente"}  # misma forma del contrato
    # en accion la marca sigue igual
    a = Asistente(llamar=lambda modo, p: RespuestaCorregir(accion="Ampliar según IS.I.OR.230."), clausulas=[])
    assert a.responder(INFORME, {"id": "H-001", "modo": "corregir"})["accion"] == f"Ampliar según IS.I.OR.230 {COLETILLA}."
