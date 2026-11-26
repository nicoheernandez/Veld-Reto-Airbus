"""Tests del auditor (puesto 2). Sin red: el LLM se sustituye por un doble."""

import json

from src.agentes import auditor
from src.agentes.comun import cargar_fixture
from src.esquemas import Clausula


def _normativa(tmp_path, clausulas: list[dict]):
    ruta = tmp_path / "normativa.json"
    ruta.write_text(json.dumps(clausulas, ensure_ascii=False), encoding="utf-8")
    return ruta


def test_normas_isior_solo_puntos_200_260_de_tipo_norma(tmp_path):
    base = [c.model_dump(mode="json") for c in cargar_fixture("clausulas_ejemplo", Clausula)]
    extra = [
        {"id": "IS.I.OR.100", "titulo": "Scope", "texto": "x", "tipo": "norma", "parte": "IS.I.OR", "fuente": "t"},
        {"id": "IS.D.OR.205", "titulo": "Otra Part", "texto": "x", "tipo": "norma", "parte": "IS.D.OR", "fuente": "t"},
    ]
    normas = auditor.normas_isior(_normativa(tmp_path, base + extra))
    ids = [c.id for c in normas]
    assert ids == sorted(ids)
    assert all(auditor.RE_PUNTO_ISIOR.match(i) for i in ids)
    assert "AMC1 IS.I.OR.245" not in ids and "IS.I.OR.100" not in ids and "IS.D.OR.205" not in ids
    assert {"IS.I.OR.205", "IS.I.OR.245"} <= set(ids)


# ---------------------------------------------------------------- auditar() con un LLM falso

import pytest

from src.esquemas import Documento, Hallazgo, Parametro, Requisito, Veredicto

NORMAS = [c for c in cargar_fixture("clausulas_ejemplo", Clausula) if auditor.RE_PUNTO_ISIOR.match(c.id)]
PARAMETROS = cargar_fixture("parametros_ejemplo", Parametro)
DOCUMENTOS = cargar_fixture("documentos_ejemplo", Documento)


def _req(n: int, doc: str = "SRS-SEC-DEMO", texto: str = "El sistema registrará los accesos.", canal: str = "prosa"):
    rid = f"DEM-SEC-{n:03d}"
    return Requisito(id=rid, texto=texto, documento=doc, ubicacion=f"{rid} (§6.{n})", seccion=f"6.{n}",
                     canal=canal, clausula_declarada="IS.I.OR.210")


def _defecto(ubicacion, tipo="No cumple", clausula="IS.I.OR.210", confianza=0.9, **kw):
    base = dict(ubicacion=ubicacion, tipo=tipo, clausula=clausula, justificacion="Contradice la norma.",
                cita_literal="registrará los accesos", cita_norma="texto de la norma", confianza=confianza)
    return auditor.DefectoLLM(**{**base, **kw})


class LLMFalso:
    """Responde según el mensaje de sistema: lote normal o búsqueda de contradicciones."""

    def __init__(self, lote=None, pares=None, fallos=0, cobertura=None):
        self.lote, self.pares, self.fallos, self.llamadas = lote or {}, pares or [], fallos, []
        self.cobertura = cobertura or []

    def __call__(self, mensajes, esquema):
        self.llamadas.append(mensajes)
        if self.fallos:
            self.fallos -= 1
            raise ValueError("JSON inválido")
        usuario = mensajes[1]["content"]
        uso = {"entrada": 100, "salida": 10, "razonamiento": 0, "segundos": 0.1}
        if esquema is auditor.RespuestaCobertura:
            return auditor.RespuestaCobertura(faltantes=self.cobertura), uso
        if mensajes[0]["content"].startswith(auditor.PROMPT_CONTRADICCIONES[:40]):
            defectos = self.pares
        else:
            defectos = [d for u, d in self.lote.items() if f"«{u}»" in usuario]
        return auditor.RespuestaLote(defectos=defectos), {"entrada": 100, "salida": 10, "razonamiento": 0, "segundos": 0.1}


@pytest.fixture
def llm(monkeypatch):
    def instalar(**kw):
        falso = LLMFalso(**kw)
        monkeypatch.setattr(auditor, "llamar_llm", falso)
        return falso
    return instalar


def _auditar(reqs, **kw):
    return auditor.auditar(reqs, PARAMETROS, DOCUMENTOS, normas=NORMAS, cache=kw.pop("cache", None), **kw)


def test_demo_sigue_devolviendo_el_fixture():
    assert auditor.auditar([], demo=True) == cargar_fixture("hallazgos_ejemplo", Hallazgo)


def test_lotes_por_documento_y_una_llamada_de_contradicciones(llm):
    falso = llm()
    reqs = [_req(i) for i in range(1, 24)] + [_req(1, doc="SRS-SEC-OTRO")] + [_req(50, canal="tabla")]
    assert _auditar(reqs) == []
    # SRS-SEC-DEMO: 23 → 3 lotes + 1 de pares + 1 de cobertura; SRS-SEC-OTRO: 1 lote (un solo requisito: ni pares
    # ni cobertura); tablas fuera
    assert len(falso.llamadas) == 6
    assert auditor.consumo["llamadas"] == 6 and auditor.consumo["entrada"] == 600


