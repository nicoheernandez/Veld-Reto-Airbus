"""Plazos de la tabla de actividades ↔ apartado y ↔ estándar (src/agentes/plazos_tabla.py), con datos sintéticos."""

from __future__ import annotations

import pytest

from src.agentes import cruces, plazos_tabla as pt
from src.esquemas import Cita, Documento, Hallazgo, Parametro, Requisito, TipoClausula, TipoHallazgo, Veredicto

DOC = "PRC-QQ-01"  # procedimiento inventado
EST = "EST-QQ-01"  # estándar inventado
DIA = 24.0


def apartado(num: str, titulo: str, texto: str, doc: str = DOC) -> Requisito:
    return Requisito(id=f"§{num}", texto=texto, documento=doc, canal="prosa", ubicacion=f"§{num}",
                     seccion=f"{num} {titulo}")


def fila(n: str | None, actividad: str, plazo: str, doc: str = DOC, tabla: str = "Tabla 3",
         seccion: str = "7") -> Requisito:
    columnas = ({"N.º": n} if n is not None else {}) | {"Actividad": actividad, "Responsable": "RSI", "Plazo": plazo}
    return Requisito(id=actividad, texto=" · ".join(f"{k}: {v}" for k, v in columnas.items()), documento=doc,
                     canal="tabla", tabla=tabla, seccion=seccion, ubicacion=f"{tabla} (§{seccion}), «{actividad}»",
                     columnas=columnas)


def estandar() -> tuple[list[Requisito], list[Parametro], list[Documento]]:
    filas = [Requisito(id=nombre, texto=f"Parámetro: {nombre} · Valor: {valor} · Origen: Corporativo", documento=EST,
                       canal="tabla", tabla="Tabla 6", seccion="7", ubicacion=f"Tabla 6 (§7), «{nombre}»",
                       columnas={"Parámetro": nombre, "Valor": valor, "Origen": "Corporativo"})
             for nombre, valor in (("Revisión de cambios urgentes", "Máximo 5 días laborables"),
                                   ("Conservación de actas", "Al menos 5 años"))]
    params = [Parametro(clave="revision_de_cambios_urgentes", valor=5, unidad="dias", fuente=f"{EST} v1.0 §7",
                        texto="Revisión de cambios urgentes: Máximo 5 días laborables", clausula="IS.I.OR.255"),
              Parametro(clave="conservacion_de_actas", valor=5, unidad="anios", fuente=f"{EST} v1.0 §7",
                        texto="Conservación de actas: Al menos 5 años", clausula="IS.I.OR.245", comparacion="min")]
    docs = [Documento(codigo=EST, nivel="estandar", vigente=True), Documento(codigo=DOC, nivel="procedimiento")]
    return filas, params, docs


def correr(reqs: list[Requisito], previos: list[Hallazgo] | None = None) -> list[Hallazgo]:
    filas_std, params, docs = estandar()
    return pt.aplicar(reqs + filas_std, params, docs, previos if previos is not None else [])


# ---------------------------------------------------------------- normalización de plazos


@pytest.mark.parametrize("texto, minimo, maximo, forma", [
    ("en un máximo de 24 horas", 24, 24, "plazo"),
    ("cinco días laborables", 5 * DIA, 7 * DIA, "plazo"),
    ("15 días hábiles", 15 * DIA, 21 * DIA, "plazo"),
    ("con la periodicidad indicada (cada 12 meses)", 12 * 28 * DIA, 12 * 31 * DIA, "periodo"),
    ("se conservan al menos 5 años", 5 * 365 * DIA, 5 * 366 * DIA, "min"),
    ("dos semanas", 14 * DIA, 14 * DIA, "plazo"),
    ("setenta y dos horas", 72, 72, "plazo"),
    ("Se notifica de inmediato", 0, 0, "plazo"),
    ("sin demora", 0, 0, "plazo"),
    ("10 días antes de la auditoría", 10 * DIA, 10 * DIA, "antelacion"),
])
def test_normaliza_plazos_en_cifra_y_en_letra(texto, minimo, maximo, forma):
    (x,) = pt.plazos(texto)
    assert (x.min_h, x.max_h, x.forma) == (pytest.approx(minimo), pytest.approx(maximo), forma)


def test_palabra_de_periodicidad_solo_en_una_celda_y_listas_como_varios_plazos():
    (x,) = pt.plazos("Trimestral", celda=True)
    assert x.forma == "periodo" and x.min_h == pytest.approx(3 * 28 * DIA)
    assert pt.plazos("Trimestral") == [] and pt.plazos("según el programa anual", celda=True) == []
    assert len(pt.plazos("90 / 180 / 365 días (crítica / alta / media)")) == 3
    assert len(pt.plazos("30 días (mayor) / 90 días (menor)")) == 2
    assert pt.plazos("en el plazo acordado con la autoridad") == [] and pt.plazos("periódicamente") == []
    assert pt.plazos("conforme a PR-SEC-020 y IS.I.OR.210") == []


