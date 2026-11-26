"""Ayuda de Veld (web/ayuda.py y POST /api/ayuda) y semáforo de salud en la página. Sin red: el LLM es un doble."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from src.esquemas import Cita, Hallazgo, InformeAuditoria, Requisito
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


# ---------------------------------------------------------------- Página


def test_la_pagina_ensena_el_semaforo_de_salud():
    html = PAGINA.read_text(encoding="utf-8")
    assert "S.salud = semaforos(informe.salud" in html and "Cómo se han leído los documentos" in html
    assert 'fetch("api/ayuda"' in html  # la página llama a la ayuda cuando api/estado dice asistente: true


def test_llamar_llm_pide_salida_estructurada_y_solo_con_la_prueba(monkeypatch):
    from types import SimpleNamespace

    from src import config
    from web import ayuda

    vistos = {}

    class Completions:
        def parse(self, **kw):
            vistos.update(kw)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=RespuestaExplicar(texto="ok")))])

    cliente = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    cliente.with_options = lambda **kw: cliente
    monkeypatch.setattr(config, "cliente_llm", lambda: cliente)
    monkeypatch.setattr(config, "despliegue", lambda tipo: "chat-dep")
    r = ayuda.llamar_llm("explicar", prueba(H1, INFORME))
    assert r.texto == "ok" and vistos["model"] == "chat-dep" and vistos["response_format"] is RespuestaExplicar
    assert "temperature" not in vistos and "Otro texto" not in json.dumps(vistos["messages"], ensure_ascii=False)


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
