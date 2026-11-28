"""Grafo: banderas de etapa, modo lote, robustez y CLI desatendida · puesto 5.

Sin red: el extractor y el auditor reales se simulan con monkeypatch y las salidas van a tmp_path.
"""

import csv
import json
import os
import re
import threading
import types
import uuid
from pathlib import Path

import pytest

import src.grafo as grafo
import src.informe as informe
from src.agentes import auditor, critico, extractor, figuras, reglas
from src.agentes.comun import cargar_fixture
from src.esquemas import Cita, Clausula, Documento, Hallazgo, Parametro, Requisito, SaludDocumento, Veredicto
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


@pytest.fixture(autouse=True)
def sin_vision(monkeypatch):
    """La visión de verdad no se llama nunca: cada test pone el `nodo` que necesita."""
    monkeypatch.setattr(figuras, "nodo", lambda estado: {}, raising=False)


MODULO_EXTRA = grafo.modulo_extra  # el de verdad, para los tests que usan los módulos si existen


SALUD_VACIA = types.SimpleNamespace(evaluar=lambda rutas, **kw: [])  # stub de src/agentes/salud.py (puesto 1)


@pytest.fixture(autouse=True)
def sin_reglas_extra(monkeypatch):
    """El grafo no depende de los módulos del puesto 1 (reglas extra y salud): cada test pone los que necesita.

    Salud es un stub que no da semáforo: sin el módulo, el grafo deja un error y los tests que miran `errores` fallarían.
    """
    monkeypatch.setattr(grafo, "modulo_extra", lambda nombre: SALUD_VACIA if nombre == grafo.SALUD else None)


@pytest.fixture
def simular(monkeypatch):
    """Sustituye el extractor y el auditor reales por datos fijos."""

    def _simular(requisitos=(), hallazgos=()):
        monkeypatch.setattr(extractor, "extraer", lambda *args, **kw: list(requisitos))
        for funcion in ("documentos", "parametros", "clausulas_estandar", "avisos"):  # las de verdad abrirían los PDF falsos
            monkeypatch.setattr(extractor, funcion, lambda rutas: [], raising=False)
        # La criba de verdad también los abriría (y los descartaría): aquí pasan todos (se prueba con PDF de verdad abajo)
        monkeypatch.setattr(grafo, "pasar_criba", lambda documentos, rutas, carpeta: {
            "documentos": list(rutas), "descartados": [], "avisos": [], "errores": []})
        monkeypatch.setattr(auditor, "auditar", lambda *args, **kw: [h.model_copy(deep=True) for h in hallazgos])

    return _simular


@pytest.fixture
def normativa(tmp_path, monkeypatch):
    """Normativa «real» de mentira: la de los fixtures, en el sitio de datos/normativa.json."""
    ruta = tmp_path / "normativa.json"
    ruta.write_text(json.dumps([c.model_dump(mode="json") for c in CLAUSULAS]), encoding="utf-8")
    monkeypatch.setattr(grafo, "NORMATIVA", ruta)
    return ruta


@pytest.fixture
def corpus(tmp_path):
    """Carpeta con PDF falsos: uno de ellos en una subcarpeta y con la extensión en mayúsculas."""
    carpeta = tmp_path / "corpus"
    (carpeta / "01_especificaciones").mkdir(parents=True)
    (carpeta / "01_especificaciones" / "SRS-SEC-DEMO.PDF").write_bytes(b"%PDF-1.4 falso")
    (carpeta / "enunciado.pdf").write_bytes(b"%PDF-1.4 ajeno")
    (carpeta / "notas.txt").write_text("no es un PDF", encoding="utf-8")
    (carpeta / "carpeta.pdf").mkdir()
    return carpeta


@pytest.fixture(autouse=True)
def sin_azure(monkeypatch):
    """`main` no comprueba los servicios de verdad: sin red aunque haya .env (se prueba en test_servicios.py)."""
    monkeypatch.setattr("src.servicios.informar", lambda *args, **kw: {})


def hallazgo(**kw):
    base = dict(id="H-1", tipo="No cumple", requisito_ids=["DEM-SEC-001"], veredicto="No cumple", justificacion="j",
                confianza=0.9, documento="SRS-SEC-DEMO", clausula="IS.I.OR.245",
                citas=[Cita(clausula_id="IS.I.OR.245", texto_literal="durante un periodo de retención definido")])
    return Hallazgo(**{**base, **kw})


def correr(**entrada):
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    return construir().invoke({"demo": False, "modo_lote": True, "clausulas": CLAUSULAS, **entrada}, config)


def errores_del_resumen(texto):
    """Líneas de «Errores (n):» en el resumen de la CLI."""
    if "Errores (" not in texto:
        return []
    return [linea.strip() for linea in texto.split("Errores (", 1)[1].splitlines()[1:] if linea.startswith("  ")]


def leer_csv(ruta):
    with open(ruta, encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------- Supervisor con banderas


def test_supervisor_solo_mira_banderas():
    estado = {}
    orden = []
    banderas = {"extractor": "extraccion_hecha", "salud": "salud_hecha", "auditor": "auditor_hecho", "figuras": "figuras_hechas",
                "reglas": "reglas_hechas", "trazabilidad": "trazabilidad_hecha", "critico": "critica_hecha",
                "revision_humana": "revision_hecha"}
    for _ in banderas:
        paso = supervisor(estado)["siguiente"]
        orden.append(paso)
        estado[banderas.get(paso)] = True  # sin requisitos ni hallazgos en ningún momento
    assert orden == list(banderas) and supervisor(estado)["siguiente"] == "informe"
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


STD = Clausula(id="STD-SEC-001 §4.2", titulo="t", texto="Revocación en 24 horas.", tipo="estandar", parte="STD",
               fuente="STD-SEC-001")


def test_los_apartados_del_estandar_se_piden_si_el_nodo_no_los_deja_y_llegan_al_auditor(simular, salida, corpus, monkeypatch):
    simular([REQ])
    pedidos, vistos = [], []
    monkeypatch.setattr(extractor, "clausulas_estandar", lambda rutas: pedidos.append(rutas) or [STD], raising=False)
    monkeypatch.setattr(auditor, "nodo", lambda estado: vistos.append(estado["clausulas"]) or {"hallazgos": []})
    rutas = grafo.buscar_pdf(str(corpus))
    final = correr(documentos=rutas)
    assert pedidos == [rutas] and vistos == [CLAUSULAS + [STD]] and final["errores"] == []
    assert final["clausulas_sin_cubrir"] and STD.id not in final["clausulas_sin_cubrir"]  # el estándar no es Part-IS


def test_si_fallan_los_apartados_del_estandar_queda_la_normativa_y_se_apunta(simular, monkeypatch):
    simular([REQ])
    monkeypatch.setattr(extractor, "clausulas_estandar", falla(KeyError("§4")), raising=False)
    res = grafo.paso_extractor({"documentos": ["a.pdf"], "clausulas": CLAUSULAS})
    assert "clausulas" not in res and res["errores"] == ["extractor.clausulas_estandar: KeyError: '§4'"]  # no se toca
    monkeypatch.delattr(extractor, "clausulas_estandar")
    assert grafo.paso_extractor({"documentos": ["a.pdf"]})["errores"] == []  # sin la función, no es un error


@pytest.mark.parametrize("devuelto", [{}, {"clausulas": []}])
def test_sin_apartados_del_estandar_la_normativa_se_queda(simular, salida, corpus, monkeypatch, devuelto):
    simular([REQ], [hallazgo()])
    monkeypatch.setattr(extractor, "nodo", lambda estado: {"requisitos": [REQ], **devuelto})
    final = correr(documentos=grafo.buscar_pdf(str(corpus)))
    assert final["clausulas"] == CLAUSULAS and final["errores"] == [] and ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}


def test_las_reglas_reciben_parametros_documentos_y_una_lista_de_hallazgos(monkeypatch):
    visto = {}
    monkeypatch.setattr(reglas, "nodo", lambda estado: visto.update(estado) or {"hallazgos": estado["hallazgos"]})
    res = grafo.paso_reglas({"parametros": [PARAM], "documentos_info": [DOC]})  # sin hallazgos: el auditor ha fallado
    assert (visto["parametros"], visto["documentos_info"]) == ([PARAM], [DOC])
    assert (visto["requisitos"], visto["hallazgos"], res["hallazgos"]) == ([], [], [])


def test_ids_repetidos_se_renombran_y_se_anota():
    hs = grafo.ids_unicos([hallazgo(id="H-1"), hallazgo(id="H-1"), hallazgo(id="H-1-2"), hallazgo(id="H-2")])
    assert [h.id for h in hs] == ["H-1", "H-1-3", "H-1-2", "H-2"]
    assert hs[1].traza == ["grafo: ID H-1 repetido, pasa a H-1-3"] and hs[0].traza == []


def test_tras_las_reglas_los_ids_ya_son_unicos(monkeypatch):
    monkeypatch.setattr(reglas, "nodo", lambda estado: {"hallazgos": [*estado["hallazgos"], hallazgo(id="H-1", origen="regla")]})
    assert [h.id for h in grafo.paso_reglas({"hallazgos": [hallazgo(id="H-1")]})["hallazgos"]] == ["H-1", "H-1-2"]


# ---------------------------------------------------------------- Reglas extra (proveedores, cruces), en la etapa de reglas


def pasa(estado):
    """`reglas.nodo` que no añade nada."""
    return {"hallazgos": estado["hallazgos"]}


def modulos(**por_nombre):
    """`modulo_extra` de mentira: el módulo de cada nombre, o una función que lo «importa» (y puede fallar).

    Salud, si no se dice otra cosa, es el stub sin semáforo (ver `sin_reglas_extra`)."""
    por_nombre = {grafo.SALUD: SALUD_VACIA, **por_nombre}
    return lambda nombre: (v() if callable(v := por_nombre.get(nombre)) else v)


def proveedores_con(**funciones):
    return modulos(proveedores=types.SimpleNamespace(**funciones))


def test_proveedores_se_suman_tras_las_reglas_sin_duplicar_documento_y_ubicacion(monkeypatch):
    ya = hallazgo(id="H-1", documento="SUP-SEC-X", ubicacion="Tabla 1 (§2), P-01")
    regla = hallazgo(id="R-1", origen="regla", documento="SUP-SEC-X", ubicacion="Tabla 2 (§3)")
    monkeypatch.setattr(reglas, "nodo", lambda estado: {"hallazgos": [*estado["hallazgos"], regla]})
    otra = dict(origen="regla", documento="SUP-SEC-X")
    vistos = []

    def nodo(estado):  # como el de verdad: devuelve lo que había más lo suyo
        vistos.append([h.id for h in estado["hallazgos"]])
        return {"hallazgos": [*estado["hallazgos"],
                              hallazgo(id="PRV-001", ubicacion="Tabla 1 (§2), P-01", **otra),  # ya la tiene el auditor
                              hallazgo(id="PRV-002", ubicacion="Tabla 1 (§2), P-04", **otra),
                              hallazgo(id="PRV-003", ubicacion="Tabla 1 (§2), P-04", **otra),  # repetida entre las suyas
                              hallazgo(id="R-1", ubicacion="Tabla 3 (§4), Formación", **otra)]}  # mismo ID que una regla

    monkeypatch.setattr(grafo, "modulo_extra", proveedores_con(nodo=nodo, aplicar=pytest.fail))
    res = grafo.paso_reglas({"hallazgos": [ya]})
    assert vistos == [["H-1", "R-1"]]  # ve también lo de las reglas
    assert [(h.id, h.ubicacion) for h in res["hallazgos"]] == [
        ("H-1", "Tabla 1 (§2), P-01"), ("R-1", "Tabla 2 (§3)"), ("PRV-002", "Tabla 1 (§2), P-04"),
        ("R-1-2", "Tabla 3 (§4), Formación")]
    assert res["errores"] == [] and res["reglas_hechas"]


def test_sin_nodo_de_proveedores_se_usa_aplicar_con_parametros_y_documentos(monkeypatch):
    monkeypatch.setattr(reglas, "nodo", pasa)
    recibido = []

    def aplicar(requisitos, parametros, documentos):
        recibido.append((requisitos, parametros, documentos))
        return [hallazgo(id="PRV-001", origen="regla", ubicacion="Tabla 1 (§2), P-02").model_dump()]  # también un dict

    monkeypatch.setattr(grafo, "modulo_extra", proveedores_con(aplicar=aplicar))
    res = grafo.paso_reglas({"requisitos": [REQ], "parametros": [PARAM], "documentos_info": [DOC]})
    assert recibido == [([REQ], [PARAM], [DOC])]
    assert [h.id for h in res["hallazgos"]] == ["PRV-001"] and isinstance(res["hallazgos"][0], Hallazgo)


@pytest.mark.parametrize("modulo", [None, types.SimpleNamespace(), types.SimpleNamespace(nodo="no es una función")])
def test_sin_modulo_o_sin_funciones_de_proveedores_quedan_las_reglas(monkeypatch, modulo):
    monkeypatch.setattr(reglas, "nodo", lambda estado: {"hallazgos": [hallazgo(origen="regla")]})
    monkeypatch.setattr(grafo, "modulo_extra", modulos(proveedores=modulo))
    res = grafo.paso_reglas({})
    assert [h.id for h in res["hallazgos"]] == ["H-1"] and res["errores"] == []


def falla_al_importar():
    raise ImportError("cannot import name '_fecha' from 'src.agentes.reglas'")


@pytest.mark.parametrize("modulo, error", [
    (proveedores_con(nodo=lambda estado: {}["requisitos"]), "proveedores: KeyError: 'requisitos'"),
    (proveedores_con(nodo=lambda estado: {"hallazgos": [{"id": "PRV-001"}]}), "proveedores: ValidationError"),
    (modulos(proveedores=falla_al_importar), "proveedores: ImportError: cannot import name '_fecha'"),
])
def test_si_fallan_los_proveedores_hay_error_y_quedan_las_reglas(monkeypatch, modulo, error):
    monkeypatch.setattr(reglas, "nodo", lambda estado: {"hallazgos": [*estado["hallazgos"], hallazgo(id="R-1", origen="regla")]})
    monkeypatch.setattr(grafo, "modulo_extra", modulo)
    res = grafo.paso_reglas({"hallazgos": [hallazgo()]})
    assert [h.id for h in res["hallazgos"]] == ["H-1", "R-1"] and res["reglas_hechas"]
    assert len(res["errores"]) == 1 and res["errores"][0].startswith(error)


def test_con_proveedores_rotos_el_csv_sale_con_auditor_y_reglas(simular, salida, monkeypatch):
    simular([REQ, RECOMENDACION], [hallazgo()])
    monkeypatch.setattr(grafo, "modulo_extra", proveedores_con(nodo=falla(RuntimeError("roto"))))
    final = correr()
    assert final["errores"] == ["proveedores: RuntimeError: roto"]
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)", "DEM-SEC-005 (§6.3)"}


def test_los_hallazgos_de_proveedores_llegan_al_csv(simular, salida, monkeypatch):
    fila = Requisito(id="P-03", texto="ID: P-03 · Pregunta: ¿Cifra los datos en reposo? · Respuesta: No",
                     documento="SUP-SEC-DEMO", ubicacion="Tabla 1 (§2), P-03", canal="tabla")
    simular([REQ, fila], [hallazgo()])  # la trazabilidad verifica la cita del proveedor contra su fila
    nuevo = hallazgo(id="PRV-001", origen="regla", documento="SUP-SEC-DEMO", ubicacion="Tabla 1 (§2), P-03",
                     citas=[Cita(clausula_id="SUP-SEC-DEMO P-03", texto_literal="No", tipo="documento")])
    monkeypatch.setattr(grafo, "modulo_extra",
                        proveedores_con(nodo=lambda estado: {"hallazgos": [*estado["hallazgos"], nuevo]}))
    final = correr()
    assert final["errores"] == []
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)", "Tabla 1 (§2), P-03"}


def test_con_el_modulo_real_de_proveedores_si_esta(monkeypatch):
    pytest.importorskip("src.agentes.proveedores")
    monkeypatch.setattr(grafo, "modulo_extra", lambda nombre: MODULO_EXTRA(nombre) if nombre == "proveedores" else None)
    monkeypatch.setattr(reglas, "nodo", pasa)
    pregunta = Requisito(id="P-01", texto="P-01 ¿Se autoriza la subcontratación? No", documento="SUP-SEC-DEMO",
                         ubicacion="Tabla 1 (§2), P-01", canal="tabla",
                         columnas={"ID": "P-01", "Pregunta": "¿Cifra los datos en reposo?", "Respuesta": "No"})
    res = grafo.paso_reglas({"requisitos": [pregunta], "hallazgos": [hallazgo(id="PRV-001", ubicacion="otra")]})
    assert res["errores"] == []
    assert [(h.id, h.documento, h.ubicacion) for h in res["hallazgos"]][1:] == [
        ("PRV-001-2", "SUP-SEC-DEMO", "Tabla 1 (§2), P-01")]


def test_las_reglas_extra_son_proveedores_y_cruces_en_ese_orden():
    assert grafo.REGLAS_EXTRA == ("proveedores", "cruces")


def test_cada_modulo_extra_ve_lo_anterior_y_no_repite_documento_y_ubicacion(monkeypatch):
    monkeypatch.setattr(reglas, "nodo", lambda estado: {"hallazgos": [*estado["hallazgos"], hallazgo(id="R-1", origen="regla")]})
    otra = dict(origen="regla", documento="IVS-SEC-X")
    vistos = {}

    def nodo(nombre, suyos):
        def _nodo(estado):
            vistos[nombre] = [h.id for h in estado["hallazgos"]]
            return {"hallazgos": [*estado["hallazgos"], *suyos]}
        return types.SimpleNamespace(nodo=_nodo)

    monkeypatch.setattr(grafo, "modulo_extra", modulos(
        proveedores=nodo("proveedores", [hallazgo(id="PRV-001", ubicacion="Tabla 2 (§3)", **otra)]),
        cruces=nodo("cruces", [hallazgo(id="CRU-001", ubicacion="Tabla 2 (§3)", **otra),  # ya la tiene proveedores
                               hallazgo(id="CRU-002", ubicacion="Tabla 3 (§4), MDR-SEC-021", **otra)])))
    res = grafo.paso_reglas({"hallazgos": [hallazgo()]})
    assert vistos == {"proveedores": ["H-1", "R-1"], "cruces": ["H-1", "R-1", "PRV-001"]}
    assert [h.id for h in res["hallazgos"]] == ["H-1", "R-1", "PRV-001", "CRU-002"] and res["errores"] == []


@pytest.mark.parametrize("roto", ["proveedores", "cruces"])
def test_si_falla_un_modulo_extra_siguen_los_demas(monkeypatch, roto):
    monkeypatch.setattr(reglas, "nodo", pasa)
    sanos = {"proveedores": hallazgo(id="PRV-001", origen="regla", ubicacion="P-01"),
             "cruces": hallazgo(id="CRU-001", origen="regla", ubicacion="Tabla 3 (§4)")}
    def modulo(nombre):
        if nombre == roto:
            return types.SimpleNamespace(nodo=falla(RuntimeError(f"{nombre} roto")))
        return types.SimpleNamespace(aplicar=lambda *args: [sanos[nombre]])
    monkeypatch.setattr(grafo, "modulo_extra", modulos(proveedores=modulo("proveedores"), cruces=modulo("cruces")))
    res = grafo.paso_reglas({"hallazgos": [hallazgo()]})
    otro = "cruces" if roto == "proveedores" else "proveedores"
    assert [h.id for h in res["hallazgos"]] == ["H-1", sanos[otro].id]
    assert res["errores"] == [f"{roto}: RuntimeError: {roto} roto"]


def test_con_los_modulos_reales_de_reglas_extra_si_estan(monkeypatch):
    for nombre in grafo.REGLAS_EXTRA:
        pytest.importorskip(f"src.agentes.{nombre}")
    monkeypatch.setattr(grafo, "modulo_extra", MODULO_EXTRA)
    monkeypatch.setattr(reglas, "nodo", pasa)
    requisitos = cargar_fixture("requisitos_ejemplo", Requisito)
    res = grafo.paso_reglas({"requisitos": requisitos, "hallazgos": [hallazgo()], "parametros": [PARAM], "documentos_info": [DOC]})
    assert res["errores"] == [] and res["hallazgos"][0].id == "H-1"


def test_dos_etapas_con_el_mismo_id_no_se_pisan(simular, salida, monkeypatch):
    simular([REQ], [hallazgo(id="H-101")])
    monkeypatch.setattr(reglas, "aplicar", lambda *args, **kw: [hallazgo(id="H-101", origen="regla", ubicacion="otra")])
    monkeypatch.setattr(critico, "consistencia", lambda *args, **kw: [hallazgo(id="H-101", origen="critico")])
    final = correr()
    assert [(h.id, h.origen) for h in final["hallazgos"]] == [
        ("H-101", "auditor"), ("H-101-2", "regla"), ("H-101-3", "critico")]


# ---------------------------------------------------------------- Salud por documento (semáforo, detrás del extractor)

TRES = [{"archivo": "SRS-SEC-DEMO.pdf", "codigo": "SRS-SEC-DEMO", "estado": "verde", "motivos": []},
        {"archivo": "REG-DEMO.pdf", "codigo": "REG-DEMO", "estado": "Ámbar", "motivos": ["3 de 12 filas sin fecha"]},
        {"archivo": "ESCANEO.pdf", "codigo": "", "estado": "rojo", "motivos": ["0 requisitos en 4 páginas"]}]