def test_evento_del_que_se_cuenta():
    (x,) = pt.plazos("máximo 30 días desde el cierre del incidente")
    (y,) = pt.plazos("4 horas tras la detección")
    assert (x.evento, y.evento) == ("cierre", "deteccion")


def test_laborables_frente_a_naturales_es_un_rango():
    (lab,) = pt.plazos("5 días laborables")
    assert lab.solapa(pt.plazos("7 días")[0]) and lab.solapa(pt.plazos("5 días")[0])
    assert not lab.solapa(pt.plazos("8 días")[0]) and not lab.solapa(pt.plazos("30 días")[0])
    assert pt.plazos("12 meses")[0].solapa(pt.plazos("un año")[0])


# ---------------------------------------------------------------- tabla ↔ apartado


def procedimiento(plazo_tabla: str, texto_apartado: str, n: str | None = "2") -> list[Requisito]:
    return [apartado("7.1", "Solicitud", "El solicitante registra la solicitud."),
            apartado("7.2", "Revisión de cambios urgentes", texto_apartado),
            fila("1", "Solicitud", "—"), fila(n, "Revisión de cambios urgentes", plazo_tabla)]


def test_plazo_de_la_tabla_distinto_del_apartado_es_inconsistencia():
    hs = correr(procedimiento("30 días", "Los cambios urgentes se revisan en un máximo de cinco días laborables."))
    (h,) = hs
    assert h.tipo == TipoHallazgo.INCONSISTENCIA and h.ubicacion == "§7.2 ↔ Tabla 3, «Revisión de cambios urgentes»"
    assert [c.texto_literal for c in h.citas] == [
        "Plazo: 30 días", "Los cambios urgentes se revisan en un máximo de cinco días laborables"]
    assert all(c.verificada for c in h.citas) and h.veredicto == Veredicto.NO_CUMPLE


def test_del_apartado_solo_cuentan_los_plazos_comparables_con_la_celda():
    reqs = [apartado("7.4", "Conservación de actas", "Las actas se conservan al menos 5 años. Las de personal se "
                     "conservan hasta 3 años después de la baja."), fila("4", "Conservación de actas", "Al menos 12 meses")]
    (h,) = correr(reqs)
    assert h.tipo == TipoHallazgo.INCONSISTENCIA and h.ubicacion == "§7.4 ↔ Tabla 3, «Conservación de actas»"
    assert h.citas[1].texto_literal == "Las actas se conservan al menos 5 años"


def test_union_por_nombre_si_no_hay_numero():
    hs = correr(procedimiento("30 días", "Se revisan en un máximo de 24 horas.", n=None))
    assert [h.ubicacion for h in hs] == ["§7.2 ↔ Tabla 3, «Revisión de cambios urgentes»"]


@pytest.mark.parametrize("plazo_tabla, texto", [
    ("7 días", "Se revisan en un máximo de 5 días laborables."),  # 5 laborables = 5–7 naturales: se solapan
    ("En un máximo de 12 meses", "Se revisan en el plazo acordado con la autoridad."),  # no comparable
    ("30 días", "Se revisan según proceda."),
    ("30 días", "Se revisan periódicamente."),
    ("Cada 12 meses", "Se conservan al menos 5 años."),  # periodo frente a mínimo
    ("30 días desde el cierre", "Se notifica en un máximo de 24 horas desde la detección."),  # eventos distintos
    ("30 días", "Se revisan en 24 horas y se cierran en 30 días."),  # dos plazos distintos en el apartado
])
def test_plazo_no_comparable_no_dispara(plazo_tabla, texto):
    hs = correr(procedimiento(plazo_tabla, texto))
    assert not [h for h in hs if h.tipo == TipoHallazgo.INCONSISTENCIA]
    if "acordado" in texto:
        assert hs == []  # el apartado remite el plazo: tampoco se compara con el estándar


def test_union_ambigua_no_dispara():
    # el N.º (2) apunta a §7.2, pero el nombre casa con §7.3: ambigua
    reqs = [apartado("7.2", "Solicitud", "Se solicita en 24 horas."),
            apartado("7.3", "Revisión de cambios urgentes", "Se revisan en un máximo de 24 horas."),
            fila("2", "Revisión de cambios urgentes", "30 días")]
    assert [h for h in correr(reqs) if h.tipo == TipoHallazgo.INCONSISTENCIA] == []
    # sin número, el nombre casa con dos apartados: ambigua
    reqs = [apartado("7.2", "Revisión de cambios urgentes", "Se revisan en 24 horas."),
            apartado("8.4", "Revisión de cambios urgentes", "Se revisan en 24 horas."),
            fila(None, "Revisión de cambios urgentes", "30 días")]
    assert [h for h in correr(reqs) if h.tipo == TipoHallazgo.INCONSISTENCIA] == []
    assert pt.nombre_normalizado("Auditoría del inventario (opcional)") == "auditoria inventario"


# ---------------------------------------------------------------- celda ↔ estándar


def test_celda_mas_laxa_que_el_estandar_es_no_cumple():
    (h,) = correr(procedimiento("30 días", "Los cambios urgentes se revisan retrospectivamente."))
    assert h.tipo == TipoHallazgo.NO_CUMPLE and h.clausula == "IS.I.OR.255"
    assert h.ubicacion == "Tabla 3 (§7), «Revisión de cambios urgentes»"
    assert [c.texto_literal for c in h.citas] == ["Plazo: 30 días", "Revisión de cambios urgentes · Máximo 5 días laborables"]
    assert all(c.verificada for c in h.citas)


def test_celda_dentro_del_estandar_o_sin_tema_claro_no_dispara():
    assert correr(procedimiento("7 días", "Los cambios urgentes se revisan retrospectivamente.")) == []
    reqs = [apartado("7.2", "Aprobación", "El comité aprueba el cambio."), fila("2", "Aprobación", "30 días")]
    assert correr(reqs) == []


def test_conservacion_por_debajo_del_minimo():
    reqs = [apartado("7.4", "Conservación de actas", "Las actas se archivan."), fila("4", "Conservación de actas", "24 meses")]
    (h,) = correr(reqs)
    assert h.tipo == TipoHallazgo.NO_CUMPLE and h.clausula == "IS.I.OR.245"
    assert correr([reqs[0], fila("4", "Conservación de actas", "6 años")]) == []


# ---------------------------------------------------------------- antiduplicados


def previo(ubicacion: str, tipo: TipoHallazgo) -> Hallazgo:
    return Hallazgo(id="R-x-001", tipo=tipo, requisito_ids=["§7.2"], veredicto=Veredicto.NO_CUMPLE,
                    justificacion="ya estaba", confianza=0.9, documento=DOC, ubicacion=ubicacion, origen="regla",
                    citas=[Cita(clausula_id=f"{DOC} §7.2", texto_literal="ya estaba", tipo=TipoClausula.DOCUMENTO)])


def test_antiduplicado_con_lo_que_ya_ha_salido():
    texto = "Los cambios urgentes se revisan en un máximo de 5 días laborables."
    reqs = procedimiento("30 días", texto)
    assert correr(reqs, [previo("§7.2", TipoHallazgo.INCONSISTENCIA)]) == []  # mismo apartado, mismo tipo
    assert correr(reqs, [previo("§7.2 ↔ Tabla 3, «Revisión de cambios urgentes»", TipoHallazgo.NO_CUMPLE)]) == []
    assert len(correr(reqs, [previo("§7.2", TipoHallazgo.NO_CUMPLE)])) == 1  # otro tipo en el apartado: sale
    # la fila con cruce no se compara además con el estándar
    assert [h.tipo for h in correr(reqs)] == [TipoHallazgo.INCONSISTENCIA]
    # la celda ↔ estándar no se repite si la prosa del mismo apartado ya es No cumple
    reqs = procedimiento("30 días", "Los cambios urgentes se revisan retrospectivamente.")
    assert correr(reqs, [previo("§7.2", TipoHallazgo.NO_CUMPLE)]) == []


def test_enganchado_en_cruces_y_sin_previos_calcula_la_regla_de_prosa():
    filas_std, params, docs = estandar()
    reqs = procedimiento("30 días", "Se revisan en un máximo de 24 horas.") + filas_std
    hs = cruces.aplicar(reqs, params, docs)
    assert [h.ubicacion for h in hs] == ["§7.2 ↔ Tabla 3, «Revisión de cambios urgentes»"]
    estado = {"hallazgos": [], "requisitos": reqs, "parametros": params, "documentos_info": docs}
    assert [h.ubicacion for h in cruces.nodo(estado)["hallazgos"]] == [hs[0].ubicacion]
    # sin `previos`, la prosa que ya incumple el estándar («30 días» en el apartado) evita repetir en la celda
    reqs = procedimiento("30 días", "Los cambios urgentes se revisan en 30 días.") + filas_std
    assert pt.aplicar(reqs, params, docs) == []


def test_si_plazos_tabla_falla_los_demas_cruces_salen(monkeypatch, caplog):
    from tests.test_cruces import ESP, especificacion, matriz

    esp = especificacion()
    reqs = esp + matriz(ESP, [(r.id, "N/A") for r in esp[:2]] + [(r.id, cruces.verif(r)) for r in esp[2:]])
    esperado = [h.ubicacion for h in cruces.aplicar(reqs)]
    assert esperado  # hay cruces que no son de plazos

    def roto(*a, **k):
        raise RuntimeError("fallo forzado")

    monkeypatch.setattr(pt, "aplicar", roto)
    with caplog.at_level("ERROR", logger="auditoria"):
        assert [h.ubicacion for h in cruces.aplicar(reqs)] == esperado
    assert "cruces.plazos_tabla: RuntimeError" in caplog.text
