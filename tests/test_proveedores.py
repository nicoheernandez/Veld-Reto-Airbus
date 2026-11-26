"""Reglas de declaraciones de proveedores (src/agentes/proveedores.py) con datos sintéticos inventados: sin red."""

from __future__ import annotations

import pytest

from src.agentes import proveedores as prv
from src.esquemas import Documento, Parametro, Requisito, TipoClausula, TipoHallazgo

DOC = "PRV-DEC-ZZ"
ANEXO = "ANX-PRV-ZZ"
FORMACION = Parametro(clave="formacion_en_seguridad", valor=12, unidad="meses", comparacion="max",
                      texto="Formación en seguridad: renovación cada 12 meses", fuente="EST-001 v1.0 §8",
                      clausula="IS.I.OR.240")


def pregunta(ref: str, texto: str, respuesta: str, doc: str = DOC) -> Requisito:
    return Requisito(id=ref, texto=f"{ref} · {texto} · {respuesta}", documento=doc, canal="tabla", tabla="Tabla 9",
                     seccion="7", ubicacion=f"Tabla 9 (§7), {ref}",
                     columnas={"Ref.": ref, "Pregunta": texto, "Respuesta del proveedor": respuesta, "Evidencia": ""})


def fila(nombre: str, columnas: dict[str, str], tabla: str = "Tabla 4", seccion: str = "4") -> Requisito:
    return Requisito(id=nombre, texto=" · ".join(columnas.values()), documento=DOC, canal="tabla", tabla=tabla,
                     seccion=seccion, ubicacion=f"{tabla} (§{seccion}), «{nombre}»", columnas=columnas)


def prosa(ident: str, texto: str, doc: str = DOC, clausula: str | None = None) -> Requisito:
    return Requisito(id=ident, texto=texto, documento=doc, canal="prosa", ubicacion=ident, clausula_declarada=clausula)


def declaracion(*filas: Requisito, fecha: str = "2026-03-10") -> tuple[list[Requisito], list[Documento]]:
    base = [prosa("§7", "Cada pregunta corresponde al requisito REQ-ZZ del mismo número en el anexo."),
            prosa("REQ-ZZ-03", "REQ-ZZ-03 — El proveedor deberá cifrar las copias. (IS.I.OR.210)", ANEXO, "IS.I.OR.210"),
            pregunta("Q-01", "¿Usa cuentas nominativas?", "Sí; todas las cuentas son nominativas.")]
    return base + list(filas), [Documento(codigo=DOC, fecha=fecha), Documento(codigo=ANEXO, fecha="2026-01-01")]


def ubicaciones(hs) -> list[str]:
    return [h.ubicacion for h in hs]


# ---------------------------------------------------------------- respuestas del cuestionario


@pytest.mark.parametrize("respuesta, esperado", [
    ("Sí; en todos los accesos.", True), ("SI: con registro de visitas", True), ("si.", True),
    ("Sí, salvo en las guardias de fin de semana.", False), ("Sí, aunque solo en producción.", False),
    ("Sí, pero sin registro.", False), ("Sí, excepto los portátiles.", False), ("Sí, parcialmente.", False),
    ("Sí, con excepciones en el soporte.", False),
    ("No.", False), ("Habitualmente sí; en urgencias no.", False), ("Se conservan 2 meses.", False),
    ("No aplica: no hay subcontratas.", None), ("N/A", None), ("", None), ("—", None),
])
def test_respuesta_afirmativa(respuesta, esperado):
    assert prv.respuesta_afirmativa(respuesta) is esperado


def test_respuesta_que_no_es_si_es_no_cumple_con_la_clausula_del_anexo():
    reqs, docs = declaracion(pregunta("Q-03", "¿Cifra las copias?", "Las copias se guardan sin cifrar."))
    hs = prv.aplicar(reqs, documentos=docs)
    assert ubicaciones(hs) == ["Tabla 9 (§7), Q-03"]
    h = hs[0]
    assert (h.tipo, h.clausula, h.documento) == (TipoHallazgo.NO_CUMPLE, "IS.I.OR.210", DOC)  # la de REQ-ZZ-03
    assert h.citas[0].texto_literal == "Las copias se guardan sin cifrar." and "REQ-ZZ-03" in h.justificacion
    assert ANEXO in h.documentos


def test_si_con_salvedad_es_no_cumple_y_si_limpio_no():
    reqs, docs = declaracion(pregunta("Q-04", "¿Registra los accesos?", "Sí, salvo en los equipos de laboratorio."),
                             pregunta("Q-05", "¿Revoca los accesos?", "Sí; en menos de 24 horas."))
    hs = prv.aplicar(reqs, documentos=docs)
    assert ubicaciones(hs) == ["Tabla 9 (§7), Q-04"]
    assert "salvedad" in hs[0].justificacion
    assert hs[0].clausula == prv.CLAUSULA_POR_PATRON["respuesta"]  # REQ-ZZ-04 no existe: la del patrón


