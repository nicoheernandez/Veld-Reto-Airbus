"""Detectores deterministas · puesto 3."""

from src.agentes import reglas
from src.agentes.comun import cargar_fixture
from src.esquemas import Documento, Parametro, Requisito

REQS = cargar_fixture("requisitos_ejemplo", Requisito)
REGISTROS = cargar_fixture("registros_ejemplo", Requisito)

PARAM_REVOCACION = Parametro(
    clave="revocacion_accesos", valor=24, unidad="horas",
    texto="Los accesos se revocarán en un máximo de 24 horas tras la baja.",
    fuente="STD-SEC-001 §4.1", clausula="IS.I.OR.210", comparacion="max",
)
PARAM_PARCHEO = Parametro(
    clave="parcheo_critica", valor=30, unidad="dias",
    texto="Las vulnerabilidades críticas se corregirán en un máximo de 30 días desde la detección.",
    fuente="STD-SEC-001 §4.3", clausula="IS.I.OR.220", comparacion="max",
)
PARAM_ROTACION = Parametro(
    clave="rotacion_claves", valor=6, unidad="meses",
    texto="Las claves se rotarán como máximo cada 6 meses.",
    fuente="STD-SEC-001 §4.2", clausula="IS.I.OR.210", comparacion="max",
)
PARAM_RETENCION = Parametro(
    clave="retencion_registros_isms", valor=3, unidad="anios",
    texto="Los registros del ISMS se conservarán durante un mínimo de 3 años.",
    fuente="STD-SEC-001 §4.5", clausula="IS.I.OR.230", comparacion="min",
)
DOCS_REGISTROS = [
    Documento(codigo="REG-ACC-DEMO", fecha="2026-12-31", familia="05_registros_operativos", nivel="registro"),
    Documento(codigo="REG-VUL-DEMO", fecha="2026-04-01", familia="05_registros_operativos", nivel="registro"),
]


def _ub(hs):
    return {h.ubicacion for h in hs}


def test_recomendacion():
    hs = reglas.recomendacion(REQS)
    assert _ub(hs) == {"DEM-SEC-005 (§6.3)"} and hs[0].clausula == "IS.I.OR.210"


def test_referencia_rota():
    hs = reglas.referencia_rota(REQS)
    assert _ub(hs) == {"DEM-SEC-007 (§6.4)"} and hs[0].clausula == "—" and hs[0].tipo == "Trazabilidad incorrecta"


def test_referencia_rota_no_marca_una_referencia_cruzada_a_otro_documento():
    """Falso positivo evitado: dos documentos comparten la convención de prefijo de ID."""
    otro_doc = Requisito(id="DEM-SEC-099", texto="Requisito real en otro documento.", documento="OTRO-DOC")
    assert reglas.referencia_rota(REQS + [otro_doc]) == []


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


def test_residual_mayor_que_inherente_ignora_vocabulario_no_reconocido():
    """Falso positivo evitado: si el nivel no es del vocabulario esperado, no se adivina."""
    r = Requisito(id="R-32", texto="t", canal="tabla", columnas={"Inherente": "N/A", "Residual": "Alto"})
    assert reglas.residual_mayor_que_inherente([r]) == []


def test_riesgo_mal_calculado_ignora_nivel_no_reconocido():
    r = Requisito(id="R-33", texto="t", canal="tabla", columnas={"P": "4", "I": "4", "Nivel": "N/A"})
    assert reglas.riesgo_mal_calculado([r]) == []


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


def test_aplicar_admite_parametros_y_documentos_sin_romper_la_firma_antigua():
    """`aplicar(requisitos)` sigue funcionando igual (compatibilidad con el resto del equipo)."""
    assert reglas.aplicar(REQS) == reglas.aplicar(REQS, None, None)


def test_plazo_registro_fila_cerrada_fuera_de_plazo():
    hs = reglas.plazo_registro(REGISTROS, [PARAM_REVOCACION], DOCS_REGISTROS)
    assert _ub(hs) == {"Tabla 1, ACC-001"}
    assert hs[0].clausula == "IS.I.OR.210"
    assert "4 días" in hs[0].justificacion


def test_plazo_registro_fila_dentro_de_plazo_no_es_defecto():
    hs = reglas.plazo_registro(REGISTROS, [PARAM_REVOCACION], DOCS_REGISTROS)
    assert "Tabla 1, ACC-002" not in _ub(hs)  # 0 días: más exigente que el máximo, no incumple


def test_plazo_registro_fila_abierta_se_mide_hasta_la_fecha_de_corte():
    hs = reglas.plazo_registro(REGISTROS, [PARAM_PARCHEO], DOCS_REGISTROS)
    ubs = _ub(hs)
    assert "Tabla 1, VUL-001" in ubs  # abierta desde 2026-01-01 hasta el corte 2026-04-01: 90 días > 30
    assert "Tabla 1, VUL-002" not in ubs  # cerrada en 9 días: cumple


def test_plazo_registro_sin_parametros_de_tiempo_no_hace_nada():
    assert reglas.plazo_registro(REGISTROS, [], DOCS_REGISTROS) == []
    assert reglas.plazo_registro(REGISTROS, None, DOCS_REGISTROS) == []


def test_valor_prosa_vs_estandar_detecta_el_incumplimiento():
    hs = reglas.valor_prosa_vs_estandar(REGISTROS, [PARAM_ROTACION])
    assert _ub(hs) == {"PROSA-001 (§5.2)"}
    assert hs[0].clausula == "IS.I.OR.210" and "12" in hs[0].justificacion


def test_valor_prosa_vs_estandar_mas_exigente_no_es_defecto():
    hs = reglas.valor_prosa_vs_estandar(REGISTROS, [PARAM_RETENCION])
    assert hs == []  # 5 años >= mínimo de 3: cumple de sobra


def test_las_reglas_nuevas_citan_texto_real():
    for h in reglas.plazo_registro(REGISTROS, [PARAM_REVOCACION, PARAM_PARCHEO], DOCS_REGISTROS):
        r = next(x for x in REGISTROS if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto
    for h in reglas.valor_prosa_vs_estandar(REGISTROS, [PARAM_ROTACION, PARAM_RETENCION]):
        r = next(x for x in REGISTROS if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto
