"""Figuras con visión simulada: sin red ni Azure."""

import json
import logging
import shutil

import pytest

from src.agentes import figuras
from src.agentes.figuras import (FiguraDescrita, Inconsistencia, RevisionFigura, a_hallazgo, completar, contexto,
                                 describir, revisar)
from src.config import FIXTURES
from src.esquemas import Clausula, Documento, Requisito, TipoClausula, Veredicto


@pytest.fixture
def carpeta(tmp_path):
    """figuras.json del fixture + dos «PNG» cuyos bytes dan exactamente los sha256 del fixture."""
    shutil.copy(FIXTURES / "figuras_ejemplo.json", tmp_path / "figuras.json")
    (tmp_path / "a.png").write_bytes(b"figura-demo-1")
    (tmp_path / "otro_nombre.png").write_bytes(b"figura-demo-2")  # el nombre da igual: se busca por sha256
    return tmp_path


def revision(tipo="flujo", elementos=(), pasos=(), *inconsistencias) -> RevisionFigura:
    return RevisionFigura(descripcion=FiguraDescrita(tipo=tipo, elementos=list(elementos), pasos=list(pasos)),
                          inconsistencias=list(inconsistencias))


class VisionSimulada:
    def __init__(self, falla_en: str | None = None):
        self.llamadas, self.falla_en = [], falla_en

    def __call__(self, png, figura, ctx):
        self.llamadas.append((png, figura.ubicacion, ctx))
        if figura.ubicacion == self.falla_en:
            raise TimeoutError("visión caída")
        if figura.ubicacion.startswith("Figura 1"):
            return revision("arquitectura", ["Red externa", "Zona operativa", "Red externa → Zona operativa"])
        return revision("flujo", ["Solicitante"], ["Solicitud", "Alta", "Registro"])


def inconsistencia(cita="los intercambios externos terminan en la DMZ", confianza=0.9, clausula="IS.I.OR.210"):
    return Inconsistencia(explicacion="La prosa dice que terminan en la DMZ pero la figura dibuja una conexión directa.",
                          cita_texto=cita, clausula=clausula, confianza=confianza)


def prosa(id_, texto, seccion=None, documento="SRS-SEC-DEMO") -> Requisito:
    return Requisito(id=id_, texto=texto, documento=documento, ubicacion=id_, seccion=seccion, canal="prosa")


ENTRADA = figuras.EntradaFigura(documento="SRS-SEC-DEMO", pie="Figura 1. Arquitectura", apartado="§2.3",
                                ubicacion="Figura 1 (§2.3)", sha256="x")
PROSA = [prosa("§2.3", "La arquitectura se muestra en la figura. Los intercambios externos terminan en la DMZ.", "2.3"),
         prosa("SRS-01", "El acceso remoto requiere MFA.", "6.1")]


# ---------------------------------------------------------------- Descripción

def test_cada_figura_es_un_requisito_con_su_ubicacion(carpeta, tmp_path):
    vision = VisionSimulada()
    reqs = {r.ubicacion: r for r in describir(carpeta / "figuras.json", vision=vision, cache=tmp_path / "c.json")}
    assert set(reqs) == {"Figura 1 (§2.3)", "Figura 2 (§3.1)"}
    flujo = reqs["Figura 2 (§3.1)"]
    assert flujo.canal == "figura" and flujo.documento == "SRS-SEC-DEMO" and flujo.tabla == "Figura 2"
    assert flujo.texto == "Figura 2. Flujo de alta y aprobación de accesos — Pasos: Solicitud → Alta → Registro"
    assert flujo.seccion == "§3.1" and flujo.pagina == 7
    assert "— Elementos: Red externa" in reqs["Figura 1 (§2.3)"].texto  # sin pasos: elementos
    assert sorted(png for png, _, _ in vision.llamadas) == [b"figura-demo-1", b"figura-demo-2"]  # su PNG, por sha256


def test_la_cache_evita_repetir_la_vision(carpeta, tmp_path):
    cache = tmp_path / "c.json"
    describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=cache)
    segunda = VisionSimulada()
    assert len(describir(carpeta / "figuras.json", vision=segunda, cache=cache)) == 2 and segunda.llamadas == []


def test_la_cache_cambia_si_cambia_la_prosa(carpeta, tmp_path):
    cache = tmp_path / "c.json"
    revisar(carpeta / "figuras.json", PROSA, vision=VisionSimulada(), cache=cache)
    otra = VisionSimulada()
    revisar(carpeta / "figuras.json", [prosa("§2.3", "Otro texto.", "2.3")], vision=otra, cache=cache)
    assert len(otra.llamadas) == 2  # otro contexto: la revisión guardada no vale


