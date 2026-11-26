"""Detectores deterministas · puesto 3."""

import os
import subprocess
import sys
from pathlib import Path

from src.agentes import reglas
from src.agentes.comun import cargar_fixture
from src.esquemas import Clausula, Documento, Parametro, Requisito

RAIZ_REPO = Path(__file__).resolve().parent.parent

REQS = cargar_fixture("requisitos_ejemplo", Requisito)
REGISTROS = cargar_fixture("registros_ejemplo", Requisito)

# Valores de prueba deliberadamente distintos de los reales de STD-SEC-001 (p. ej. revisión de accesos
# cada 6 meses, corrección de críticas en 7 días): así no hay ningún valor del corpus en el código.
PARAM_REVISION_ACCESOS = Parametro(
    clave="revision_accesos", valor=8, unidad="meses",
    texto="Los derechos de acceso se revisan con una periodicidad máxima de 8 meses (valor de prueba).",
    fuente="STD-SEC-001 (ficticio, test) §2", clausula="IS.I.OR.210", comparacion="max",
)
PARAM_PARCHEO_CRITICA = Parametro(
    clave="correccion_vulnerabilidades_criticas", valor=15, unidad="dias",
    texto="La corrección de una vulnerabilidad de severidad crítica tiene un plazo de prueba de 15 días desde la detección.",
    fuente="STD-SEC-001 (ficticio, test) §7", clausula="IS.I.OR.210", comparacion="max",
)
PARAM_PARCHEO_ALTA = Parametro(
    clave="correccion_vulnerabilidades_altas", valor=50, unidad="dias",
    texto="La corrección de una vulnerabilidad de severidad alta tiene un plazo de prueba de 50 días desde la detección.",
    fuente="STD-SEC-001 (ficticio, test) §7", clausula="IS.I.OR.210", comparacion="max",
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
PARAM_REVOCACION = Parametro(
    clave="revocacion_accesos", valor=48, unidad="horas",
    texto="La revocación de una cuenta tras la baja o el cambio de función tiene un plazo de prueba de 48 horas.",
    fuente="STD-SEC-001 (ficticio, test) §2", clausula="IS.I.OR.210", comparacion="max",
)
PARAM_FORMACION = Parametro(
    clave="renovacion_formacion_seguridad", valor=12, unidad="meses",
    texto="La formación en seguridad se renueva con una periodicidad máxima de prueba de 12 meses desde la última renovación.",
    fuente="STD-SEC-001 (ficticio, test) §6", clausula="IS.I.OR.240", comparacion="max",
)
PARAM_PUNTUACION = Parametro(
    clave="evaluacion_de_la_competencia", valor=80, unidad="porcentaje",
    texto="Evaluación de la competencia: Puntuación mínima de prueba del 80 %.",
    fuente="STD-SEC-001 (ficticio, test) §6", clausula="IS.I.OR.240", comparacion="min",
)
# Fechas de corte reales de los documentos copiados en fixtures/registros_ejemplo.json.
DOCS_REGISTROS = [
    Documento(codigo="REG-ACC-2026", fecha="2026-09-30", familia="05_registros_operativos", nivel="registro"),
    Documento(codigo="REG-VUL-2026", fecha="2026-09-30", familia="05_registros_operativos", nivel="registro"),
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


def test_residual_mayor_que_inherente_columna_nivel():
    """Las tablas de evaluación de riesgos (EVR-*, Tabla 8 de las SRS) llaman "Nivel" al riesgo

    inherente, no "Inherente" (defecto real no detectado: EVR-C2L, Tabla 3 (§5), R-31).
    """
    r = Requisito(id="R-31", texto="t", canal="tabla", columnas={"Nivel": "Bajo", "Residual": "Alto"})
    assert len(reglas.residual_mayor_que_inherente([r])) == 1


def test_residual_mayor_que_inherente_columna_nivel_cumple_no_es_defecto():
    r = Requisito(id="R-33b", texto="t", canal="tabla", columnas={"Nivel": "Alto", "Residual": "Bajo"})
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


def test_plazo_registro_revision_de_accesos_fuera_de_plazo():
    """Fila real de REG-ACC-2026 Tabla 2: 426 días entre 'Revisión anterior' y 'Revisión'."""
    hs = reglas.plazo_registro(REGISTROS, [PARAM_REVISION_ACCESOS], DOCS_REGISTROS)
    assert _ub(hs) == {"Tabla 2, TLM (revisión del 2025-07-04)"}
    assert hs[0].clausula == "IS.I.OR.210"
    assert "426 días" in hs[0].justificacion


def test_plazo_registro_revision_de_accesos_dentro_de_plazo_no_es_defecto():
    """Misma fila real, revisión siguiente: 174 días, dentro del máximo de prueba (8 meses)."""
    hs = reglas.plazo_registro(REGISTROS, [PARAM_REVISION_ACCESOS], DOCS_REGISTROS)
    assert "Tabla 2, TLM (revisión del 2025-12-25)" not in _ub(hs)


def test_plazo_registro_no_empareja_alta_de_cuenta_con_revocacion():
    """Falso positivo evitado: REG-ACC-2026 Tabla 1 empareja 'Alta de la cuenta' con 'Revocación'

    (antigüedad de la cuenta), no la baja real de la persona (eso vive en REG-PER-2026 y es un
    cruce de fase B). Con una fila real revocada 4 años después de darse de alta, no debe saltar.
    """
    hs = reglas.plazo_registro(REGISTROS, [PARAM_REVISION_ACCESOS], DOCS_REGISTROS)
    assert "Tabla 1, cuenta adm1012" not in _ub(hs)


def test_plazo_registro_distingue_vulnerabilidad_critica_de_alta():
    """Con los dos parámetros a la vez, cada severidad se compara con su propio plazo (no con

    el de cualquier otra): una vulnerabilidad 'Alta' corregida en 1 día cumple de sobra (VUL-2026-001
    no aparece), pero una 'Crítica' corregida en 61 días (fila real) incumple su plazo, mucho más corto.
    """
    hs = reglas.plazo_registro(REGISTROS, [PARAM_PARCHEO_CRITICA, PARAM_PARCHEO_ALTA], DOCS_REGISTROS)
    ubs = _ub(hs)
    assert "Tabla 1, VUL-2026-071" in ubs
    assert "Tabla 1, VUL-2026-001" not in ubs
    critica = next(h for h in hs if h.ubicacion == "Tabla 1, VUL-2026-071")
    assert "61 días" in critica.justificacion


def test_plazo_registro_fila_abierta_se_mide_hasta_la_fecha_de_corte():
    """Fila real VUL-2026-080: 'Corrección: Pendiente', severidad Alta; se mide hasta 2026-09-30."""
    hs = reglas.plazo_registro(REGISTROS, [PARAM_PARCHEO_ALTA], DOCS_REGISTROS)
    ubs = _ub(hs)
    assert "Tabla 1, VUL-2026-080" in ubs
    assert "Tabla 1, VUL-2026-001" not in ubs  # corregida en 1 día: cumple de sobra


def test_plazo_registro_no_afirma_incumplimiento_si_hay_excepcion_citada():
    """Falso positivo real evitado: VUL-2026-020 (fila real) está 'Pendiente' muy por encima del

    plazo de prueba, pero cita 'Excepción: EXC-024'. Si esa excepción es válida (vigente y para
    el sistema correcto) solo se sabe cruzando con REG-EXC-2026 — eso es de fase B — así que hoy
    no se afirma el incumplimiento solo con esta fila.
    """
    hs = reglas.plazo_registro(REGISTROS, [PARAM_PARCHEO_CRITICA], DOCS_REGISTROS)
    assert "Tabla 1, VUL-2026-020" not in _ub(hs)


def test_plazo_registro_sin_parametros_de_tiempo_no_hace_nada():
    assert reglas.plazo_registro(REGISTROS, [], DOCS_REGISTROS) == []
    assert reglas.plazo_registro(REGISTROS, None, DOCS_REGISTROS) == []


PARAM_EXCEPCIONES = Parametro(
    clave="excepciones", valor=6, unidad="meses",
    texto="Excepciones: Aprobadas por el RSI; vigencia máxima de prueba de 6 meses.",
    fuente="STD-SEC-001 (ficticio, test) §9", clausula="IS.I.OR.210", comparacion="max",
)
# Mismo concepto que la columna "Requisito exceptuado" de las filas reales de EXC-024/EXC-042
# ("Parcheo en plazo"): a propósito, para comprobar que no se confunde con el plazo de la propia
# excepción (ese es el falso positivo real que corrigió esta regla, ver abajo).
PARAM_PARCHEO_EN_PLAZO = Parametro(
    clave="parcheo_en_plazo", valor=15, unidad="dias",
    texto="El parcheo en plazo tiene un máximo de prueba de 15 días.",
    fuente="STD-SEC-001 (ficticio, test) §7", clausula="IS.I.OR.220", comparacion="max",
)


def test_plazo_registro_excepcion_compara_con_vigencia_no_con_el_requisito_exceptuado():
    """Falso positivo real evitado: en una fila de REG-EXC-2026 (EXC-024, real), la columna

    'Requisito exceptuado' dice 'Parcheo en plazo', y antes esa palabra contaminaba el contexto
    genérico y emparejaba con el plazo de PARCHEO (el control exceptuado) en vez de con la
    vigencia máxima de la propia excepción. Con ambos parámetros a la vez, EXC-024 (288 días,
    real) debe compararse con 'excepciones' (6 meses de prueba) y no con 'parcheo_en_plazo'.
    """
    hs = reglas.plazo_registro(REGISTROS, [PARAM_EXCEPCIONES, PARAM_PARCHEO_EN_PLAZO], DOCS_REGISTROS)
    exc = next(h for h in hs if h.ubicacion == "Tabla 1, EXC-024")
    assert exc.clausula == "IS.I.OR.210"
    assert "Excepciones" in exc.justificacion
    assert "parcheo" not in exc.justificacion.lower()


def test_plazo_registro_excepcion_dentro_de_plazo_no_es_defecto():
    """Filas reales EXC-042 (146 días) y EXC-060 (85 días): dentro del máximo de prueba (6 meses)."""
    hs = reglas.plazo_registro(REGISTROS, [PARAM_EXCEPCIONES, PARAM_PARCHEO_EN_PLAZO], DOCS_REGISTROS)
    ubs = _ub(hs)
    assert "Tabla 1, EXC-042" not in ubs
    assert "Tabla 1, EXC-060" not in ubs


def test_plazo_registro_excepcion_sin_parametro_de_excepciones_no_adivina():
    """Sin un parámetro de 'excepciones' disponible, no se adivina con el del requisito

    exceptuado (sería afirmar un incumplimiento sobre un concepto distinto): no debe saltar nada.
    """
    hs = reglas.plazo_registro(REGISTROS, [PARAM_PARCHEO_EN_PLAZO], DOCS_REGISTROS)
    assert "Tabla 1, EXC-024" not in _ub(hs)


def test_fecha_admite_iso_y_dd_mm_aaaa():
    assert reglas._fecha("2026-01-05") == reglas._fecha("05/01/2026")
    assert reglas._fecha("31/02/2026") is None  # fecha inválida: no revienta
    assert reglas._fecha("no es una fecha") is None


def test_normalizar_unidad_devuelve_none_si_no_reconoce_la_palabra():
    assert reglas._normalizar_unidad("horas") == "horas"
    assert reglas._normalizar_unidad("quincenas") is None


def test_mejor_parametro_exige_minimo_de_palabras_compartidas():
    # Una sola palabra compartida ("acceso") no basta para emparejar.
    debil = Parametro(clave="acceso_generico", valor=1, unidad="dias", texto="Algo sobre el acceso.", fuente="t")
    assert reglas._mejor_parametro("revisión anterior de accesos del sistema", [debil]) is None
    fuerte = Parametro(clave="revision_accesos", valor=1, unidad="dias", texto="Revisión de accesos.", fuente="t")
    assert reglas._mejor_parametro("revisión anterior de accesos del sistema", [fuerte]) is fuerte


def test_mejor_parametro_exige_que_el_concepto_aparezca_no_solo_unidad_y_cuantificador():
    """Dos frases sobre plazos distintos pueden compartir "máximo" + "horas" (dos palabras, cumple

    el mínimo) sin tener nada que ver: el concepto del parámetro (su `clave`) tiene que aparecer
    en la frase o no se empareja, por duda no se adivina.
    """
    revocacion = Parametro(clave="revocacion_accesos", valor=24, unidad="horas",
                            texto="Los accesos se revocarán en un máximo de 24 horas tras la baja.", fuente="t")
    notificacion = "Los incidentes se notificarán en un plazo máximo de 72 horas a través del portal."
    assert reglas._mejor_parametro(notificacion, [revocacion]) is None


def test_valor_fecha_o_abierta_reconoce_genero_numero_y_frases_largas():
    for valor in ["Abierta", "abierto", "Abiertos", "En curso", "Pendiente", "Pendiente de cierre",
                  "— (abierto)", "sin cerrar", "-", "—", ""]:
        fecha, abierta = reglas._valor_fecha_o_abierta(valor)
        assert fecha is None and abierta is True, valor
    fecha, abierta = reglas._valor_fecha_o_abierta("No aplica")
    assert fecha is None and abierta is False  # no interpretable: no se adivina en ningún sentido


def test_valor_prosa_vs_estandar_detecta_el_incumplimiento():
    hs = reglas.valor_prosa_vs_estandar(REGISTROS, [PARAM_ROTACION])
    assert _ub(hs) == {"PROSA-001 (§5.2)"}
    assert hs[0].clausula == "IS.I.OR.210" and "12" in hs[0].justificacion


def test_valor_prosa_vs_estandar_mas_exigente_no_es_defecto():
    hs = reglas.valor_prosa_vs_estandar(REGISTROS, [PARAM_RETENCION])
    assert hs == []  # 5 años >= mínimo de 3: cumple de sobra


def test_valor_prosa_vs_estandar_no_confunde_notificacion_con_revocacion():
    """Falso positivo real visto en --demo: DEM-SEC-004 («72 horas» de notificación de incidentes)

    no tiene nada que ver con el parámetro de revocación de accesos (24 horas), aunque ambas frases
    compartan "máximo" y "horas" — son cuantificador y unidad, no el concepto. El concepto del
    parámetro ("revocación") no aparece en la frase, así que no se genera ningún hallazgo.
    """
    dem_sec_004 = next(r for r in REQS if r.id == "DEM-SEC-004")
    assert "72 horas" in dem_sec_004.texto
    assert reglas.valor_prosa_vs_estandar([dem_sec_004], [PARAM_REVOCACION]) == []


def test_las_reglas_nuevas_citan_texto_real():
    parametros = [PARAM_REVISION_ACCESOS, PARAM_PARCHEO_CRITICA, PARAM_PARCHEO_ALTA]
    for h in reglas.plazo_registro(REGISTROS, parametros, DOCS_REGISTROS):
        r = next(x for x in REGISTROS if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto
    for h in reglas.valor_prosa_vs_estandar(REGISTROS, [PARAM_ROTACION, PARAM_RETENCION]):
        r = next(x for x in REGISTROS if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


# Falsos positivos reales de la medición oficial del puesto 4 sobre main (9 FP de valor_prosa:
# python -m evaluacion.evaluar --sin-nucleo). Patrón reproducido con valores de prueba, no los
# reales de STD-SEC-001.
PARAM_RETENCION_AUDITORIA = Parametro(
    clave="conservacion_de_registros_tecnicos_de_auditoria", valor=1, unidad="anios",
    texto="Conservación de registros técnicos de auditoría: al menos 1 año de prueba.",
    fuente="STD-SEC-001 (ficticio, test) §4", clausula="IS.I.OR.245", comparacion="min",
)
PARAM_RESPUESTA_ALTA = Parametro(
    clave="inicio_de_la_respuesta_alta", valor=4, unidad="horas",
    texto="Alta: 4 horas de prueba.", fuente="STD-SEC-001 (ficticio, test) §6",
    clausula="IS.I.OR.220", comparacion="max",
)
PARAM_RESPUESTA_MEDIA = Parametro(
    clave="inicio_de_la_respuesta_media", valor=24, unidad="horas",
    texto="Media: 24 horas de prueba.", fuente="STD-SEC-001 (ficticio, test) §6",
    clausula="IS.I.OR.220", comparacion="max",
)
PARAM_RESPUESTA_BAJA = Parametro(
    clave="inicio_de_la_respuesta_baja", valor=72, unidad="horas",
    texto="Baja: 72 horas de prueba.", fuente="STD-SEC-001 (ficticio, test) §6",
    clausula="IS.I.OR.220", comparacion="max",
)
PARAMS_RESPUESTA = [PARAM_RESPUESTA_ALTA, PARAM_RESPUESTA_MEDIA, PARAM_RESPUESTA_BAJA]


def test_valor_prosa_vs_estandar_ignora_el_metadato_de_verificacion():
    """Falso positivo real (SRS-SEC-C2L/MPS/MDR, varios requisitos): el extractor añade ". Tipo:

    X · IS.I.OR.NNN · Verif.: Revisión documental." al final de cada requisito en prosa; sin
    quitarlo, "Verif.: Revisión documental" empareja por error con `PARAM_REVISION_ACCESOS` (que
    no tiene nada que ver) en vez de con el de retención de registros, que es el concepto real de
    la frase y con el que sí cumple de sobra (2 años >= 1 año mínimo).
    """
    r = Requisito(
        id="DEMO-RET-01", canal="prosa", documento="SRS-SEC-DEMO", ubicacion="DEMO-RET-01",
        texto="DEMO-RET-01 — Los registros de auditoría deben conservarse durante un mínimo de 2 años. "
              "Tipo: Registros · IS.I.OR.245 · Verif.: Revisión documental.",
    )
    assert reglas.valor_prosa_vs_estandar([r], [PARAM_RETENCION_AUDITORIA, PARAM_REVISION_ACCESOS]) == []


def test_valor_prosa_vs_estandar_metadato_con_salto_de_linea():
    """Variante real vista en el corpus: el extractor a veces mete un salto de línea dentro del

    propio metadato ("IS.I.OR.245\\n· Verif.: ..."); tiene que quitarse igual.
    """
    r = Requisito(
        id="DEMO-RET-02", canal="prosa", documento="SRS-SEC-DEMO", ubicacion="DEMO-RET-02",
        texto="DEMO-RET-02 — Los registros de auditoría deben conservarse durante un mínimo de 2 años. "
              "Tipo: Registros · IS.I.OR.245\n· Verif.: Revisión documental.",
    )
    assert reglas.valor_prosa_vs_estandar([r], [PARAM_RETENCION_AUDITORIA, PARAM_REVISION_ACCESOS]) == []


def test_valor_prosa_vs_estandar_severidad_cumple_no_es_defecto():
    """Falso positivo real (SRS-SEC-C2L-039/MPS-045/MDR-045 y MPS-075): una frase con un plazo por

    severidad en la misma oración comparaba TODOS los números contra el mismo `Parametro` (el
    mejor para la frase entera), no el de su propia severidad. Con los tres valores exactos del
    estándar de prueba, los tres cumplen y no debe salir ningún hallazgo.
    """
    r = Requisito(
        id="DEMO-INC-01", canal="prosa", documento="SRS-SEC-DEMO", ubicacion="DEMO-INC-01",
        texto="DEMO-INC-01 — La respuesta a incidentes debe iniciarse en un máximo de 4 horas para "
              "severidad alta, 24 horas para severidad media y 72 horas para severidad baja. "
              "Tipo: Incidentes · IS.I.OR.220 · Verif.: Simulacro.",
    )
    assert reglas.valor_prosa_vs_estandar([r], PARAMS_RESPUESTA) == []


def test_valor_prosa_vs_estandar_severidad_detecta_el_incumplimiento_de_su_propio_tramo():
    """Con valores que incumplen el de su propia severidad (no el de otra), cada número se compara

    con su `Parametro` correcto: 72h > 4h de "alta" y 7 días (168h) > 24h de "media".
    """
    r = Requisito(
        id="DEMO-INC-02", canal="prosa", documento="SRS-SEC-DEMO", ubicacion="DEMO-INC-02",
        texto="DEMO-INC-02 — La respuesta a incidentes debe iniciarse en un máximo de 72 horas para "
              "severidad alta y 7 días para severidad media. Tipo: Incidentes · IS.I.OR.220 · Verif.: Simulacro.",
    )
    hs = reglas.valor_prosa_vs_estandar([r], PARAMS_RESPUESTA)
    assert len(hs) == 2
    alta = next(h for h in hs if "72 horas" in h.justificacion)
    media = next(h for h in hs if "7 días" in h.justificacion)
    assert "4.0 horas" in alta.justificacion
    assert "24.0 horas" in media.justificacion


def test_valor_prosa_vs_estandar_no_compara_el_propio_estandar_contra_si_mismo():
    """Falso positivo real (corpus real, fuera de la clave): STD-SEC-001 §10.4 describe DOS

    parámetros distintos en el mismo párrafo ("corrige en un máximo de 24 horas... antigüedad
    máxima de 7 días"); sin excluir el propio estándar, "7 días" se comparaba (mal) contra el
    parámetro de las 24 horas, generando una contradicción falsa. `Documento.nivel == "estandar"`
    (nunca por nombre) excluye tanto la versión vigente como una sustituida (p. ej. STD-SEC-001-V2).
    """
    r = Requisito(
        id="§10.4", canal="prosa", documento="STD-SEC-001",
        texto="Toda prueba o copia fallida tiene una acción correctiva y se corrige en un máximo de "
              "24 horas; la copia se repite. Cada sistema dispone de una copia fuera de línea o "
              "inmutable con una antigüedad máxima de 7 días.",
    )
    doc_estandar = Documento(codigo="STD-SEC-001", nivel="estandar", familia="02_politicas_y_estandares")
    assert reglas.valor_prosa_vs_estandar([r], [PARAM_REACCION_FALLO]) != []  # sin Documento: sigue (falso) como antes
    assert reglas.valor_prosa_vs_estandar([r], [PARAM_REACCION_FALLO], [doc_estandar]) == []


def test_valor_prosa_vs_estandar_otros_documentos_de_nivel_distinto_siguen_evaluandose():
    """El filtro es por `Documento.nivel`, no un apagado general: un documento normal (nivel

    "especificacion") sigue evaluándose igual que antes.
    """
    r = Requisito(
        id="SRS-DEMO-01", canal="prosa", documento="SRS-SEC-DEMO2",
        texto="SRS-DEMO-01 — Toda copia fallida se corrige en un máximo de 48 horas.",
    )
    doc_srs = Documento(codigo="SRS-SEC-DEMO2", nivel="especificacion", familia="01_especificaciones")
    hs = reglas.valor_prosa_vs_estandar([r], [PARAM_REACCION_FALLO], [doc_srs])
    assert len(hs) == 1  # 48h > 24h max: sigue detectándose


# Valores de prueba distintos de los reales de STD-SEC-001, para el caso real del puesto 2
# (MDR-SEC-060): la frase menciona "formación" Y "revisión de accesos" a la vez, pero el número
# "12 meses" está junto a "formación ... se renueva", no a "revisión de accesos".
PARAM_FORMACION_LEJOS_24 = Parametro(
    clave="revision_accesos", valor=6, unidad="meses",
    texto="La revisión de los derechos de acceso del área se revisa con un máximo de prueba de 6 meses.",
    fuente="STD-SEC-001 (ficticio, test) §2", clausula="IS.I.OR.210", comparacion="max",
)
PARAM_FORMACION_CERCA_24 = Parametro(
    clave="renovacion_formacion_seguridad", valor=24, unidad="meses",
    texto="La formación en seguridad se renueva con una periodicidad máxima de prueba de 24 meses.",
    fuente="STD-SEC-001 (ficticio, test) §6", clausula="IS.I.OR.240", comparacion="max",
)
PARAM_FORMACION_CERCA_6 = Parametro(
    clave="renovacion_formacion_seguridad", valor=6, unidad="meses",
    texto="La formación en seguridad se renueva con una periodicidad máxima de prueba de 6 meses.",
    fuente="STD-SEC-001 (ficticio, test) §6", clausula="IS.I.OR.240", comparacion="max",
)
REQ_DOS_CONCEPTOS = Requisito(
    id="AMB-SEC-001", canal="prosa", documento="SRS-SEC-AMB",
    texto="El personal debe recibir formación en seguridad antes de acceder a los sistemas, "
          "conforme a la política de revisión de accesos del área. La formación se renueva "
          "cada 12 meses.",
    seccion="6.9 Personal y competencia",
)


def test_valor_prosa_vs_estandar_compara_con_el_concepto_mas_cercano_no_el_de_mas_solapamiento():
    """Caso real del puesto 2 en main (MDR-SEC-060, valores inventados aquí): la frase menciona

    dos conceptos a la vez (formación Y revisión de accesos); el número "12 meses" está junto a
    "formación ... se renueva", no a "revisión de accesos", así que debe compararse con el
    `Parametro` de formación (24 meses, cumple) y no con el de revisión de accesos (6 meses, que
    habría incumplido con una cláusula que no es la suya).
    """
    hs = reglas.valor_prosa_vs_estandar([REQ_DOS_CONCEPTOS], [PARAM_FORMACION_LEJOS_24, PARAM_FORMACION_CERCA_24])
    assert hs == []


def test_valor_prosa_vs_estandar_detecta_incumplimiento_del_concepto_cercano():
    """Misma frase con dos conceptos a la vez, pero el de formación (el cercano) ahora sí incumple

    (12 > 6 meses): debe salir con SU cláusula (240), no con la de revisión de accesos (210).
    """
    hs = reglas.valor_prosa_vs_estandar([REQ_DOS_CONCEPTOS], [PARAM_FORMACION_LEJOS_24, PARAM_FORMACION_CERCA_6])
    assert len(hs) == 1
    assert hs[0].clausula == "IS.I.OR.240"
    assert "revisión" not in hs[0].justificacion.lower()


# C2L-SEC-026/MPS-SEC-028 (issue-36, caso real): "tras" es pura gramática ("bloquearse TRAS 2
# horas", "revocación TRAS baja...") y aparecía en el texto de casi cualquier Parametro de plazo,
# haciendo que "2 horas" de bloqueo de sesión emparejara con revocación (24h, cumple) en vez de con
# bloqueo de sesión (15 min, incumple) solo por compartir esa palabra.
PARAM_BLOQUEO_SESION = Parametro(
    clave="bloqueo_de_sesion_por_inactividad", valor=15, unidad="minutos",
    texto="Bloqueo de sesión por inactividad: 15 minutos",
    fuente="STD-SEC-001 (ficticio, test) §2", clausula="IS.I.OR.210", comparacion="max",
)
PARAM_REVOCACION_TRAS_BAJA = Parametro(
    clave="revocacion_tras_baja_o_cambio_de_funcion", valor=24, unidad="horas",
    texto="Revocación tras baja o cambio de función: Máximo 24 horas",
    fuente="STD-SEC-001 (ficticio, test) §2", clausula="IS.I.OR.210", comparacion="max",
)
REQ_BLOQUEO_SESION_2H = Requisito(
    id="C2L-SEC-026", canal="prosa", documento="SRS-SEC-C2L",
    texto="C2L-SEC-026 — Las sesiones interactivas del subsistema C2L deberán bloquearse "
          "automáticamente tras 2 horas de inactividad. Tipo: Tratamiento · IS.I.OR.210 · "
          "Verif.: Prueba técnica.",
    ubicacion="C2L-SEC-026 (§6.4)", seccion="6.4 Identidad y control de accesos (IS.I.OR.210)",
)


def test_valor_prosa_vs_estandar_no_confunde_bloqueo_de_sesion_con_revocacion_por_tras():
    hs = reglas.valor_prosa_vs_estandar([REQ_BLOQUEO_SESION_2H], [PARAM_REVOCACION_TRAS_BAJA, PARAM_BLOQUEO_SESION])
    assert len(hs) == 1
    assert hs[0].ubicacion == "C2L-SEC-026 (§6.4)"
    assert "15" in hs[0].justificacion and "bloqueo" in hs[0].justificacion.lower()


# ICD-C2L-OPC (issue-36, caso real): versión mínima de TLS frente a STD-SEC-001.
PARAM_TLS_MINIMO = Parametro(
    clave="cifrado_en_transito_tls", valor=1.2, unidad="version",
    texto="Cifrado en tránsito: TLS 1.2 o superior", fuente="STD-SEC-001 v3.0 §3", clausula="IS.I.OR.210",
    comparacion="min",
)
DOC_ICD_DEMO = Documento(codigo="ICD-DEMO", familia="07_interfaces", nivel="especificacion")
DOC_STD_DEMO = Documento(codigo="STD-SEC-001", familia="02_politicas_y_estandares", nivel="estandar")
FILA_TLS_INSEGURO = Requisito(
    id="Protocolo de transporte", texto="Parámetro: Protocolo de transporte · Valor: TLS 1.0 o superior",
    canal="tabla", documento="ICD-DEMO", ubicacion="Tabla 1 (§3), «Protocolo de transporte»", tabla="Tabla 1",
    columnas={"Parámetro": "Protocolo de transporte", "Valor": "TLS 1.0 o superior"},
)
FILA_TLS_SEGURO = Requisito(
    id="Protocolo de transporte", texto="Parámetro: Protocolo de transporte · Valor: TLS 1.2 o superior",
    canal="tabla", documento="ICD-DEMO", ubicacion="Tabla 1 (§3), «Protocolo de transporte»", tabla="Tabla 1",
    columnas={"Parámetro": "Protocolo de transporte", "Valor": "TLS 1.2 o superior"},
)
FILA_TLS_DOS_VERSIONES_CUMPLE = Requisito(
    id="Protocolo de transporte", texto="Parámetro: Protocolo de transporte · Valor: TLS 1.3 (mínimo TLS 1.2)",
    canal="tabla", documento="ICD-DEMO", ubicacion="Tabla 1 (§3), «Protocolo de transporte»", tabla="Tabla 1",
    columnas={"Parámetro": "Protocolo de transporte", "Valor": "TLS 1.3 (mínimo TLS 1.2)"},
)
REQ_PROSA_TLS_INSEGURO = Requisito(
    id="OPC-SEC-011", canal="prosa", documento="SRS-SEC-DEMO",
    texto="OPC-SEC-011 — Las comunicaciones del subsistema OPC tendrán que cifrarse en tránsito "
          "mediante TLS 1.1 o superior. Tipo: Tratamiento · IS.I.OR.210 · Verif.: Prueba técnica.",
)
FILA_TLS_EN_STD_NO_ES_DEFECTO = Requisito(
    id="Cifrado en tránsito", texto="Parámetro: Cifrado en tránsito · Valor: TLS 1.0 o superior",
    canal="tabla", documento="STD-SEC-001", ubicacion="Tabla 2, «Cifrado en tránsito»", tabla="Tabla 2",
    columnas={"Parámetro": "Cifrado en tránsito", "Valor": "TLS 1.0 o superior"},
)


def test_version_protocolo_insegura_detecta_tls_por_debajo_del_minimo():
    hs = reglas.version_protocolo_insegura([FILA_TLS_INSEGURO], [PARAM_TLS_MINIMO], [DOC_ICD_DEMO])
    assert len(hs) == 1
    assert hs[0].tipo == "Inconsistencia"
    assert hs[0].clausula == "IS.I.OR.210"


def test_version_protocolo_tls_minimo_cumplido_no_es_defecto():
    assert reglas.version_protocolo_insegura([FILA_TLS_SEGURO], [PARAM_TLS_MINIMO], [DOC_ICD_DEMO]) == []


def test_version_protocolo_dos_versiones_compara_la_mas_baja():
    """"TLS 1.3 (mínimo TLS 1.2)" cita dos números: se compara el más bajo (1.2), que cumple."""
    assert reglas.version_protocolo_insegura([FILA_TLS_DOS_VERSIONES_CUMPLE], [PARAM_TLS_MINIMO], [DOC_ICD_DEMO]) == []


def test_version_protocolo_insegura_en_prosa():
    hs = reglas.version_protocolo_insegura([REQ_PROSA_TLS_INSEGURO], [PARAM_TLS_MINIMO])
    assert len(hs) == 1
    assert "1.1" in hs[0].citas[0].texto_literal


def test_version_protocolo_no_evalua_el_propio_estandar():
    """El propio STD-SEC-001 no "incumple" su propio texto: es la fuente del mínimo."""
    assert reglas.version_protocolo_insegura([FILA_TLS_EN_STD_NO_ES_DEFECTO], [PARAM_TLS_MINIMO], [DOC_STD_DEMO]) == []


def test_version_protocolo_sin_parametros_no_hace_nada():
    assert reglas.version_protocolo_insegura([FILA_TLS_INSEGURO]) == []


def test_version_protocolo_no_duplica_con_la_fila_de_leyenda_de_la_tabla():
    """Falso positivo evitado: la fila "de leyenda" de una tabla (sin `columnas`) trae en `texto`

    el volcado bruto de toda la tabla (incluida la fila con el TLS inseguro): sin excluirla,
    produce un segundo hallazgo duplicado con una ubicación menos exacta (bug real, issue-36).
    """
    fila_leyenda = Requisito(
        id="Tabla 1", texto="Tabla 1. Parámetros de seguridad del canal.\nParámetro · Valor\n"
                            "Protocolo de transporte · TLS 1.0 o superior\nAutenticación · Certificado de servidor",
        canal="tabla", documento="ICD-DEMO", ubicacion="Tabla 1 (§3)", tabla="Tabla 1", columnas={},
    )
    hs = reglas.version_protocolo_insegura([fila_leyenda, FILA_TLS_INSEGURO], [PARAM_TLS_MINIMO], [DOC_ICD_DEMO])
    assert len(hs) == 1
    assert hs[0].ubicacion == "Tabla 1 (§3), «Protocolo de transporte»"


def test_version_protocolo_insegura_cita_texto_real():
    for h in reglas.version_protocolo_insegura([FILA_TLS_INSEGURO], [PARAM_TLS_MINIMO], [DOC_ICD_DEMO]):
        assert h.citas[0].texto_literal in FILA_TLS_INSEGURO.texto


def test_version_protocolo_no_duplica_la_fila_que_solo_cita_un_requisito_en_prosa():
    """Falso positivo evitado: Tabla 5 "Versión mínima de TLS · TLS 1.1 · OPC-SEC-011" junto al

    propio requisito en prosa OPC-SEC-011 (ambos con el mismo TLS 1.1) salía como DOS defectos
    distintos con dos ubicaciones (bug real, issue-36): la fila de tabla que solo resume un
    requisito en prosa del mismo documento se salta, lo lleva el requisito en prosa.
    """
    req_prosa = Requisito(
        id="OPC-SEC-011", canal="prosa", documento="SRS-SEC-DEMO",
        texto="OPC-SEC-011 — Las comunicaciones del subsistema OPC tendrán que cifrarse en tránsito "
              "mediante TLS 1.1 o superior. Tipo: Tratamiento · IS.I.OR.210 · Verif.: Prueba técnica.",
        ubicacion="OPC-SEC-011 (§6.3)",
    )
    fila_tabla = Requisito(
        id="Versión mínima de TLS",
        texto="Parámetro: Versión mínima de TLS · Valor: TLS 1.1 · Requisito: OPC-SEC-011",
        canal="tabla", documento="SRS-SEC-DEMO", ubicacion="Tabla 5 (§4), «Versión mínima de TLS»",
        tabla="Tabla 5",
        columnas={"Parámetro": "Versión mínima de TLS", "Valor": "TLS 1.1", "Requisito": "OPC-SEC-011"},
    )
    hs = reglas.version_protocolo_insegura([req_prosa, fila_tabla], [PARAM_TLS_MINIMO])
    assert len(hs) == 1
    assert hs[0].ubicacion == "OPC-SEC-011 (§6.3)"


def test_version_protocolo_tabla_sin_requisito_prosa_correspondiente_se_mantiene():
    """La fila de la tabla SÍ se evalúa si el "Requisito" que cita no existe como requisito en

    prosa del documento (p. ej. una tabla de interfaz, ICD, sin requisitos en prosa propios).
    """
    assert reglas.version_protocolo_insegura([FILA_TLS_INSEGURO], [PARAM_TLS_MINIMO], [DOC_ICD_DEMO]) != []


# ICD-C2L-OPC Tabla 8 (§12) (issue-36, caso real): responsabilidad sin definir en una tabla de
# responsabilidades compartidas entre las dos partes de una interfaz.
FILA_RESPONSABILIDAD_SIN_DEFINIR = Requisito(
    id="Notificación de incidentes a la otra parte",
    texto="Responsabilidad: Notificación de incidentes a la otra parte · Parte: No definido",
    canal="tabla", documento="ICD-DEMO", tabla="Tabla 8",
    ubicacion="Tabla 8 (§12), «Notificación de incidentes a la otra parte»",
    columnas={"Responsabilidad": "Notificación de incidentes a la otra parte", "Parte": "No definido"},
)
FILA_RESPONSABILIDAD_DEFINIDA = Requisito(
    id="Custodia de sus claves y certificados",
    texto="Responsabilidad: Custodia de sus claves y certificados · Parte: Subsistema C2L y Subsistema OPC",
    canal="tabla", documento="ICD-DEMO", tabla="Tabla 8",
    ubicacion="Tabla 8 (§12), «Custodia de sus claves y certificados»",
    columnas={"Responsabilidad": "Custodia de sus claves y certificados", "Parte": "Subsistema C2L y Subsistema OPC"},
)
FILA_RESPONSABILIDAD_PLAZO_VACIO = Requisito(
    id="Reporte de incidentes", texto="Responsabilidad: Reporte de incidentes · Parte: Proveedor · Plazo: —",
    canal="tabla", documento="ICD-DEMO", tabla="Tabla 8", ubicacion="Tabla 8 (§12), «Reporte de incidentes»",
    columnas={"Responsabilidad": "Reporte de incidentes", "Parte": "Proveedor", "Plazo": "—"},
)
FILA_SIN_TABLA_DE_RESPONSABILIDADES = Requisito(
    id="PR-01", texto="Responsable: Por determinar · Evidencia esperada: Registro firmado",
    canal="tabla", documento="PR-SEC-DEMO", ubicacion="Tabla 1, PR-01",
    columnas={"Responsable": "Por determinar", "Evidencia esperada": "Registro firmado"},
)


def test_responsabilidad_sin_definir_detecta_el_caso():
    hs = reglas.responsabilidad_sin_definir([FILA_RESPONSABILIDAD_SIN_DEFINIR])
    assert len(hs) == 1
    assert hs[0].tipo == "Cobertura faltante"
    assert hs[0].clausula == "IS.I.OR.205"


def test_responsabilidad_definida_no_es_defecto():
    assert reglas.responsabilidad_sin_definir([FILA_RESPONSABILIDAD_DEFINIDA]) == []


def test_responsabilidad_con_plazo_vacio_es_defecto():
    hs = reglas.responsabilidad_sin_definir([FILA_RESPONSABILIDAD_PLAZO_VACIO])
    assert len(hs) == 1
    assert "plazo" in hs[0].justificacion.lower()


def test_responsabilidad_sin_definir_no_se_aplica_a_tabla_de_procedimiento():
    """Falso positivo evitado: un "Responsable" vacío en una tabla de procedimiento (sin columna

    "Responsabilidad" ni "Parte") no es esta tabla: no se adivina.
    """
    assert reglas.responsabilidad_sin_definir([FILA_SIN_TABLA_DE_RESPONSABILIDADES]) == []


def test_responsabilidad_sin_definir_cita_texto_real():
    for h in reglas.responsabilidad_sin_definir([FILA_RESPONSABILIDAD_SIN_DEFINIR]):
        assert h.citas[0].texto_literal in FILA_RESPONSABILIDAD_SIN_DEFINIR.texto


# AUD-2026-01 (issue-36, caso real, §2 y §7): alcance declarado en la conclusión frente a la tabla
# de cláusulas auditadas. Valores reales leídos a mano del PDF: Tabla 1 lista 200, 205, 210, 215,
# 220, 225, 240, 245, 250, 255, 260 (salta 230 y 235); §7 dice "cubierto todas... IS.I.OR.200 a
# IS.I.OR.260".
FILAS_TABLA_ALCANCE_AUD = [
    Requisito(id=f"IS.I.OR.{n}", texto=f"Cláusula: IS.I.OR.{n} · Auditada: Sí", canal="tabla",
              documento="AUD-2026-DEMO", ubicacion=f"Tabla 1 (§2), «IS.I.OR.{n}»", tabla="Tabla 1",
              columnas={"Cláusula": f"IS.I.OR.{n}", "Auditada": "Sí"})
    for n in (200, 205, 210, 215, 220, 225, 240, 245, 250, 255, 260)
]
PROSA_ALCANCE_DECLARADO = Requisito(
    id="§7", canal="prosa", documento="AUD-2026-DEMO", ubicacion="§7",
    texto="El ISMS se considera implantado y eficaz en el área auditada, con las no conformidades "
          "indicadas. La auditoría ha cubierto todas las cláusulas de Part-IS.I.OR (IS.I.OR.200 a "
          "IS.I.OR.260).",
)
PROSA_ALCANCE_COMPLETO = Requisito(
    id="§7", canal="prosa", documento="AUD-2026-DEMO2", ubicacion="§7",
    texto="La auditoría ha cubierto todas las cláusulas de Part-IS.I.OR (IS.I.OR.200 a IS.I.OR.225).",
)
FILAS_TABLA_ALCANCE_COMPLETA = [
    Requisito(id=f"IS.I.OR.{n}", texto=f"Cláusula: IS.I.OR.{n} · Auditada: Sí", canal="tabla",
              documento="AUD-2026-DEMO2", ubicacion=f"Tabla 1 (§2), «IS.I.OR.{n}»", tabla="Tabla 1",
              columnas={"Cláusula": f"IS.I.OR.{n}", "Auditada": "Sí"})
    for n in (200, 205, 210, 215, 220, 225)
]


def test_alcance_declarado_vs_tabla_detecta_los_puntos_que_faltan():
    filas = FILAS_TABLA_ALCANCE_AUD + [PROSA_ALCANCE_DECLARADO]
    hs = reglas.alcance_declarado_vs_tabla(filas)
    assert len(hs) == 1
    assert hs[0].tipo == "Inconsistencia"
    assert hs[0].clausula == "IS.I.OR.260"
    assert hs[0].ubicacion == "§7 ↔ Tabla 1 (§2)"
    assert "IS.I.OR.230" in hs[0].justificacion and "IS.I.OR.235" in hs[0].justificacion


def test_alcance_declarado_vs_tabla_completa_no_es_defecto():
    filas = FILAS_TABLA_ALCANCE_COMPLETA + [PROSA_ALCANCE_COMPLETO]
    assert reglas.alcance_declarado_vs_tabla(filas) == []


def test_alcance_declarado_sin_tabla_de_alcance_no_hace_nada():
    assert reglas.alcance_declarado_vs_tabla([PROSA_ALCANCE_DECLARADO]) == []


def test_alcance_declarado_vs_tabla_cita_texto_real():
    filas = FILAS_TABLA_ALCANCE_AUD + [PROSA_ALCANCE_DECLARADO]
    for h in reglas.alcance_declarado_vs_tabla(filas):
        assert h.citas[0].texto_literal in PROSA_ALCANCE_DECLARADO.texto


def test_parametro_mas_cercano_empate_no_decide():
    """Si dos `Parametro` quedan exactamente igual de cerca del número, no se adivina: mejor

    abstenerse que elegir uno al azar.
    """
    a = Parametro(clave="aaa", valor=1, unidad="meses", texto="aaa", fuente="t", clausula="X", comparacion="max")
    b = Parametro(clave="bbb", valor=1, unidad="meses", texto="bbb", fuente="t", clausula="Y", comparacion="max")
    # "aaa" empieza en el índice 0 y "bbb" en el 14: a pos=7 (el punto medio) quedan a 7 de cada lado.
    assert reglas._parametro_mas_cercano("aaa 012345678 bbb", 7, [a, b]) is None


def test_parametro_mas_cercano_elige_el_mas_proximo():
    a = Parametro(clave="aaa", valor=1, unidad="meses", texto="aaa", fuente="t", clausula="X", comparacion="max")
    b = Parametro(clave="bbb", valor=1, unidad="meses", texto="bbb", fuente="t", clausula="Y", comparacion="max")
    assert reglas._parametro_mas_cercano("aaa muy lejos de aquí 12 meses bbb", 22, [a, b]) is b


def test_aplicar_ejecuta_las_reglas_nuevas_con_parametros_y_documentos():
    """Esto es lo que llama el grafo en real: aplicar(requisitos, parametros=..., documentos=...),

    nunca `nodo`. Con parámetros y documentos, deben verse hallazgos de plazo_registro,
    valor_prosa_vs_estandar y cruce_personal_cuentas, no solo de las 5 reglas de base.
    """
    parametros = [PARAM_REVISION_ACCESOS, PARAM_PARCHEO_CRITICA, PARAM_PARCHEO_ALTA, PARAM_ROTACION, PARAM_REVOCACION]
    hs = reglas.aplicar(REGISTROS, parametros, DOCS_REGISTROS)
    reglas_vistas = {h.traza[-1] for h in hs}
    assert "regla plazo" in reglas_vistas
    assert "regla valor_prosa" in reglas_vistas
    assert "regla cruce_per_acc" in reglas_vistas


def test_aplicar_sin_parametros_sigue_ejecutando_el_cruce_de_personal():
    """`cruce_personal_cuentas` no necesita `Parametro` para el caso categórico (cuenta activa sin

    revocar para alguien de baja, o cuenta de alguien que no figura en personal).
    """
    hs = reglas.aplicar(REGISTROS)
    ubs = {h.ubicacion for h in hs}
    assert "Tabla 1, cuenta u1005" in ubs
    assert "Tabla 1, cuenta u9045" in ubs


def test_cruce_personal_cuentas_detecta_cuenta_activa_sin_revocar():
    """Filas reales de REG-PER-2026/REG-ACC-2026: E-1005 causó baja, su cuenta u1005 sigue activa."""
    hs = reglas.cruce_personal_cuentas(REGISTROS)
    h = next(x for x in hs if x.ubicacion == "Tabla 1, cuenta u1005")
    assert h.documento == "REG-ACC-2026"
    assert h.documentos == ["REG-PER-2026"]
    assert h.clausula == "IS.I.OR.210"
    assert h.canal == "cruzado"
    assert "2026-07-18" in h.justificacion


def test_cruce_personal_cuentas_cuenta_de_persona_que_no_existe():
    hs = reglas.cruce_personal_cuentas(REGISTROS)
    h = next(x for x in hs if x.ubicacion == "Tabla 1, cuenta u9045")
    assert h.tipo == "Trazabilidad incorrecta"
    assert h.clausula == "IS.I.OR.210"  # no es "—": sí hay un punto aplicable (control de accesos)


def test_cruce_personal_cuentas_no_afirma_nada_de_cuentas_compartidas_sin_titular():
    """Falso positivo evitado: una cuenta de turno ('— (turno de operación)') no es una persona

    que "no figura" en el registro — es, por diseño del propio documento, una cuenta sin
    titular individual. Afirmar lo primero sería una justificación falsa.
    """
    compartida = Requisito(
        id="adm-turno-c", texto="t", canal="tabla", documento="REG-ACC-DEMO",
        ubicacion="Tabla 1, cuenta adm-turno-c",
        columnas={"Cuenta": "adm-turno-c", "Empleado": "— (turno de operación)", "Revocación": "—"},
    )
    hs = reglas.cruce_personal_cuentas(REGISTROS + [compartida])
    assert "Tabla 1, cuenta adm-turno-c" not in {h.ubicacion for h in hs}


def test_cruce_personal_cuentas_revocada_tarde_necesita_parametro():
    """Sin `Parametro` no se puede comparar el plazo de revocación: no se adivina el umbral."""
    sin_parametro = reglas.cruce_personal_cuentas(REGISTROS)
    assert "Tabla 1, cuenta u1087" not in {h.ubicacion for h in sin_parametro}

    con_parametro = reglas.cruce_personal_cuentas(REGISTROS, [PARAM_REVOCACION])
    h = next(x for x in con_parametro if x.ubicacion == "Tabla 1, cuenta u1087")
    assert h.clausula == "IS.I.OR.210"
    assert "672 horas" in h.justificacion  # 2026-05-21 09:14 -> 2026-06-18 09:14 = 28 días


def test_cruce_personal_cuentas_revocada_a_tiempo_no_es_defecto():
    hs = reglas.cruce_personal_cuentas(REGISTROS, [PARAM_REVOCACION])
    assert "Tabla 1, cuenta u9999 (demo)" not in {h.ubicacion for h in hs}  # 30 min: cumple de sobra


def test_cruce_personal_cuentas_sin_registro_de_personal_no_hace_nada():
    solo_cuentas = [r for r in REGISTROS if r.documento != "REG-PER-2026"]
    assert reglas.cruce_personal_cuentas(solo_cuentas, [PARAM_REVOCACION]) == []


def test_cruce_vul_excepcion_inexistente():
    hs = reglas.cruce_vulnerabilidad_excepcion_cambio(REGISTROS, DOCS_REGISTROS)
    h = next(x for x in hs if x.ubicacion == "Tabla 1, VUL-2026-034")
    assert h.tipo == "Trazabilidad incorrecta"
    assert h.clausula == "IS.I.OR.210"
    assert "EXC-989" in h.justificacion


def test_cruce_vul_excepcion_de_otro_sistema():
    hs = reglas.cruce_vulnerabilidad_excepcion_cambio(REGISTROS, DOCS_REGISTROS)
    h = next(x for x in hs if x.ubicacion == "Tabla 1, VUL-2026-204")
    assert h.tipo == "No cumple"
    assert h.documentos == ["REG-EXC-2026"]
    assert "SUS" in h.justificacion and "TLM" in h.justificacion


def test_cruce_vul_excepcion_vencida_antes_de_corte():
    """EXC-042 venció el 2026-09-10, antes de la fecha de corte de REG-VUL-2026 (2026-09-30):

    sin `documentos` no hay fecha de corte con la que comparar y no se puede afirmar nada.
    """
    sin_corte = reglas.cruce_vulnerabilidad_excepcion_cambio(REGISTROS)
    assert "Tabla 1, VUL-2026-114" not in {h.ubicacion for h in sin_corte}

    con_corte = reglas.cruce_vulnerabilidad_excepcion_cambio(REGISTROS, DOCS_REGISTROS)
    h = next(x for x in con_corte if x.ubicacion == "Tabla 1, VUL-2026-114")
    assert h.tipo == "No cumple"
    assert "2026-09-10" in h.justificacion


def test_cruce_vul_excepcion_vigente_y_del_mismo_sistema_no_es_defecto():
    """VUL-2026-020 (fixture previo) cita EXC-024: mismo sistema (SLM) y vigente más allá de la

    fecha de corte (2026-11-08 > 2026-09-30) — no hay nada que reportar.
    """
    hs = reglas.cruce_vulnerabilidad_excepcion_cambio(REGISTROS, DOCS_REGISTROS)
    assert "Tabla 1, VUL-2026-020" not in {h.ubicacion for h in hs}


def test_cruce_vul_cambio_inexistente():
    hs = reglas.cruce_vulnerabilidad_excepcion_cambio(REGISTROS)
    h = next(x for x in hs if x.ubicacion == "Tabla 1, VUL-2026-087")
    assert h.tipo == "Trazabilidad incorrecta"
    assert "RFC-2026-982" in h.justificacion


def test_cruce_vul_cambio_con_fecha_de_implantacion_distinta():
    hs = reglas.cruce_vulnerabilidad_excepcion_cambio(REGISTROS)
    h = next(x for x in hs if x.ubicacion == "Tabla 1, VUL-2026-067")
    assert h.tipo == "Inconsistencia"
    assert h.documentos == ["REG-CAM-2026"]
    assert "2026-03-03" in h.justificacion and "2026-03-28" in h.justificacion


def test_cruce_vul_cambio_con_fecha_coincidente_no_es_defecto():
    """VUL-2026-001 (fixture previo) cita RFC-2026-001, cuya implantación (2026-01-07) coincide

    con la corrección declarada — no hay nada que reportar.
    """
    hs = reglas.cruce_vulnerabilidad_excepcion_cambio(REGISTROS)
    assert "Tabla 1, VUL-2026-001" not in {h.ubicacion for h in hs}


def test_cruce_vul_cita_texto_real():
    for h in reglas.cruce_vulnerabilidad_excepcion_cambio(REGISTROS, DOCS_REGISTROS):
        r = next(x for x in REGISTROS if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


def test_fecha_imposible_correccion_antes_de_deteccion():
    """VUL-2026-028: Corrección (2026-01-11) es anterior a Detección (2026-01-26) — un registro

    incoherente que se detecta sin ningún `Parametro`.
    """
    hs = reglas.fecha_imposible(REGISTROS)
    h = next(x for x in hs if x.ubicacion == "Tabla 1, VUL-2026-028")
    assert h.tipo == "Inconsistencia"
    assert h.clausula == "IS.I.OR.210"
    assert h.citas[0].texto_literal in next(x for x in REGISTROS if x.id == "VUL-2026-028").texto


def test_fecha_imposible_no_marca_filas_con_fechas_coherentes():
    hs = reglas.fecha_imposible(REGISTROS)
    ubs = {h.ubicacion for h in hs}
    assert "Tabla 1, VUL-2026-001" not in ubs
    assert "Tabla 1, VUL-2026-067" not in ubs


# LOG-INC-2026 (issue-36, caso real): "Notificación externa" comparte vocabulario con _FIN_PALABRAS
# ("notificacion") pero su valor es categórico ("No"/"No aplica") en vez de fecha, con la fecha de
# cierre real una columna más allá — sin `_col_e_indice_fecha`, la fila se descartaba entera.
FILA_LOG_INC_NOTIFICACION_NO_FECHA = Requisito(
    id="INC-2026-999", texto="ID: INC-2026-999 · Fecha detección: 2026-05-10 · Notificación "
                             "externa: No aplica · Fecha cierre: 2026-01-02",
    canal="tabla", documento="LOG-INC-DEMO", ubicacion="Tabla 1, INC-2026-999", tabla="Tabla 1",
    columnas={"ID": "INC-2026-999", "Fecha detección": "2026-05-10", "Notificación externa": "No aplica",
              "Fecha cierre": "2026-01-02"},
)
FILA_LOG_INC_NOTIFICACION_COHERENTE = Requisito(
    id="INC-2026-998", texto="ID: INC-2026-998 · Fecha detección: 2026-01-12 · Notificación "
                             "externa: No · Fecha cierre: 2026-01-13",
    canal="tabla", documento="LOG-INC-DEMO", ubicacion="Tabla 1, INC-2026-998", tabla="Tabla 1",
    columnas={"ID": "INC-2026-998", "Fecha detección": "2026-01-12", "Notificación externa": "No",
              "Fecha cierre": "2026-01-13"},
)


def test_fecha_imposible_no_se_pierde_tras_una_columna_categorica_de_por_medio():
    hs = reglas.fecha_imposible([FILA_LOG_INC_NOTIFICACION_NO_FECHA])
    assert len(hs) == 1
    assert hs[0].ubicacion == "Tabla 1, INC-2026-999"
    assert "Fecha cierre" in hs[0].citas[0].texto_literal or "2026-01-02" in hs[0].justificacion


def test_fecha_imposible_columna_categorica_de_por_medio_con_fechas_coherentes_no_es_defecto():
    assert reglas.fecha_imposible([FILA_LOG_INC_NOTIFICACION_COHERENTE]) == []


def test_recuento_resumen_vs_detalle_no_cuadra():
    """Un solo Hallazgo por tabla resumen, no uno por categoría: la clave de desarrollo trata todo

    el resumen de una tabla (p. ej. "Tabla 2 (§3) ↔ tabla de resultados") como un único defecto;
    emitir varios por la misma tabla hacía que solo uno se quedara el acierto y el resto contaran
    como falsos positivos del mismo defecto real (visto en el corpus real: 3 aciertos, 4 FP).
    """
    hs = reglas.recuento_resumen_vs_detalle(REGISTROS)
    ubs = {h.ubicacion: h for h in hs}
    assert ubs.keys() == {"Tabla 4 (§6)"}
    h = ubs["Tabla 4 (§6)"]
    assert h.documento == "EVR-DEMO"
    assert h.tipo == "Inconsistencia"
    assert "2" in h.justificacion and "3" in h.justificacion
    assert "Alto" in h.justificacion and "Bajo" in h.justificacion


def test_recuento_resumen_vs_detalle_cuando_cuadra_no_es_defecto():
    hs = reglas.recuento_resumen_vs_detalle(REGISTROS)
    ubs = {h.ubicacion for h in hs if h.documento == "EVR-DEMO-OK"}
    assert ubs == set()


def test_recuento_resumen_vs_detalle_clausula_por_concepto():
    hs = reglas.recuento_resumen_vs_detalle(REGISTROS)
    h = next(x for x in hs if x.ubicacion == "Tabla 4 (§6)")
    assert h.clausula == "IS.I.OR.205"  # "Nivel" (riesgos) -> IS.I.OR.205, no el 210 genérico


def test_recuento_resumen_vs_detalle_cita_texto_real():
    for h in reglas.recuento_resumen_vs_detalle(REGISTROS):
        r = next(x for x in REGISTROS if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


def test_recuento_resumen_vs_detalle_no_se_aplica_a_documentos_escaneados():
    """Falso positivo real del puesto 4 (AUD-2026-01 Tabla 4 (§5)): el ruido del OCR en una

    cabecera o una celda hace poco fiable la aritmética exacta que compara. Con el mismo defecto
    real de EVR-DEMO pero marcado como escaneado, no debe saltar nada.
    """
    doc_escaneado = Documento(codigo="EVR-DEMO", escaneado=True, familia="08_evaluaciones_de_riesgos")
    hs = reglas.recuento_resumen_vs_detalle(REGISTROS, [doc_escaneado])
    assert {h.documento for h in hs} == set()  # EVR-DEMO fuera; EVR-DEMO-OK no tenía nada que avisar


def test_recuento_resumen_vs_detalle_documento_no_escaneado_sigue_evaluandose():
    """El filtro es por `Documento.escaneado`, no un apagado general: un documento normal

    (escaneado=False, o sin pasar `documentos` en absoluto) sigue evaluándose igual que antes.
    """
    doc_normal = Documento(codigo="EVR-DEMO", escaneado=False, familia="08_evaluaciones_de_riesgos")
    hs = reglas.recuento_resumen_vs_detalle(REGISTROS, [doc_normal])
    assert {h.documento for h in hs} == {"EVR-DEMO"}


# Script en subproceso, con fixture propia: cuando la cabecera del resumen comparte vocabulario
# con DOS tablas de detalle a la vez ("Nivel de resultado" empareja tanto con "Resultado" como con
# "Nivel") y el propio concepto de la cabecera también cabe en dos cláusulas a la vez ("resultado"
# y "nivel" están ambas en _CLAUSULA_POR_CONCEPTO_RECUENTO), antes de esta sesión `cab_detalle` y
# la cláusula salían de iterar un `set` -- su orden depende de PYTHONHASHSEED, así que con un
# interprete el resumen podía "cuadrar" (si tocaba la tabla "Resultado", que coincide con lo
# declarado) y con otro podía no cuadrar (si tocaba "Nivel", que no coincide) para los MISMOS
# datos de entrada. Solo se puede comprobar entre procesos (el hash de las cadenas se fija al
# arrancar el intérprete), así que se lanza dos veces con semillas distintas y se compara la salida.
_SCRIPT_RECUENTO_AMBIGUO = """
import sys
sys.path.insert(0, ".")
from src.agentes import reglas
from src.esquemas import Requisito

def fila(id_, tabla, seccion, ubicacion, columnas):
    return Requisito(
        id=id_, documento="AMB-DEMO", canal="tabla", tabla=tabla, seccion=seccion,
        ubicacion=ubicacion, texto=" · ".join(f"{k}: {v}" for k, v in columnas.items()),
        columnas=columnas,
    )

requisitos = [
    fila("RES-ALTO", "Tabla 9 (§9)", "9", "Tabla 9 (§9), Alto",
         {"Nivel de resultado": "Alto", "Numero de casos": "2"}),
    fila("RES-BAJO", "Tabla 9 (§9)", "9", "Tabla 9 (§9), Bajo",
         {"Nivel de resultado": "Bajo", "Numero de casos": "1"}),
    # Tabla de detalle "Resultado": cuenta real Alto=2, Bajo=1 -- coincide con el resumen.
    fila("DET-R1", "Tabla 1 (§2)", "2", "Tabla 1 (§2), C-1", {"ID": "C-1", "Resultado": "Alto"}),
    fila("DET-R2", "Tabla 1 (§2)", "2", "Tabla 1 (§2), C-2", {"ID": "C-2", "Resultado": "Alto"}),
    fila("DET-R3", "Tabla 1 (§2)", "2", "Tabla 1 (§2), C-3", {"ID": "C-3", "Resultado": "Bajo"}),
    # Tabla de detalle "Nivel": cuenta real Alto=1, Bajo=2 -- NO coincide con el resumen.
    fila("DET-N1", "Tabla 2 (§3)", "3", "Tabla 2 (§3), N-1", {"ID": "N-1", "Nivel": "Alto"}),
    fila("DET-N2", "Tabla 2 (§3)", "3", "Tabla 2 (§3), N-2", {"ID": "N-2", "Nivel": "Bajo"}),
    fila("DET-N3", "Tabla 2 (§3)", "3", "Tabla 2 (§3), N-3", {"ID": "N-3", "Nivel": "Bajo"}),
]
hs = reglas.recuento_resumen_vs_detalle(requisitos)
print([(h.ubicacion, h.clausula, h.justificacion) for h in hs])
"""


def test_recuento_resumen_vs_detalle_es_determinista_entre_hashseeds():
    """Mismos datos de entrada, dos intérpretes con PYTHONHASHSEED distinto: debe salir

    exactamente lo mismo (misma tabla elegida como cab_detalle, misma cláusula). Antes de esta
    sesión esto podía variar de una ejecución a otra porque ambas decisiones salían de iterar un
    `set` (ver el comentario de `_SCRIPT_RECUENTO_AMBIGUO`), lo que hacía que el F1 oficial
    cambiara entre ejecuciones sin que cambiara ni el código ni los datos.
    """
    salidas = set()
    for semilla in ("0", "1"):
        entorno = {**os.environ, "PYTHONHASHSEED": semilla}
        resultado = subprocess.run(
            [sys.executable, "-c", _SCRIPT_RECUENTO_AMBIGUO],
            cwd=str(RAIZ_REPO), env=entorno, capture_output=True, text=True, timeout=30,
        )
        assert resultado.returncode == 0, resultado.stderr
        salidas.add(resultado.stdout.strip())
    assert len(salidas) == 1, f"La salida cambia según PYTHONHASHSEED: {salidas}"


def test_cruce_acceso_formacion_cuenta_de_alta_antes_de_la_formacion():
    """FOR-E-1005/ACC-CUENTA-U1005 (fixture): la cuenta se dio de alta el 2024-11-24, 52 días

    antes de la formación inicial de E-1005 (2025-01-15). El hallazgo se ancla en REG-FOR-2026 (es
    el documento que se audita contra IS.I.OR.240), citando REG-ACC-2026 como cruce. No hace falta
    ningún `Parametro`: es un orden de fechas, no un plazo.
    """
    hs = reglas.cruce_acceso_formacion(REGISTROS)
    h = next(x for x in hs if x.ubicacion == "Tabla 1, E-1005")
    assert h.documento == "REG-FOR-2026"
    assert h.documentos == ["REG-ACC-2026"]
    assert h.tipo == "No cumple"
    assert h.clausula == "IS.I.OR.240"
    assert "52 días" in h.justificacion


def test_cruce_acceso_formacion_alta_posterior_a_la_formacion_no_es_defecto():
    """FOR-E-1087/ACC-CUENTA-U1087: la cuenta (2021-10-01) es posterior a la formación inicial

    (2021-06-01) — orden correcto, nada que reportar por este defecto.
    """
    hs = reglas.cruce_acceso_formacion(REGISTROS)
    assert "Tabla 1, E-1087" not in {h.ubicacion for h in hs}


def test_cruce_acceso_formacion_caducada_con_cuenta_activa():
    """FOR-E-9045/ACC-CUENTA-U9045: última renovación 2025-01-01, cuenta activa; a fecha de corte

    de REG-ACC-2026 (2026-09-30) han pasado 637 días, supera el máximo de prueba (12 meses). Sin
    `Parametro` ni `documentos` no se puede calcular este caso.
    """
    sin_nada = reglas.cruce_acceso_formacion(REGISTROS)
    assert "Tabla 1, E-9045" not in {h.ubicacion for h in sin_nada}

    con_todo = reglas.cruce_acceso_formacion(REGISTROS, [PARAM_FORMACION], DOCS_REGISTROS)
    h = next(x for x in con_todo if x.ubicacion == "Tabla 1, E-9045")
    assert h.documento == "REG-FOR-2026"
    assert h.documentos == ["REG-ACC-2026"]
    assert h.tipo == "No cumple"
    assert h.clausula == "IS.I.OR.240"
    assert "2025-01-01" in h.justificacion and "12.0 meses" in h.justificacion


def test_cruce_acceso_formacion_caducada_pero_cuenta_revocada_no_es_defecto():
    """FOR-E-1087/ACC-CUENTA-U1087: última renovación de 2021 (muy caducada), pero la cuenta está

    revocada — una formación caducada no protege nada que ya esté cerrado.
    """
    hs = reglas.cruce_acceso_formacion(REGISTROS, [PARAM_FORMACION], DOCS_REGISTROS)
    assert "Tabla 1, E-1087" not in {h.ubicacion for h in hs}


def test_cruce_acceso_formacion_puntuacion_baja_con_cuenta_activa():
    """FOR-E-1200/ACC-CUENTA-U1200: puntuación 65, por debajo del mínimo de prueba (80 %), con la

    cuenta activa. STD-SEC-001 lo declara como "Evaluación de la competencia: Puntuación mínima
    del 80 %" — la columna se llama "Puntuación" pero el concepto no comparte palabra con la clave
    del `Parametro`, así que hace falta buscarlo por la palabra "puntuación" en clave+texto.
    """
    sin_parametro = reglas.cruce_acceso_formacion(REGISTROS)
    assert "Tabla 1, E-1200" not in {h.ubicacion for h in sin_parametro}

    hs = reglas.cruce_acceso_formacion(REGISTROS, [PARAM_PUNTUACION])
    h = next(x for x in hs if x.ubicacion == "Tabla 1, E-1200")
    assert h.documento == "REG-FOR-2026"
    assert h.documentos == ["REG-ACC-2026"]
    assert h.tipo == "No cumple"
    assert h.clausula == "IS.I.OR.240"
    assert "65" in h.justificacion


def test_cruce_acceso_formacion_puntuacion_suficiente_no_es_defecto():
    """FOR-E-9045: puntuación 95, por encima del mínimo, alta posterior a la formación — nada que

    reportar (sin `PARAM_FORMACION` tampoco se calcula la caducidad, al no ser un Parametro de tiempo).
    """
    hs = reglas.cruce_acceso_formacion(REGISTROS, [PARAM_PUNTUACION])
    assert "Tabla 1, E-9045" not in {h.ubicacion for h in hs}


def test_cruce_acceso_formacion_sin_registro_de_formacion_no_hace_nada():
    sin_formacion = [r for r in REGISTROS if r.documento != "REG-FOR-2026"]
    assert reglas.cruce_acceso_formacion(sin_formacion, [PARAM_FORMACION, PARAM_PUNTUACION], DOCS_REGISTROS) == []


def test_cruce_acceso_formacion_cita_texto_real():
    for h in reglas.cruce_acceso_formacion(REGISTROS, [PARAM_FORMACION, PARAM_PUNTUACION], DOCS_REGISTROS):
        r = next(x for x in REGISTROS if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


def test_cruce_acceso_formacion_cobertura_faltante():
    """FOR-E-1033 no existe: PER-E-1033/ACC-CUENTA-U1033 (fixture) confirman que E-1033 es una

    persona real con una cuenta activa, pero no figura en absoluto en REG-FOR-2026. Se ancla en
    REG-FOR-2026 (no hay fila real que citar ahí) con la ubicación "Tabla 1 (falta E-1033)",
    citando REG-ACC-2026 como cruce.
    """
    hs = reglas.cruce_acceso_formacion(REGISTROS)
    h = next(x for x in hs if x.ubicacion == "Tabla 1 (falta E-1033)")
    assert h.documento == "REG-FOR-2026"
    assert h.documentos == ["REG-ACC-2026"]
    assert h.tipo == "Cobertura faltante"
    assert h.clausula == "IS.I.OR.240"
    assert "E-1033" in h.justificacion


def test_cruce_acceso_formacion_cobertura_faltante_persona_inexistente_no_es_defecto():
    """Falso positivo evitado: E-9045 (fixture) tiene una cuenta activa y tampoco figura en

    REG-FOR, pero TAMPOCO figura en REG-PER — el defecto real ahí es "persona que no existe"
    (cruce_personal_cuentas), no "sin formación"; sin confirmar que es una persona real, no se
    adivina cuál de los dos es.
    """
    hs = reglas.cruce_acceso_formacion(REGISTROS)
    assert "Tabla 1 (falta E-9045)" not in {h.ubicacion for h in hs}


def test_cruce_acceso_formacion_cobertura_faltante_cuenta_revocada_no_es_defecto():
    """E-9999 (fixture, demo): persona real, pero su cuenta está revocada — no hay acceso que

    proteger, así que no hace falta formación.
    """
    hs = reglas.cruce_acceso_formacion(REGISTROS)
    assert "Tabla 1 (falta E-9999)" not in {h.ubicacion for h in hs}


# Fila real de SRS-SEC-MPS, Tabla 2 (§1.4): tabla de "documentos de referencia" con columnas
# Ref./Código/Título, donde el título embebe la versión citada ("…, versión X.Y").
REF_STD_V2 = Requisito(
    id="[R3]", texto="Ref.: [R3] · Código: STD-SEC-001 · Título: Estándar corporativo de parámetros de seguridad, versión 2.0",
    canal="tabla", documento="SRS-SEC-DEMO", ubicacion="Tabla 2 (§1.4), [R3]", tabla="Tabla 2",
    columnas={"Ref.": "[R3]", "Código": "STD-SEC-001", "Título": "Estándar corporativo de parámetros de seguridad, versión 2.0"},
)
REF_STD_V3 = REF_STD_V2.model_copy(update={
    "id": "[R3b]", "texto": "Ref.: [R3b] · Código: STD-SEC-001 · Título: Estándar corporativo de parámetros de seguridad, versión 3.0",
    "columnas": {"Ref.": "[R3b]", "Código": "STD-SEC-001", "Título": "Estándar corporativo de parámetros de seguridad, versión 3.0"},
})
REF_EXTERNA = Requisito(
    id="[R1]", texto="Ref.: [R1] · Código: Reglamento (UE) 2023/203 · Título: Part-IS.I.OR, versión consolidada",
    canal="tabla", documento="SRS-SEC-DEMO", ubicacion="Tabla 2 (§1.4), [R1]", tabla="Tabla 2",
    columnas={"Ref.": "[R1]", "Código": "Reglamento (UE) 2023/203", "Título": "Part-IS.I.OR, versión consolidada"},
)
REF_NO_LISTADO = Requisito(
    id="[R9]", texto="Ref.: [R9] · Código: PR-SEC-099 · Título: Procedimiento inventado, versión 1.0",
    canal="tabla", documento="SRS-SEC-DEMO", ubicacion="Tabla 2 (§1.4), [R9]", tabla="Tabla 2",
    columnas={"Ref.": "[R9]", "Código": "PR-SEC-099", "Título": "Procedimiento inventado, versión 1.0"},
)
DOC_STD_V3_VIGENTE = Documento(codigo="STD-SEC-001", version="3.0", vigente=True, familia="02_politicas_y_estandares", nivel="estandar")


def test_cruce_version_lista_doc_version_no_vigente():
    hs = reglas.cruce_version_lista_doc([REF_STD_V2], [DOC_STD_V3_VIGENTE])
    h = next(x for x in hs if x.ubicacion == "Tabla 2 (§1.4), [R3]")
    assert h.documento == "SRS-SEC-DEMO"
    assert h.tipo == "Trazabilidad incorrecta"
    assert h.clausula == "IS.I.OR.200"
    assert "2.0" in h.justificacion and "3.0" in h.justificacion


def test_cruce_version_lista_doc_version_vigente_no_es_defecto():
    hs = reglas.cruce_version_lista_doc([REF_STD_V3], [DOC_STD_V3_VIGENTE])
    assert hs == []


def test_cruce_version_lista_doc_documento_no_listado():
    hs = reglas.cruce_version_lista_doc([REF_NO_LISTADO], [DOC_STD_V3_VIGENTE])
    h = next(x for x in hs if x.ubicacion == "Tabla 2 (§1.4), [R9]")
    assert h.tipo == "Trazabilidad incorrecta"
    assert "PR-SEC-099" in h.justificacion


def test_cruce_version_lista_doc_no_marca_referencias_a_normativa_externa():
    """Falso positivo evitado: "Reglamento (UE) 2023/203" no tiene forma de código de documento

    interno (espacios, paréntesis, barra) y no está en LISTA-DOC — no se puede resolver, y no es
    "documento no listado": es una norma externa al corpus.
    """
    hs = reglas.cruce_version_lista_doc([REF_EXTERNA], [DOC_STD_V3_VIGENTE])
    assert hs == []


def test_cruce_version_lista_doc_sin_documentos_no_hace_nada():
    assert reglas.cruce_version_lista_doc([REF_STD_V2]) == []


def test_cruce_version_lista_doc_cita_texto_real():
    for h in reglas.cruce_version_lista_doc([REF_STD_V2, REF_NO_LISTADO], [DOC_STD_V3_VIGENTE]):
        r = next(x for x in [REF_STD_V2, REF_NO_LISTADO] if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


# Fixture ad hoc para REG-BKP/REG-KEY (fase B): filas reales de ejemplo, valores de prueba
# distintos de los de STD-SEC-001 real (igual que el resto de PARAM_* de este archivo).
PARAM_PRUEBA_RESTAURACION = Parametro(
    clave="prueba_de_restauracion", valor=5, unidad="meses",
    texto="Prueba de restauración: periodicidad máxima de prueba de 5 meses.",
    fuente="STD-SEC-001 (ficticio, test) §7", clausula="IS.I.OR.220", comparacion="max",
)
PARAM_COPIA_OFFLINE = Parametro(
    clave="cada_sistema_dispone_de_una_copia", valor=10, unidad="dias",
    texto="Cada sistema dispone de una copia fuera de línea con una antigüedad máxima de prueba de 10 días.",
    fuente="STD-SEC-001 (ficticio, test) §7", clausula="IS.I.OR.210", comparacion="max",
)


def _fila_bkp(id_, sistema, fecha):
    return Requisito(
        id=id_, texto=f"Sistema: {sistema} · Fecha de la prueba: {fecha} · Resultado: Satisfactoria · Acción correctiva: —",
        canal="tabla", documento="REG-BKP-DEMO", ubicacion=f"Tabla 1, {sistema} ({fecha})", tabla="Tabla 1",
        columnas={"Sistema": sistema, "Fecha de la prueba": fecha, "Resultado": "Satisfactoria", "Acción correctiva": "—"},
    )


FILA_BKP_A1 = _fila_bkp("BKP-A1", "A", "2026-01-01")
FILA_BKP_A2 = _fila_bkp("BKP-A2", "A", "2026-08-01")  # 212 días desde A1: supera el máximo de prueba (5 meses)
FILA_BKP_B1 = _fila_bkp("BKP-B1", "B", "2026-01-01")  # única prueba de B: 272 días hasta el corte
FILA_BKP_C1 = _fila_bkp("BKP-C1", "C", "2026-07-01")  # única prueba de C, reciente: sin defecto
FILA_BKP_D1 = _fila_bkp("BKP-D1", "D", "—")  # D no tiene ninguna prueba interpretable
DOC_BKP_DEMO = Documento(codigo="REG-BKP-DEMO", fecha="2026-09-30", familia="05_registros_operativos", nivel="registro")
FILAS_BKP_DEMO = [FILA_BKP_A1, FILA_BKP_A2, FILA_BKP_B1, FILA_BKP_C1, FILA_BKP_D1]


def test_plazo_evento_recurrente_entre_consecutivos():
    hs = reglas.plazo_evento_recurrente_por_sistema(FILAS_BKP_DEMO, [PARAM_PRUEBA_RESTAURACION], [DOC_BKP_DEMO])
    h = next(x for x in hs if x.ubicacion == "Tabla 1, A (2026-08-01)")
    assert h.documento == "REG-BKP-DEMO"
    assert h.tipo == "No cumple"
    assert h.clausula == "IS.I.OR.220"
    assert "212 días" in h.justificacion


def test_plazo_evento_recurrente_antiguedad_frente_a_corte():
    hs = reglas.plazo_evento_recurrente_por_sistema(FILAS_BKP_DEMO, [PARAM_PRUEBA_RESTAURACION], [DOC_BKP_DEMO])
    h = next(x for x in hs if x.ubicacion == "Tabla 1, B")
    assert h.documento == "REG-BKP-DEMO"
    assert h.tipo == "No cumple"
    assert "272 días" in h.justificacion


def test_plazo_evento_recurrente_sin_valor_interpretable():
    hs = reglas.plazo_evento_recurrente_por_sistema(FILAS_BKP_DEMO, [PARAM_PRUEBA_RESTAURACION], [DOC_BKP_DEMO])
    h = next(x for x in hs if x.ubicacion == "Tabla 1, D")
    assert h.tipo == "No cumple"
    assert "interpretable" in h.justificacion


def test_plazo_evento_recurrente_reciente_no_es_defecto():
    hs = reglas.plazo_evento_recurrente_por_sistema(FILAS_BKP_DEMO, [PARAM_PRUEBA_RESTAURACION], [DOC_BKP_DEMO])
    ubs = {h.ubicacion for h in hs}
    assert "Tabla 1, C" not in ubs


def test_plazo_evento_recurrente_sin_parametros_no_hace_nada():
    assert reglas.plazo_evento_recurrente_por_sistema(FILAS_BKP_DEMO, [], [DOC_BKP_DEMO]) == []
    assert reglas.plazo_evento_recurrente_por_sistema(FILAS_BKP_DEMO) == []


def test_plazo_evento_recurrente_elige_el_parametro_por_concepto_no_por_coincidencia_de_hora():
    """Falso positivo evitado: "Fecha de la prueba" comparte la palabra "prueba" con un parámetro

    de reacción a un fallo puntual ("toda prueba o copia fallida tiene..., 24 horas"), no con el
    de periodicidad. Se excluye explícitamente por tener "fallida" en la clave.
    """
    param_reaccion = Parametro(
        clave="toda_prueba_o_copia_fallida_tiene", valor=24, unidad="horas",
        texto="Toda prueba o copia fallida se corrige en un máximo de prueba de 24 horas.",
        fuente="STD-SEC-001 (ficticio, test) §10", clausula="IS.I.OR.210", comparacion="max",
    )
    hs = reglas.plazo_evento_recurrente_por_sistema(FILAS_BKP_DEMO, [param_reaccion], [DOC_BKP_DEMO])
    assert hs == []  # sin un parametro de periodicidad real, no se calcula nada (no el de 24h)


def test_plazo_evento_recurrente_cita_texto_real():
    for h in reglas.plazo_evento_recurrente_por_sistema(FILAS_BKP_DEMO, [PARAM_PRUEBA_RESTAURACION], [DOC_BKP_DEMO]):
        r = next(x for x in FILAS_BKP_DEMO if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


# REG-BKP Tabla 3 (una copia fuera de línea por sistema, no una serie): mismo motor, cabecera "copia".
FILA_BKP_COPIA_VIEJA = Requisito(
    id="BKP-COPIA-MPS", texto="Sistema: MPS · Última copia fuera de línea: 2026-04-01 · Soporte: Cinta en caja fuerte",
    canal="tabla", documento="REG-BKP-DEMO", ubicacion="Tabla 3, MPS", tabla="Tabla 3",
    columnas={"Sistema": "MPS", "Última copia fuera de línea": "2026-04-01", "Soporte": "Cinta en caja fuerte"},
)


def test_plazo_evento_recurrente_una_sola_fecha_por_sistema_antiguedad():
    """REG-BKP Tabla 3: un único valor de "Última copia fuera de línea" por sistema, sin serie que

    comparar entre sí — solo la antigüedad frente al corte, con el parámetro de copias (no el de
    pruebas de restauración: comparten "copia" en la clave, no "prueba").
    """
    hs = reglas.plazo_evento_recurrente_por_sistema([FILA_BKP_COPIA_VIEJA], [PARAM_COPIA_OFFLINE], [DOC_BKP_DEMO])
    h = next(x for x in hs if x.ubicacion == "Tabla 3, MPS")
    assert h.clausula == "IS.I.OR.210"
    assert "182 días" in h.justificacion


# REG-KEY (fase B): límite de rotación ya calculado por el propio documento.
FILA_KEY_VENCIDA = Requisito(
    id="KEY-001", texto="ID: KEY-001 · Sistema: OPC · Generación: 2024-05-02 · Límite de rotación: 2025-05-02 · Estado: Activa",
    canal="tabla", documento="REG-KEY-DEMO", ubicacion="Tabla 1, KEY-001", tabla="Tabla 1",
    columnas={"ID": "KEY-001", "Sistema": "OPC", "Generación": "2024-05-02", "Límite de rotación": "2025-05-02", "Estado": "Activa"},
)
FILA_KEY_RETIRADA = FILA_KEY_VENCIDA.model_copy(update={
    "id": "KEY-002", "ubicacion": "Tabla 1, KEY-002",
    "texto": "ID: KEY-002 · Sistema: OPC · Generación: 2022-05-02 · Límite de rotación: 2023-05-02 · Estado: Retirada",
    "columnas": {"ID": "KEY-002", "Sistema": "OPC", "Generación": "2022-05-02", "Límite de rotación": "2023-05-02", "Estado": "Retirada"},
})
FILA_KEY_VIGENTE = FILA_KEY_VENCIDA.model_copy(update={
    "id": "KEY-003", "ubicacion": "Tabla 1, KEY-003",
    "texto": "ID: KEY-003 · Sistema: SLM · Generación: 2026-01-01 · Límite de rotación: 2027-01-01 · Estado: Activa",
    "columnas": {"ID": "KEY-003", "Sistema": "SLM", "Generación": "2026-01-01", "Límite de rotación": "2027-01-01", "Estado": "Activa"},
})
DOC_KEY_DEMO = Documento(codigo="REG-KEY-DEMO", fecha="2026-09-30", familia="05_registros_operativos", nivel="registro")


def test_limite_vencido_con_estado_activo_detecta_clave_vencida_activa():
    hs = reglas.limite_vencido_con_estado_activo([FILA_KEY_VENCIDA], [DOC_KEY_DEMO])
    h = next(x for x in hs if x.ubicacion == "Tabla 1, KEY-001")
    assert h.documento == "REG-KEY-DEMO"
    assert h.tipo == "No cumple"
    assert "2025-05-02" in h.justificacion and "Activa" in h.justificacion


def test_limite_vencido_con_estado_activo_retirada_no_es_defecto():
    hs = reglas.limite_vencido_con_estado_activo([FILA_KEY_RETIRADA], [DOC_KEY_DEMO])
    assert hs == []


def test_limite_vencido_con_estado_activo_aun_vigente_no_es_defecto():
    hs = reglas.limite_vencido_con_estado_activo([FILA_KEY_VIGENTE], [DOC_KEY_DEMO])
    assert hs == []


def test_limite_vencido_con_estado_activo_sin_documentos_no_hace_nada():
    assert reglas.limite_vencido_con_estado_activo([FILA_KEY_VENCIDA]) == []


def test_limite_vencido_con_estado_activo_cita_texto_real():
    for h in reglas.limite_vencido_con_estado_activo([FILA_KEY_VENCIDA], [DOC_KEY_DEMO]):
        r = next(x for x in [FILA_KEY_VENCIDA] if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


# REG-ACC (issue-32, familia registros_operativos): cuentas privilegiadas inseguras.
FILA_ACC_SIN_MFA = Requisito(
    id="ACC-SIN-MFA", texto="Cuenta: admX · Empleado: E-2000 · Sistema: MPS · Tipo: Privilegiada · MFA: No · "
                            "Alta de la cuenta: 2021-06-23 · Revocación: — · Estado: Activa",
    canal="tabla", documento="REG-ACC-DEMO", ubicacion="Tabla 1, cuenta admX", tabla="Tabla 1",
    columnas={"Cuenta": "admX", "Empleado": "E-2000", "Sistema": "MPS", "Tipo": "Privilegiada", "MFA": "No",
              "Alta de la cuenta": "2021-06-23", "Revocación": "—", "Estado": "Activa"},
)
FILA_ACC_COMPARTIDA = Requisito(
    id="ACC-COMPARTIDA", texto="Cuenta: adm-turno-x · Empleado: — (turno de operación) · Sistema: OPC · "
                                "Tipo: Privilegiada · MFA: Sí · Alta de la cuenta: 2025-09-17 · Revocación: — · Estado: Activa",
    canal="tabla", documento="REG-ACC-DEMO", ubicacion="Tabla 1, cuenta adm-turno-x", tabla="Tabla 1",
    columnas={"Cuenta": "adm-turno-x", "Empleado": "— (turno de operación)", "Sistema": "OPC",
              "Tipo": "Privilegiada", "MFA": "Sí", "Alta de la cuenta": "2025-09-17", "Revocación": "—", "Estado": "Activa"},
)
FILA_ACC_OK = Requisito(
    id="ACC-OK", texto="Cuenta: admY · Empleado: E-2001 · Sistema: SLM · Tipo: Privilegiada · MFA: Sí · "
                       "Alta de la cuenta: 2023-05-02 · Revocación: — · Estado: Activa",
    canal="tabla", documento="REG-ACC-DEMO", ubicacion="Tabla 1, cuenta admY", tabla="Tabla 1",
    columnas={"Cuenta": "admY", "Empleado": "E-2001", "Sistema": "SLM", "Tipo": "Privilegiada", "MFA": "Sí",
              "Alta de la cuenta": "2023-05-02", "Revocación": "—", "Estado": "Activa"},
)
FILA_ACC_ORDINARIA_SIN_MFA = Requisito(
    id="ACC-ORD-SIN-MFA", texto="Cuenta: u2002 · Empleado: E-2002 · Sistema: TLM · Tipo: Ordinaria · MFA: No · "
                                 "Alta de la cuenta: 2024-01-01 · Revocación: — · Estado: Activa",
    canal="tabla", documento="REG-ACC-DEMO", ubicacion="Tabla 1, cuenta u2002", tabla="Tabla 1",
    columnas={"Cuenta": "u2002", "Empleado": "E-2002", "Sistema": "TLM", "Tipo": "Ordinaria", "MFA": "No",
              "Alta de la cuenta": "2024-01-01", "Revocación": "—", "Estado": "Activa"},
)


def test_cuenta_privilegiada_insegura_sin_mfa():
    hs = reglas.cuenta_privilegiada_insegura([FILA_ACC_SIN_MFA])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"
    assert "MFA" in hs[0].justificacion


def test_cuenta_privilegiada_insegura_compartida_sin_titular():
    hs = reglas.cuenta_privilegiada_insegura([FILA_ACC_COMPARTIDA])
    assert len(hs) == 1
    assert "sin titular individual" in hs[0].justificacion


def test_cuenta_privilegiada_insegura_con_mfa_y_titular_no_es_defecto():
    assert reglas.cuenta_privilegiada_insegura([FILA_ACC_OK]) == []


def test_cuenta_privilegiada_insegura_ordinaria_sin_mfa_no_es_defecto():
    """Falso positivo evitado: el control de MFA aquí es solo para cuentas privilegiadas; una

    cuenta ordinaria sin MFA puede ser un defecto de otra regla, pero no de esta.
    """
    assert reglas.cuenta_privilegiada_insegura([FILA_ACC_ORDINARIA_SIN_MFA]) == []


def test_cuenta_privilegiada_insegura_cita_texto_real():
    filas = [FILA_ACC_SIN_MFA, FILA_ACC_COMPARTIDA]
    for h in reglas.cuenta_privilegiada_insegura(filas):
        r = next(x for x in filas if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


# REG-ACC Tabla 2 (revisiones de acceso): incoherencias.
FILA_REV_REVOCADOS_MAYOR = Requisito(
    id="REV-01", texto="Sistema: XIG · Propietario: C. Izquierdo · Revisión anterior: 2025-02-01 · "
                        "Revisión: 2025-07-10 · Accesos revisados: 51 · Accesos revocados: 65 · Firmada por: C. Izquierdo",
    canal="tabla", documento="REG-ACC-DEMO", ubicacion="Tabla 2, XIG (2025-07-10)", tabla="Tabla 2",
    columnas={"Sistema": "XIG", "Propietario": "C. Izquierdo", "Revisión anterior": "2025-02-01",
              "Revisión": "2025-07-10", "Accesos revisados": "51", "Accesos revocados": "65", "Firmada por": "C. Izquierdo"},
)
FILA_REV_FIRMA_DISTINTA = Requisito(
    id="REV-02", texto="Sistema: OPC · Propietario: R. Cano · Revisión anterior: 2026-01-09 · "
                        "Revisión: 2026-07-02 · Accesos revisados: 70 · Accesos revocados: 0 · Firmada por: Administrador IAM",
    canal="tabla", documento="REG-ACC-DEMO", ubicacion="Tabla 2, OPC (2026-07-02)", tabla="Tabla 2",
    columnas={"Sistema": "OPC", "Propietario": "R. Cano", "Revisión anterior": "2026-01-09",
              "Revisión": "2026-07-02", "Accesos revisados": "70", "Accesos revocados": "0", "Firmada por": "Administrador IAM"},
)
FILA_REV_OK = Requisito(
    id="REV-03", texto="Sistema: TLM · Propietario: A. Urbano · Revisión anterior: 2025-07-04 · "
                        "Revisión: 2025-12-25 · Accesos revisados: 35 · Accesos revocados: 1 · Firmada por: A. Urbano",
    canal="tabla", documento="REG-ACC-DEMO", ubicacion="Tabla 2, TLM (2025-12-25)", tabla="Tabla 2",
    columnas={"Sistema": "TLM", "Propietario": "A. Urbano", "Revisión anterior": "2025-07-04",
              "Revisión": "2025-12-25", "Accesos revisados": "35", "Accesos revocados": "1", "Firmada por": "A. Urbano"},
)


def test_revision_accesos_incoherente_revocados_mayor_que_revisados():
    hs = reglas.revision_accesos_incoherente([FILA_REV_REVOCADOS_MAYOR])
    assert len(hs) == 1
    assert hs[0].tipo == "Inconsistencia"
    assert hs[0].clausula == "IS.I.OR.245"
    assert "65" in hs[0].justificacion and "51" in hs[0].justificacion


def test_revision_accesos_incoherente_firma_distinta_del_propietario():
    hs = reglas.revision_accesos_incoherente([FILA_REV_FIRMA_DISTINTA])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"
    assert "Administrador IAM" in hs[0].justificacion and "R. Cano" in hs[0].justificacion


def test_revision_accesos_incoherente_fila_coherente_no_es_defecto():
    assert reglas.revision_accesos_incoherente([FILA_REV_OK]) == []


def test_revision_accesos_incoherente_cita_texto_real():
    filas = [FILA_REV_REVOCADOS_MAYOR, FILA_REV_FIRMA_DISTINTA]
    for h in reglas.revision_accesos_incoherente(filas):
        r = next(x for x in filas if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


# REG-VUL (issue-32): corregida y cerrada sin verificar.
FILA_VUL_SIN_VERIFICAR = Requisito(
    id="VUL-DEMO-01", texto="ID: VUL-DEMO-01 · Sistema: XIG · Severidad: Media · Detección: 2026-01-21 · "
                             "Corrección: 2026-01-27 · Verificada: No · Excepción: —",
    canal="tabla", documento="REG-VUL-DEMO", ubicacion="Tabla 1, VUL-DEMO-01", tabla="Tabla 1",
    columnas={"ID": "VUL-DEMO-01", "Sistema": "XIG", "Severidad": "Media", "Detección": "2026-01-21",
              "Corrección": "2026-01-27", "Verificada": "No", "Excepción": "—"},
)
FILA_VUL_VERIFICADA = FILA_VUL_SIN_VERIFICAR.model_copy(update={
    "id": "VUL-DEMO-02", "texto": "ID: VUL-DEMO-02 · Sistema: XIG · Corrección: 2026-01-27 · Verificada: Sí",
    "columnas": {"ID": "VUL-DEMO-02", "Corrección": "2026-01-27", "Verificada": "Sí"},
})
FILA_VUL_PENDIENTE_SIN_VERIFICAR = FILA_VUL_SIN_VERIFICAR.model_copy(update={
    "id": "VUL-DEMO-03", "texto": "ID: VUL-DEMO-03 · Sistema: XIG · Corrección: Pendiente · Verificada: No",
    "columnas": {"ID": "VUL-DEMO-03", "Corrección": "Pendiente", "Verificada": "No"},
})


def test_vulnerabilidad_cerrada_sin_verificar_detecta_el_caso():
    hs = reglas.vulnerabilidad_cerrada_sin_verificar([FILA_VUL_SIN_VERIFICAR])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"
    assert "Verificada: No" in hs[0].justificacion


def test_vulnerabilidad_cerrada_sin_verificar_verificada_no_es_defecto():
    assert reglas.vulnerabilidad_cerrada_sin_verificar([FILA_VUL_VERIFICADA]) == []


def test_vulnerabilidad_cerrada_sin_verificar_pendiente_no_es_defecto():
    """Si la corrección sigue pendiente, "Verificada: No" es lo esperable, no un defecto de esta regla."""
    assert reglas.vulnerabilidad_cerrada_sin_verificar([FILA_VUL_PENDIENTE_SIN_VERIFICAR]) == []


def test_vulnerabilidad_cerrada_sin_verificar_cita_texto_real():
    for h in reglas.vulnerabilidad_cerrada_sin_verificar([FILA_VUL_SIN_VERIFICAR]):
        assert h.citas[0].texto_literal in FILA_VUL_SIN_VERIFICAR.texto


# REG-BKP (issue-32): pruebas de restauración e incidencias de copia incoherentes.
FILA_BKP_FALLIDA_SIN_CORRECTIVA = Requisito(
    id="BKP-T1-01", texto="Sistema: C2L · Fecha de la prueba: 2026-05-11 · RTO objetivo (h): 4 · "
                           "Tiempo real (h): 2.1 · Resultado: Fallida · Acción correctiva: —",
    canal="tabla", documento="REG-BKP-DEMO2", ubicacion="Tabla 1, C2L (2026-05-11)", tabla="Tabla 1",
    columnas={"Sistema": "C2L", "Fecha de la prueba": "2026-05-11", "RTO objetivo (h)": "4",
              "Tiempo real (h)": "2.1", "Resultado": "Fallida", "Acción correctiva": "—"},
)
FILA_BKP_TIEMPO_SUPERA_RTO = Requisito(
    id="BKP-T1-02", texto="Sistema: RMG · Fecha de la prueba: 2026-07-14 · RTO objetivo (h): 4 · "
                           "Tiempo real (h): 15.0 · Resultado: Satisfactoria · Acción correctiva: —",
    canal="tabla", documento="REG-BKP-DEMO2", ubicacion="Tabla 1, RMG (2026-07-14)", tabla="Tabla 1",
    columnas={"Sistema": "RMG", "Fecha de la prueba": "2026-07-14", "RTO objetivo (h)": "4",
              "Tiempo real (h)": "15.0", "Resultado": "Satisfactoria", "Acción correctiva": "—"},
)
FILA_BKP_OK = Requisito(
    id="BKP-T1-03", texto="Sistema: MPS · Fecha de la prueba: 2025-08-22 · RTO objetivo (h): 4 · "
                           "Tiempo real (h): 2.0 · Resultado: Satisfactoria · Acción correctiva: —",
    canal="tabla", documento="REG-BKP-DEMO2", ubicacion="Tabla 1, MPS (2025-08-22)", tabla="Tabla 1",
    columnas={"Sistema": "MPS", "Fecha de la prueba": "2025-08-22", "RTO objetivo (h)": "4",
              "Tiempo real (h)": "2.0", "Resultado": "Satisfactoria", "Acción correctiva": "—"},
)
FILA_BKP_COPIA_NO_REPETIDA = Requisito(
    id="BKP-T2-01", texto="Fecha: 2026-04-04 02:54 · Sistema: IAM · Incidencia: Copia incompleta · "
                           "Corregida: 2026-04-04 15:54 · Copia repetida: No",
    canal="tabla", documento="REG-BKP-DEMO2", ubicacion="Tabla 2, IAM (2026-04-04 02:54)", tabla="Tabla 2",
    columnas={"Fecha": "2026-04-04 02:54", "Sistema": "IAM", "Incidencia": "Copia incompleta",
              "Corregida": "2026-04-04 15:54", "Copia repetida": "No"},
)
FILA_BKP_COPIA_REPETIDA = Requisito(
    id="BKP-T2-02", texto="Fecha: 2026-01-05 23:43 · Sistema: MPS · Incidencia: Fallo de verificación · "
                           "Corregida: 2026-01-06 08:43 · Copia repetida: Sí",
    canal="tabla", documento="REG-BKP-DEMO2", ubicacion="Tabla 2, MPS (2026-01-05 23:43)", tabla="Tabla 2",
    columnas={"Fecha": "2026-01-05 23:43", "Sistema": "MPS", "Incidencia": "Fallo de verificación",
              "Corregida": "2026-01-06 08:43", "Copia repetida": "Sí"},
)


def test_prueba_restauracion_incoherente_fallida_sin_correctiva():
    hs = reglas.prueba_restauracion_incoherente([FILA_BKP_FALLIDA_SIN_CORRECTIVA])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"
    assert hs[0].clausula == "IS.I.OR.220"


def test_prueba_restauracion_incoherente_tiempo_supera_rto():
    hs = reglas.prueba_restauracion_incoherente([FILA_BKP_TIEMPO_SUPERA_RTO])
    assert len(hs) == 1
    assert hs[0].tipo == "Inconsistencia"
    assert hs[0].clausula == "IS.I.OR.220"
    assert "15.0" in hs[0].justificacion and "4.0" in hs[0].justificacion


def test_prueba_restauracion_incoherente_ok_no_es_defecto():
    assert reglas.prueba_restauracion_incoherente([FILA_BKP_OK]) == []


def test_prueba_restauracion_incoherente_copia_no_repetida():
    hs = reglas.prueba_restauracion_incoherente([FILA_BKP_COPIA_NO_REPETIDA])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"
    assert hs[0].clausula == "IS.I.OR.220"


def test_prueba_restauracion_incoherente_copia_repetida_no_es_defecto():
    assert reglas.prueba_restauracion_incoherente([FILA_BKP_COPIA_REPETIDA]) == []


def test_prueba_restauracion_incoherente_cita_texto_real():
    filas = [FILA_BKP_FALLIDA_SIN_CORRECTIVA, FILA_BKP_TIEMPO_SUPERA_RTO, FILA_BKP_COPIA_NO_REPETIDA]
    for h in reglas.prueba_restauracion_incoherente(filas):
        r = next(x for x in filas if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


# REG-BKP Tabla 2 (issue-32): incidencia de copia corregida fuera de plazo.
PARAM_REACCION_FALLO = Parametro(
    clave="toda_prueba_o_copia_fallida_tiene", valor=24, unidad="horas",
    texto="Toda prueba o copia fallida se corrige en un máximo de prueba de 24 horas.",
    fuente="STD-SEC-001 (ficticio, test) §10", clausula="IS.I.OR.210", comparacion="max",
)
FILA_BKP_INCIDENCIA_FUERA_DE_PLAZO = Requisito(
    id="BKP-T2-03", texto="Fecha: 2026-01-22 21:46 · Sistema: OPC · Incidencia: Copia incompleta · "
                           "Corregida: 2026-02-01 21:46 · Copia repetida: Sí",
    canal="tabla", documento="REG-BKP-DEMO2", ubicacion="Tabla 2, OPC (2026-01-22 21:46)", tabla="Tabla 2",
    columnas={"Fecha": "2026-01-22 21:46", "Sistema": "OPC", "Incidencia": "Copia incompleta",
              "Corregida": "2026-02-01 21:46", "Copia repetida": "Sí"},
)


def test_incidencia_copia_fuera_de_plazo_detecta_el_retraso():
    hs = reglas.incidencia_copia_fuera_de_plazo([FILA_BKP_INCIDENCIA_FUERA_DE_PLAZO], [PARAM_REACCION_FALLO])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"
    assert "240" in hs[0].justificacion


def test_incidencia_copia_fuera_de_plazo_dentro_de_plazo_no_es_defecto():
    assert reglas.incidencia_copia_fuera_de_plazo([FILA_BKP_COPIA_NO_REPETIDA], [PARAM_REACCION_FALLO]) == []


def test_incidencia_copia_fuera_de_plazo_sin_parametros_no_hace_nada():
    assert reglas.incidencia_copia_fuera_de_plazo([FILA_BKP_INCIDENCIA_FUERA_DE_PLAZO]) == []


def test_incidencia_copia_fuera_de_plazo_cita_texto_real():
    for h in reglas.incidencia_copia_fuera_de_plazo([FILA_BKP_INCIDENCIA_FUERA_DE_PLAZO], [PARAM_REACCION_FALLO]):
        assert h.citas[0].texto_literal in FILA_BKP_INCIDENCIA_FUERA_DE_PLAZO.texto


# LOG-INC <-> REG-NOT (issue-32, mandatado): sin defectos en la clave de desarrollo (ni LOG-INC-2026
# -- núcleo -- ni REG-NOT-2026 están en los 19 documentos de datos/kit/clave_desarrollo.csv), así
# que se valida solo con fixture propio, no contra la clave.
PARAM_NOTIFICACION_AUTORIDAD = Parametro(
    clave="notificacion_de_incidentes_por_el_proveedor", valor=24, unidad="horas",
    texto="Notificación de incidentes: máximo de prueba de 24 horas.",
    fuente="STD-SEC-001 (ficticio, test) §8", clausula="IS.I.OR.230", comparacion="max",
)
FILA_INC_SIN_NOTIFICACION = Requisito(
    id="INC-DEMO-01", texto="ID: INC-DEMO-01 · Detección: 2026-01-01 00:00 · Sistema: XIG · Severidad: Media · "
                             "Notificable: Sí · Ref. notificación: —",
    canal="tabla", documento="LOG-INC-DEMO", ubicacion="Tabla 1, INC-DEMO-01", tabla="Tabla 1",
    columnas={"ID": "INC-DEMO-01", "Detección": "2026-01-01 00:00", "Sistema": "XIG", "Severidad": "Media",
              "Notificable": "Sí", "Ref. notificación": "—"},
)
FILA_INC_NOTIFICACION_INEXISTENTE = Requisito(
    id="INC-DEMO-02", texto="ID: INC-DEMO-02 · Detección: 2026-01-02 00:00 · Notificable: Sí · Ref. notificación: NOT-9999",
    canal="tabla", documento="LOG-INC-DEMO", ubicacion="Tabla 1, INC-DEMO-02", tabla="Tabla 1",
    columnas={"ID": "INC-DEMO-02", "Detección": "2026-01-02 00:00", "Notificable": "Sí", "Ref. notificación": "NOT-9999"},
)
FILA_NOT_DEMO_01 = Requisito(
    id="NOT-DEMO-01", texto="ID: NOT-DEMO-01 · Incidente: INC-DEMO-03 · Envío de la notificación: 2026-01-05 03:00",
    canal="tabla", documento="REG-NOT-DEMO", ubicacion="Tabla 1, NOT-DEMO-01", tabla="Tabla 1",
    columnas={"ID": "NOT-DEMO-01", "Incidente": "INC-DEMO-03", "Envío de la notificación": "2026-01-05 03:00"},
)
FILA_INC_FUERA_DE_PLAZO = Requisito(
    id="INC-DEMO-03", texto="ID: INC-DEMO-03 · Detección: 2026-01-01 00:00 · Notificable: Sí · Ref. notificación: NOT-DEMO-01",
    canal="tabla", documento="LOG-INC-DEMO", ubicacion="Tabla 1, INC-DEMO-03", tabla="Tabla 1",
    columnas={"ID": "INC-DEMO-03", "Detección": "2026-01-01 00:00", "Notificable": "Sí", "Ref. notificación": "NOT-DEMO-01"},
)
FILA_NOT_DEMO_02 = FILA_NOT_DEMO_01.model_copy(update={
    "id": "NOT-DEMO-02", "texto": "ID: NOT-DEMO-02 · Incidente: INC-DEMO-04 · Envío de la notificación: 2026-01-01 10:00",
    "columnas": {"ID": "NOT-DEMO-02", "Incidente": "INC-DEMO-04", "Envío de la notificación": "2026-01-01 10:00"},
})
FILA_INC_DENTRO_DE_PLAZO = Requisito(
    id="INC-DEMO-04", texto="ID: INC-DEMO-04 · Detección: 2026-01-01 00:00 · Notificable: Sí · Ref. notificación: NOT-DEMO-02",
    canal="tabla", documento="LOG-INC-DEMO", ubicacion="Tabla 1, INC-DEMO-04", tabla="Tabla 1",
    columnas={"ID": "INC-DEMO-04", "Detección": "2026-01-01 00:00", "Notificable": "Sí", "Ref. notificación": "NOT-DEMO-02"},
)
FILA_INC_NO_NOTIFICABLE = Requisito(
    id="INC-DEMO-05", texto="ID: INC-DEMO-05 · Detección: 2026-01-01 00:00 · Notificable: No · Ref. notificación: —",
    canal="tabla", documento="LOG-INC-DEMO", ubicacion="Tabla 1, INC-DEMO-05", tabla="Tabla 1",
    columnas={"ID": "INC-DEMO-05", "Detección": "2026-01-01 00:00", "Notificable": "No", "Ref. notificación": "—"},
)


def test_notificacion_incidente_sin_ninguna_notificacion():
    hs = reglas.notificacion_incidente_fuera_de_plazo([FILA_INC_SIN_NOTIFICACION])
    h = next(x for x in hs if x.ubicacion == "Tabla 1, INC-DEMO-01")
    assert h.documento == "LOG-INC-DEMO"
    assert h.tipo == "Cobertura faltante"
    assert h.clausula == "IS.I.OR.230"


def test_notificacion_incidente_citada_no_existe():
    hs = reglas.notificacion_incidente_fuera_de_plazo([FILA_INC_NOTIFICACION_INEXISTENTE])
    h = next(x for x in hs if x.ubicacion == "Tabla 1, INC-DEMO-02")
    assert h.tipo == "Trazabilidad incorrecta"
    assert "NOT-9999" in h.justificacion


def test_notificacion_incidente_fuera_de_plazo_detecta_el_retraso():
    filas = [FILA_INC_FUERA_DE_PLAZO, FILA_NOT_DEMO_01]
    hs = reglas.notificacion_incidente_fuera_de_plazo(filas, [PARAM_NOTIFICACION_AUTORIDAD])
    h = next(x for x in hs if x.ubicacion == "Tabla 1, INC-DEMO-03")
    assert h.documento == "LOG-INC-DEMO"
    assert h.documentos == ["REG-NOT-DEMO"]
    assert h.tipo == "No cumple"
    assert "99" in h.justificacion


def test_notificacion_incidente_dentro_de_plazo_no_es_defecto():
    filas = [FILA_INC_DENTRO_DE_PLAZO, FILA_NOT_DEMO_02]
    hs = reglas.notificacion_incidente_fuera_de_plazo(filas, [PARAM_NOTIFICACION_AUTORIDAD])
    assert "Tabla 1, INC-DEMO-04" not in {h.ubicacion for h in hs}


def test_notificacion_incidente_no_notificable_no_hace_nada():
    assert reglas.notificacion_incidente_fuera_de_plazo([FILA_INC_NO_NOTIFICABLE], [PARAM_NOTIFICACION_AUTORIDAD]) == []


def test_notificacion_incidente_sin_parametros_no_calcula_el_plazo_pero_si_lo_demas():
    """Sin `Parametro` no se puede calcular el plazo, pero sí los dos defectos categóricos

    (sin notificación citada, o citada una que no existe).
    """
    hs = reglas.notificacion_incidente_fuera_de_plazo([FILA_INC_FUERA_DE_PLAZO, FILA_NOT_DEMO_01])
    assert hs == []
    hs2 = reglas.notificacion_incidente_fuera_de_plazo([FILA_INC_SIN_NOTIFICACION])
    assert len(hs2) == 1


def test_aplicar_no_calcula_el_plazo_de_notificacion_de_incidentes():
    """Desactivado a propósito en `aplicar()` (ver el docstring de la función): no hay ningún

    `Parametro` real de "notificación a la autoridad" con el que calcular el plazo, así que
    `aplicar()` llama a la función sin `parametros` aunque sí reciba alguno. Con parámetros que SÍ
    activarían el plazo si se le pasaran directamente, `aplicar()` no debe generar ese hallazgo.
    """
    filas = [FILA_INC_FUERA_DE_PLAZO, FILA_NOT_DEMO_01]
    assert reglas.notificacion_incidente_fuera_de_plazo(filas, [PARAM_NOTIFICACION_AUTORIDAD]) != []
    hs = reglas.aplicar(filas, [PARAM_NOTIFICACION_AUTORIDAD])
    assert "regla notificacion_incidente" not in {h.traza[-1] for h in hs}


def test_notificacion_incidente_cita_texto_real():
    filas = [FILA_INC_SIN_NOTIFICACION, FILA_INC_NOTIFICACION_INEXISTENTE, FILA_INC_FUERA_DE_PLAZO, FILA_NOT_DEMO_01]
    for h in reglas.notificacion_incidente_fuera_de_plazo(filas, [PARAM_NOTIFICACION_AUTORIDAD]):
        r = next(x for x in filas if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


# Proveedores (issue-32, mandatado): SUP-SEC-* están escaneados y sin OCR en este entorno, así
# que se valida solo con fixture propio (columnas inferidas del texto de la clave, no confirmadas
# contra una extracción real).
DOC_SUP_DEMO = Documento(codigo="SUP-SEC-DEMO", fecha="2026-05-28", familia="04_proveedores", nivel="otro")
PARAM_FORMACION_PROVEEDOR = Parametro(
    clave="formacion_en_seguridad", valor=12, unidad="meses",
    texto="Formación en seguridad: renovación de prueba cada 12 meses.",
    fuente="STD-SEC-001 (ficticio, test) §6", clausula="IS.I.OR.240", comparacion="max",
)
FILA_SUP_CERT_CADUCADA_VIGENTE = Requisito(
    id="SUP-CERT-01", texto="Certificación: ISO/IEC 27001 · Caducidad: 2026-03-21 · Vigente: Sí",
    canal="tabla", documento="SUP-SEC-DEMO", ubicacion="Tabla 2 (§3), «ISO/IEC 27001»", tabla="Tabla 2",
    columnas={"Certificación": "ISO/IEC 27001", "Caducidad": "2026-03-21", "Vigente": "Sí"},
)
FILA_SUP_CERT_VIGENTE_DE_VERDAD = Requisito(
    id="SUP-CERT-02", texto="Certificación: ISO/IEC 27001 · Caducidad: 2027-01-01 · Vigente: Sí",
    canal="tabla", documento="SUP-SEC-DEMO", ubicacion="Tabla 2 (§3), «ISO/IEC 27001»", tabla="Tabla 2",
    columnas={"Certificación": "ISO/IEC 27001", "Caducidad": "2027-01-01", "Vigente": "Sí"},
)
FILA_SUP_CERT_CADUCADA_RECONOCIDA = Requisito(
    id="SUP-CERT-03", texto="Certificación: ISO/IEC 27001 · Caducidad: 2026-03-21 · Vigente: No",
    canal="tabla", documento="SUP-SEC-DEMO", ubicacion="Tabla 2 (§3), «ISO/IEC 27001»", tabla="Tabla 2",
    columnas={"Certificación": "ISO/IEC 27001", "Caducidad": "2026-03-21", "Vigente": "No"},
)
FILA_SUP_FORMACION_CADUCADA = Requisito(
    id="SUP-PER-01", texto="Nombre: L. Escudero · Última formación: 2024-10-07",
    canal="tabla", documento="SUP-SEC-DEMO", ubicacion="Tabla 3 (§4), L. Escudero", tabla="Tabla 3",
    columnas={"Nombre": "L. Escudero", "Última formación": "2024-10-07"},
)
FILA_SUP_FORMACION_RECIENTE = Requisito(
    id="SUP-PER-02", texto="Nombre: A. Reciente · Última formación: 2026-01-01",
    canal="tabla", documento="SUP-SEC-DEMO", ubicacion="Tabla 3 (§4), A. Reciente", tabla="Tabla 3",
    columnas={"Nombre": "A. Reciente", "Última formación": "2026-01-01"},
)


def test_proveedor_declaracion_incoherente_certificacion_caducada_declarada_vigente():
    hs = reglas.proveedor_declaracion_incoherente([FILA_SUP_CERT_CADUCADA_VIGENTE], [DOC_SUP_DEMO])
    h = next(x for x in hs if x.ubicacion == 'Tabla 2 (§3), «ISO/IEC 27001»')
    assert h.tipo == "Inconsistencia"
    assert h.clausula == "IS.I.OR.235"
    assert "2026-03-21" in h.justificacion


def test_proveedor_declaracion_incoherente_certificacion_vigente_de_verdad_no_es_defecto():
    assert reglas.proveedor_declaracion_incoherente([FILA_SUP_CERT_VIGENTE_DE_VERDAD], [DOC_SUP_DEMO]) == []


def test_proveedor_declaracion_incoherente_certificacion_caducada_reconocida_no_es_defecto():
    """Si la propia fila ya dice "Vigente: No", no hay contradicción que señalar."""
    assert reglas.proveedor_declaracion_incoherente([FILA_SUP_CERT_CADUCADA_RECONOCIDA], [DOC_SUP_DEMO]) == []


def test_proveedor_declaracion_incoherente_formacion_caducada():
    hs = reglas.proveedor_declaracion_incoherente(
        [FILA_SUP_FORMACION_CADUCADA], [DOC_SUP_DEMO], [PARAM_FORMACION_PROVEEDOR],
    )
    h = next(x for x in hs if x.ubicacion == "Tabla 3 (§4), L. Escudero")
    assert h.tipo == "Inconsistencia"
    assert h.clausula == "IS.I.OR.240"


def test_proveedor_declaracion_incoherente_formacion_reciente_no_es_defecto():
    hs = reglas.proveedor_declaracion_incoherente(
        [FILA_SUP_FORMACION_RECIENTE], [DOC_SUP_DEMO], [PARAM_FORMACION_PROVEEDOR],
    )
    assert hs == []


def test_proveedor_declaracion_incoherente_sin_documentos_no_hace_nada():
    assert reglas.proveedor_declaracion_incoherente([FILA_SUP_CERT_CADUCADA_VIGENTE]) == []


def test_aplicar_no_ejecuta_proveedor_declaracion_incoherente():
    """Desactivada en aplicar() (ver su docstring): sin OCR real con el que confirmar los nombres

    de columna, que son los que describe la clave en prosa, no los confirmados.
    """
    hs = reglas.aplicar([FILA_SUP_CERT_CADUCADA_VIGENTE], None, [DOC_SUP_DEMO])
    assert "regla proveedor_declaracion" not in {h.traza[-1] for h in hs}


def test_proveedor_declaracion_incoherente_cita_texto_real():
    filas = [FILA_SUP_CERT_CADUCADA_VIGENTE, FILA_SUP_FORMACION_CADUCADA]
    for h in reglas.proveedor_declaracion_incoherente(filas, [DOC_SUP_DEMO], [PARAM_FORMACION_PROVEEDOR]):
        r = next(x for x in filas if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


# EVR-* (issue-32): riesgo de nivel Alto sin tratamiento.
FILA_RIESGO_ALTO_SIN_TRATAMIENTO = Requisito(
    id="R-17", texto="ID: R-17 · Activo: Enlace de comunicaciones · Nivel: Alto · Tratamiento: Ninguno (riesgo asumido)",
    canal="tabla", documento="EVR-DEMO2", ubicacion="Tabla 3 (§5), R-17", tabla="Tabla 3",
    columnas={"ID": "R-17", "Activo": "Enlace de comunicaciones", "Nivel": "Alto", "Tratamiento": "Ninguno (riesgo asumido)"},
)
FILA_RIESGO_ALTO_CON_TRATAMIENTO = Requisito(
    id="R-06", texto="ID: R-06 · Activo: Servidor principal · Nivel: Alto · Tratamiento: Segmentación de red",
    canal="tabla", documento="EVR-DEMO2", ubicacion="Tabla 3 (§5), R-06", tabla="Tabla 3",
    columnas={"ID": "R-06", "Activo": "Servidor principal", "Nivel": "Alto", "Tratamiento": "Segmentación de red"},
)
FILA_RIESGO_BAJO_SIN_TRATAMIENTO = Requisito(
    id="R-02", texto="ID: R-02 · Activo: Cortafuegos · Nivel: Bajo · Tratamiento: Ninguno (riesgo asumido)",
    canal="tabla", documento="EVR-DEMO2", ubicacion="Tabla 3 (§5), R-02", tabla="Tabla 3",
    columnas={"ID": "R-02", "Activo": "Cortafuegos", "Nivel": "Bajo", "Tratamiento": "Ninguno (riesgo asumido)"},
)


def test_riesgo_alto_sin_tratamiento_detecta_el_caso():
    hs = reglas.riesgo_alto_sin_tratamiento([FILA_RIESGO_ALTO_SIN_TRATAMIENTO])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"


def test_riesgo_alto_con_tratamiento_no_es_defecto():
    assert reglas.riesgo_alto_sin_tratamiento([FILA_RIESGO_ALTO_CON_TRATAMIENTO]) == []


def test_riesgo_bajo_sin_tratamiento_no_es_defecto():
    """Falso positivo evitado: asumir un riesgo Bajo sin tratamiento es aceptable; solo Alto no."""
    assert reglas.riesgo_alto_sin_tratamiento([FILA_RIESGO_BAJO_SIN_TRATAMIENTO]) == []


def test_riesgo_alto_sin_tratamiento_cita_texto_real():
    for h in reglas.riesgo_alto_sin_tratamiento([FILA_RIESGO_ALTO_SIN_TRATAMIENTO]):
        assert h.citas[0].texto_literal in FILA_RIESGO_ALTO_SIN_TRATAMIENTO.texto


# AUD-2026-01 (issue-35, escaneado, sin OCR en este entorno): tabla de seguimiento de hallazgos/
# acciones. Valores reales leídos a mano del PDF (Tabla 3, §4; Tabla 5, §6), sin extracción real
# con la que validar aquí (ver notas-claude/estado.md).
DOC_AUD_DEMO = Documento(codigo="AUD-2026-DEMO", fecha="2026-05-26", familia="09_auditorias_y_revision",
                         nivel="registro", escaneado=True)

FILA_SEG_OK = Requisito(
    id="H-01-01", texto="ID: H-01-01 · Responsable: R. Ferrer · Fecha límite: 2026-04-26 · Cierre: 2026-02-12 · "
                        "Evidencia: EV-AUD-654 · Verificado por: Q. Echeverría",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 3 (§4), H-01-01", tabla="Tabla 3",
    columnas={"ID": "H-01-01", "Responsable": "R. Ferrer", "Fecha límite": "2026-04-26", "Cierre": "2026-02-12",
              "Evidencia": "EV-AUD-654", "Verificado por": "Q. Echeverría"},
)
FILA_SEG_EVIDENCIA_VACIA = Requisito(
    id="H-01-09", texto="ID: H-01-09 · Responsable: N. Beltrán · Fecha límite: 2026-04-26 · Cierre: 2026-03-09 · "
                        "Evidencia: — · Verificado por: S. Gallardo",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 3 (§4), H-01-09", tabla="Tabla 3",
    columnas={"ID": "H-01-09", "Responsable": "N. Beltrán", "Fecha límite": "2026-04-26", "Cierre": "2026-03-09",
              "Evidencia": "—", "Verificado por": "S. Gallardo"},
)
FILA_SEG_VERIFICADO_IGUAL_RESPONSABLE = Requisito(
    id="H-01-02", texto="ID: H-01-02 · Responsable: N. Beltrán · Fecha límite: 2026-04-26 · Cierre: 2026-03-25 · "
                        "Evidencia: EV-AUD-708 · Verificado por: N. Beltrán",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 3 (§4), H-01-02", tabla="Tabla 3",
    columnas={"ID": "H-01-02", "Responsable": "N. Beltrán", "Fecha límite": "2026-04-26", "Cierre": "2026-03-25",
              "Evidencia": "EV-AUD-708", "Verificado por": "N. Beltrán"},
)
FILA_SEG_ABIERTA_VENCIDA = Requisito(
    id="H-01-14", texto="ID: H-01-14 · Responsable: U. Iglesias · Fecha límite: 2026-04-26 · Cierre: Abierto · "
                        "Evidencia: — · Verificado por: —",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 3 (§4), H-01-14", tabla="Tabla 3",
    columnas={"ID": "H-01-14", "Responsable": "U. Iglesias", "Fecha límite": "2026-04-26", "Cierre": "Abierto",
              "Evidencia": "—", "Verificado por": "—"},
)
FILA_SEG_ABIERTA_AUN_VIGENTE = Requisito(
    id="H-01-07", texto="ID: H-01-07 · Responsable: H. Salcedo · Fecha límite: 2026-09-14 · Cierre: Abierto · "
                        "Evidencia: — · Verificado por: —",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 3 (§4), H-01-07", tabla="Tabla 3",
    columnas={"ID": "H-01-07", "Responsable": "H. Salcedo", "Fecha límite": "2026-09-14", "Cierre": "Abierto",
              "Evidencia": "—", "Verificado por": "—"},
)
FILA_SEG_OBSERVACION = Requisito(
    id="H-01-03", texto="ID: H-01-03 · Responsable: F. Quiroga · Fecha límite: — · Cierre: — · Evidencia: — · "
                        "Verificado por: —",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 3 (§4), H-01-03", tabla="Tabla 3",
    columnas={"ID": "H-01-03", "Responsable": "F. Quiroga", "Fecha límite": "—", "Cierre": "—", "Evidencia": "—",
              "Verificado por": "—"},
)
# Tabla 5 (§6): sin "Fecha límite", el estado es categórico ("Cerrado"/"Abierto, con el plazo vencido").
FILA_SEG5_CERRADA_OK = Requisito(
    id="H-25-01", texto="ID: H-25-01 · Tipo: NC mayor · Estado: Cerrado · Evidencia de cierre: EV-AUD-922",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 5 (§6), H-25-01", tabla="Tabla 5",
    columnas={"ID": "H-25-01", "Tipo": "NC mayor", "Estado": "Cerrado", "Evidencia de cierre": "EV-AUD-922"},
)
FILA_SEG5_CERRADA_SIN_EVIDENCIA = Requisito(
    id="H-25-03", texto="ID: H-25-03 · Tipo: NC menor · Estado: Cerrado · Evidencia de cierre: —",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 5 (§6), H-25-03", tabla="Tabla 5",
    columnas={"ID": "H-25-03", "Tipo": "NC menor", "Estado": "Cerrado", "Evidencia de cierre": "—"},
)
FILA_SEG5_ABIERTA_VENCIDA = Requisito(
    id="H-25-05", texto="ID: H-25-05 · Tipo: NC menor · Estado: Abierto, con el plazo vencido · "
                        "Evidencia de cierre: —",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 5 (§6), H-25-05", tabla="Tabla 5",
    columnas={"ID": "H-25-05", "Tipo": "NC menor", "Estado": "Abierto, con el plazo vencido",
              "Evidencia de cierre": "—"},
)


def test_seguimiento_cerrada_con_evidencia_distinto_verificador_no_es_defecto():
    assert reglas.seguimiento_accion_incoherente([FILA_SEG_OK], [DOC_AUD_DEMO]) == []


def test_seguimiento_cerrada_sin_evidencia_es_defecto():
    hs = reglas.seguimiento_accion_incoherente([FILA_SEG_EVIDENCIA_VACIA], [DOC_AUD_DEMO])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"
    assert hs[0].clausula == "IS.I.OR.260"
    assert "evidencia" in hs[0].traza[0] or "evidencia" in hs[0].justificacion.lower()


def test_seguimiento_verificado_igual_responsable_es_defecto():
    hs = reglas.seguimiento_accion_incoherente([FILA_SEG_VERIFICADO_IGUAL_RESPONSABLE], [DOC_AUD_DEMO])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"
    assert hs[0].clausula == "IS.I.OR.260"
    assert "N. Beltrán" in hs[0].justificacion


def test_seguimiento_abierta_con_fecha_limite_vencida_es_defecto():
    hs = reglas.seguimiento_accion_incoherente([FILA_SEG_ABIERTA_VENCIDA], [DOC_AUD_DEMO])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"


def test_seguimiento_abierta_aun_dentro_de_plazo_no_es_defecto():
    assert reglas.seguimiento_accion_incoherente([FILA_SEG_ABIERTA_AUN_VIGENTE], [DOC_AUD_DEMO]) == []


def test_seguimiento_observacion_sin_plazo_no_es_defecto():
    """Falso positivo evitado: una Observación sin Fecha límite/Cierre/Evidencia/Verificado (todo

    '—') no es una acción pendiente de seguimiento, es una fila sin acción asociada.
    """
    assert reglas.seguimiento_accion_incoherente([FILA_SEG_OBSERVACION], [DOC_AUD_DEMO]) == []


def test_seguimiento_tabla5_cerrada_con_evidencia_no_es_defecto():
    assert reglas.seguimiento_accion_incoherente([FILA_SEG5_CERRADA_OK], [DOC_AUD_DEMO]) == []


def test_seguimiento_tabla5_cerrada_sin_evidencia_es_defecto():
    hs = reglas.seguimiento_accion_incoherente([FILA_SEG5_CERRADA_SIN_EVIDENCIA], [DOC_AUD_DEMO])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"


def test_seguimiento_tabla5_abierta_vencida_sin_fecha_limite_es_defecto():
    """El propio documento dice «vencido» en el estado: no hace falta Fecha límite para flagarlo."""
    hs = reglas.seguimiento_accion_incoherente([FILA_SEG5_ABIERTA_VENCIDA], [DOC_AUD_DEMO])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"


def test_seguimiento_sin_documentos_no_calcula_vencido_pero_si_lo_categorico():
    """Sin `documentos` no se puede comprobar la fecha límite, pero sí los dos defectos categóricos."""
    hs = reglas.seguimiento_accion_incoherente(
        [FILA_SEG_EVIDENCIA_VACIA, FILA_SEG_VERIFICADO_IGUAL_RESPONSABLE, FILA_SEG_ABIERTA_VENCIDA])
    ids = {h.requisito_ids[0] for h in hs}
    assert ids == {"H-01-09", "H-01-02"}


def test_seguimiento_accion_incoherente_cita_texto_real():
    filas = [FILA_SEG_EVIDENCIA_VACIA, FILA_SEG_VERIFICADO_IGUAL_RESPONSABLE, FILA_SEG_ABIERTA_VENCIDA]
    for h in reglas.seguimiento_accion_incoherente(filas, [DOC_AUD_DEMO]):
        r = next(x for x in filas if x.id == h.requisito_ids[0])
        assert h.citas[0].texto_literal in r.texto


# H-01-07 (issue-36, caso real): el plazo de corrección asignado supera el máximo que exige
# STD-SEC-001 para esa categoría (NC mayor: 30 días desde la fecha del informe, NO la de corte de
# seguimiento), sin que importe si la fila sigue abierta o ya se cerró. El máximo sale de un
# Parametro real de STD-SEC-001 (v3.0 §9), nunca de la prosa de AUD-2026-01 ni fijo en el código.
PARAM_PLAZO_CORRECTIVAS_MAYOR = Parametro(
    clave="plazo_de_acciones_correctivas_mayor", valor=30, unidad="dias",
    texto="Plazo de acciones correctivas: Mayor: 30 días; menor: 90 días",
    fuente="STD-SEC-001 v3.0 §9", clausula="IS.I.OR.260", comparacion="max",
)
PARAM_PLAZO_CORRECTIVAS_MENOR = Parametro(
    clave="plazo_de_acciones_correctivas_menor", valor=90, unidad="dias",
    texto="Plazo de acciones correctivas: Mayor: 30 días; menor: 90 días",
    fuente="STD-SEC-001 v3.0 §9", clausula="IS.I.OR.260", comparacion="max",
)
PARAMS_PLAZO_CORRECTIVAS = [PARAM_PLAZO_CORRECTIVAS_MAYOR, PARAM_PLAZO_CORRECTIVAS_MENOR]
PROSA_SEG_FECHA_INFORME = Requisito(
    id="§1", canal="prosa", documento="AUD-2026-DEMO",
    texto="Fecha del informe: 2026-01-26. Fecha de corte de seguimiento de acciones: 2026-05-26.",
)
FILA_SEG_NC_MAYOR_PLAZO_EXCESIVO = Requisito(
    id="H-01-07", texto="ID: H-01-07 · Cláusula: IS.I.OR.255 · Tipo: NC mayor · Fecha límite: "
                        "2026-09-14 · Cierre: Abierto",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 3 (§4), H-01-07", tabla="Tabla 3",
    columnas={"Cláusula": "IS.I.OR.255", "Tipo": "NC mayor", "Fecha límite": "2026-09-14", "Cierre": "Abierto"},
)
FILA_SEG_NC_MENOR_PLAZO_DENTRO = Requisito(
    id="H-01-04", texto="ID: H-01-04 · Cláusula: IS.I.OR.245 · Tipo: NC menor · Fecha límite: "
                        "2026-04-26 · Cierre: 2026-03-06",
    canal="tabla", documento="AUD-2026-DEMO", ubicacion="Tabla 3 (§4), H-01-04", tabla="Tabla 3",
    columnas={"Cláusula": "IS.I.OR.245", "Tipo": "NC menor", "Fecha límite": "2026-04-26", "Cierre": "2026-03-06"},
)


def test_plazo_correccion_std_lee_el_parametro_por_categoria():
    assert reglas._plazo_correccion_std("mayor", PARAMS_PLAZO_CORRECTIVAS) is PARAM_PLAZO_CORRECTIVAS_MAYOR
    assert reglas._plazo_correccion_std("menor", PARAMS_PLAZO_CORRECTIVAS) is PARAM_PLAZO_CORRECTIVAS_MENOR


def test_seguimiento_plazo_correccion_excesivo_es_defecto():
    """H-01-07: Fecha límite 2026-09-14 son 231 días desde la fecha del informe (2026-01-26); el

    máximo de STD-SEC-001 para "NC mayor" es 30 días — con independencia de que siga abierta (no
    la atrapa el chequeo de "vencida a fecha de corte": su límite es posterior a la de corte).
    """
    filas = [PROSA_SEG_FECHA_INFORME, FILA_SEG_NC_MAYOR_PLAZO_EXCESIVO]
    hs = reglas.seguimiento_accion_incoherente(filas, [DOC_AUD_DEMO], PARAMS_PLAZO_CORRECTIVAS)
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"
    assert hs[0].clausula == "IS.I.OR.260"
    assert "231" in hs[0].justificacion and "30" in hs[0].justificacion


def test_seguimiento_plazo_correccion_dentro_del_maximo_no_es_defecto():
    filas = [PROSA_SEG_FECHA_INFORME, FILA_SEG_NC_MENOR_PLAZO_DENTRO]
    assert reglas.seguimiento_accion_incoherente(filas, [DOC_AUD_DEMO], PARAMS_PLAZO_CORRECTIVAS) == []


def test_seguimiento_plazo_correccion_sin_parametros_no_hace_nada():
    """Sin los `Parametro` de STD-SEC-001 no hay con qué comparar: no se adivina (y no se lee de

    la prosa del documento auditado, que es lo que se corrigió en esta sesión).
    """
    filas = [PROSA_SEG_FECHA_INFORME, FILA_SEG_NC_MAYOR_PLAZO_EXCESIVO]
    assert reglas.seguimiento_accion_incoherente(filas, [DOC_AUD_DEMO]) == []


def test_seguimiento_plazo_correccion_cita_texto_real():
    filas = [PROSA_SEG_FECHA_INFORME, FILA_SEG_NC_MAYOR_PLAZO_EXCESIVO]
    for h in reglas.seguimiento_accion_incoherente(filas, [DOC_AUD_DEMO], PARAMS_PLAZO_CORRECTIVAS):
        assert h.citas[0].texto_literal in FILA_SEG_NC_MAYOR_PLAZO_EXCESIVO.texto


# EVR-C2L/EVR-IAM (issue-35): periodicidad de la evaluación de riesgos frente a STD-SEC-001.
PARAM_REVISION_RIESGOS = Parametro(
    clave="revision_de_la_evaluacion_de_riesgos", valor=12.0, unidad="meses",
    texto="Revisión de la evaluación de riesgos: Al menos cada 12 meses y ante cambios significativos",
    fuente="STD-SEC-001 v3.0 §5", clausula="IS.I.OR.205", comparacion="max",
)
DOC_EVR_DEMO = Documento(codigo="EVR-DEMO", fecha="2026-05-02", familia="08_evaluaciones_de_riesgos", nivel="registro")
FILA_EVR_PERIODICIDAD_VENCIDA = Requisito(
    id="§1", texto="Este informe recoge la evaluación de riesgos de seguridad de la información de: Enlace de "
                   "mando y control (C2L). Se ha realizado conforme a PR-SEC-025.\nFecha de esta evaluación: "
                   "2026-05-02. Fecha de la evaluación anterior: 2023-06-02.",
    canal="prosa", documento="EVR-DEMO", ubicacion="§1",
)
FILA_EVR_PERIODICIDAD_OK = Requisito(
    id="§1", texto="Este informe recoge la evaluación de riesgos de seguridad de la información de: Servicio de "
                   "identidad y accesos (IAM). Se ha realizado conforme a PR-SEC-025.\nFecha de esta evaluación: "
                   "2026-05-02. Fecha de la evaluación anterior: 2025-08-01.",
    canal="prosa", documento="EVR-DEMO", ubicacion="§1",
)


def test_plazo_evaluacion_periodica_detecta_el_retraso():
    hs = reglas.plazo_evaluacion_periodica([FILA_EVR_PERIODICIDAD_VENCIDA], [PARAM_REVISION_RIESGOS], [DOC_EVR_DEMO])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"
    assert hs[0].clausula == "IS.I.OR.205"
    assert hs[0].ubicacion == "§1"


def test_plazo_evaluacion_periodica_dentro_de_plazo_no_es_defecto():
    hs = reglas.plazo_evaluacion_periodica([FILA_EVR_PERIODICIDAD_OK], [PARAM_REVISION_RIESGOS], [DOC_EVR_DEMO])
    assert hs == []


def test_plazo_evaluacion_periodica_sin_parametros_no_hace_nada():
    assert reglas.plazo_evaluacion_periodica([FILA_EVR_PERIODICIDAD_VENCIDA], [], [DOC_EVR_DEMO]) == []


def test_plazo_evaluacion_periodica_sin_documentos_no_hace_nada():
    assert reglas.plazo_evaluacion_periodica([FILA_EVR_PERIODICIDAD_VENCIDA], [PARAM_REVISION_RIESGOS]) == []


def test_plazo_evaluacion_periodica_cita_texto_real():
    for h in reglas.plazo_evaluacion_periodica([FILA_EVR_PERIODICIDAD_VENCIDA], [PARAM_REVISION_RIESGOS],
                                               [DOC_EVR_DEMO]):
        assert h.citas[0].texto_literal in FILA_EVR_PERIODICIDAD_VENCIDA.texto


# EVR-PRV (issue-36, caso real): "evaluación de riesgos... de: Servicios prestados por
# proveedores" comparte "evaluación" con el Parametro de evaluación de PROVEEDORES (IS.I.OR.235,
# concepto distinto); debe ganar igualmente el de periodicidad de RIESGOS (IS.I.OR.205).
PARAM_EVALUACION_PROVEEDOR = Parametro(
    clave="evaluacion_de_seguridad_del_proveedor", valor=12.0, unidad="meses",
    texto="Evaluación de seguridad del proveedor: Antes de contratar y al menos cada 12 meses",
    fuente="STD-SEC-001 v3.0 §8", clausula="IS.I.OR.235", comparacion="max",
)
FILA_EVR_PRV_PERIODICIDAD_VENCIDA = Requisito(
    id="§1", texto="Este informe recoge la evaluación de riesgos de seguridad de la información "
                   "de: Servicios prestados por proveedores. Se ha realizado conforme a "
                   "PR-SEC-025.\nFecha de esta evaluación: 2026-02-24. Fecha de la evaluación "
                   "anterior: 2024-03-24.",
    canal="prosa", documento="EVR-DEMO", ubicacion="§1",
)


def test_plazo_evaluacion_periodica_no_confunde_con_evaluacion_de_proveedor():
    doc = DOC_EVR_DEMO.model_copy(update={"fecha": "2026-02-24"})
    hs = reglas.plazo_evaluacion_periodica(
        [FILA_EVR_PRV_PERIODICIDAD_VENCIDA], [PARAM_EVALUACION_PROVEEDOR, PARAM_REVISION_RIESGOS], [doc])
    assert len(hs) == 1
    assert hs[0].clausula == "IS.I.OR.205"


# EVR-IAM R-17 (issue-35): tratamiento con plazo vencido y todavía sin iniciar.
FILA_TRATAMIENTO_VENCIDO_SIN_INICIAR = Requisito(
    id="R-17", texto="ID: R-17 · Activo: Cortafuegos · Nivel: Medio · Tratamiento: Parcheo en plazo · "
                     "Responsable: W. Lara · Plazo: 2025-07-19 · Estado: Planificado",
    canal="tabla", documento="EVR-DEMO", ubicacion="Tabla 3 (§5), R-17", tabla="Tabla 3",
    columnas={"ID": "R-17", "Activo": "Cortafuegos", "Nivel": "Medio", "Tratamiento": "Parcheo en plazo",
              "Responsable": "W. Lara", "Plazo": "2025-07-19", "Estado": "Planificado"},
)
FILA_TRATAMIENTO_EN_CURSO_NO_ES_DEFECTO = Requisito(
    id="R-01", texto="ID: R-01 · Activo: Servidor principal · Nivel: Alto · Tratamiento: MFA y revisión de "
                     "accesos · Responsable: Y. Navarro · Plazo: 2026-01-05 · Estado: En curso",
    canal="tabla", documento="EVR-DEMO", ubicacion="Tabla 3 (§5), R-01", tabla="Tabla 3",
    columnas={"ID": "R-01", "Activo": "Servidor principal", "Nivel": "Alto", "Tratamiento": "MFA y revisión de accesos",
              "Responsable": "Y. Navarro", "Plazo": "2026-01-05", "Estado": "En curso"},
)
FILA_TRATAMIENTO_PLANIFICADO_AUN_VIGENTE = Requisito(
    id="R-03", texto="ID: R-03 · Activo: Registros de auditoría · Nivel: Medio · Tratamiento: Firma e "
                     "integridad · Responsable: A. Ibarra · Plazo: 2026-08-06 · Estado: Planificado",
    canal="tabla", documento="EVR-DEMO", ubicacion="Tabla 3 (§5), R-03", tabla="Tabla 3",
    columnas={"ID": "R-03", "Activo": "Registros de auditoría", "Nivel": "Medio", "Tratamiento": "Firma e integridad",
              "Responsable": "A. Ibarra", "Plazo": "2026-08-06", "Estado": "Planificado"},
)


def test_tratamiento_riesgo_vencido_sin_iniciar_detecta_el_caso():
    hs = reglas.tratamiento_riesgo_vencido_sin_iniciar([FILA_TRATAMIENTO_VENCIDO_SIN_INICIAR], [DOC_EVR_DEMO])
    assert len(hs) == 1
    assert hs[0].tipo == "No cumple"


def test_tratamiento_en_curso_vencido_no_es_defecto():
    """Ya iniciado ('En curso'): no es 'sin iniciar', aunque el plazo esté lejos todavía."""
    assert reglas.tratamiento_riesgo_vencido_sin_iniciar([FILA_TRATAMIENTO_EN_CURSO_NO_ES_DEFECTO], [DOC_EVR_DEMO]) == []


def test_tratamiento_planificado_aun_dentro_de_plazo_no_es_defecto():
    assert reglas.tratamiento_riesgo_vencido_sin_iniciar([FILA_TRATAMIENTO_PLANIFICADO_AUN_VIGENTE], [DOC_EVR_DEMO]) == []


def test_tratamiento_riesgo_vencido_sin_documentos_no_hace_nada():
    assert reglas.tratamiento_riesgo_vencido_sin_iniciar([FILA_TRATAMIENTO_VENCIDO_SIN_INICIAR]) == []


def test_tratamiento_riesgo_vencido_cita_texto_real():
    for h in reglas.tratamiento_riesgo_vencido_sin_iniciar([FILA_TRATAMIENTO_VENCIDO_SIN_INICIAR], [DOC_EVR_DEMO]):
        assert h.citas[0].texto_literal in FILA_TRATAMIENTO_VENCIDO_SIN_INICIAR.texto


# EVR-C2L (issue-35): activo del registro de riesgos que no está en el inventario del documento.
FILA_INVENTARIO_SERVIDOR = Requisito(
    id="A-03", texto="ID: A-03 · Activo: Servidor principal · Propietario: T. Herrero · Criticidad: Media",
    canal="tabla", documento="EVR-DEMO", ubicacion="Tabla 2 (§4), A-03", tabla="Tabla 2",
    columnas={"ID": "A-03", "Activo": "Servidor principal", "Propietario": "T. Herrero", "Criticidad": "Media"},
)
FILA_RIESGO_ACTIVO_EN_INVENTARIO = Requisito(
    id="R-01", texto="ID: R-01 · Activo: Servidor principal · Amenaza: Acceso no autorizado · Nivel: Alto",
    canal="tabla", documento="EVR-DEMO", ubicacion="Tabla 3 (§5), R-01", tabla="Tabla 3",
    columnas={"ID": "R-01", "Activo": "Servidor principal", "Amenaza": "Acceso no autorizado", "Nivel": "Alto"},
)
FILA_RIESGO_ACTIVO_FUERA_DE_INVENTARIO = Requisito(
    id="R-21", texto="ID: R-21 · Activo: Consola de mantenimiento remoto · Amenaza: Acceso no autorizado · Nivel: Medio",
    canal="tabla", documento="EVR-DEMO", ubicacion="Tabla 3 (§5), R-21", tabla="Tabla 3",
    columnas={"ID": "R-21", "Activo": "Consola de mantenimiento remoto", "Amenaza": "Acceso no autorizado", "Nivel": "Medio"},
)


def test_activo_riesgo_no_en_inventario_detecta_el_caso():
    filas = [FILA_INVENTARIO_SERVIDOR, FILA_RIESGO_ACTIVO_FUERA_DE_INVENTARIO]
    hs = reglas.activo_riesgo_no_en_inventario(filas)
    assert len(hs) == 1
    assert hs[0].tipo == "Trazabilidad incorrecta"
    assert hs[0].ubicacion == "Tabla 3 (§5), R-21"


def test_activo_riesgo_en_inventario_no_es_defecto():
    filas = [FILA_INVENTARIO_SERVIDOR, FILA_RIESGO_ACTIVO_EN_INVENTARIO]
    assert reglas.activo_riesgo_no_en_inventario(filas) == []


def test_activo_riesgo_sin_tabla_de_inventario_no_hace_nada():
    """Sin inventario en el documento no se puede comprobar: no se adivina."""
    assert reglas.activo_riesgo_no_en_inventario([FILA_RIESGO_ACTIVO_FUERA_DE_INVENTARIO]) == []


def test_activo_riesgo_no_en_inventario_cita_texto_real():
    filas = [FILA_INVENTARIO_SERVIDOR, FILA_RIESGO_ACTIVO_FUERA_DE_INVENTARIO]
    for h in reglas.activo_riesgo_no_en_inventario(filas):
        assert h.citas[0].texto_literal in FILA_RIESGO_ACTIVO_FUERA_DE_INVENTARIO.texto


# EVR-C2L (issue-35): aceptación del riesgo residual por un rol distinto del que exige STD-SEC-001
# (el rol, leído del propio estándar, nunca fijo). Texto real de la Tabla 4 del estándar (§5).
CLAUSULA_PARAMETROS_RIESGO = Clausula(
    id="STD-SEC-001 §5", titulo="Parámetros de gestión de riesgos", tipo="estandar", fuente="STD-SEC-001 v3.0",
    texto="Tabla 4. Parámetros de gestión de riesgos.\nParámetro · Valor · Origen\n"
          "Revisión de la evaluación de riesgos · Al menos cada 12 meses y ante cambios significativos · Corporativo\n"
          "Aceptación del riesgo residual · Dirección · Corporativo\n"
          "Riesgos de nivel alto · No aceptables sin tratamiento; plan aprobado en 30 días · Corporativo\n"
          "Cálculo del nivel · Probabilidad (1–5) × Impacto (1–5): ≥15 Alto; 8–14 Medio; <8 Bajo · Corporativo",
)
FILA_ACEPTACION_ROL_INCORRECTO = Requisito(
    id="«Riesgos residuales de nivel Medio y Bajo»",
    texto="Ámbito: Riesgos residuales de nivel Medio y Bajo · Aceptado por: Propietario del sistema · Fecha: 2026-05-12",
    canal="tabla", documento="EVR-DEMO", ubicacion="Tabla 5 (§7), «Riesgos residuales de nivel Medio y Bajo»",
    tabla="Tabla 5",
    columnas={"Ámbito": "Riesgos residuales de nivel Medio y Bajo", "Aceptado por": "Propietario del sistema",
              "Fecha": "2026-05-12"},
)
FILA_ACEPTACION_ROL_CORRECTO = Requisito(
    id="«Riesgos residuales de nivel Medio y Bajo»",
    texto="Ámbito: Riesgos residuales de nivel Medio y Bajo · Aceptado por: Dirección · Fecha: 2026-05-12",
    canal="tabla", documento="EVR-DEMO", ubicacion="Tabla 5 (§7), «Riesgos residuales de nivel Medio y Bajo»",
    tabla="Tabla 5",
    columnas={"Ámbito": "Riesgos residuales de nivel Medio y Bajo", "Aceptado por": "Dirección", "Fecha": "2026-05-12"},
)
FILA_ACEPTACION_NO_SE_ACEPTA = Requisito(
    id="«Riesgos residuales de nivel Alto»",
    texto="Ámbito: Riesgos residuales de nivel Alto · Aceptado por: No se aceptan: requieren tratamiento adicional · "
          "Fecha: —",
    canal="tabla", documento="EVR-DEMO", ubicacion="Tabla 5 (§7), «Riesgos residuales de nivel Alto»", tabla="Tabla 5",
    columnas={"Ámbito": "Riesgos residuales de nivel Alto",
              "Aceptado por": "No se aceptan: requieren tratamiento adicional", "Fecha": "—"},
)


def test_aceptacion_riesgo_residual_rol_incorrecto_detecta_el_caso():
    hs = reglas.aceptacion_riesgo_residual_rol_incorrecto([FILA_ACEPTACION_ROL_INCORRECTO], [CLAUSULA_PARAMETROS_RIESGO])
    assert len(hs) == 1
    assert hs[0].tipo == "Inconsistencia"
    assert hs[0].clausula == "IS.I.OR.210"


def test_aceptacion_riesgo_residual_rol_correcto_no_es_defecto():
    assert reglas.aceptacion_riesgo_residual_rol_incorrecto(
        [FILA_ACEPTACION_ROL_CORRECTO], [CLAUSULA_PARAMETROS_RIESGO]) == []


def test_aceptacion_riesgo_residual_no_se_acepta_no_es_defecto():
    """Falso positivo evitado: "No se aceptan..." no nombra ningún rol, es la propia decisión de

    no aceptar el riesgo: no hay nada que comparar con el rol exigido.
    """
    assert reglas.aceptacion_riesgo_residual_rol_incorrecto(
        [FILA_ACEPTACION_NO_SE_ACEPTA], [CLAUSULA_PARAMETROS_RIESGO]) == []


def test_aceptacion_riesgo_residual_sin_clausulas_no_hace_nada():
    assert reglas.aceptacion_riesgo_residual_rol_incorrecto([FILA_ACEPTACION_ROL_INCORRECTO]) == []


def test_rol_aceptacion_residual_lee_el_rol_de_la_tabla_del_estandar():
    assert reglas._rol_aceptacion_residual([CLAUSULA_PARAMETROS_RIESGO]) == "Dirección"


def test_aceptacion_riesgo_residual_cita_texto_real():
    for h in reglas.aceptacion_riesgo_residual_rol_incorrecto([FILA_ACEPTACION_ROL_INCORRECTO],
                                                               [CLAUSULA_PARAMETROS_RIESGO]):
        assert h.citas[0].texto_literal in FILA_ACEPTACION_ROL_INCORRECTO.texto


def test_nodo_pasa_clausulas_a_aplicar_y_dispara_aceptacion_residual():
    """`nodo()` es lo que llama el grafo (nunca `aplicar()` directamente): comprueba que

    `estado["clausulas"]` de verdad llega a `aceptacion_riesgo_residual_rol_incorrecto`, no solo
    que `aplicar()` lo acepte como argumento.
    """
    estado = {
        "requisitos": [FILA_ACEPTACION_ROL_INCORRECTO],
        "hallazgos": [],
        "clausulas": [CLAUSULA_PARAMETROS_RIESGO],
    }
    res = reglas.nodo(estado)
    nombres = {t.split()[1] for h in res["hallazgos"] for t in h.traza if t.startswith("regla ")}
    assert "aceptacion_residual" in nombres


def test_nodo_sin_clausulas_sigue_funcionando_como_hasta_ahora():
    """Sin `estado["clausulas"]` (p. ej. en demo, o si el extractor no las deja), `nodo()` no

    rompe: `aceptacion_riesgo_residual_rol_incorrecto` simplemente no dispara, el resto de reglas
    sigue igual.
    """
    estado = {"requisitos": [FILA_ACEPTACION_ROL_INCORRECTO], "hallazgos": []}
    res = reglas.nodo(estado)
    nombres = {t.split()[1] for h in res["hallazgos"] for t in h.traza if t.startswith("regla ")}
    assert "aceptacion_residual" not in nombres