def salud_con(evaluar):
    """`modulo_extra` con un salud.py de mentira (la firma del puesto 1); lo demás, sin módulo."""
    return modulos(salud=types.SimpleNamespace(evaluar=evaluar))


def tres_estados(vistos=None):
    """`evaluar` de mentira que da un documento de cada color y apunta con qué se le llama."""
    def evaluar(rutas, documentos=None, requisitos=None, avisos=None):
        if vistos is not None:
            vistos.append({"rutas": rutas, "documentos": documentos, "requisitos": requisitos, "avisos": avisos})
        return [dict(s) for s in TRES]
    return evaluar


def test_la_salud_va_justo_detras_del_extractor_y_llega_al_informe(simular, salida, monkeypatch):
    simular([REQ], [hallazgo()])
    monkeypatch.setattr(extractor, "documentos", lambda rutas: [DOC], raising=False)
    monkeypatch.setattr(extractor, "avisos", lambda rutas: ["ESCANEO.pdf: escaneado, se lee con OCR"], raising=False)
    vistos = []
    monkeypatch.setattr(grafo, "modulo_extra", salud_con(tres_estados(vistos)))
    (pdf := salida.parent / "SRS-SEC-DEMO.pdf").write_bytes(b"%PDF-1.4")  # el informe calcula su sha256
    final = correr(documentos=[str(pdf)])
    assert list(final["tiempos"])[:3] == ["extractor", "salud", "auditor"] and final["errores"] == []
    [v] = vistos  # lo que dejó el extractor, antes del auditor
    assert v["rutas"] == [str(pdf)] and v["documentos"] == [DOC] and v["requisitos"] == [REQ]
    assert "ESCANEO.pdf: escaneado, se lee con OCR" in v["avisos"]
    assert [(s.codigo, s.estado, s.motivos) for s in final["salud"]] == [
        ("SRS-SEC-DEMO", "verde", []), ("REG-DEMO", "ambar", ["3 de 12 filas sin fecha"]),
        ("", "rojo", ["0 requisitos en 4 páginas"])]
    guardado = json.loads((salida / "informe.json").read_text(encoding="utf-8"))["salud"]
    assert [s["estado"] for s in guardado] == ["verde", "ambar", "rojo"]
    html = (salida / "informe.html").read_text(encoding="utf-8").split("Salud de los documentos", 1)[1]
    assert "1 rojo" in html and "1 ámbar" in html and "1 verde" in html
    assert "ESCANEO.pdf" in html and "3 de 12 filas sin fecha" in html


def test_con_ocr_dudoso_sus_hallazgos_van_a_revision_y_no_al_csv(simular, salida, monkeypatch):
    """Salvaguarda del crítico: confianza media del OCR < critico.UMBRAL_OCR_DUDOSO → Requiere revisión, fuera del CSV."""
    otro = hallazgo(id="H-2", documento="OTRO-DOC", ubicacion="§2")
    simular([REQ], [hallazgo(), otro])
    dudoso = {"archivo": "SRS-SEC-DEMO.pdf", "codigo": "SRS-SEC-DEMO", "estado": "ambar",
              "motivos": ["confianza media del OCR 56 % (< 80 %)"], "confianza_ocr": 0.56}
    monkeypatch.setattr(grafo, "modulo_extra", salud_con(lambda rutas, **kw: [dudoso]))
    final = correr()
    veredictos = {h.documento: h.veredicto for h in final["hallazgos"]}
    assert veredictos == {"SRS-SEC-DEMO": Veredicto.REVISAR, "OTRO-DOC": Veredicto.NO_CUMPLE}
    assert {(f["documento"], f["ubicacion"]) for f in leer_csv(salida / "respuestas.csv")} == {("OTRO-DOC", "§2")}
    guardado = json.loads((salida / "informe.json").read_text(encoding="utf-8"))
    [h] = [h for h in guardado["hallazgos"] if h["documento"] == "SRS-SEC-DEMO"]
    assert h["veredicto"] == "Requiere revisión" and any("crítico: OCR dudoso" in t for t in h["traza"])
    assert guardado["salud"][0]["confianza_ocr"] == 0.56


def test_la_salud_no_cambia_lo_que_se_audita_ni_el_csv(simular, salida, monkeypatch):
    """Aunque toque lo que recibe, el grafo solo se queda con el semáforo."""
    simular([REQ], [hallazgo()])
    final_sin = correr()
    antes = (salida / "respuestas.csv").read_bytes()

    def destrozar(rutas, documentos=None, requisitos=None, avisos=None):
        for lista in (rutas, documentos, requisitos, avisos):
            lista.clear()
        return [dict(s) for s in TRES]

    monkeypatch.setattr(grafo, "modulo_extra", salud_con(destrozar))
    final = correr()
    assert final["requisitos"] == final_sin["requisitos"] == [REQ]
    assert [h.id for h in final["hallazgos"]] == [h.id for h in final_sin["hallazgos"]] == ["H-1"]
    assert (salida / "respuestas.csv").read_bytes() == antes and len(final["salud"]) == 3


def test_sin_modulo_de_salud_queda_un_error_y_se_sigue(simular, salida, monkeypatch):
    simular([REQ], [hallazgo()])
    monkeypatch.setattr(grafo, "modulo_extra", lambda nombre: None)
    final = correr()
    assert final["errores"] == [grafo.SIN_SALUD] and final["salud"] == []
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}
    assert not re.match(r"^(\w+): ([A-Za-z_][\w.]*): ", grafo.SIN_SALUD)  # evaluacion.medir no la cuenta como etapa caída


def test_un_modulo_de_salud_sin_evaluar_es_como_si_no_estuviera(monkeypatch):
    monkeypatch.setattr(grafo, "modulo_extra", modulos(salud=types.SimpleNamespace(nodo=lambda estado: {})))
    assert grafo.paso_salud({})["errores"] == [grafo.SIN_SALUD]


def test_si_la_salud_lanza_queda_un_error_y_se_sigue(simular, salida, monkeypatch):
    simular([REQ], [hallazgo()])
    monkeypatch.setattr(grafo, "modulo_extra", salud_con(lambda rutas, **kw: (_ for _ in ()).throw(RuntimeError("roto"))))
    final = correr()
    assert final["errores"] == ["salud: RuntimeError: roto"] and final["salud"] == []
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"} and final["auditor_hecho"]


def test_un_semaforo_que_no_valida_se_quita_y_los_demas_se_quedan(monkeypatch):
    raros = [*TRES, {"archivo": "MAL.pdf", "estado": "morado"}, {"estado": "verde"}, "no es un dict"]
    monkeypatch.setattr(grafo, "modulo_extra", salud_con(lambda rutas, **kw: raros))
    res = grafo.paso_salud({})
    assert [s.estado for s in res["salud"]] == ["verde", "ambar", "rojo"]
    [error] = res["errores"]
    assert error.startswith("salud: 3 semáforos no validan") and "MAL.pdf" in error
    assert not re.match(r"^(\w+): ([A-Za-z_][\w.]*): ", error)  # no es una etapa caída


@pytest.mark.parametrize("devuelve", [[], None])
def test_si_la_salud_no_da_nada_no_hay_semaforo_ni_error(monkeypatch, devuelve):
    monkeypatch.setattr(grafo, "modulo_extra", salud_con(lambda rutas, **kw: devuelve))
    assert grafo.paso_salud({}) == {"salud": [], "salud_hecha": True, "errores": []}


def test_si_no_se_puede_importar_salud_queda_un_error(monkeypatch):
    monkeypatch.setattr(grafo, "modulo_extra", modulos(salud=lambda: (_ for _ in ()).throw(SyntaxError("mal"))))
    res = grafo.paso_salud({"requisitos": [REQ]})
    assert res["errores"] == ["salud: SyntaxError: mal"] and res["salud_hecha"]


def test_en_demo_sin_modulo_la_salud_sale_del_fixture(monkeypatch):
    monkeypatch.setattr(grafo, "modulo_extra", lambda nombre: None)
    res = grafo.paso_salud({"demo": True})
    assert res["salud"] == cargar_fixture("salud_ejemplo", SaludDocumento) and "errores" not in res


# ---------------------------------------------------------------- Figuras (visión)

PROSA = Requisito(id="§2.2", texto="Todo el tráfico exterior termina en la DMZ antes de llegar a la zona operativa.",
                  documento="SRS-SEC-DEMO", ubicacion="§2.2")
FIGURA = Requisito(id="Figura 1", texto="Figura 1. Arquitectura del sistema.", documento="SRS-SEC-DEMO", canal="figura",
                   ubicacion="Figura 1 (§2.2)", tabla="Figura 1", referencias=["2.2"])
COMPLETADA = FIGURA.model_copy(update={
    "texto": "Figura 1. Arquitectura del sistema. — Elementos: MCC, red exterior, zona operativa",
    "figuras": ["arquitectura: Figura 1. Arquitectura del sistema."]})


def de_figura(**kw):
    """El hallazgo que da `figuras.nodo`: Inconsistencia con una frase literal del documento."""
    return hallazgo(**{**dict(id="VLM-001", tipo="Inconsistencia", requisito_ids=["Figura 1"], origen="vlm", canal="figura",
                              ubicacion="Figura 1 (§2.2)",
                              citas=[Cita(clausula_id="SRS-SEC-DEMO §2.2", tipo="documento",
                                          texto_literal="Todo el tráfico exterior termina en la DMZ")]), **kw})


def ver(monkeypatch, *, requisitos=None, hallazgos=None, **resto):
    """`figuras.nodo` que devuelve eso. La lista que devuelve `ver` recoge el estado con el que se le llama."""
    res, estados = {k: v for k, v in (("requisitos", requisitos), ("hallazgos", hallazgos)) if v is not None}, []
    monkeypatch.setattr(figuras, "nodo", lambda estado: estados.append(estado) or {**res, **resto}, raising=False)
    return estados


def test_la_figura_completada_sustituye_a_la_del_extractor_y_su_hallazgo_sale_verificado(simular, salida, monkeypatch):
    simular([PROSA, FIGURA, REQ], [hallazgo()])
    ver(monkeypatch, requisitos=[COMPLETADA], hallazgos=[de_figura()])
    final = correr()
    assert final["requisitos"] == [PROSA, COMPLETADA, REQ] and final["errores"] == []  # en su sitio y una sola vez
    [vlm] = [h for h in final["hallazgos"] if h.origen == "vlm"]
    assert vlm.id == "VLM-001" and [c.verificada for c in vlm.citas] == [True]
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)", "Figura 1 (§2.2)"}


def test_una_cita_inventada_de_una_figura_no_sale_verificada(simular, salida, monkeypatch):
    simular([PROSA, FIGURA])
    inventada = Cita(clausula_id="SRS-SEC-DEMO §2.2", tipo="documento", texto_literal="No hay DMZ", verificada=True)
    ver(monkeypatch, requisitos=[COMPLETADA], hallazgos=[de_figura(citas=[inventada])])
    [vlm] = correr()["hallazgos"]
    assert [c.verificada for c in vlm.citas] == [False]