def test_si_falla_una_figura_sigue_con_las_demas(carpeta, tmp_path, caplog):
    with caplog.at_level(logging.ERROR, logger=figuras.__name__):
        reqs = describir(carpeta / "figuras.json", vision=VisionSimulada(falla_en="Figura 1 (§2.3)"), cache=tmp_path / "c.json")
    assert [r.ubicacion for r in reqs] == ["Figura 2 (§3.1)"]
    assert "Figura 1 (§2.3)" in caplog.text and "TimeoutError" in caplog.text
    # La que falló no se queda en caché: se reintentará la próxima vez
    assert len(json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))) == 1


def test_figura_sin_png_se_salta_y_se_apunta(carpeta, tmp_path, caplog):
    (carpeta / "a.png").unlink()
    with caplog.at_level(logging.ERROR, logger=figuras.__name__):
        reqs = describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=tmp_path / "c.json")
    assert [r.ubicacion for r in reqs] == ["Figura 2 (§3.1)"]
    assert "no hay PNG" in caplog.text


def test_entrada_no_valida_no_para_el_resto(carpeta, tmp_path):
    datos = json.loads((carpeta / "figuras.json").read_text(encoding="utf-8"))
    datos.append({"documento": "SRS-SEC-DEMO", "pie": "Figura 9. Sin ubicación"})  # faltan ubicacion y sha256
    (carpeta / "figuras.json").write_text(json.dumps(datos), encoding="utf-8")
    assert len(describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=tmp_path / "c.json")) == 2


def test_sin_figuras_json_devuelve_lista_vacia(tmp_path):
    assert describir(tmp_path / "no_existe.json", vision=VisionSimulada(), cache=None) == []


def test_modo_demo_sin_red(monkeypatch):
    def sin_azure(*_):
        raise AssertionError("el modo demo no debe llamar a Azure")
    monkeypatch.setattr(figuras, "vision_azure", sin_azure)
    reqs = describir(demo=True)
    assert len(reqs) == 2 and all(r.canal == "figura" and "— Pasos:" in r.texto for r in reqs)
    res = figuras.nodo({"demo": True, "requisitos": []})
    assert res["requisitos"] == reqs and "hallazgos" not in res  # la demo no inventa defectos


def test_el_prompt_lleva_tres_ejemplos_inventados_y_uno_sin_inconsistencia():
    assert figuras.PROMPT_SISTEMA.count("(inventado") == 3
    assert '"inconsistencias": []' in figuras.PROMPT_SISTEMA


# ---------------------------------------------------------------- Contexto

def test_contexto_empieza_por_el_parrafo_de_la_figura_y_solo_su_documento():
    otro = prosa("X-01", "Texto de otro documento.", "2.3", documento="OTRO")
    normas = [Clausula(id="IS.I.OR.210", titulo="Controles", texto="…", tipo=TipoClausula.NORMA, fuente="EAR")]
    ctx = contexto(ENTRADA, [PROSA[1], otro, PROSA[0]], normas)
    assert ctx.index("IS.I.OR.210: Controles") < ctx.index("terminan en la DMZ") < ctx.index("[SRS-01] El acceso remoto")
    assert "otro documento" not in ctx
    assert contexto(ENTRADA, PROSA, maximo=40).endswith("[…]")


# ---------------------------------------------------------------- Hallazgos

def test_inconsistencia_con_cita_literal_es_un_hallazgo_de_la_figura():
    h = a_hallazgo(ENTRADA, revision("arquitectura", (), (), inconsistencia()), PROSA, {"IS.I.OR.210"}, 1)
    assert h.veredicto == Veredicto.NO_CUMPLE and h.tipo.value == "Inconsistencia"
    assert (h.documento, h.ubicacion, h.clausula, h.canal, h.origen) == (
        "SRS-SEC-DEMO", "Figura 1 (§2.3)", "IS.I.OR.210", "figura", "vlm")
    assert h.requisito_ids == ["Figura 1"] and h.citas[0].verificada
    assert h.citas[0].clausula_id == "SRS-SEC-DEMO §2.3"  # el requisito que contiene la cita


def test_sin_inconsistencias_no_hay_hallazgo():
    assert a_hallazgo(ENTRADA, revision(), PROSA, set(), 1) is None


def test_cita_inventada_o_confianza_baja_va_a_revisar():
    inventada = a_hallazgo(ENTRADA, revision("x", (), (), inconsistencia(cita="todo pasa por el cortafuegos")), PROSA, set(), 1)
    assert inventada.veredicto == Veredicto.REVISAR and not inventada.citas
    dudosa = a_hallazgo(ENTRADA, revision("x", (), (), inconsistencia(confianza=0.4)), PROSA, set(), 1)
    assert dudosa.veredicto == Veredicto.REVISAR and dudosa.citas  # cita buena, pero dudosa