def test_prompt_lleva_normas_parametros_y_tipo_de_documento(llm):
    falso = llm()
    _auditar([_req(1)])
    sistema, usuario = falso.llamadas[0][0]["content"], falso.llamadas[0][1]["content"]
    assert all(c.id in sistema for c in NORMAS)
    assert PARAMETROS[0].texto in sistema
    assert "Especificación de ejemplo" in usuario and "«DEM-SEC-001 (§6.1)»" in usuario


def test_defecto_se_convierte_en_hallazgo_con_dos_citas(llm):
    llm(lote={"DEM-SEC-002 (§6.2)": _defecto("DEM-SEC-002", cita_norma=PARAMETROS[0].texto[:30])})
    [h] = _auditar([_req(1), _req(2)])
    assert h.origen == "auditor" and h.veredicto == Veredicto.NO_CUMPLE
    assert h.documento == "SRS-SEC-DEMO" and h.ubicacion == "DEM-SEC-002 (§6.2)"  # reconstruida
    assert h.requisito_ids == ["DEM-SEC-002"] and h.clausula == "IS.I.OR.210"
    assert [c.tipo.value for c in h.citas] == ["documento", "estandar"]
    assert h.citas[0].clausula_id == "SRS-SEC-DEMO DEM-SEC-002" and h.citas[1].clausula_id == PARAMETROS[0].fuente


def test_contradiccion_con_ubicacion_de_par(llm):
    par = _defecto("DEM-SEC-007 (§6.7) ↔ DEM-SEC-002 (§6.2)", tipo="Inconsistencia", cita_norma="otro texto")
    llm(pares=[par])
    [h] = _auditar([_req(i) for i in range(1, 9)])
    assert h.tipo.value == "Inconsistencia"
    assert h.ubicacion == "DEM-SEC-007 (§6.7) ↔ DEM-SEC-002 (§6.2)"
    assert h.requisito_ids == ["DEM-SEC-007", "DEM-SEC-002"]
    assert [c.clausula_id for c in h.citas] == ["SRS-SEC-DEMO DEM-SEC-007", "SRS-SEC-DEMO DEM-SEC-002"]


def test_ubicacion_inventada_o_par_incompleto_se_descartan(llm):
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-999 (§6.1)")}, pares=[_defecto("DEM-SEC-001 ↔ DEM-SEC-999")])
    assert _auditar([_req(1), _req(2)]) == []


def test_clausula_invalida_o_confianza_baja_quedan_en_revisar(llm):
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", clausula="IS.I.OR.999"),
              "DEM-SEC-002 (§6.2)": _defecto("DEM-SEC-002", confianza=0.3)})
    hs = {h.requisito_ids[0]: h for h in _auditar([_req(1), _req(2)])}
    assert hs["DEM-SEC-001"].veredicto == Veredicto.REVISAR and hs["DEM-SEC-001"].clausula == "—"
    assert hs["DEM-SEC-002"].veredicto == Veredicto.REVISAR


def test_un_reintento_y_si_vuelve_a_fallar_se_sigue(llm):
    falso = llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001")}, fallos=1)
    assert len(_auditar([_req(1)])) == 1 and len(falso.llamadas) == 2
    falso = llm(fallos=99)
    [h] = _auditar([_req(1)])  # el lote falla del todo: su requisito queda en Requiere revisión, no se pierde
    assert len(auditor.consumo["errores"]) == 1 and len(falso.llamadas) == 2
    assert h.veredicto == Veredicto.REVISAR and h.ubicacion == "DEM-SEC-001 (§6.1)" and h.confianza == 0


def test_cache_evita_repetir_la_llamada(llm, tmp_path):
    falso = llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001")})
    primero = _auditar([_req(1)], cache=tmp_path)
    segundo = _auditar([_req(1)], cache=tmp_path)
    assert len(falso.llamadas) == 1 and auditor.consumo["cache"] == 1
    assert [h.ubicacion for h in primero] == [h.ubicacion for h in segundo]


def test_un_defecto_por_requisito_el_par_absorbe_al_suelto(llm):
    llm(lote={"DEM-SEC-002 (§6.2)": _defecto("DEM-SEC-002")},
        pares=[_defecto("DEM-SEC-002 (§6.2) ↔ DEM-SEC-005 (§6.5)", tipo="Inconsistencia", cita_norma="otro")])
    [h] = _auditar([_req(i) for i in range(1, 7)])
    assert h.ubicacion == "DEM-SEC-002 (§6.2) ↔ DEM-SEC-005 (§6.5)"


def test_un_defecto_por_requisito_gana_la_mayor_confianza(llm):
    llm(lote={"DEM-SEC-002 (§6.2)": _defecto("DEM-SEC-002", confianza=0.95)},
        pares=[_defecto("DEM-SEC-002 ↔ DEM-SEC-005", tipo="Inconsistencia", confianza=0.7)])
    [h] = _auditar([_req(i) for i in range(1, 7)])
    assert h.ubicacion == "DEM-SEC-002 (§6.2)"


# ---------------------------------------------------------------- nodo()


def test_nodo_pasa_parametros_y_documentos_del_estado(monkeypatch):
    recibido = {}

    def espia(requisitos, parametros=None, documentos=None, demo=False, **kw):
        recibido.update(requisitos=requisitos, parametros=parametros, documentos=documentos, demo=demo, **kw)
        return []

    monkeypatch.setattr(auditor, "auditar", espia)
    reqs = [_req(1)]
    res = auditor.nodo({"requisitos": reqs, "parametros": PARAMETROS, "documentos_info": DOCUMENTOS})
    assert recibido == {"requisitos": reqs, "parametros": PARAMETROS, "documentos": DOCUMENTOS, "demo": False,
                        "estandar": None}
    assert res == {"hallazgos": [], "auditor_hecho": True}


