"""Detectores deterministas · puesto 3."""

from src.agentes import reglas
from src.agentes.comun import cargar_fixture
from src.esquemas import Documento, Parametro, Requisito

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


def test_aplicar_ejecuta_las_reglas_nuevas_con_parametros_y_documentos():
    """Esto es lo que llama el grafo en real: aplicar(requisitos, parametros=..., documentos=...),

    nunca `nodo`. Con parámetros y documentos, deben verse hallazgos de plazo_registro y
    cruce_personal_cuentas, no solo de las 5 reglas de base.
    """
    parametros = [PARAM_REVISION_ACCESOS, PARAM_PARCHEO_CRITICA, PARAM_PARCHEO_ALTA, PARAM_ROTACION, PARAM_REVOCACION]
    hs = reglas.aplicar(REGISTROS, parametros, DOCS_REGISTROS)
    reglas_vistas = {h.traza[-1] for h in hs}
    assert "regla plazo" in reglas_vistas
    assert "regla cruce_per_acc" in reglas_vistas


def test_aplicar_no_ejecuta_valor_prosa_vs_estandar():
    """Desactivada (ver su docstring): medida sobre el corpus real da más falsos positivos que

    aciertos. Sigue entera y con tests (se puede llamar directamente), pero `aplicar()` no la
    incluye.
    """
    parametros = [PARAM_REVISION_ACCESOS, PARAM_PARCHEO_CRITICA, PARAM_PARCHEO_ALTA, PARAM_ROTACION, PARAM_REVOCACION]
    hs = reglas.aplicar(REGISTROS, parametros, DOCS_REGISTROS)
    assert "regla valor_prosa" not in {h.traza[-1] for h in hs}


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


def test_recuento_resumen_vs_detalle_no_cuadra():
    hs = reglas.recuento_resumen_vs_detalle(REGISTROS)
    ubs = {h.ubicacion: h for h in hs}
    assert "Tabla 4 (§6), Alto" in ubs and "Tabla 4 (§6), Bajo" in ubs
    assert ubs["Tabla 4 (§6), Alto"].documento == "EVR-DEMO"
    assert ubs["Tabla 4 (§6), Alto"].tipo == "Inconsistencia"
    assert "2" in ubs["Tabla 4 (§6), Alto"].justificacion and "3" in ubs["Tabla 4 (§6), Alto"].justificacion


def test_recuento_resumen_vs_detalle_cuando_cuadra_no_es_defecto():
    hs = reglas.recuento_resumen_vs_detalle(REGISTROS)
    ubs = {h.ubicacion for h in hs if h.documento == "EVR-DEMO-OK"}
    assert ubs == set()


def test_recuento_resumen_vs_detalle_cita_texto_real():
    for h in reglas.recuento_resumen_vs_detalle(REGISTROS):
        r = next(x for x in REGISTROS if x.id.startswith("EVR-DEMO") and x.ubicacion == h.ubicacion)
        assert h.citas[0].texto_literal in r.texto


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