def test_clausula_no_valida_pasa_a_la_residual():
    h = a_hallazgo(ENTRADA, revision("x", (), (), inconsistencia(clausula="IS.I.OR.210(a)")), PROSA, {"IS.I.OR.210"}, 1)
    assert h.clausula == "IS.I.OR.210" and any("no válida" in t for t in h.traza)
    h = a_hallazgo(ENTRADA, revision("x", (), (), inconsistencia(clausula="IS.I.OR.299")), PROSA, {"IS.I.OR.210"}, 1)
    assert h.clausula == "IS.I.OR.210"


def test_una_por_figura_gana_la_de_cita_literal():
    mala = inconsistencia(cita="frase que no está", confianza=0.99)
    h = a_hallazgo(ENTRADA, revision("x", (), (), mala, inconsistencia(confianza=0.7)), PROSA, set(), 1)
    assert h.veredicto == Veredicto.NO_CUMPLE and h.confianza == 0.7 and any("también" in t for t in h.traza)


def test_normas_isior_solo_los_puntos_2xx(tmp_path):
    def c(id_, tipo="norma"):
        return {"id": id_, "titulo": id_, "texto": "…", "tipo": tipo, "fuente": "EAR"}
    ruta = tmp_path / "normativa.json"
    ruta.write_text(json.dumps([c("IS.I.OR.210"), c("IS.I.OR.200"), c("AMC1 IS.I.OR.210", "amc"), c("IS.D.OR.210"),
                                c("IS.I.OR.100")]), encoding="utf-8")
    assert [n.id for n in figuras.normas_isior(ruta)] == ["IS.I.OR.200", "IS.I.OR.210"]
    assert figuras.normas_isior(tmp_path / "no_existe.json") == []


# ---------------------------------------------------------------- Encaje con el extractor (puesto 1) y el grafo

def req_extractor(numero: int, seccion: str, documento: str = "SRS-SEC-DEMO") -> Requisito:
    """Como `_figuras_requisitos` del extractor: un Requisito por pie, con el texto del pie."""
    return Requisito(id=f"Figura {numero}", texto=f"Figura {numero}. Pie del extractor", documento=documento,
                     ubicacion=f"Figura {numero} (§{seccion})", canal="figura", tabla=f"Figura {numero}",
                     seccion=seccion, referencias=["REF-01"])


def test_completar_no_duplica_y_conserva_lo_del_extractor(carpeta):
    descritas = describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=None)
    texto = Requisito(id="SRS-01", texto="El acceso requiere aprobación.", documento="SRS-SEC-DEMO")
    otra = req_extractor(2, "3.1", documento="OTRO-DOC")  # misma figura en otro documento: no se toca
    reqs = completar([texto, req_extractor(2, "3.1"), otra], descritas)
    claves = [(r.documento, r.id) for r in reqs]
    assert len(claves) == len(set(claves))  # el informe indexa por (documento, id)
    figura2 = next(r for r in reqs if (r.documento, r.id) == ("SRS-SEC-DEMO", "Figura 2"))
    assert figura2.texto.endswith("Pasos: Solicitud → Alta → Registro") and figura2.figuras
    assert figura2.referencias == ["REF-01"]  # lo que puso el extractor se queda
    assert next(r for r in reqs if r.documento == "OTRO-DOC").texto == "Figura 2. Pie del extractor"
    assert reqs[-1].ubicacion == "Figura 1 (§2.3)" and reqs[:2] == [texto, reqs[1]]  # la que faltaba, al final


def test_completar_empareja_por_id_si_la_ubicacion_difiere(carpeta):
    descritas = describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=None)
    sin_apartado = req_extractor(2, "3.1").model_copy(update={"ubicacion": "Figura 2"})
    reqs = completar([sin_apartado], descritas)
    assert [r.id for r in reqs] == ["Figura 2", "Figura 1"] and "Pasos:" in reqs[0].texto


def test_solo_las_figuras_de_los_documentos_de_esta_ejecucion(carpeta):
    assert describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=None, documentos={"OTRO"}) == []
    assert len(describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=None, documentos={"SRS-SEC-DEMO"})) == 2