def test_nodo_sin_parametros_ni_documentos_pasa_none(monkeypatch):
    recibido = {}
    monkeypatch.setattr(auditor, "auditar", lambda r, parametros=None, documentos=None, demo=False, **kw:
                        recibido.update(parametros=parametros, documentos=documentos) or [])
    auditor.nodo({"requisitos": [_req(1)]})
    assert recibido == {"parametros": None, "documentos": None}


def test_nodo_real_con_none_funciona(llm, monkeypatch):
    """Con parametros y documentos_info a None, el auditor real (LLM falso) sigue funcionando."""
    import functools

    falso = llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001")})
    monkeypatch.setattr(auditor, "auditar", functools.partial(auditor.auditar, normas=NORMAS, cache=None))
    res = auditor.nodo({"requisitos": [_req(1)], "parametros": None, "documentos_info": None})
    [h] = res["hallazgos"]
    assert h.ubicacion == "DEM-SEC-001 (§6.1)" and "auditor: veredicto inicial" in h.traza
    assert "(no disponibles)" in falso.llamadas[0][0]["content"]  # sin STD
    assert "desconocido" in falso.llamadas[0][1]["content"]  # sin documentos_info


# ---------------------------------------------------------------- STD por apartados (Clausula tipo estandar)

STD = [c for c in cargar_fixture("clausulas_ejemplo", Clausula) if c.tipo.value == "estandar"]


def test_nodo_pasa_solo_los_apartados_del_estandar(monkeypatch):
    recibido = {}
    monkeypatch.setattr(auditor, "auditar", lambda r, **kw: recibido.update(kw) or [])
    auditor.nodo({"requisitos": [_req(1)], "clausulas": NORMAS + STD})
    assert STD and recibido["estandar"] == STD


def test_estandar_por_apartados_va_al_prompt_y_su_cita_apunta_al_apartado(llm):
    literal = STD[0].texto.split(".")[0]
    falso = llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", cita_norma=f"«{literal}»")})
    [h] = auditor.auditar([_req(1)], PARAMETROS, DOCUMENTOS, estandar=STD, normas=NORMAS, cache=None)
    sistema = falso.llamadas[0][0]["content"]
    assert f"### {STD[0].id}" in sistema and STD[0].texto in sistema
    assert f"- [{PARAMETROS[0].fuente}]" not in sistema  # con apartados no va la lista de parámetros
    assert h.citas[1].clausula_id == STD[0].id and h.citas[1].tipo.value == "estandar"


def test_con_ids_no_se_juzgan_los_apartados_sueltos_y_sin_ids_si(llm):
    falso = llm()
    intro = Requisito(id="§1.1", texto="Este documento define…", documento="SRS-SEC-DEMO", ubicacion="§1.1")
    _auditar([intro, _req(1), _req(2)])
    assert all("§1.1" not in m[1]["content"] for m in falso.llamadas)
    falso = llm()
    politica = [Requisito(id=f"§{i}", texto="La organización hará X.", documento="POL-DEMO", ubicacion=f"§{i}")
                for i in (3, 4)]
    _auditar(politica)
    assert any("«§3»" in m[1]["content"] for m in falso.llamadas)


# ---------------------------------------------------------------- calibración: +BONO_CITAS con evidencia literal


def test_bono_si_las_dos_citas_son_literales(llm):
    literal_norma = NORMAS[0].texto.split(".")[1].strip()
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", cita_norma=literal_norma),
              "DEM-SEC-002 (§6.2)": _defecto("DEM-SEC-002", cita_norma="frase que no está en la norma")})
    hs = {h.requisito_ids[0]: h for h in _auditar([_req(1), _req(2)])}
    assert hs["DEM-SEC-001"].confianza == pytest.approx(0.9 + auditor.BONO_CITAS)
    assert hs["DEM-SEC-001"].confianza > 0.9  # supera a las reglas (CONFIANZA_REGLA = 0,9)
    assert hs["DEM-SEC-002"].confianza == pytest.approx(0.9)


def test_bono_en_pares_con_la_segunda_cita_en_el_otro_requisito(llm):
    reqs = [_req(1), _req(2, texto="Queda prohibido registrar los accesos.")]
    llm(pares=[_defecto("DEM-SEC-001 ↔ DEM-SEC-002", tipo="Inconsistencia", confianza=0.6,
                        cita_norma="prohibido registrar los accesos")])
    [h] = _auditar(reqs)
    assert h.confianza == pytest.approx(0.6 + auditor.BONO_CITAS)  # interpretativo: sigue por debajo de las reglas


def test_solo_entra_la_prosa_figuras_tablas_y_registros_no(llm):
    falso = llm()
    figura = Requisito(id="Figura 1", texto="Pasos: a → b", documento="SRS-SEC-DEMO", ubicacion="Figura 1 (§2.3)",
                       canal="figura")
    fila = Requisito(id="VUL-2026-001", texto="id: VUL-2026-001 · severidad: Crítica", documento="REG-DEMO",
                     ubicacion="Tabla 1, VUL-2026-001", canal="tabla", columnas={"severidad": "Crítica"})
    cruce = Requisito(id="CRU-SEC-001", texto="cruce", documento="REG-DEMO", canal="cruzado")
    assert _auditar([figura, fila, cruce]) == [] and falso.llamadas == []
    _auditar([figura, fila, cruce, _req(1)])
    assert len(falso.llamadas) == 1 and "«DEM-SEC-001 (§6.1)»" in falso.llamadas[0][1]["content"]
    assert all(x not in falso.llamadas[0][1]["content"] for x in ("Figura 1", "VUL-2026-001", "CRU-SEC-001"))