def test_sin_frase_de_correspondencia_la_clausula_es_la_del_patron():
    reqs, docs = declaracion(pregunta("Q-03", "¿Cifra las copias?", "No."))
    reqs = [r for r in reqs if r.id != "§7"]
    assert [h.clausula for h in prv.aplicar(reqs, documentos=docs)] == [prv.CLAUSULA_POR_PATRON["respuesta"]]


def test_no_aplica_y_vacia_no_se_emiten():
    reqs, docs = declaracion(pregunta("Q-06", "¿Subcontrata?", "No aplica: no hay subcontratas."),
                             pregunta("Q-07", "¿Tiene plan de continuidad?", ""))
    assert prv.aplicar(reqs, documentos=docs) == []


def test_sin_cuestionario_no_es_una_declaracion():
    reqs = [fila("Gamma SL", {"Empresa": "Gamma SL", "Autorización": "Sin autorización"})]
    assert prv.aplicar(reqs, documentos=[Documento(codigo=DOC, fecha="2026-03-10")]) == []


# ---------------------------------------------------------------- subcontratas


AUTORIZA = ("Q-09", "¿Pide autorización previa antes de subcontratar?")


def test_subcontrata_sin_autorizacion_frente_a_un_si_es_inconsistencia():
    reqs, docs = declaracion(pregunta(*AUTORIZA, "Sí; siempre por escrito."),
                             fila("Gamma SL", {"Empresa": "Gamma SL", "Autorización del cliente": "Sin autorización",
                                               "Anexo trasladado": "No"}),
                             fila("Delta SA", {"Empresa": "Delta SA", "Autorización del cliente": "AUT-77",
                                               "Anexo trasladado": "Sí"}))
    hs = prv.aplicar(reqs, documentos=docs)
    assert ubicaciones(hs) == ["Tabla 4 (§4), «Gamma SL» ↔ Q-09"]
    assert hs[0].tipo == TipoHallazgo.INCONSISTENCIA and hs[0].clausula == "IS.I.OR.235"
    assert {c.texto_literal for c in hs[0].citas} == {"Autorización del cliente: Sin autorización; Anexo trasladado: No",
                                                      "Sí; siempre por escrito."}


def test_subcontrata_sin_autorizacion_con_respuesta_no_la_cubre_la_respuesta():
    reqs, docs = declaracion(pregunta(*AUTORIZA, "No siempre."),
                             fila("Gamma SL", {"Empresa": "Gamma SL", "Autorización del cliente": "Sin autorización"}))
    assert ubicaciones(prv.aplicar(reqs, documentos=docs)) == ["Tabla 9 (§7), Q-09"]  # una sola fila, no dos


def test_subcontrata_autorizada_no_se_emite():
    reqs, docs = declaracion(pregunta(*AUTORIZA, "Sí."),
                             fila("Delta SA", {"Empresa": "Delta SA", "Autorización del cliente": "AUT-77"}))
    assert prv.aplicar(reqs, documentos=docs) == []


# ---------------------------------------------------------------- certificados


def test_certificado_caducado_en_la_fecha_del_documento():
    reqs, docs = declaracion(
        prosa("§3", "El proveedor declara las certificaciones siguientes, vigentes en la fecha de la declaración."),
        fila("Norma A-1", {"Certificación": "Norma A-1", "Válida hasta": "2026-01-31"}, "Tabla 2", "3"),
        fila("Norma B-2", {"Certificación": "Norma B-2", "Válida hasta": "2027-05-01"}, "Tabla 2", "3"),
        fecha="2026-03-10")
    hs = prv.aplicar(reqs, documentos=docs)
    assert ubicaciones(hs) == ["Tabla 2 (§3), «Norma A-1»"]
    assert hs[0].tipo == TipoHallazgo.INCONSISTENCIA  # §3 la declara vigente
    assert "38 días" in hs[0].justificacion and "vigentes" in hs[0].justificacion


def test_certificado_sin_fecha_del_documento_no_se_juzga():
    reqs, _ = declaracion(fila("Norma A-1", {"Certificación": "Norma A-1", "Válida hasta": "2020-01-31"}, "Tabla 2", "3"))
    assert prv.aplicar(reqs, documentos=[Documento(codigo=DOC)]) == []


# ---------------------------------------------------------------- formación