def test_las_llamadas_a_la_vision_van_en_paralelo(carpeta):
    import threading
    juntas = threading.Barrier(2, timeout=5)  # en serie, la primera llamada esperaría a la segunda para siempre

    def vision(png, figura, ctx):
        juntas.wait()
        return revision("otro", ["x"])

    reqs = describir(carpeta / "figuras.json", vision=vision, cache=None, paralelo=2)
    assert [r.ubicacion for r in reqs] == ["Figura 1 (§2.3)", "Figura 2 (§3.1)"]  # y en el orden de figuras.json


def test_nodo_completa_requisitos_y_anade_hallazgos_a_los_que_habia(carpeta, tmp_path, monkeypatch):
    from src.agentes import extractor
    from src.esquemas import Hallazgo
    llamada = {}

    def exportar_figuras(docs, destino):  # simula la del puesto 1: escribe figuras.json y los PNG
        llamada["docs"] = [d.codigo for d in docs]
        shutil.copytree(carpeta, destino)
        return json.loads((destino / "figuras.json").read_text(encoding="utf-8"))

    def vision(png, figura, ctx):
        if figura.ubicacion.startswith("Figura 1"):
            return revision("arquitectura", ["Red externa → Zona operativa (directa)"], (), inconsistencia())
        return revision("flujo", (), ["Solicitud", "Alta"])

    monkeypatch.setattr(extractor, "exportar_figuras", exportar_figuras, raising=False)
    monkeypatch.setattr(figuras, "vision_azure", vision)
    monkeypatch.setattr(figuras, "CACHE", tmp_path / "cache.json")
    monkeypatch.setattr(figuras, "NORMATIVA", tmp_path / "no_hay.json")
    previo = Hallazgo(id="H-001", tipo="No cumple", requisito_ids=["SRS-01"], veredicto="Requiere revisión",
                      justificacion="del auditor", confianza=0.5)
    estado = {"salida": str(tmp_path / "salidas"), "requisitos": [*PROSA, req_extractor(2, "3.1")], "hallazgos": [previo],
              "documentos_info": [Documento(codigo="SRS-SEC-DEMO", ruta="demo.pdf"), Documento(codigo="SIN-RUTA")]}
    res = figuras.nodo(estado)
    assert llamada["docs"] == ["SRS-SEC-DEMO"]  # solo los que tienen PDF
    assert (tmp_path / "salidas" / "figuras" / "figuras.json").exists()
    # Solo lo nuevo: los requisitos de figura (la 2 completada, con el id del extractor; la 1, nueva), no la prosa
    assert [r.id for r in res["requisitos"]] == ["Figura 2", "Figura 1"]
    assert res["requisitos"][0].referencias == ["REF-01"] and "Pasos:" in res["requisitos"][0].texto
    # y solo los hallazgos de figura: los del auditor los conserva el grafo
    assert [h.id for h in res["hallazgos"]] == ["VLM-001"] and previo not in res["hallazgos"]
    assert res["hallazgos"][0].ubicacion == "Figura 1 (§2.3)" and res["hallazgos"][0].veredicto == Veredicto.NO_CUMPLE


def test_nodo_sin_exportar_figuras_ni_figuras_json_no_cambia_nada(tmp_path, monkeypatch):
    from src.agentes import extractor
    monkeypatch.delattr(extractor, "exportar_figuras", raising=False)
    monkeypatch.setattr(figuras, "FIGURAS_JSON", tmp_path / "no_existe.json")
    monkeypatch.setattr(figuras, "NORMATIVA", tmp_path / "no_hay.json")
    estado = {"requisitos": [req_extractor(1, "2.3")], "documentos_info": [Documento(codigo="X", ruta="x.pdf")]}
    assert figuras.nodo(estado) == {}


def test_nodo_avisa_si_alguna_figura_se_queda_sin_revisar(carpeta, tmp_path, monkeypatch):
    monkeypatch.setattr(figuras, "vision_azure", VisionSimulada(falla_en="Figura 1 (§2.3)"))
    monkeypatch.setattr(figuras, "FIGURAS_JSON", carpeta / "figuras.json")
    monkeypatch.setattr(figuras, "CACHE", tmp_path / "cache.json")
    monkeypatch.setattr(figuras, "NORMATIVA", tmp_path / "no_hay.json")
    res = figuras.nodo({"requisitos": [req_extractor(1, "2.3"), req_extractor(2, "3.1")]})
    assert res["avisos"] == ["figuras: 1 de 2 figuras sin revisar (falla la visión o falta su PNG; detalle en el log de figuras)"]
    monkeypatch.setattr(figuras, "vision_azure", VisionSimulada())
    monkeypatch.setattr(figuras, "CACHE", tmp_path / "otra.json")
    assert "avisos" not in figuras.nodo({"requisitos": [req_extractor(1, "2.3")]})