# ---------------------------------------------------------------- Cobertura faltante (una llamada por documento)


def _faltante(clausula="IS.I.OR.210", apartado="§6.2", confianza=0.9):
    return auditor.FaltanteLLM(obligacion="tratamiento", clausula=clausula, apartado=apartado,
                               justificacion="Evalúa riesgos pero no exige tratarlos.",
                               cita_norma="texto de la norma", confianza=confianza)


def test_cobertura_en_documento_con_ids_va_al_capitulo(llm):
    falso = llm(cobertura=[_faltante()])
    [h] = _auditar([_req(1), _req(2)])
    assert h.tipo.value == "Cobertura faltante" and h.clausula == "IS.I.OR.210"
    assert h.ubicacion == "Capítulo 6 (documento completo)" and h.veredicto == Veredicto.NO_CUMPLE
    assert h.citas[0].clausula_id == "IS.I.OR.210" and h.citas[0].tipo.value == "norma"
    [cob] = [m for m in falso.llamadas if m[0]["content"].startswith(auditor.PROMPT_COBERTURA[:200])]
    assert "### §6.1 (declara IS.I.OR.210)" in cob[1]["content"] and "El sistema registrará los accesos." in cob[1]["content"]


def test_cobertura_lleva_la_clausula_de_lo_que_falta_aunque_no_este_declarada(llm):
    llm(cobertura=[_faltante(clausula="IS.I.OR.230")])  # el documento solo declara IS.I.OR.210
    [h] = _auditar([_req(1), _req(2)])
    assert h.tipo.value == "Cobertura faltante" and h.clausula == "IS.I.OR.230"


def test_cobertura_fuera_de_los_puntos_200_260_se_descarta(llm):
    llm(cobertura=[_faltante(clausula="IS.I.OR.999")])
    assert _auditar([_req(1), _req(2)]) == []


def test_prompt_de_cobertura_pide_la_clausula_de_lo_que_falta():
    assert "de la obligación que FALTA" in auditor.PROMPT_COBERTURA and "IS.I.OR.230" in auditor.PROMPT_COBERTURA


def test_cobertura_en_documento_por_apartados_va_al_apartado(llm):
    pol = [Requisito(id=f"§{n}", texto=t, documento="POL-DEMO", ubicacion=f"§{n}", seccion=str(n),
                     clausula_declarada="IS.I.OR.205") for n, t in ((4, "Se identificarán los activos."),
                                                                     (5, "Se evaluará la probabilidad de cada amenaza."))]
    llm(cobertura=[_faltante(clausula="IS.I.OR.205", apartado="§5"), _faltante(clausula="IS.I.OR.205", apartado="§9")])
    [h] = _auditar(pol)  # el §9 no existe en el documento: se descarta
    assert h.ubicacion == "§5" and h.requisito_ids == ["§5"]


def test_sin_puntos_declarados_no_hay_llamada_de_cobertura(llm):
    falso = llm(cobertura=[_faltante()])
    reqs = [r.model_copy(update={"clausula_declarada": None}) for r in (_req(1), _req(2))]
    assert _auditar(reqs) == []
    assert all(not m[0]["content"].startswith(auditor.PROMPT_COBERTURA[:200]) for m in falso.llamadas)


def test_no_verificable_del_lote_se_convierte(llm):
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", tipo="No verificable")})
    [h] = _auditar([_req(1)])
    assert h.tipo.value == "No verificable" and h.ubicacion == "DEM-SEC-001 (§6.1)"


def test_no_verificable_usa_la_clausula_declarada_por_el_requisito(llm):
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", tipo="No verificable", clausula="IS.I.OR.205")})
    [h] = _auditar([_req(1)])  # _req declara IS.I.OR.210
    assert h.clausula == "IS.I.OR.210" and any("cláusula declarada" in t for t in h.traza)


# ---------------------------------------------------------------- Trazabilidad incorrecta (en los lotes)


def test_trazabilidad_lleva_la_clausula_del_contenido(llm):
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", tipo="Trazabilidad incorrecta", clausula="IS.I.OR.205")})
    [h] = _auditar([_req(1)])  # _req declara IS.I.OR.210
    assert h.tipo.value == "Trazabilidad incorrecta" and h.clausula == "IS.I.OR.205"
    assert h.veredicto == Veredicto.NO_CUMPLE and h.ubicacion == "DEM-SEC-001 (§6.1)"
    assert any("declara IS.I.OR.210" in t and "IS.I.OR.205" in t for t in h.traza)


def test_trazabilidad_con_la_misma_clausula_declarada_se_descarta(llm):
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", tipo="Trazabilidad incorrecta", clausula="IS.I.OR.210")})
    assert _auditar([_req(1)]) == []


def test_trazabilidad_si_declara_varios_puntos_basta_con_uno(llm):
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", tipo="Trazabilidad incorrecta", clausula="IS.I.OR.205")})
    req = _req(1).model_copy(update={"clausula_declarada": "IS.I.OR.205 / IS.I.OR.210"})
    assert _auditar([req]) == []