def test_las_figuras_van_despues_del_auditor_y_antes_de_las_reglas(simular, salida, monkeypatch):
    simular([FIGURA], [hallazgo()])
    de_vision, de_reglas = ver(monkeypatch, requisitos=[COMPLETADA], hallazgos=[de_figura()]), []
    monkeypatch.setattr(reglas, "nodo", lambda e: de_reglas.append(e) or {"hallazgos": e["hallazgos"]})
    final = correr()
    assert list(final["tiempos"])[:6] == ["extractor", "salud", "auditor", "figuras", "reglas", "trazabilidad"]
    assert [[h.id for h in e["hallazgos"]] for e in (*de_vision, *de_reglas)] == [["H-1"], ["H-1", "VLM-001"]]
    assert [e["requisitos"] for e in (*de_vision, *de_reglas)] == [[FIGURA], [COMPLETADA]]


def test_una_figura_que_no_tenia_el_extractor_se_anade_al_final(monkeypatch):
    ver(monkeypatch, requisitos=[COMPLETADA])
    otra = FIGURA.model_copy(update={"documento": "OTRO"})  # la misma «Figura 1» de otro documento no es la misma
    assert grafo.paso_figuras({"requisitos": [REQ, otra]})["requisitos"] == [REQ, otra, COMPLETADA]


def test_los_ids_repetidos_del_extractor_se_conservan(monkeypatch):
    repetido = REQ.model_copy(update={"texto": "Otro texto con el mismo ID."})  # lo buscan las reglas
    antes = [REQ, repetido, FIGURA]
    for devueltos in ([COMPLETADA], [REQ, repetido, COMPLETADA], [COMPLETADA, COMPLETADA]):
        ver(monkeypatch, requisitos=devueltos)
        assert grafo.paso_figuras({"requisitos": antes})["requisitos"] == [REQ, repetido, COMPLETADA]
    assert antes == [REQ, repetido, FIGURA]  # la lista del estado no se cambia por debajo


def test_la_vision_no_puede_cambiar_un_requisito_que_no_es_figura(monkeypatch):
    ver(monkeypatch, requisitos=[REQ.model_copy(update={"texto": "Reescrito."})])
    assert grafo.paso_figuras({"requisitos": [REQ]})["requisitos"] == [REQ]


def test_los_hallazgos_de_figura_se_suman_sin_repetir_ni_perder_ninguno(monkeypatch):
    auditado = hallazgo(id="VLM-001")
    ver(monkeypatch, hallazgos=[auditado, de_figura()])  # también vale si devuelve los que ya había
    res = grafo.paso_figuras({"hallazgos": [auditado, hallazgo(id="H-2")]})
    assert [(h.id, h.origen) for h in res["hallazgos"]] == [("VLM-001", "auditor"), ("H-2", "auditor"), ("VLM-001-2", "vlm")]


@pytest.mark.parametrize("devuelto", [{}, None])
def test_si_no_hay_nada_nuevo_se_queda_lo_que_habia(monkeypatch, devuelto):
    monkeypatch.setattr(figuras, "nodo", lambda estado: devuelto, raising=False)
    res = grafo.paso_figuras({"requisitos": [REQ], "hallazgos": [hallazgo()]})
    assert (res["requisitos"], [h.id for h in res["hallazgos"]], res["avisos"]) == ([REQ], ["H-1"], [])


@pytest.mark.parametrize("con_nodo", [True, False])
def test_si_no_se_revisa_ninguna_figura_se_avisa(simular, salida, monkeypatch, con_nodo):
    if not con_nodo:
        monkeypatch.delattr(figuras, "nodo")
    simular([FIGURA, REQ], [hallazgo()])
    final = correr()
    assert final["avisos"] == ["figuras: no se ha revisado ninguna de las 1 figuras"] and final["errores"] == []
    assert final["requisitos"] == [FIGURA, REQ] and ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}


def test_los_avisos_y_errores_de_figuras_llegan_al_resumen(simular, salida, monkeypatch):
    simular([FIGURA])
    ver(monkeypatch, avisos=["figuras: 1 sin PNG"], errores=["figuras: 3 fallos de visión"])
    final = correr()
    assert (final["avisos"], final["errores"]) == (["figuras: 1 sin PNG"], ["figuras: 3 fallos de visión"])


def test_si_fallan_las_figuras_el_csv_sale_con_el_resto(simular, salida, monkeypatch):
    simular([REQ, FIGURA, RECOMENDACION], [hallazgo()])
    monkeypatch.setattr(figuras, "nodo", falla(RuntimeError("sin visión")))
    final = correr()
    assert final["errores"] == ["figuras: RuntimeError: sin visión"] and FIGURA in final["requisitos"]
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)", "DEM-SEC-005 (§6.3)"}


def test_tras_reevaluar_no_se_vuelven_a_mirar_las_figuras(simular, salida, monkeypatch):
    simular([REQ], [hallazgo(confianza=0.4)])
    monkeypatch.setattr(auditor, "reevaluar", lambda h, *args, **kw: h)
    estados = ver(monkeypatch, hallazgos=[de_figura()])
    final = correr()
    assert len(estados) == 1 and final["rondas_critico"] == critico.MAX_RONDAS


# ---------------------------------------------------------------- Robustez: cada etapa puede fallar

RECOMENDACION = Requisito(id="DEM-SEC-005", texto="Se recomienda cifrar los datos.", documento="SRS-SEC-DEMO",
                          ubicacion="DEM-SEC-005 (§6.3)")


def ubicaciones(carpeta):
    assert validar_csv(carpeta / "respuestas.csv") == []
    return {f["ubicacion"] for f in leer_csv(carpeta / "respuestas.csv")}


def test_si_falla_el_auditor_el_csv_sale_con_las_reglas(simular, salida, monkeypatch):
    simular([REQ, RECOMENDACION])
    monkeypatch.setattr(auditor, "auditar", falla(RuntimeError("sin Azure")))
    final = correr()
    assert final["errores"] == ["auditor: RuntimeError: sin Azure"]
    assert ubicaciones(salida) == {"DEM-SEC-005 (§6.3)"}


def test_si_fallan_las_reglas_el_csv_sale_con_el_auditor(simular, salida, monkeypatch):
    simular([REQ, RECOMENDACION], [hallazgo()])
    monkeypatch.setattr(reglas, "aplicar", falla(KeyError("columna")))
    final = correr()
    assert len(final["errores"]) == 1 and final["errores"][0].startswith("reglas: KeyError")
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}


def test_si_falla_la_trazabilidad_o_el_critico_se_sigue(simular, salida, monkeypatch):
    simular([REQ], [hallazgo()])
    monkeypatch.setattr(critico, "consistencia", falla(RuntimeError("critico roto")))
    final = correr(clausulas=[])  # sin normativa: la trazabilidad no puede verificar nada
    assert [e.split(":")[0] for e in final["errores"]] == ["trazabilidad", "critico"]
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}


def test_si_falla_la_reevaluacion_no_se_repite(simular, salida, monkeypatch):
    simular([REQ], [hallazgo(confianza=0.4)])
    monkeypatch.setattr(auditor, "reevaluar", falla(TimeoutError("LLM")))
    final = correr()
    assert final["errores"] == ["auditor: TimeoutError: LLM"] and ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}


def test_si_falla_el_informe_el_csv_ya_esta(simular, salida, monkeypatch):
    simular([REQ], [hallazgo()])
    monkeypatch.setattr(informe, "a_html", falla(ValueError("plantilla")))
    final = correr()
    assert final["errores"] == ["informe: ValueError: plantilla"] and ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}


def test_si_no_se_pueden_formar_las_filas_el_csv_sale_vacio_y_se_dice(simular, salida, monkeypatch):
    simular([REQ], [hallazgo()])
    original = informe.a_filas
    monkeypatch.setattr(informe, "a_filas", lambda hs, *args: falla(ValueError("fila"))() if hs else original(hs, *args))
    final = correr()
    assert any("el CSV sale vacío" in e for e in final["errores"]) and ubicaciones(salida) == set()


def test_un_hallazgo_sin_documento_se_apunta_en_errores(simular, salida):
    simular([REQ], [hallazgo(), hallazgo(id="H-2", documento=None, requisito_ids=["NO-EXISTE"])])
    final = correr()
    assert final["errores"] == ["H-2 no sale en el CSV: le falta el documento"]
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}


def test_si_fallan_documentos_o_parametros_la_extraccion_vale(simular, salida, monkeypatch):
    simular([REQ, RECOMENDACION])
    monkeypatch.setattr(extractor, "documentos", falla(NotImplementedError("pendiente")), raising=False)
    final = correr()
    assert final["errores"] == ["extractor.documentos: NotImplementedError: pendiente"] and not final.get("error_grave")
    assert ubicaciones(salida) == {"DEM-SEC-005 (§6.3)"}


def test_extractor_sin_implementar_es_error_grave(salida, normativa, corpus, monkeypatch, capsys):
    monkeypatch.setattr(extractor, "extraer", falla(NotImplementedError("pendiente")))
    monkeypatch.setattr(auditor, "auditar", falla(AssertionError("no hay nada que auditar")))
    assert grafo.main([str(corpus)]) == 1
    assert ubicaciones(salida) == set()
    assert "El extractor no está implementado" in capsys.readouterr().err


def test_si_el_grafo_revienta_se_rescata_el_csv(simular, salida, normativa, monkeypatch):
    simular([REQ], [hallazgo()])
    original = grafo.supervisor

    def roto(estado):
        if original(estado)["siguiente"] == "informe":
            raise RuntimeError("supervisor roto")
        return original(estado)

    monkeypatch.setattr(grafo, "supervisor", roto)
    final, _ = ejecutar(modo_lote=True)
    assert "supervisor roto" in final["error_grave"]
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}


