"""Grafo: banderas de etapa, modo lote, robustez y CLI desatendida · puesto 5.

Sin red: el extractor y el auditor reales se simulan con monkeypatch y las salidas van a tmp_path.
"""

import csv
import json
import uuid

import pytest

import src.grafo as grafo
import src.informe as informe
from src.agentes import auditor, critico, extractor, reglas
from src.agentes.comun import cargar_fixture
from src.esquemas import Cita, Clausula, Documento, Hallazgo, Parametro, Requisito
from src.grafo import construir, ejecutar, reanudar, revisar_en_consola, supervisor
from src.informe import validar_csv

CLAUSULAS = cargar_fixture("clausulas_ejemplo", Clausula)
REQ = Requisito(id="DEM-SEC-001", texto="El sistema registrará los accesos administrativos.", documento="SRS-SEC-DEMO",
                ubicacion="DEM-SEC-001 (§6.1)")


@pytest.fixture
def salida(tmp_path, monkeypatch):
    """Las salidas del test van a una carpeta temporal, no a salidas/."""
    carpeta = tmp_path / "salidas"
    monkeypatch.setattr(informe, "SALIDAS", carpeta)
    return carpeta


@pytest.fixture
def simular(monkeypatch):
    """Sustituye el extractor y el auditor reales por datos fijos."""

    def _simular(requisitos=(), hallazgos=()):
        monkeypatch.setattr(extractor, "extraer", lambda *args, **kw: list(requisitos))
        monkeypatch.setattr(auditor, "auditar", lambda *args, **kw: [h.model_copy(deep=True) for h in hallazgos])

    return _simular


@pytest.fixture
def normativa(tmp_path, monkeypatch):
    """Normativa «real» de mentira: la de los fixtures, en el sitio de datos/normativa.json."""
    ruta = tmp_path / "normativa.json"
    ruta.write_text(json.dumps([c.model_dump(mode="json") for c in CLAUSULAS]), encoding="utf-8")
    monkeypatch.setattr(grafo, "NORMATIVA", ruta)
    return ruta


def hallazgo(**kw):
    base = dict(id="H-1", tipo="No cumple", requisito_ids=["DEM-SEC-001"], veredicto="No cumple", justificacion="j",
                confianza=0.9, documento="SRS-SEC-DEMO", clausula="IS.I.OR.245",
                citas=[Cita(clausula_id="IS.I.OR.245", texto_literal="durante un periodo de retención definido")])
    return Hallazgo(**{**base, **kw})


def correr(**entrada):
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    return construir().invoke({"demo": False, "modo_lote": True, "clausulas": CLAUSULAS, **entrada}, config)