def test_trazabilidad_sin_clausula_declarada_se_descarta(llm):
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", tipo="Trazabilidad incorrecta", clausula="IS.I.OR.205")})
    assert _auditar([_req(1).model_copy(update={"clausula_declarada": None})]) == []


def test_trazabilidad_cede_ante_otro_defecto_del_mismo_requisito(llm):
    traz = _defecto("DEM-SEC-002", tipo="Trazabilidad incorrecta", clausula="IS.I.OR.205", confianza=0.95)
    par = _defecto("DEM-SEC-002 ↔ DEM-SEC-005", tipo="Inconsistencia", confianza=0.6, cita_norma="otro")
    llm(lote={"DEM-SEC-002 (§6.2)": traz}, pares=[par])
    [h] = _auditar([_req(i) for i in range(1, 7)])
    assert h.tipo.value == "Inconsistencia"  # aunque tenga menos confianza


def test_lote_lleva_la_clausula_que_declara_el_apartado(llm):
    falso = llm()
    cab = Requisito(id="§6.1", texto="Introducción del apartado.", documento="SRS-SEC-DEMO", ubicacion="§6.1",
                    seccion="6.1", clausula_declarada="IS.I.OR.235")
    _auditar([cab, _req(1), _req(2)])
    lote = falso.llamadas[0][1]["content"]
    assert "apartado: 6.1 (el apartado declara IS.I.OR.235) | cláusula declarada: IS.I.OR.210" in lote
    pares = next(m for m in falso.llamadas if m[0]["content"].startswith(auditor.PROMPT_CONTRADICCIONES[:40]))
    assert "el apartado declara" not in pares[1]["content"]  # contradicciones: sin cambios


def _cab(seccion="6.1", declara="IS.I.OR.210"):
    return Requisito(id=f"§{seccion}", texto="Introducción.", documento="SRS-SEC-DEMO", ubicacion=f"§{seccion}",
                     seccion=seccion, clausula_declarada=declara)


def test_trazabilidad_coherente_con_su_apartado_se_descarta(llm):
    # declara lo mismo que su apartado (210) y lo propuesto (220) no es del apartado: discute el tema del apartado
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", tipo="Trazabilidad incorrecta", clausula="IS.I.OR.220")})
    assert _auditar([_cab(declara="IS.I.OR.210"), _req(1), _req(2)]) == []


def test_trazabilidad_con_cola_distinta_del_apartado_se_mantiene(llm):
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", tipo="Trazabilidad incorrecta", clausula="IS.I.OR.240")})
    [h] = _auditar([_cab(declara="IS.I.OR.240"), _req(1), _req(2)])  # cola 210 en un apartado 240
    assert h.clausula == "IS.I.OR.240"


def test_trazabilidad_hacia_otro_punto_del_apartado_se_mantiene(llm):
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", tipo="Trazabilidad incorrecta", clausula="IS.I.OR.205")})
    [h] = _auditar([_cab(declara="IS.I.OR.205 / IS.I.OR.210"), _req(1), _req(2)])
    assert h.clausula == "IS.I.OR.205"


def test_trazabilidad_por_debajo_de_su_umbral_queda_en_revisar(llm):
    # 0,7 basta para otros tipos (umbral 0,6) pero no para Trazabilidad incorrecta (0,8)
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", tipo="Trazabilidad incorrecta", clausula="IS.I.OR.205",
                                              confianza=0.7),
              "DEM-SEC-002 (§6.2)": _defecto("DEM-SEC-002", confianza=0.7)})
    hs = {h.requisito_ids[0]: h for h in _auditar([_req(1), _req(2)])}
    assert hs["DEM-SEC-001"].veredicto == Veredicto.REVISAR and hs["DEM-SEC-001"].clausula == "IS.I.OR.205"
    assert any("< 0.8" in t for t in hs["DEM-SEC-001"].traza)
    assert hs["DEM-SEC-002"].veredicto == Veredicto.NO_CUMPLE


# ---------------------------------------------------------------- Alcance, equivalencia con el estándar y ubicación

def _param(texto, valor, unidad, comparacion="max"):
    return Parametro(clave="p", valor=valor, unidad=unidad, texto=texto, fuente="STD-SEC-001 v3.0 §5",
                     comparacion=comparacion)


REVISION = _param("Revisión del inventario: Al menos cada 12 meses y ante cambios relevantes", 12, "meses")


@pytest.mark.parametrize("texto, descarta", [
    ("El inventario se revisará cada 9 meses y ante cambios relevantes.", True),   # más estricto, misma fórmula
    ("El inventario se revisará cada 12 meses.", True),                             # igual
    ("El inventario se revisará cada 18 meses.", False),                            # más laxo
    ("El inventario se revisará cada 2 años.", False),                              # más laxo en otra unidad
    ("El inventario se revisará periódicamente.", False),                           # sin cifra: decide el LLM
])
def test_igual_o_mas_estricto_que_el_estandar(texto, descarta):
    assert bool(auditor._igual_o_mas_estricto(texto, REVISION.texto, [REVISION])) is descarta


