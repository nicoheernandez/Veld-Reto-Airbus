"""Detectores deterministas · puesto 3."""

from src.agentes import reglas
from src.agentes.comun import cargar_fixture
from src.esquemas import Parametro, Requisito

REQS = cargar_fixture("requisitos_ejemplo", Requisito)


def _ub(hs):
    return {h.ubicacion for h in hs}


def test_recomendacion():
    hs = reglas.recomendacion(REQS)
    assert _ub(hs) == {"DEM-SEC-005 (§6.3)"} and hs[0].clausula == "IS.I.OR.210"


def test_referencia_rota():
    hs = reglas.referencia_rota(REQS)
    assert _ub(hs) == {"DEM-SEC-007 (§6.4)"} and hs[0].clausula == "—" and hs[0].tipo == "Trazabilidad incorrecta"


def test_id_duplicado():
    dup = REQS + [Requisito(id="DEM-SEC-001", texto="otro requisito", documento="SRS-SEC-DEMO")]
    assert len(reglas.id_duplicado(dup)) == 1
    assert reglas.id_duplicado(REQS) == []


def test_riesgo_mal_calculado():
    hs = reglas.riesgo_mal_calculado(REQS)
    assert _ub(hs) == {"Tabla 8 (§9), RSK-DEM-01"}  # 4×4=16 es Alto; RSK-DEM-02 (2×2 Bajo) está bien
    assert "16" in hs[0].justificacion


def test_residual_mayor_que_inherente():
    r = Requisito(id="R-31", texto="t", canal="tabla", columnas={"Inherente": "Bajo", "Residual": "Alto"})
    assert len(reglas.residual_mayor_que_inherente([r])) == 1


def test_comparar_parametro_convierte_unidades():
    p = Parametro(clave="revocacion_accesos", valor=24, unidad="horas", texto="t", fuente="STD")
    assert reglas.comparar_parametro(1, "dias", p)
    assert not reglas.comparar_parametro(72, "horas", p)
    ret = Parametro(clave="retencion", valor=5, unidad="anios", texto="t", fuente="STD", comparacion="min")
    assert not reglas.comparar_parametro(24, "meses", ret)


def test_las_reglas_citan_texto_real():
    for h in reglas.aplicar(REQS):
        r = next(x for x in REQS if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto
