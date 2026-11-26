"""Vocabulario de «optativo» de la regla `recomendacion` (issue-17). Sin red."""

from src.agentes import reglas
from src.esquemas import Parametro, Requisito, TipoHallazgo

DOC = "PR-TEST-001"
OPCIONAL = "Esta actividad es opcional y se realiza cuando la disponibilidad de recursos lo permite. El RSI revisa el inventario."


def prosa(seccion: str, texto: str, id_: str | None = None) -> Requisito:
    return Requisito(id=id_ or f"§{seccion}", texto=texto, seccion=seccion, documento=DOC,
                     ubicacion=f"{id_} (§{seccion})" if id_ else f"§{seccion}", canal="prosa")


def test_apartado_opcional_sin_id_da_no_cumple_con_cita_literal():
    out = reglas.recomendacion([prosa("7", "Desarrollo"), prosa("7.9", OPCIONAL)])
    assert [(h.ubicacion, h.tipo, h.clausula, h.origen) for h in out] == [
        ("§7.9", TipoHallazgo.NO_CUMPLE, "IS.I.OR.210", "regla")]
    assert out[0].citas[0].texto_literal in OPCIONAL


def test_cada_patron_dispara_solo():
    for texto in ("La copia se verifica cuando la carga de trabajo lo permita.",
                  "Se revisan los registros en la medida de lo posible.",
                  "Los accesos se revisan si es posible cada trimestre.",
                  "La revisión de cuentas es optativa."):
        assert reglas.recomendacion([prosa("7.2", texto)]), texto


def test_cuando_lo_permita_solo_si_habla_de_recursos():
    for texto in ("El acceso se concede solo si el propietario lo permite.",
                  "Se instala cuando el fabricante lo permite.",
                  "El cambio se aplica únicamente si los recursos lo permiten.",
                  "La copia se repite siempre que el tiempo lo permita."):
        assert reglas.recomendacion([prosa("7.2", texto)]) == [], texto
    for texto in ("Se revisa si el presupuesto lo permite.", "Se forma al equipo cuando el personal lo permita."):
        assert reglas.recomendacion([prosa("7.2", texto)]), texto


def test_clausula_de_lo_optativo_por_tema_si_no_declara():
    from src.esquemas import Documento
    docs = [Documento(codigo=DOC, titulo="Procedimiento de gestión de cambios")]
    assert reglas.recomendacion([prosa("7.4", OPCIONAL)], [], docs)[0].clausula == "IS.I.OR.255"
    # La frase manda sobre el título del documento; sin ningún tema, .210.
    texto = "La formación de refuerzo es opcional."
    assert reglas.recomendacion([prosa("7.4", texto)], [], docs)[0].clausula == "IS.I.OR.240"
    assert reglas.recomendacion([prosa("7.4", OPCIONAL)], [], [Documento(codigo=DOC, titulo="Procedimiento")])[0].clausula == "IS.I.OR.210"


def test_la_recomendacion_no_cambia_de_clausula():
    r = prosa("6.5", "XX-SEC-030 — El sistema debería cifrar los registros de auditoría.", "XX-SEC-030")
    assert reglas.recomendacion([r])[0].clausula == "IS.I.OR.210"  # `_punto` sin declarada: .210 como antes


def test_misma_logica_de_clausula_que_la_recomendacion():
    r = prosa("6.5", "XX-SEC-031 — El sistema registrará, cuando sea posible, los accesos.", "XX-SEC-031")
    r.clausula_declarada = "IS.I.OR.245"
    assert reglas.recomendacion([r])[0].clausula == "IS.I.OR.245"


def test_una_sola_fila_por_requisito_si_es_recomendacion_y_optativo():
    r = prosa("6.5", "XX-SEC-028 — El sistema debería registrar, en la medida de lo posible, los accesos.", "XX-SEC-028")
    out = reglas.recomendacion([r])
    assert len(out) == 1 and "recomendación («debería»)" in out[0].justificacion


def test_no_dispara_en_definiciones_alcance_notas_ni_ejemplos():
    reqs = [
        prosa("4", "Definiciones"), prosa("4.1", "Campo opcional: el que puede quedar vacío en el registro."),
        prosa("2", "Alcance"), prosa("2.1", "Las auditorías opcionales de proveedores no críticos quedan fuera."),
        prosa("7.3", "Nota: el campo de observaciones es opcional."),
        prosa("7.4", "Ejemplo: un informe opcional de tendencias."),
    ]
    assert reglas.recomendacion(reqs) == []


def test_no_dispara_con_la_frase_negada():
    for texto in ("Esta actividad no es opcional.", "La revisión en ningún caso será opcional.",
                  "Nunca es opcional registrar el uso de claves de firma."):
        assert reglas.recomendacion([prosa("7.1", texto)]) == [], texto


def test_no_dispara_si_el_estandar_lo_deja_como_opcional():
    texto = "La verificación del inventario de claves es opcional."
    permite = Parametro(clave="verificacion_inventario_claves", valor=12, unidad="meses",
                        texto="La verificación del inventario de claves es opcional (valor de prueba).",
                        fuente="STD-SEC-001 (ficticio, test) §3", clausula="IS.I.OR.210")
    assert reglas.recomendacion([prosa("7.9", texto)], [permite]) == []
    otro = Parametro(clave="rotacion_claves", valor=12, unidad="meses", texto="Las claves se rotan cada 12 meses.",
                     fuente="STD-SEC-001 (ficticio, test) §3", clausula="IS.I.OR.210")
    assert reglas.recomendacion([prosa("7.9", texto)], [otro])


def test_las_filas_de_tabla_no_cambian():
    fila = Requisito(id="Auditoría (opcional)", texto="N.º: 9 · Actividad: Auditoría (opcional)", documento=DOC,
                     seccion="7", ubicacion="Tabla 4 (§7), «Auditoría (opcional)»", canal="tabla", tabla="Tabla 4",
                     columnas={"N.º": "9", "Actividad": "Auditoría (opcional)"})
    assert reglas.recomendacion([fila]) == []