def test_minimo_del_estandar_y_cita_de_otro_concepto():
    longitud = _param("Longitud mínima de contraseña: 14 caracteres", 14, "caracteres", "min")
    assert auditor._igual_o_mas_estricto("Contraseñas de 16 caracteres.", longitud.texto, [longitud])
    assert not auditor._igual_o_mas_estricto("Contraseñas de 10 caracteres.", longitud.texto, [longitud])
    assert not auditor._igual_o_mas_estricto("Contraseñas de 16 caracteres.", "otro texto de 14 caracteres", [longitud])
    # sin cifra en la cita, la objeción no es numérica: decide el LLM
    assert not auditor._igual_o_mas_estricto("Contraseñas de 16 caracteres.", "Longitud mínima de contraseña", [longitud])


def test_parametro_con_varios_aspectos_solo_descarta_el_aspecto_numerico():
    curso = _param("Curso de seguridad: Antes de operar el sistema; repetición cada 12 meses", 12, "meses")
    tarde = "El operador hará el curso de seguridad dentro de los 12 meses siguientes a empezar a operar."
    assert not auditor._igual_o_mas_estricto(tarde, curso.texto, [curso])  # el defecto es «antes de operar»
    assert not auditor._igual_o_mas_estricto(tarde, "Antes de operar el sistema", [curso])
    assert auditor._igual_o_mas_estricto("El curso se repetirá cada 9 meses.", "repetición cada 12 meses", [curso])


def test_no_cumple_igual_o_mas_estricto_que_el_estandar_no_sale(llm):
    req = Requisito(id="DEM-SEC-001", texto="El inventario se revisará cada 9 meses y ante cambios relevantes.",
                    documento="SRS-SEC-DEMO", ubicacion="DEM-SEC-001 (§6.1)", seccion="6.1")
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", cita_literal="cada 9 meses", cita_norma=REVISION.texto)})
    assert auditor.auditar([req], [REVISION], DOCUMENTOS, normas=NORMAS, cache=None) == []


def test_la_ubicacion_sigue_a_la_cita_si_esta_en_otro_requisito_del_lote(llm):
    reqs = [_req(1), _req(2, texto="Los cambios se aplicarán por el medio más ágil.")]
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", cita_literal="por el medio más ágil", clausula="IS.I.OR.255")})
    [h] = _auditar(reqs)
    assert h.ubicacion == "DEM-SEC-002 (§6.2)" and h.requisito_ids == ["DEM-SEC-002"]


def test_cobertura_lleva_el_alcance_declarado():
    alcance = Requisito(id="§1", texto="Esta política regula el uso de soportes extraíbles.", documento="POL-DEMO",
                        seccion="1. Objeto y alcance", clausula_declarada=None)
    reqs = [alcance, _req(1, doc="POL-DEMO"), _req(2, doc="POL-DEMO")]
    assert auditor.alcance_declarado(reqs) == "Esta política regula el uso de soportes extraíbles."
    assert "Alcance declarado: Esta política regula" in auditor.mensaje_cobertura("POL-DEMO", "Política", reqs)
    assert "Alcance declarado: (sin apartado" in auditor.mensaje_cobertura("POL-DEMO", "Política", reqs[1:])
    assert "ALCANCE DECLARADO" in auditor.PROMPT_COBERTURA


def test_la_ubicacion_no_se_mueve_si_la_cita_esta_en_varios_requisitos(llm):
    texto = "Los cambios se aplicarán por el medio más ágil."
    reqs = [_req(1), _req(2, texto=texto), _req(3, texto=texto)]
    llm(lote={"DEM-SEC-001 (§6.1)": _defecto("DEM-SEC-001", cita_literal="por el medio más ágil", clausula="IS.I.OR.255")})
    [h] = _auditar(reqs)
    assert h.ubicacion == "DEM-SEC-001 (§6.1)"  # ambigua: se queda la del LLM


# ---------------------------------------------------------------- Concurrencia, reintentos y costes (sin red)

import httpx
import openai


def test_concurrencia_por_variable_de_entorno(monkeypatch):
    monkeypatch.delenv("AUDITOR_CONCURRENCIA", raising=False)
    assert auditor.concurrencia() == auditor.MAX_PARALELO == 8
    for valor, esperado in (("4", 4), (" 12 ", 12), ("0", 1), ("ocho", 8)):
        monkeypatch.setenv("AUDITOR_CONCURRENCIA", valor)
        assert auditor.concurrencia() == esperado


def _error(estado: int, cabeceras: dict | None = None):
    respuesta = httpx.Response(estado, headers=cabeceras or {}, request=httpx.Request("POST", "https://llm.invalid"))
    clase = {429: openai.RateLimitError, 400: openai.BadRequestError}.get(estado, openai.InternalServerError)
    return clase(f"error {estado}", response=respuesta, body=None)


class ClienteFalso:
    """Imita `AzureOpenAI`: lanza los errores de `errores` en orden y después responde con `usage`."""

    def __init__(self, errores=()):
        self.errores, self.llamadas, self.opciones = list(errores), 0, None
        self.chat = type("Chat", (), {"completions": self})()

    def with_options(self, **kw):
        self.opciones = kw
        return self

    def parse(self, **kw):
        self.llamadas += 1
        if self.errores:
            raise self.errores.pop(0)
        uso = type("U", (), {"prompt_tokens": 1000, "completion_tokens": 50,
                             "prompt_tokens_details": type("P", (), {"cached_tokens": 800})(),
                             "completion_tokens_details": type("C", (), {"reasoning_tokens": 20})()})()
        msg = type("M", (), {"parsed": auditor.RespuestaLote(defectos=[]), "refusal": None})()
        return type("R", (), {"choices": [type("Ch", (), {"message": msg})()], "usage": uso})()