@pytest.mark.parametrize("tiempo_max", [None, 5])  # con límite, el grafo corre en otro hilo: tiene que ser igual
def test_ctrl_c_deja_el_csv_con_lo_que_habia(simular, salida, normativa, monkeypatch, tiempo_max):
    simular([REQ, RECOMENDACION], [hallazgo()])
    monkeypatch.setattr(critico, "consistencia", falla(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        ejecutar(modo_lote=True, tiempo_max=tiempo_max)
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)", "DEM-SEC-005 (§6.3)"}


def test_tiempos_y_log_por_etapa(salida):
    final, _ = ejecutar(demo=True, modo_lote=True)
    assert set(final["tiempos"]) == set(grafo.ETAPAS) and all(t >= 0 for t in final["tiempos"].values())
    texto = (salida / "ejecucion.log").read_text(encoding="utf-8")
    assert all(f"{etapa}: " in texto for etapa in grafo.ETAPAS)
    assert f"{len(final['requisitos'])} requisitos · {len(final['hallazgos'])} hallazgos" in texto
    assert not grafo.log.handlers  # no se quedan abiertos


# ---------------------------------------------------------------- CSV progresivo


def mirar_csv(monkeypatch, carpeta, modulo, funcion, vistos):
    """Cada vez que se llama a `modulo.funcion`, apunta antes las ubicaciones que tiene ya respuestas.csv."""
    original = getattr(modulo, funcion)

    def espia(*args, **kw):
        vistos.append(ubicaciones(carpeta))  # y que es válido
        return original(*args, **kw)

    monkeypatch.setattr(modulo, funcion, espia)


def test_el_csv_se_reescribe_valido_tras_cada_etapa(simular, salida, normativa, monkeypatch):
    simular([REQ, RECOMENDACION], [hallazgo()])
    vistos = []
    mirar_csv(monkeypatch, salida, reglas, "nodo", vistos)  # tras el auditor y las figuras
    mirar_csv(monkeypatch, salida, critico, "consistencia", vistos)  # tras las reglas y la trazabilidad
    ejecutar(modo_lote=True)
    assert vistos == [{"DEM-SEC-001 (§6.1)"}, {"DEM-SEC-001 (§6.1)", "DEM-SEC-005 (§6.3)"}]
    log = (salida / "ejecucion.log").read_text(encoding="utf-8")
    assert re.search(r"INFO extractor: [\d.]+ s · 2 requisitos · 0 hallazgos · CSV 0 filas", log)
    assert re.search(r"INFO reglas: [\d.]+ s · 2 requisitos · 2 hallazgos · CSV 2 filas", log)
    assert re.search(r"INFO informe: [\d.]+ s · 2 requisitos · 2 hallazgos\n", log)  # el informe escribe el final


def test_el_csv_parcial_filtra_las_citas_como_el_final(simular, salida, monkeypatch):
    inventada = Cita(clausula_id="IS.I.OR.245", texto_literal="esto no lo dice la norma")
    simular([REQ], [hallazgo(citas=[inventada])])
    vistos = []
    mirar_csv(monkeypatch, salida, reglas, "nodo", vistos)  # antes de pasar por la trazabilidad
    final = correr()
    assert vistos == [set()] and ubicaciones(salida) == set()
    assert final["hallazgos"][0].veredicto == "Requiere revisión"


def test_si_el_csv_parcial_no_se_puede_escribir_la_auditoria_sigue(simular, salida, monkeypatch, caplog):
    simular([REQ], [hallazgo()])
    monkeypatch.setattr(grafo, "entregar", falla(PermissionError(13, "abierto en Excel")))
    final = correr()
    assert final["errores"] == [] and ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}  # el final lo escribe el informe
    assert "CSV parcial: no se ha podido escribir, se queda el anterior (PermissionError" in caplog.text


# ---------------------------------------------------------------- Límite de tiempo (--tiempo-max)

LIMITE = 0.02  # minutos: 1,2 s, de sobra para las etapas simuladas que no se cuelgan


class Colgadas:
    """Funciones que se quedan esperando, como una llamada al LLM que no vuelve, hasta `soltar()`."""

    def __init__(self, monkeypatch):
        self.monkeypatch, self.evento, self.llamadas = monkeypatch, threading.Event(), []

    def colgar(self, modulo, funcion, devuelve=None):
        def colgada(*args, **kw):
            self.llamadas.append(funcion)
            self.evento.wait(30)
            return devuelve

        self.monkeypatch.setattr(modulo, funcion, colgada, raising=False)

    def soltar(self):
        """Suelta las colgadas y espera a que acaben los hilos cortados."""
        self.evento.set()
        for hilo in threading.enumerate():
            if hilo.name.startswith(grafo.HILO):
                hilo.join(10)


@pytest.fixture
def colgadas(monkeypatch):
    c = Colgadas(monkeypatch)
    yield c
    c.soltar()  # antes de deshacer los monkeypatch: los hilos cortados aún los usan


def test_al_agotar_el_tiempo_se_cierra_sin_llm_con_lo_que_habia(simular, salida, normativa, colgadas):
    simular([REQ, RECOMENDACION], [hallazgo()])
    colgadas.colgar(auditor, "nodo", devuelve={"hallazgos": [hallazgo()]})
    final, _ = ejecutar(modo_lote=True, tiempo_max=LIMITE)
    assert colgadas.llamadas == ["nodo"]  # el cierre no vuelve a llamar al auditor
    assert ubicaciones(salida) == {"DEM-SEC-005 (§6.3)"} and final["informe"] and not final.get("error_grave")
    [error] = final["errores"]
    assert error.startswith(f"Tiempo agotado (--tiempo-max {LIMITE:g} min) durante «auditor»: se cierra con lo que había")
    assert final["avisos"] == []  # no es «desactivado por opción»
    assert f"ERROR {error}" in (salida / "ejecucion.log").read_text(encoding="utf-8")
    assert {"documentos_info.json", "informe.html"} <= {p.name for p in salida.iterdir()}  # el informe también sale
    colgadas.soltar()  # el auditor vuelve con su hallazgo, tarde
    assert not grafo.quedan_hilos() and ubicaciones(salida) == {"DEM-SEC-005 (§6.3)"}  # lo cortado no escribe


def test_si_el_tiempo_se_agota_al_reevaluar_se_mantiene_el_veredicto(simular, salida, normativa, colgadas):
    simular([REQ], [hallazgo(confianza=0.4)])  # dudoso: el crítico pide reevaluarlo
    colgadas.colgar(auditor, "reevaluar")
    final, _ = ejecutar(modo_lote=True, tiempo_max=LIMITE)
    [h] = final["hallazgos"]
    assert h.veredicto == "No cumple" and ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}
    assert f"Tiempo agotado (--tiempo-max {LIMITE:g} min) durante «auditor»: no se reevalúa, se mantiene el veredicto" in h.traza


def test_si_el_tiempo_se_agota_en_la_extraccion_el_csv_sale_vacio_y_es_grave(simular, salida, normativa, corpus, colgadas,
                                                                              capsys):
    simular()  # lo que pide el grafo tras el nodo del extractor, cuando se suelte
    colgadas.colgar(extractor, "nodo", devuelve={"requisitos": [RECOMENDACION]})
    assert grafo.main([str(corpus), "--tiempo-max", str(LIMITE)]) == 1
    assert ubicaciones(salida) == set()
    assert f"Tiempo agotado (--tiempo-max {LIMITE:g} min) durante «extractor»" in capsys.readouterr().err


def test_si_el_cierre_tampoco_acaba_queda_el_csv_de_la_ultima_etapa(simular, salida, normativa, colgadas, monkeypatch):
    simular([REQ, RECOMENDACION], [hallazgo()])
    monkeypatch.setattr(grafo, "RESERVA_CIERRE", 0.5)
    colgadas.colgar(figuras, "nodo")  # se corta en las figuras, con el auditor ya hecho
    colgadas.colgar(reglas, "nodo")  # y el cierre se cuelga en las reglas
    final, _ = ejecutar(modo_lote=True, tiempo_max=LIMITE)
    assert "el cierre tampoco ha terminado en 0.5 s" in final["error_grave"]
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)"}  # lo del auditor, con las citas comprobadas


def test_con_tiempo_de_sobra_el_limite_no_cambia_nada(simular, salida, normativa):
    simular([REQ, RECOMENDACION], [hallazgo()])
    sin, _ = ejecutar(modo_lote=True)
    con, _ = ejecutar(modo_lote=True, tiempo_max=5)
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)", "DEM-SEC-005 (§6.3)"} and not grafo.quedan_hilos()
    assert (con["errores"], con["avisos"], con.get("error_grave")) == ([], [], None)
    assert [(h.id, h.veredicto) for h in con["hallazgos"]] == [(h.id, h.veredicto) for h in sin["hallazgos"]]


def test_cli_tiempo_max_cierra_valida_y_sale_con_0(simular, salida, normativa, corpus, colgadas, capsys):
    simular([REQ, RECOMENDACION], [hallazgo()])
    colgadas.colgar(auditor, "nodo", devuelve={"hallazgos": []})
    assert grafo.main([str(corpus), "--tiempo-max", str(LIMITE)]) == 0
    texto = capsys.readouterr().out
    assert f"Errores (1):\n  Tiempo agotado (--tiempo-max {LIMITE:g} min) durante «auditor»" in texto
    assert "Filas del CSV: 1" in texto and "Formato del CSV: OK" in texto
    assert grafo.quedan_hilos()  # el auditor sigue colgado: por eso `python -m src.grafo` sale con os._exit


@pytest.mark.parametrize("valor", ["0", "-3", "nan"])
def test_cli_tiempo_max_tiene_que_ser_positivo(capsys, valor):
    with pytest.raises(SystemExit):
        grafo.main(["--demo", "--tiempo-max", valor])
    assert "--tiempo-max" in capsys.readouterr().err


# ---------------------------------------------------------------- CLI desatendida


def test_cli_sobre_una_carpeta_deja_un_csv_valido_y_sale_con_0(simular, normativa, corpus, tmp_path, capsys):
    simular([REQ, RECOMENDACION], [hallazgo()])
    destino = tmp_path / "entrega" / "jueves"
    assert grafo.main([str(corpus), "--salida", str(destino)]) == 0
    assert ubicaciones(destino) == {"DEM-SEC-001 (§6.1)", "DEM-SEC-005 (§6.3)"}
    assert {f.name for f in destino.iterdir()} == {"respuestas.csv", "informe.json", "informe.html", "hallazgos.json",
                                                   "documentos_info.json", "ejecucion.log", "respuestas_entrega.csv",
                                                   "progreso.json"}  # criba.json no: aquí la criba es de mentira
    texto = capsys.readouterr().out
    for esperado in ("Tiempo: ", "Documentos: 2 PDF · 1 con requisitos", "Requisitos: 2 · Hallazgos: 2", "Filas del CSV: 2",
                     "Formato del CSV: OK"):
        assert esperado in texto


@pytest.fixture
def pdf(tmp_path, monkeypatch):
    """PDF de verdad, con el extractor de verdad y su caché en la carpeta del test."""
    pymupdf = pytest.importorskip("pymupdf")
    monkeypatch.setattr(extractor, "OCR_ACTIVO", False)
    monkeypatch.setattr(extractor, "_cache_extraccion", lambda sha: tmp_path / "cache" / f"{sha}.json")
    monkeypatch.setattr(auditor, "auditar", lambda *args, **kw: [])

    def _pdf(nombre, codigo):
        ruta = tmp_path / "corpus" / "01_especificaciones" / nombre
        ruta.parent.mkdir(parents=True, exist_ok=True)
        doc = pymupdf.open()
        pagina, y = doc.new_page(), 60
        for tam, linea in ((16, "<b>Especificación de prueba</b>"), (9, "Documento"), (9, codigo), (9, "Versión"), (9, "1.0"),
                           (13, "<b>3. Requisitos</b>"), (11.5, "<b>3.1 Cifrado (IS.I.OR.240)</b>"),
                           (10, f"<b>{codigo[-3:]}-SEC-001 —</b> Se recomienda cifrar los datos almacenados.")):
            pagina.insert_htmlbox(pymupdf.Rect(45, y, 560, y + tam * 2), f'<p style="font-size:{tam}pt;margin:0">{linea}</p>')
            y += tam * 2
        doc.save(ruta)
        return ruta

    return _pdf


@pytest.mark.parametrize("contenido", [b"%PDF-1.4 cortado a la mitad", b"", b"\x00\x01 ni siquiera es un PDF"])
def test_un_pdf_danado_no_deja_sin_csv_a_los_demas(pdf, salida, normativa, capsys, contenido):
    corpus = pdf("a.pdf", "SRS-SEC-AAA").parents[1]
    pdf("c.pdf", "SRS-SEC-CCC")
    (corpus / "01_especificaciones" / "b.pdf").write_bytes(contenido)
    assert grafo.main([str(corpus), "--sin-criba"]) == 0  # la red del extractor (con criba no llega: ver más abajo)
    with open(salida / "respuestas.csv", encoding="utf-8", newline="") as f:
        assert {fila["documento"] for fila in csv.DictReader(f)} == {"SRS-SEC-AAA", "SRS-SEC-CCC"}
    texto = capsys.readouterr().out
    assert "b.pdf: no se puede leer, no se audita" in texto
    # sin estándar ni lista entre los legibles, el extractor puede sospechar del dañado: es el único error que cabe
    assert all("NO LEGIBLE" in e for e in errores_del_resumen(texto))
    assert "Documentos: 2 PDF · 2 con requisitos" in texto
    # y se ve en el informe, no solo en la consola
    assert [d.codigo for d in informe.leer_documentos(salida)] == ["SRS-SEC-AAA", "SRS-SEC-CCC", "b"]
    assert "1 documento sin auditar" in (salida / "informe.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------- Criba antes del extractor (PDF de verdad)


def _sin_codigo(ruta: Path) -> Path:
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 60), "Guía de la plataforma del concurso\nCómo subir la entrega.", fontsize=12)
    doc.save(ruta)
    return ruta


@pytest.fixture
def lote_criba(pdf):
    """Dos especificaciones buenas y, junto a ellas, un dañado, un duplicado y uno de texto sin código."""
    a = pdf("a.pdf", "SRS-SEC-AAA")
    pdf("c.pdf", "SRS-SEC-CCC")
    carpeta = a.parent
    (carpeta / "b.pdf").write_bytes(b"%PDF-1.4 cortado a la mitad")
    (carpeta / "copia.pdf").write_bytes(a.read_bytes())
    _sin_codigo(carpeta / "enunciado.pdf")
    return carpeta.parent


@pytest.fixture
def extraidos(monkeypatch):
    """Rutas (nombres) que el extractor lee enteras."""
    vistos = []
    real = extractor.extraer_pdf
    monkeypatch.setattr(extractor, "extraer_pdf", lambda ruta: vistos.append(Path(ruta).name) or real(ruta))
    return vistos


def test_con_criba_los_descartados_no_llegan_al_extractor(lote_criba, salida, normativa, extraidos, capsys):
    assert grafo.main([str(lote_criba)]) == 0
    assert set(extraidos) == {"a.pdf", "c.pdf"}  # ni el dañado, ni la copia, ni el enunciado se leen enteros
    with open(salida / "respuestas.csv", encoding="utf-8", newline="") as f:
        assert {fila["documento"] for fila in csv.DictReader(f)} == {"SRS-SEC-AAA", "SRS-SEC-CCC"}
    texto = capsys.readouterr().out
    assert "criba: 01_especificaciones/copia.pdf no se audita (duplicado de 01_especificaciones/a.pdf)" in texto
    assert "criba: 01_especificaciones/enunciado.pdf no se audita (sin código de documento en la portada)" in texto
    assert "criba: 01_especificaciones/b.pdf no se audita (ilegible" in texto
    assert "Documentos: 2 PDF · 2 con requisitos" in texto
    inf = json.loads((salida / "informe.json").read_text(encoding="utf-8"))
    assert sorted(d["archivo"] for d in inf["descartados"]) == ["b.pdf", "copia.pdf", "enunciado.pdf"]
    maquina = str(lote_criba.parent)  # sin rutas de la máquina, ni en los descartados ni en criba.json
    assert all(not d["ruta"].startswith(maquina) and not Path(d["ruta"]).is_absolute() for d in inf["descartados"])
    assert maquina not in (salida / "criba.json").read_text(encoding="utf-8").replace("\\\\", "\\")
    assert "PDF que no se auditan" in (salida / "informe.html").read_text(encoding="utf-8")
    criba = json.loads((salida / "criba.json").read_text(encoding="utf-8"))
    assert criba["resumen"]["auditar"] == 2 and criba["resumen"]["descartados"] == 3


def test_con_y_sin_criba_el_mismo_csv(pdf, salida, normativa, tmp_path):
    corpus = pdf("a.pdf", "SRS-SEC-AAA").parents[1]
    pdf("c.pdf", "SRS-SEC-CCC")
    _sin_codigo(corpus / "01_especificaciones" / "enunciado.pdf")
    assert grafo.main([str(corpus), "--sin-criba", "--salida", str(tmp_path / "A")]) == 0
    assert grafo.main([str(corpus), "--salida", str(tmp_path / "B")]) == 0
    for nombre in ("respuestas.csv", "respuestas_entrega.csv"):
        assert (tmp_path / "A" / nombre).read_bytes() == (tmp_path / "B" / nombre).read_bytes()
    assert not (tmp_path / "A" / "criba.json").exists() and (tmp_path / "B" / "criba.json").exists()


def test_el_dudoso_entra_en_modo_desatendido(pdf, salida, normativa, extraidos, capsys):
    from tests.test_extractor import pdf_escaneado

    corpus = pdf("a.pdf", "SRS-SEC-AAA").parents[1]
    pdf_escaneado(corpus / "04_proveedores" / "escaneo_0001.pdf")
    assert grafo.main([str(corpus)]) == 0
    assert "escaneo_0001.pdf" in extraidos  # sin OCR no se sabe: lo decide la extracción, como antes
    assert "criba: 04_proveedores/escaneo_0001.pdf entra aunque es dudoso" in capsys.readouterr().out


def test_si_ningun_pdf_pasa_la_criba_es_error_grave(tmp_path, salida, normativa, extraidos, capsys):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    _sin_codigo(corpus / "enunciado.pdf")
    assert grafo.main([str(corpus)]) == 1
    assert "Ningún PDF pasa la criba" in capsys.readouterr().err and extraidos == []
    assert json.loads((salida / "progreso.json").read_text(encoding="utf-8"))["estado"] == "error"


def test_un_archivo_suelto_que_no_es_pdf_no_llega_al_extractor(pdf, salida, normativa, tmp_path, extraidos, capsys):
    a = pdf("a.pdf", "SRS-SEC-AAA")
    notas = tmp_path / "notas.md"
    notas.write_text("# notas", encoding="utf-8")
    assert grafo.main([str(a), str(notas)]) == 0
    assert set(extraidos) == {"a.pdf"}
    # la criba lo ve (es la misma lista que sin criba) y lo descarta con su motivo, también en el informe
    assert "criba: notas.md no se audita (no es un PDF)" in capsys.readouterr().out
    informe = json.loads((salida / "informe.json").read_text(encoding="utf-8"))
    assert [(e["archivo"], e["motivo"]) for e in informe["descartados"]] == [("notas.md", "no es un PDF")]


@pytest.fixture
def con_ocultos(pdf):
    """a.pdf normal; b.pdf dentro de una carpeta que empieza por punto; c.pdf con el atributo oculto de Windows;
    .d.pdf, que empieza por punto. Sin criba se auditan a, b y c."""
    import os
    import shutil

    a = pdf("a.pdf", "SRS-SEC-AAA")
    corpus = a.parents[1]
    (corpus / ".git").mkdir()
    shutil.move(pdf("b.pdf", "SRS-SEC-BBB"), corpus / ".git" / "b.pdf")
    c = pdf("c.pdf", "SRS-SEC-CCC")
    if os.name == "nt":
        import ctypes

        assert ctypes.windll.kernel32.SetFileAttributesW(str(c), 0x2)  # FILE_ATTRIBUTE_HIDDEN
    shutil.move(pdf("d.pdf", "SRS-SEC-DDD"), a.parent / ".d.pdf")
    return corpus


@pytest.mark.parametrize("opciones", [[], ["--sin-criba"]])
def test_con_criba_y_sin_ella_se_auditan_los_mismos_pdf(con_ocultos, salida, normativa, extraidos, opciones, capsys):
    """La criba no cambia qué se audita (una sola lista, `src.rutas.listar_pdf`): el oculto de Windows y el de la
    carpeta «.git» se auditan con criba y sin ella; «.d.pdf» no se audita en ninguno, y el informe lo dice. El de
    «.git» se audita, pero la página de Veld no lo subiría: lo dicen el log y el informe."""
    from src.rutas import OCULTO

    assert grafo.main([str(con_ocultos), *opciones]) == 0
    assert set(extraidos) == {"a.pdf", "b.pdf", "c.pdf"}
    with open(salida / "respuestas.csv", encoding="utf-8", newline="") as f:
        assert {fila["documento"] for fila in csv.DictReader(f)} == {"SRS-SEC-AAA", "SRS-SEC-BBB", "SRS-SEC-CCC"}
    informe = json.loads((salida / "informe.json").read_text(encoding="utf-8"))
    assert [(e["archivo"], e["motivo"]) for e in informe["descartados"]] == [(".d.pdf", OCULTO)]
    aviso = "criba: .git/b.pdf se audita aunque está en una carpeta oculta (.git); la página de Veld no lo subiría"
    assert [a for a in informe["avisos_criba"] if "carpeta oculta" in a] == [aviso]  # ni a.pdf ni el oculto de Windows
    capturado = capsys.readouterr()
    assert aviso in capturado.out + capturado.err
    assert aviso in (salida / "ejecucion.log").read_text(encoding="utf-8")