def leer_csv(ruta):
    with open(ruta, encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- Supervisor con banderas


def test_supervisor_solo_mira_banderas():
    estado = {}
    orden = []
    banderas = {"extractor": "extraccion_hecha", "auditor": "auditor_hecho", "reglas": "reglas_hechas",
                "trazabilidad": "trazabilidad_hecha", "critico": "critica_hecha", "revision_humana": "revision_hecha"}
    while (paso := supervisor(estado)["siguiente"]) in banderas:
        orden.append(paso)
        estado[banderas[paso]] = True  # sin requisitos ni hallazgos en ningún momento
    assert orden == list(banderas) and paso == "informe"
    assert supervisor({**estado, "reevaluar": ["H-1"]})["siguiente"] == "auditor"
    assert supervisor({**estado, "informe": {}})["siguiente"] == "__end__"


def test_documento_sin_requisitos_llega_al_informe_con_csv_vacio(simular, salida):
    simular()
    final = correr()
    assert final["requisitos"] == [] and final["hallazgos"] == []
    assert leer_csv(salida / "respuestas.csv") == [] and validar_csv(salida / "respuestas.csv") == []


def test_documento_con_requisitos_y_sin_hallazgos_llega_al_informe(simular, salida):
    simular([REQ])
    final = correr()
    assert len(final["requisitos"]) == 1 and final["hallazgos"] == []
    assert leer_csv(salida / "respuestas.csv") == [] and validar_csv(salida / "respuestas.csv") == []


def test_el_bucle_termina_aunque_reevaluar_no_sume_rondas(simular, salida, monkeypatch):
    simular([REQ], [hallazgo(confianza=0.4)])
    monkeypatch.setattr(auditor, "reevaluar", lambda h, *args, **kw: h)  # ni copia ni cuenta la ronda
    final = correr()
    assert [h.rondas_reflexion for h in final["hallazgos"]] == [critico.MAX_RONDAS]


def test_el_bucle_termina_aunque_reevaluar_devuelva_hallazgos_nuevos(simular, salida, monkeypatch):
    simular([REQ], [hallazgo(confianza=0.4)])
    monkeypatch.setattr(auditor, "reevaluar", lambda h, *args, **kw: h.model_copy(update={"id": h.id + "x"}))
    final = correr()
    assert final["rondas_critico"] == critico.MAX_RONDAS and final["informe"]


# ---------------------------------------------------------------- Modo lote y revisión humana


@pytest.mark.parametrize("bandera", ["modo_lote", "auto_aprobar"])  # auto_aprobar es el alias antiguo
def test_modo_lote_no_para_ni_aprueba_nada(salida, bandera):
    final, _ = ejecutar(demo=True, **{bandera: True})
    assert "__interrupt__" not in final and final["informe"]
    assert {h.revision_humana for h in final["hallazgos"]} == {"pendiente"}
    assert all("exportado en lote, sin revisar" in h.traza for h in final["hallazgos"])


def test_revisar_para_el_grafo_y_lo_rechazado_no_sale_en_el_csv(salida):
    g = construir()
    parcial, config = ejecutar(demo=True, grafo=g)
    pendientes = parcial["__interrupt__"][0].value["hallazgos"]
    respuestas = iter(["r", "falso positivo", "a", ""])  # 1.º rechazado, 2.º aprobado; después se acaba la entrada

    def leer(_):
        try:
            return next(respuestas)
        except StopIteration:
            raise EOFError from None

    decisiones = revisar_en_consola(pendientes, leer)
    final = reanudar(g, config, decisiones)
    estados = [h.revision_humana for h in final["hallazgos"] if h.veredicto != "Cumple"]
    assert estados[:2] == ["rechazado", "aprobado"] and set(estados[2:]) == {"pendiente"}
    rechazado = next(h for h in final["hallazgos"] if h.revision_humana == "rechazado")
    assert rechazado.comentario_revisor == "falso positivo"
    ubicaciones = {f["ubicacion"] for f in leer_csv(salida / "respuestas.csv")}
    assert not any(rechazado.requisito_ids[0] in u for u in ubicaciones) and ubicaciones


def test_reanudar_sin_ninguna_decision_termina_con_todo_pendiente(salida):
    g = construir()
    _, config = ejecutar(demo=True, grafo=g)
    final = reanudar(g, config, {})
    assert final["informe"] and {h.revision_humana for h in final["hallazgos"]} == {"pendiente"}


def test_sin_hallazgos_no_se_espera_al_humano(simular, salida):
    simular([REQ])
    final = correr(modo_lote=False)
    assert "__interrupt__" not in final and final["informe"]


# ---------------------------------------------------------------- Ningún fixture fuera de demo


def test_fuera_de_demo_se_usa_la_normativa_real_y_ningun_documento_de_ejemplo(simular, salida, normativa):
    otra = Clausula(id="IS.I.OR.245", titulo="t", texto="Texto real de la norma.", tipo="norma", parte="IS.I.OR", fuente="EASA")
    normativa.write_text(json.dumps([otra.model_dump(mode="json")]), encoding="utf-8")
    simular([REQ], [hallazgo(citas=[Cita(clausula_id="IS.I.OR.245", texto_literal="texto real de la norma")])])
    final, _ = ejecutar(modo_lote=True)
    assert [c.fuente for c in final["clausulas"]] == ["EASA"] and final["hallazgos"][0].citas[0].verificada
    guardado = json.loads((salida / "informe.json").read_text(encoding="utf-8"))
    assert (guardado["documento"], guardado["sha256_documento"], guardado["normativa"]) == ("", "", "EASA")


@pytest.mark.parametrize("contenido", [None, "[{]", '[{"id": "IS.I.OR.200"}]'])
def test_sin_normativa_valida_el_error_dice_como_generarla(salida, normativa, contenido):
    normativa.unlink() if contenido is None else normativa.write_text(contenido, encoding="utf-8")
    with pytest.raises((FileNotFoundError, ValueError), match="python -m src.normativa.cargar"):
        ejecutar(modo_lote=True)


def falla(error):
    def _falla(*args, **kwargs):
        raise error

    return _falla


def test_reevaluar_sin_implementar_se_anota_y_no_se_vuelve_a_pedir(simular, salida, monkeypatch):
    simular([REQ], [hallazgo(confianza=0.4)])
    monkeypatch.setattr(auditor, "reevaluar", falla(NotImplementedError("pendiente")))
    final = correr()
    assert final["rondas_critico"] == 1 and final["informe"]
    assert "auditor: reevaluación no disponible, se mantiene el veredicto" in final["hallazgos"][0].traza


# ---------------------------------------------------------------- Envoltorios de los nodos

DOC = Documento(codigo="SRS-SEC-DEMO", fecha="2026-06-01")
PARAM = Parametro(clave="revocacion_accesos", valor=24, unidad="horas", texto="t", fuente="STD-SEC-001 §4.1")


def test_en_demo_parametros_y_documentos_salen_de_los_fixtures(salida):
    final, _ = ejecutar(demo=True, modo_lote=True)
    assert {d.codigo for d in final["documentos_info"]} == {"SRS-SEC-DEMO", "STD-DEMO"}
    assert {p.clave for p in final["parametros"]} == {"revocacion_accesos", "revision_accesos"}


def test_lo_que_deja_el_nodo_del_extractor_no_se_toca(monkeypatch):
    monkeypatch.setattr(extractor, "nodo", lambda estado: {"requisitos": [REQ], "documentos_info": [DOC], "parametros": [PARAM]})
    monkeypatch.setattr(extractor, "documentos", falla(AssertionError("no hacía falta")), raising=False)
    monkeypatch.setattr(extractor, "parametros", falla(AssertionError("no hacía falta")), raising=False)
    res = grafo.paso_extractor({"documentos": ["a.pdf"]})
    assert (res["requisitos"], res["documentos_info"], res["parametros"]) == ([REQ], [DOC], [PARAM])


def test_si_el_extractor_no_los_deja_se_piden_a_sus_funciones(simular, monkeypatch):
    simular([REQ])
    pedidas = []
    monkeypatch.setattr(extractor, "documentos", lambda rutas: pedidas.append(rutas) or [DOC], raising=False)
    monkeypatch.setattr(extractor, "parametros", lambda rutas: pedidas.append(rutas) or [PARAM], raising=False)
    res = grafo.paso_extractor({"documentos": ["a.pdf"]})
    assert (res["documentos_info"], res["parametros"]) == ([DOC], [PARAM]) and pedidas == [["a.pdf"], ["a.pdf"]]


def test_si_tampoco_hay_funciones_van_vacios(simular, monkeypatch):
    simular([REQ])
    for nombre in ("documentos", "parametros"):
        monkeypatch.delattr(extractor, nombre, raising=False)
    res = grafo.paso_extractor({"documentos": ["a.pdf"]})
    assert (res["documentos_info"], res["parametros"]) == ([], [])


def test_las_clausulas_del_estandar_se_suman_a_la_normativa(monkeypatch):
    std = Clausula(id="STD-SEC-001 §4.2", titulo="t", texto="t", tipo="estandar", parte="STD", fuente="STD-SEC-001")
    monkeypatch.setattr(extractor, "nodo", lambda estado: {"requisitos": [REQ], "clausulas": [std]})
    res = grafo.paso_extractor({"clausulas": CLAUSULAS})
    assert [c.id for c in res["clausulas"]] == [c.id for c in CLAUSULAS] + ["STD-SEC-001 §4.2"]


def test_las_reglas_reciben_parametros_documentos_y_una_lista_de_hallazgos(monkeypatch):
    visto = {}
    monkeypatch.setattr(reglas, "nodo", lambda estado: visto.update(estado) or {"hallazgos": estado["hallazgos"]})
    res = grafo.paso_reglas({"parametros": [PARAM], "documentos_info": [DOC]})  # sin hallazgos: el auditor ha fallado
    assert (visto["parametros"], visto["documentos_info"], visto["documentos_obj"]) == ([PARAM], [DOC], [DOC])
    assert (visto["requisitos"], visto["hallazgos"], res["hallazgos"]) == ([], [], [])


def test_ids_repetidos_se_renombran_y_se_anota():
    hs = grafo.ids_unicos([hallazgo(id="H-1"), hallazgo(id="H-1"), hallazgo(id="H-1-2"), hallazgo(id="H-2")])
    assert [h.id for h in hs] == ["H-1", "H-1-3", "H-1-2", "H-2"]
    assert hs[1].traza == ["grafo: ID H-1 repetido, pasa a H-1-3"] and hs[0].traza == []


def test_dos_etapas_con_el_mismo_id_no_se_pisan(simular, salida, monkeypatch):
    simular([REQ], [hallazgo(id="H-101")])
    monkeypatch.setattr(reglas, "aplicar", lambda *args, **kw: [hallazgo(id="H-101", origen="regla", ubicacion="otra")])
    monkeypatch.setattr(critico, "consistencia", lambda *args, **kw: [hallazgo(id="H-101", origen="critico")])
    final = correr()
    assert [(h.id, h.origen) for h in final["hallazgos"]] == [
        ("H-101", "auditor"), ("H-101-2", "regla"), ("H-101-3", "critico")]