@pytest.fixture
def cliente(monkeypatch, tmp_path):
    import src.config as config

    esperas = []
    monkeypatch.setattr(auditor.time, "sleep", esperas.append)
    monkeypatch.setattr(auditor, "RUTA_COSTES", tmp_path / "costes" / "auditor.jsonl")
    monkeypatch.setattr(config, "despliegue", lambda tipo: "modelo-falso")

    def instalar(errores=()):
        falso = ClienteFalso(errores)
        monkeypatch.setattr(config, "cliente_llm", lambda: falso)
        auditor._reiniciar_consumo()
        return falso, esperas

    return instalar


MENSAJES = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]


def test_429_reintenta_respetando_retry_after_y_cuenta(cliente):
    falso, esperas = cliente([_error(429, {"retry-after": "3"}), _error(429, {"retry-after-ms": "1500"}), _error(503)])
    _, uso = auditor.llamar_llm(MENSAJES, auditor.RespuestaLote)
    assert falso.llamadas == 4 and falso.opciones == {"max_retries": 0, "timeout": auditor.TIEMPO_MAX_LLAMADA}  # sin los del SDK
    assert esperas[:2] == [3.0, 1.5] and 2 <= esperas[2] <= 4  # 3.º sin Retry-After: exponencial (4 s × 0,5–1)
    assert uso["n429"] == 2 and uso["reintentos"] == 3
    assert auditor.consumo["n429"] == 2 and auditor.consumo["reintentos"] == 3


def test_espera_exponencial_sin_retry_after_con_tope():
    esperas = [auditor._espera(_error(500), n) for n in range(8)]
    assert all(auditor.ESPERA_BASE * 2 ** n * 0.5 <= e <= auditor.ESPERA_BASE * 2 ** n for n, e in enumerate(esperas[:5]))
    assert max(esperas) <= auditor.ESPERA_MAX


def test_tras_5_reintentos_falla_sin_insistir_y_el_lote_queda_en_revisar(cliente):
    falso, esperas = cliente([_error(429)] * 20)
    assert auditor._llamar_con_cache(MENSAJES, auditor.RespuestaLote, None) is None
    assert falso.llamadas == 1 + auditor.MAX_REINTENTOS  # sin la segunda vuelta de `_llamar_con_cache`
    assert auditor.consumo["reintentos"] == 5 and auditor.consumo["n429"] == 6 and len(auditor.consumo["errores"]) == 1
    assert "FalloTransitorio" not in auditor.consumo["errores"][0] and "tras 5 reintentos" in auditor.consumo["errores"][0]


def test_error_no_transitorio_no_se_reintenta(cliente):
    falso, esperas = cliente([_error(400)])
    with pytest.raises(openai.BadRequestError):
        auditor.llamar_llm(MENSAJES, auditor.RespuestaLote)
    assert falso.llamadas == 1 and esperas == []


def test_cada_llamada_real_apunta_su_usage(cliente):
    cliente([_error(429, {"retry-after": "0"})])
    auditor.llamar_llm(MENSAJES, auditor.RespuestaLote)
    [linea] = [json.loads(x) for x in auditor.RUTA_COSTES.read_text(encoding="utf-8").splitlines()]
    assert {k: linea[k] for k in ("modelo", "esquema", "prompt_tokens", "cached_tokens", "completion_tokens",
                                   "reasoning_tokens", "reintentos", "n429")} == {
        "modelo": "modelo-falso", "esquema": "RespuestaLote", "prompt_tokens": 1000, "cached_tokens": 800,
        "completion_tokens": 50, "reasoning_tokens": 20, "reintentos": 1, "n429": 1}
    assert linea["ejecucion"] and linea["fecha"]


def test_un_fallo_definitivo_no_tumba_la_auditoria_y_no_quita_defectos(llm, monkeypatch):
    # el lote de DEM-SEC-001..010 responde; el de pares falla siempre: un hallazgo en revisión por documento
    falso = llm(lote={"DEM-SEC-002 (§6.2)": _defecto("DEM-SEC-002")})
    original = falso.__call__

    def con_pares_rotos(mensajes, esquema):
        if mensajes[0]["content"].startswith(auditor.PROMPT_CONTRADICCIONES[:40]):
            raise auditor.FalloTransitorio("429 tras 5 reintentos")
        return original(mensajes, esquema)

    monkeypatch.setattr(auditor, "llamar_llm", con_pares_rotos)
    hs = _auditar([_req(i) for i in range(1, 4)])
    defecto = [h for h in hs if h.veredicto == Veredicto.NO_CUMPLE]
    revisar = [h for h in hs if h.veredicto == Veredicto.REVISAR]
    assert [h.ubicacion for h in defecto] == ["DEM-SEC-002 (§6.2)"]
    assert len(revisar) == 1 and revisar[0].tipo.value == "Inconsistencia" and revisar[0].confianza == 0
    assert revisar[0].requisito_ids == ["DEM-SEC-001", "DEM-SEC-002", "DEM-SEC-003"]
    assert len({h.id for h in hs}) == len(hs)


def test_llamada_colgada_cuenta_como_transitoria(cliente):
    falso, esperas = cliente([openai.APITimeoutError(request=httpx.Request("POST", "https://llm.invalid"))])
    _, uso = auditor.llamar_llm(MENSAJES, auditor.RespuestaLote)
    assert falso.llamadas == 2 and uso["reintentos"] == 1 and uso["n429"] == 0 and len(esperas) == 1