def test_criba_previa_empareja_por_sha256_aunque_las_rutas_se_escriban_distinto(tmp_path, monkeypatch):
    """Lo que escribe Veld para un lote fuera de la carpeta del proyecto: criba.json con 'carpeta/archivo' y la lista
    con rutas absolutas. El auditado no puede salir también como «no elegido para auditar»."""
    import os

    from src import criba
    from tests.test_criba import pdf_sin_codigo
    from tests.test_extractor import pdf_con_texto

    lote = tmp_path / "lote"
    a = pdf_con_texto(lote / "01_x" / "Doc_001_SRS-SEC-ABC_e.pdf", codigo="SRS-SEC-ABC")
    pdf_con_texto(lote / "01_x" / "Doc_002_SRS-SEC-XYZ_e.pdf", codigo="SRS-SEC-XYZ")
    pdf_sin_codigo(lote / "guia.pdf")
    c = criba.cribar(lote)
    escrita = c.model_copy(update={"entradas": [e.model_copy(update={"ruta": criba.nombre(e)}) for e in c.entradas]})
    (tmp_path / "criba.json").write_text(escrita.model_dump_json(), encoding="utf-8")
    monkeypatch.chdir(tmp_path / "lote" / "01_x")  # otra carpeta de trabajo: 'carpeta/archivo' no lleva a ningún sitio
    res = grafo.usar_criba_previa(tmp_path / "criba.json", [str(a.resolve())])
    motivos = {e.archivo: (e.decision, e.motivo) for e in res["descartados"]}
    assert motivos == {"Doc_002_SRS-SEC-XYZ_e.pdf": ("descartar", grafo.NO_ELEGIDO),
                       "guia.pdf": ("descartar", criba.SIN_CODIGO)}
    assert not any(os.path.isabs(e.ruta) for e in res["descartados"])


def test_criba_previa_con_duplicados_empareja_cada_ruta_con_su_entrada(tmp_path):
    import shutil

    from src import criba
    from tests.test_extractor import pdf_con_texto

    lote = tmp_path / "lote"
    a = pdf_con_texto(lote / "a.pdf", codigo="SRS-SEC-ABC")
    shutil.copy(a, lote / "copia.pdf")
    criba.guardar(criba.cribar(lote), tmp_path)
    res = grafo.usar_criba_previa(tmp_path / "criba.json", [str(lote / "copia.pdf")])  # el mismo contenido
    # mismo SHA-256 en las dos entradas: la de la lista es la que acaba igual ('copia.pdf'); sale la otra
    assert [(e.archivo, e.motivo) for e in res["descartados"]] == [("a.pdf", grafo.NO_ELEGIDO)]


def test_lote_fuera_del_proyecto_sin_rutas_absolutas_en_el_informe(pdf, salida, normativa, tmp_path, monkeypatch):
    """`--lista` con rutas absolutas (lo que escribe Veld para un lote fuera de la carpeta del proyecto) y
    `--criba-previa`: ni informe.json ni documentos_info.json llevan rutas de la máquina, y lo auditado no sale
    como descartado."""
    from src import criba

    a, c = pdf("a.pdf", "SRS-SEC-AAA"), pdf("c.pdf", "SRS-SEC-CCC")
    corpus = a.parents[1]
    escrita = criba.cribar(corpus)
    escrita = escrita.model_copy(update={"entradas": [e.model_copy(update={"ruta": criba.nombre(e)})
                                                      for e in escrita.entradas]})
    (tmp_path / "criba.json").write_text(escrita.model_dump_json(), encoding="utf-8")
    lista = tmp_path / "lista.txt"
    lista.write_text(f"{a.resolve()}\n", encoding="utf-8")
    assert not str(tmp_path.resolve()).startswith(str(Path.cwd().resolve()))  # el lote, fuera de la carpeta de trabajo
    assert grafo.main(["--lista", str(lista), "--sin-criba", "--criba-previa", str(tmp_path / "criba.json")]) == 0
    texto = (salida / "informe.json").read_text(encoding="utf-8")
    inf = json.loads(texto)
    assert [(e["archivo"], e["motivo"]) for e in inf["descartados"]] == [("c.pdf", grafo.NO_ELEGIDO)]
    for nombre in ("informe.json", "documentos_info.json"):
        contenido = (salida / nombre).read_text(encoding="utf-8")
        assert str(tmp_path) not in contenido and str(tmp_path).replace("\\", "\\\\") not in contenido, nombre
    assert "a.pdf" in inf["documento"]


def test_criba_previa_sin_sin_criba_es_un_error_de_argumentos(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        grafo.main([str(tmp_path), "--criba-previa", str(tmp_path / "criba.json")])
    assert e.value.code == 2 and "--criba-previa solo vale con --sin-criba" in capsys.readouterr().err


def test_en_demo_no_hay_criba(salida):
    final, _ = ejecutar(demo=True, modo_lote=True)
    assert not final.get("criba") and not (salida / "criba.json").exists()
    assert "criba" not in json.loads((salida / "progreso.json").read_text(encoding="utf-8"))["etapas"]


# ---------------------------------------------------------------- --lista


def test_lista_una_ruta_por_linea_sin_vacias_ni_comentarios(pdf, salida, normativa, tmp_path, extraidos):
    a, c = pdf("a.pdf", "SRS-SEC-AAA"), pdf("c.pdf", "SRS-SEC-CCC")
    lista = tmp_path / "lista.txt"
    lista.write_text(f"# elegidos en la web\n\n{a}\n   \n# {c} no\n", encoding="utf-8")
    assert grafo.main(["--lista", str(lista)]) == 0
    assert set(extraidos) == {"a.pdf"}
    assert grafo.main([str(c), "--lista", str(lista)]) == 0  # se suma a las de la línea de comandos
    assert set(extraidos) == {"a.pdf", "c.pdf"}


@pytest.mark.parametrize("contenido, mensaje", [(None, "no existe el fichero"), ("no/esta.pdf\n", "línea 1: no/esta.pdf"),
                                                ("# nada\n\n", "no tiene ninguna ruta")])
def test_lista_con_errores_para_antes_de_empezar(tmp_path, salida, normativa, capsys, contenido, mensaje):
    lista = tmp_path / "lista.txt"
    if contenido is not None:
        lista.write_text(contenido, encoding="utf-8")
    with pytest.raises(SystemExit) as fin:
        grafo.main(["--lista", str(lista)])
    assert fin.value.code == 2 and mensaje in capsys.readouterr().err and not salida.exists()


# ---------------------------------------------------------------- progreso.json


def test_progreso_por_etapa_y_al_terminar(simular, salida, normativa, corpus, monkeypatch):
    simular([REQ, RECOMENDACION], [hallazgo()])
    vistos = []
    real = grafo.escribir_progreso
    monkeypatch.setattr(grafo, "escribir_progreso", lambda estado, etapa, *a, **kw: vistos.append(
        (etapa, *a, *kw.values())) or real(estado, etapa, *a, **kw))
    assert grafo.main([str(corpus)]) == 0
    etapas = [v[0] for v in vistos]
    assert etapas[:3] == ["criba", "extractor", "salud"] and etapas[-1] == "informe" and vistos[-1][1] == "terminado"
    datos = json.loads((salida / "progreso.json").read_text(encoding="utf-8"))
    assert (datos["estado"], datos["etapa"], datos["orden"], datos["total"]) == ("terminado", "informe", 10, 10)
    assert datos["etapas"] == ["criba", *grafo.ETAPAS] and datos["documentos"] == 2 and datos["error"] is None
    assert datos["inicio"] <= datos["actualizado"] and datos["segundos"] >= 0
    assert not list(salida.glob("*.tmp"))
    assert grafo.main([str(corpus), "--sin-criba"]) == 0
    assert json.loads((salida / "progreso.json").read_text(encoding="utf-8"))["total"] == len(grafo.ETAPAS)


def test_si_no_se_puede_escribir_el_progreso_la_auditoria_sigue(simular, salida, normativa, corpus, monkeypatch):
    simular([REQ, RECOMENDACION], [hallazgo()])
    real = os.replace

    def replace(origen, destino):
        if Path(destino).name == grafo.PROGRESO:
            raise PermissionError("bloqueado")
        return real(origen, destino)

    monkeypatch.setattr(grafo.os, "replace", replace)
    assert grafo.main([str(corpus)]) == 0
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)", "DEM-SEC-005 (§6.3)"}
    assert not (salida / grafo.PROGRESO).exists()
    assert "progreso.json: no se ha podido escribir" in (salida / "ejecucion.log").read_text(encoding="utf-8")


def test_el_resto_se_vuelve_a_leer_junto_y_el_danado_no_se_vuelve_a_tocar(monkeypatch):
    pedidos = []

    def nodo(estado):
        pedidos.append(estado["documentos"])
        if "b.pdf" in estado["documentos"]:
            raise ValueError("dañado")
        return {"requisitos": [REQ], "avisos": [f"leídos {len(estado['documentos'])}"]}

    tocados = []
    monkeypatch.setattr(extractor, "nodo", nodo)
    for funcion in ("documentos", "parametros"):
        monkeypatch.setattr(extractor, funcion, lambda rutas: tocados.append(rutas) or [], raising=False)
    res = grafo.paso_extractor({"documentos": ["a.pdf", "b.pdf", "c.pdf"]})
    assert pedidos == [["a.pdf", "b.pdf", "c.pdf"], ["a.pdf"], ["b.pdf"], ["c.pdf"], ["a.pdf", "c.pdf"]]
    assert tocados == [["a.pdf", "c.pdf"]] * 2 and res["documentos"] == ["a.pdf", "c.pdf"] and res["ilegibles"] == ["b.pdf"]
    assert res["avisos"][:2] == ["leídos 2", "b.pdf: no se puede leer, no se audita"] and res["errores"] == []
    assert len(res["requisitos"]) == 1  # lo de uno en uno solo sirve para saber cuál falla


def test_si_los_legibles_tampoco_se_leen_juntos_vale_lo_de_cada_uno(monkeypatch):
    def nodo(estado):
        if len(estado["documentos"]) > 1:
            raise ValueError("juntos no")
        return {"requisitos": [REQ.model_copy(update={"id": estado["documentos"][0]})], "avisos": []}

    monkeypatch.setattr(extractor, "nodo", nodo)
    res = grafo.extraer_lote({"documentos": ["a.pdf", "c.pdf"]})
    assert [r.id for r in res["requisitos"]] == ["a.pdf", "c.pdf"] and (res["ilegibles"], res["avisos"]) == ([], [])


def test_si_no_se_puede_leer_ninguno_es_error_grave(salida, normativa, corpus, monkeypatch, capsys):
    monkeypatch.setattr(extractor, "extraer", falla(ValueError("dañado")))
    assert grafo.main([str(corpus)]) == 1
    assert "El extractor ha fallado" in capsys.readouterr().err and ubicaciones(salida) == set()


def test_si_el_extractor_devuelve_vacio_porque_no_lee_ninguno_es_error_grave(salida, normativa, corpus, monkeypatch, capsys):
    aviso = "enunciado.pdf: no se puede leer, no se audita (PDF sin páginas)"
    monkeypatch.setattr(extractor, "nodo", lambda estado: {"requisitos": [], "avisos": [aviso]})  # no lanza
    monkeypatch.setattr(extractor, "documentos", lambda rutas: [])
    monkeypatch.setattr(extractor, "parametros", lambda rutas: [])
    monkeypatch.setattr(auditor, "nodo", falla(AssertionError("no hay nada que auditar")))
    assert grafo.main([str(corpus), "--sin-criba"]) == 1
    texto = capsys.readouterr()
    assert "no se ha podido leer ningún PDF" in texto.err and aviso in texto.out  # y por qué, PDF a PDF
    assert ubicaciones(salida) == set()
    fichas = json.loads((salida / "documentos_info.json").read_text(encoding="utf-8"))
    assert {d["codigo"] for d in fichas} == {"SRS-SEC-DEMO", "enunciado"}  # salen «sin auditar»


@pytest.mark.parametrize("ficha", [[], [Documento(codigo="SUP-SEC-HAL", ruta="SUP-SEC-HAL.pdf")]])
def test_sin_requisitos_no_es_grave_si_algun_pdf_se_ha_leido(salida, normativa, corpus, monkeypatch, ficha):
    monkeypatch.setattr(extractor, "nodo", lambda estado: {"requisitos": [], "documentos_info": ficha, "parametros": [PARAM]})
    monkeypatch.setattr(extractor, "documentos", lambda rutas: [])
    # un escaneado sin OCR se ha leído, aunque no dé requisitos (PDF falsos: sin criba, que los descartaría)
    assert grafo.main([str(corpus), "--sin-criba"]) == (0 if ficha else 1)


@pytest.mark.parametrize("que", ["ESTÁNDAR CORPORATIVO NO LEGIBLE: puede ser std.pdf", "LISTA MAESTRA NO LEGIBLE: puede ser lista.pdf"])
def test_sin_estandar_o_lista_maestra_es_un_error_no_grave(salida, normativa, corpus, monkeypatch, capsys, que):
    otro = "DOC: página 3: tablas no legibles (…)"  # una página mala sigue siendo un aviso
    monkeypatch.setattr(extractor, "nodo", lambda estado: {"requisitos": [RECOMENDACION], "documentos_info": [DOC],
                                                           "parametros": [PARAM], "avisos": [otro, que]})
    monkeypatch.setattr(extractor, "clausulas_estandar", lambda rutas: [], raising=False)
    monkeypatch.setattr(auditor, "nodo", lambda estado: {"hallazgos": []})
    assert grafo.main([str(corpus), "--sin-criba"]) == 0  # la auditoría vale, pero se ve en el resumen
    texto = capsys.readouterr().out
    assert f"Errores (1):\n  {que}" in texto and f"  {otro}" in texto and texto.count(que) == 1
    assert f"ERROR {que}" in (salida / "ejecucion.log").read_text(encoding="utf-8")
    assert ubicaciones(salida) == {"DEM-SEC-005 (§6.3)"}


def test_con_todos_los_pdf_bien_el_extractor_se_llama_una_vez(monkeypatch):
    pedidos = []
    monkeypatch.setattr(extractor, "nodo", lambda estado: pedidos.append(1) or {"requisitos": [REQ], "avisos": []})
    grafo.extraer_lote({"documentos": ["a.pdf", "b.pdf"]})
    assert pedidos == [1]


def test_cli_sin_auditor_da_solo_reglas_y_no_es_un_error(simular, salida, normativa, corpus, monkeypatch, capsys):
    simular([REQ, RECOMENDACION], [hallazgo()])
    monkeypatch.setattr(auditor, "nodo", falla(AssertionError("no se le llama")))
    assert grafo.main([str(corpus), "--sin-auditor"]) == 0
    assert ubicaciones(salida) == {"DEM-SEC-005 (§6.3)"}  # solo la fila de la regla
    texto = capsys.readouterr().out
    assert "Errores" not in texto and texto.count("auditor desactivado por opción") == 1
    log = (salida / "ejecucion.log").read_text(encoding="utf-8")
    assert "WARNING auditor desactivado por opción" in log and " ERROR " not in log

    assert grafo.main([str(corpus)]) == 0  # sin la opción, un auditor que falla sí se apunta como error
    texto = capsys.readouterr().out
    assert "Errores (1)" in texto and "desactivado" not in texto


def test_sin_auditor_en_demo(salida, monkeypatch):
    monkeypatch.setattr(auditor, "nodo", falla(AssertionError("no se le llama")))
    final, _ = ejecutar(demo=True, modo_lote=True, sin_auditor=True)
    assert final["errores"] == [] and final["avisos"] == ["auditor desactivado por opción"]
    assert {h.origen for h in final["hallazgos"]} == {"regla", "critico"}
    assert set(final["tiempos"]) == set(grafo.ETAPAS)  # la etapa pasa, pero no hace nada


def test_cli_sin_figuras_no_llama_a_la_vision_y_no_es_un_error(simular, salida, normativa, corpus, monkeypatch, capsys):
    simular([REQ, FIGURA, RECOMENDACION], [hallazgo()])
    monkeypatch.setattr(figuras, "nodo", falla(AssertionError("no se le llama")))
    assert grafo.main([str(corpus), "--sin-figuras"]) == 0
    assert ubicaciones(salida) == {"DEM-SEC-001 (§6.1)", "DEM-SEC-005 (§6.3)"}
    texto = capsys.readouterr().out
    assert "Errores" not in texto and texto.count("figuras desactivadas por opción") == 1

    assert grafo.main([str(corpus), "--sin-figuras", "--sin-auditor"]) == 0  # solo reglas
    assert ubicaciones(salida) == {"DEM-SEC-005 (§6.3)"}
    texto = capsys.readouterr().out
    assert "Errores" not in texto and "figuras desactivadas" in texto and "auditor desactivado" in texto

    assert grafo.main([str(corpus)]) == 0  # sin la opción, una visión que falla sí se apunta como error
    assert "Errores (1)" in capsys.readouterr().out


def test_sin_auditor_tampoco_se_reevalua_y_el_bucle_termina(simular, salida, monkeypatch):
    simular([REQ])
    dudoso = hallazgo(confianza=0.1, origen="auditor")
    monkeypatch.setattr(reglas, "nodo", lambda estado: {"hallazgos": [dudoso]})
    monkeypatch.setattr(auditor, "nodo", falla(AssertionError("no se le llama")))
    final = correr(sin_auditor=True)
    assert final["errores"] == [] and final["avisos"] == ["auditor desactivado por opción"]
    [h] = final["hallazgos"]
    assert h.veredicto == "No cumple" and h.rondas_reflexion == critico.MAX_RONDAS
    assert any(p.startswith("auditor desactivado por opción: no se reevalúa") for p in h.traza)


def test_cli_lista_los_pdf_en_el_log(simular, salida, normativa, corpus):
    simular([REQ])
    grafo.main([str(corpus), str(corpus / "enunciado.pdf")])  # repetido: cuenta una vez
    texto = (salida / "ejecucion.log").read_text(encoding="utf-8")
    assert "2 PDF encontrados" in texto and "SRS-SEC-DEMO.PDF" in texto and "enunciado.pdf" in texto
    assert "notas.txt" not in texto


def test_un_pdf_sin_codigo_de_documento_no_se_audita(salida, normativa, corpus, monkeypatch, capsys):
    ajeno = Requisito(id="R-1", texto="Se recomienda leer el enunciado.", ubicacion="R-1")
    vacio = Requisito(id="DEM-SEC-009", texto="Se recomienda otra cosa.", documento=" ", ubicacion="DEM-SEC-009")
    monkeypatch.setattr(extractor, "nodo", lambda estado: {
        "requisitos": [RECOMENDACION, ajeno, vacio],
        "documentos_info": [Documento(codigo="SRS-SEC-DEMO", ruta=str(corpus / "01_especificaciones" / "SRS-SEC-DEMO.PDF")),
                            Documento(codigo="", ruta=str(corpus / "enunciado.pdf"))]})
    auditados = []
    monkeypatch.setattr(auditor, "auditar", lambda reqs, *args, **kw: auditados.extend(reqs) or [])
    assert grafo.main([str(corpus), "--sin-criba"]) == 0  # lo que hace el grafo si un PDF sin código llega al extractor
    assert [r.id for r in auditados] == ["DEM-SEC-005"] and ubicaciones(salida) == {"DEM-SEC-005 (§6.3)"}
    texto = capsys.readouterr().out + (salida / "ejecucion.log").read_text(encoding="utf-8")
    assert texto.count("enunciado.pdf: sin código de documento, no se audita") == 2  # en el resumen y en el log
    assert "2 requisitos sin código de documento, descartados" in texto


def test_avisos_de_los_pdf_solo_si_se_sabe_de_donde_sale_cada_codigo():
    res = {"requisitos": [REQ], "documentos_info": [Documento(codigo="OTRO", ruta="otro.pdf")]}
    assert grafo.descartar_ajenos(res, ["otro.pdf", "quizas-el-de-REQ.pdf"]) == []  # SRS-SEC-DEMO no dice su ruta
    doble = {"requisitos": [REQ], "documentos_info": [Documento(codigo="SRS-SEC-DEMO", ruta=r) for r in ("a.pdf", "b.pdf")]}
    assert grafo.descartar_ajenos(doble, ["a.pdf", "b.pdf"]) == ["SRS-SEC-DEMO: mismo código en 2 PDF"]


@pytest.mark.parametrize("caso", ["sin_pdf", "no_existe", "sin_normativa"])
def test_cli_si_no_puede_empezar_sale_con_1_y_no_toca_la_salida(salida, normativa, corpus, tmp_path, capsys, caso):
    salida.mkdir()
    (salida / "respuestas.csv").write_text("entrega anterior", encoding="utf-8")
    (tmp_path / "vacia").mkdir()
    rutas = {"sin_pdf": tmp_path / "vacia", "no_existe": tmp_path / "nada", "sin_normativa": corpus}
    if caso == "sin_normativa":
        normativa.unlink()
    assert grafo.main([str(rutas[caso])]) == 1
    assert "ERROR: No" in capsys.readouterr().err
    assert [f.name for f in salida.iterdir()] == ["respuestas.csv"]
    assert (salida / "respuestas.csv").read_text(encoding="utf-8") == "entrega anterior"


def test_cli_sin_documentos_ni_demo_lo_dice(capsys):
    with pytest.raises(SystemExit):
        grafo.main([])
    assert "--demo" in capsys.readouterr().err


def test_cli_demo_y_csv_invalido_sale_con_1(salida, monkeypatch, capsys):
    assert grafo.main(["--demo"]) == 0
    monkeypatch.setattr(grafo, "validar_csv", lambda ruta: ["Línea 2: tipo «X» no es uno de los cinco"])
    assert grafo.main(["--demo"]) == 1
    assert "Formato del CSV con problemas" in capsys.readouterr().out


@pytest.mark.parametrize("corte", [EOFError(), OSError("sin consola"), KeyboardInterrupt()])
def test_cli_revisar_sin_nadie_al_teclado_termina(salida, monkeypatch, corte):
    monkeypatch.setattr("builtins.input", falla(corte))
    assert grafo.main(["--demo", "--revisar"]) == 0
    assert ubicaciones(salida)