def test_formacion_mas_antigua_que_el_plazo_del_estandar():
    reqs, docs = declaracion(
        pregunta("Q-11", "¿Forma a su personal y renueva la formación cada año?", "Sí; renovación anual."),
        pregunta("Q-12", "¿Protege la información del cliente?", "Sí."),  # «información» no es una pregunta de formación
        fila("P. Ruiz", {"Persona": "P. Ruiz", "Última formación": "2025-02-01"}, "Tabla 3", "4"),
        fila("M. Sanz", {"Persona": "M. Sanz", "Última formación": "2025-03-10"}, "Tabla 3", "4"),  # 12 meses justos
        fecha="2026-03-10")
    hs = prv.aplicar(reqs, [FORMACION], docs)
    assert ubicaciones(hs) == ["Tabla 3 (§4), «P. Ruiz»"]
    h = hs[0]
    assert (h.tipo, h.clausula) == (TipoHallazgo.INCONSISTENCIA, "IS.I.OR.240")  # la del Parametro
    assert any(c.tipo == TipoClausula.ESTANDAR and c.texto_literal == FORMACION.texto for c in h.citas)
    assert "Q-11" not in h.justificacion and "¿Forma a su personal" in h.justificacion


def test_formacion_sin_parametro_del_estandar_no_se_juzga():
    reqs, docs = declaracion(fila("P. Ruiz", {"Persona": "P. Ruiz", "Última formación": "2020-01-01"}, "Tabla 3", "4"))
    assert prv.aplicar(reqs, [], docs) == []  # el plazo nunca va fijo en el código


def test_plazo_de_formacion_en_dias_o_anios():
    reqs, docs = declaracion(fila("P. Ruiz", {"Persona": "P. Ruiz", "Última formación": "2025-01-01"}, "Tabla 3", "4"),
                             fecha="2026-03-10")
    dias = FORMACION.model_copy(update={"valor": 400, "unidad": "dias"})
    anios = FORMACION.model_copy(update={"valor": 2, "unidad": "anios"})
    assert ubicaciones(prv.aplicar(reqs, [dias], docs)) == ["Tabla 3 (§4), «P. Ruiz»"]
    assert prv.aplicar(reqs, [anios], docs) == []


# ---------------------------------------------------------------- salida


def test_salida_ordenada_sin_duplicados_y_con_evidencia():
    reqs, docs = declaracion(pregunta("Q-21", "¿B?", "No."), pregunta("Q-20", "¿A?", "No."),
                             pregunta("Q-20", "¿A?", "No."))  # la misma ubicación dos veces
    hs = prv.aplicar(reqs, documentos=docs)
    assert ubicaciones(hs) == ["Tabla 9 (§7), Q-20", "Tabla 9 (§7), Q-21"]
    assert [h.id for h in hs] == ["PRV-001", "PRV-002"]
    assert all(h.citas and h.origen == "regla" and h.canal == "tabla" for h in hs)


def test_nodo_no_repite_lo_que_ya_hay():
    reqs, docs = declaracion(pregunta("Q-20", "¿A?", "No."))
    ya = prv.aplicar(reqs, documentos=docs)
    estado = {"hallazgos": ya, "requisitos": reqs, "documentos_info": docs}
    assert prv.nodo(estado)["hallazgos"] == ya


def test_ubicacion_de_la_pregunta_termina_en_su_id_y_una_fila_por_id():
    """Dos filas con el mismo ID (el OCR repitió una): sale una, la más completa, y la ubicación sin el texto."""
    a = pregunta("Q-10", "¿Corrige en plazo?", "Los parches se aplican una vez al año.")
    b = pregunta("Q-10", "¿Corrige en plazo?", "")
    a.ubicacion, b.ubicacion = "Tabla 9 (§7), Q-10 (Los parches se aplican una vez al año.)", "Tabla 9 (§7), Q-10 ()"
    reqs, docs = declaracion(b, a)
    hs = prv.aplicar(reqs, documentos=docs)
    assert ubicaciones(hs) == ["Tabla 9 (§7), Q-10"]
    assert hs[0].citas[0].texto_literal == "Los parches se aplican una vez al año."
    assert prv.ubicacion_pregunta(a, "Q-10") == "Tabla 9 (§7), Q-10"
    assert prv.ubicacion_pregunta(a, "Q-1") == a.ubicacion  # Q-1 no es Q-10: no se corta


@pytest.mark.parametrize("respuesta, esperado", [
    ("S1; en todos los accesos.", True), ("5i, con certificado.", True), ("Sl: probado.", True),
    ("Si¿ firmado.", True), ("Se comparte una cuenta.", False), ("Sistema propio.", False),
])
def test_respuesta_afirmativa_si_del_ocr(respuesta, esperado):
    assert prv.respuesta_afirmativa(respuesta) is esperado


def test_id_pregunta_con_cifra_mal_leida():
    r = Requisito(id="Tabla 5, P-1O", texto="x", canal="tabla", columnas={"Ref.": "P-1O", "Pregunta": "¿?",
                                                                          "Respuesta": "No"})
    assert prv._id_pregunta(r) == "P-10"
    assert prv.id_ocr("P-1O") == "P-10" and prv.id_ocr("P-OS") == "P-OS"