def test_tiempo_agotado_como_mucho_2_reintentos(cliente):
    colgada = openai.APITimeoutError(request=httpx.Request("POST", "https://llm.invalid"))
    falso, esperas = cliente([colgada] * 10)
    with pytest.raises(auditor.FalloTransitorio, match="tras 2 reintentos"):
        auditor.llamar_llm(MENSAJES, auditor.RespuestaLote)
    assert falso.llamadas == 1 + auditor.MAX_REINTENTOS_TIEMPO == 3 and len(esperas) == 2


# ---------------------------------------------------------------- Pares cercanos por embeddings (sin red)

def _req_sec(n, texto, seccion):
    rid = f"DEM-SEC-{n:03d}"
    return Requisito(id=rid, texto=f"{rid} — {texto} Tipo: Protección · IS.I.OR.210 · Verif.: Revisión documental.",
                     documento="SRS-SEC-DEMO", ubicacion=f"{rid} (§{seccion})", seccion=seccion)


def test_pares_cercanos_del_requisito_permisivo_en_otro_apartado():
    rs = [_req_sec(1, "Las cintas retiradas podrán reutilizarse sin borrado.", "6.3"),
          _req_sec(2, "Las cintas se destruirán con borrado seguro.", "6.14"),
          _req_sec(3, "Las cintas se etiquetarán al recibirlas.", "6.3"),     # mismo apartado que el permisivo
          _req_sec(4, "El sistema registrará los accesos.", "6.5")]
    vectores = [[1.0, 0.0], [0.9, 0.1], [1.0, 0.0], [0.0, 1.0]]
    pares = auditor.pares_cercanos(rs, vectores)
    assert pares[0] == (rs[0], rs[1]) and (rs[0], rs[2]) not in pares
    assert all(rs[0] in p for p in pares)  # solo los del requisito permisivo
    assert auditor._texto_embedding(rs[0]) == "Las cintas retiradas podrán reutilizarse sin borrado."


def test_como_mucho_max_pares_emb_por_documento():
    rs = [_req_sec(i, f"El operador podrá omitir el paso {i}.", f"6.{i}") for i in range(1, 30)]
    vectores = [[1.0, i / 100] for i in range(1, 30)]
    assert len(auditor.pares_cercanos(rs, vectores)) == auditor.MAX_PARES_EMB


def _muchos(n):
    return [_req_sec(1, "Las cintas retiradas podrán reutilizarse sin borrado.", "6.3"),
            *[_req_sec(i, f"El sistema registrará el evento {i}.", f"6.{i % 7 + 4}") for i in range(2, n + 1)]]


def test_llamada_de_pares_cercanos_solo_en_documentos_grandes(llm, monkeypatch):
    pedidos = []

    def emb(textos, cache=None):
        pedidos.append(len(textos))
        return [[1.0, i / 1000] for i in range(len(textos))]

    monkeypatch.setattr(auditor, "embeddings", emb)
    falso = llm()
    _auditar(_muchos(auditor.MIN_REQ_CONTRADICCIONES_EMB - 1))
    assert pedidos == [] and not any(auditor.PROMPT_PARES_CERCANOS[:30] in m[1]["content"] for m in falso.llamadas)
    falso = llm()
    _auditar(_muchos(auditor.MIN_REQ_CONTRADICCIONES_EMB))
    assert pedidos == [auditor.MIN_REQ_CONTRADICCIONES_EMB]
    assert sum(auditor.PROMPT_PARES_CERCANOS[:30] in m[1]["content"] for m in falso.llamadas) == 1


class ClienteEmb:
    def __init__(self, errores=()):
        self.errores, self.llamadas = list(errores), 0
        self.embeddings = self

    def with_options(self, **kw):
        return self

    def create(self, model, input):
        self.llamadas += 1
        if self.errores:
            raise self.errores.pop(0)
        return type("R", (), {"data": [type("D", (), {"embedding": [1.0, 0.0]})() for _ in input]})()


def test_embeddings_reintenta_ante_429_y_si_fallan_se_sigue_sin_ellos(monkeypatch, tmp_path):
    import src.config as config

    monkeypatch.setattr(auditor.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "despliegue", lambda tipo: "emb-falso")
    cliente = ClienteEmb([_error(429, {"retry-after": "0"})])
    monkeypatch.setattr(config, "cliente_llm", lambda: cliente)
    auditor._reiniciar_consumo()
    assert auditor.embeddings(["a", "b"], cache=tmp_path) == [[1.0, 0.0], [1.0, 0.0]] and cliente.llamadas == 2
    assert auditor.embeddings(["a", "b"], cache=tmp_path) and cliente.llamadas == 2  # de la caché
    roto = ClienteEmb([_error(400)])
    monkeypatch.setattr(config, "cliente_llm", lambda: roto)
    assert auditor.embeddings(["c"], cache=None) is None and roto.llamadas == 1
    assert auditor.consumo["errores"] == ["embeddings: BadRequestError"]


def test_si_fallan_los_embeddings_la_auditoria_sigue(llm, monkeypatch):
    monkeypatch.setattr(auditor, "embeddings", lambda textos, cache=None: None)
    falso = llm()
    _auditar(_muchos(auditor.MIN_REQ_CONTRADICCIONES_EMB))
    assert falso.llamadas and not any(auditor.PROMPT_PARES_CERCANOS[:30] in m[1]["content"] for m in falso.llamadas)
