"""Grafo: banderas de etapa, modo lote, robustez y CLI desatendida · puesto 5.

Sin red: el extractor y el auditor reales se simulan con monkeypatch y las salidas van a tmp_path.
"""

import csv
import uuid

import pytest

import src.informe as informe
from src.agentes import auditor, critico, extractor
from src.agentes.comun import cargar_fixture
from src.esquemas import Cita, Clausula, Hallazgo, Requisito
from src.grafo import construir, supervisor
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
    """Sustituye el extractor y el auditor reales (y la consistencia del crítico) por datos fijos."""

    def _simular(requisitos=(), hallazgos=()):
        monkeypatch.setattr(extractor, "extraer", lambda rutas, demo=False: list(requisitos))
        monkeypatch.setattr(auditor, "auditar", lambda reqs, demo=False: [h.model_copy(deep=True) for h in hallazgos])
        monkeypatch.setattr(critico, "consistencia", lambda reqs, demo=False: [])

    return _simular


def hallazgo(**kw):
    base = dict(id="H-1", tipo="No cumple", requisito_ids=["DEM-SEC-001"], veredicto="No cumple", justificacion="j",
                confianza=0.9, documento="SRS-SEC-DEMO", clausula="IS.I.OR.245",
                citas=[Cita(clausula_id="IS.I.OR.245", texto_literal="durante un periodo de retención definido")])
    return Hallazgo(**{**base, **kw})


def correr(**entrada):
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    return construir().invoke({"demo": False, "auto_aprobar": True, "clausulas": CLAUSULAS, **entrada}, config)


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
    monkeypatch.setattr(auditor, "reevaluar", lambda h, argumentos, demo=False: h)  # ni copia ni cuenta la ronda
    final = correr()
    assert [h.rondas_reflexion for h in final["hallazgos"]] == [critico.MAX_RONDAS]


def test_el_bucle_termina_aunque_reevaluar_devuelva_hallazgos_nuevos(simular, salida, monkeypatch):
    simular([REQ], [hallazgo(confianza=0.4)])
    monkeypatch.setattr(auditor, "reevaluar", lambda h, argumentos, demo=False: h.model_copy(update={"id": h.id + "x"}))
    final = correr()
    assert final["rondas_critico"] == critico.MAX_RONDAS and final["informe"]
