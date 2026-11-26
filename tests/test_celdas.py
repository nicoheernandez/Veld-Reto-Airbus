"""Celdas dudosas del OCR (issue-16): detector, confianza por celda, helper `valor_fiable` y efecto en reglas,
cruces y proveedores. Sin red: filas sintéticas y una respuesta de Document Intelligence mínima."""

from src.agentes import celdas, reglas
from src.agentes.comun import apartar_celdas_dudosas, celda_dudosa_citada, valor_fiable
from src.agentes.extractor import confianza_celdas_ocr
from src.esquemas import Cita, Documento, Hallazgo, Parametro, Requisito, TipoClausula, TipoHallazgo, Veredicto

CAB = ["ID", "Detección", "Corrección", "Cambio", "Verificada", "Puntuación"]


def _tabla(n=8):
    return [[f"VUL-2026-{i:03d}", f"2026-0{1 + i % 8}-1{i % 9}", f"2026-0{2 + i % 7}-2{i % 9}", f"RFC-2026-{100 + i}",
             "Sí" if i % 3 else "No", str(80 + i)] for i in range(1, n + 1)]


def _marca(valor, columna, n=8, conf=None, anio=2026):
    filas = _tabla(n)
    j = CAB.index(columna)
    filas[0][j] = valor
    return celdas.marcar_tabla(CAB, filas, (lambda t: conf) if conf is not None else None, anio)[0].get(columna)


# ---------------------------------------------------------------- detector


def test_tabla_bien_leida_no_marca_nada():
    assert all(m == {} for m in celdas.marcar_tabla(CAB, _tabla(), lambda t: 0.1, 2026))


def test_sello_en_la_celda():
    assert _marca("2026-04-30 RECIBIDO", "Corrección") == "sello en la celda"
    assert _marca("RECIBIDO RFC-2026-206 RFC-2026-180", "Cambio") == "sello en la celda"


def test_recibido_en_minusculas_no_es_sello():
    assert not celdas.tiene_sello("Recibido por el proveedor")


def test_celda_vacia_en_fila_con_sello():
    filas = _tabla()
    filas[0][CAB.index("Detección")] = "2026-01-30 RECIBIDO"
    filas[0][CAB.index("Corrección")] = ""
    m = celdas.marcar_tabla(CAB, filas)[0]
    assert m["Corrección"] == "celda vacía en una fila con sello"


def test_celda_vacia_sin_sello_no_se_marca():
    """Una celda vacía sin más es un posible defecto real («celda vacía»): no se toca."""
    assert _marca("", "Corrección") is None


def test_fechas_mal_formadas():
    for v in ["2026883-24", "2026-04:02", "026-05-28", "2026 02 1", "2021-06-1"]:
        assert _marca(v, "Corrección") == "fecha mal formada", v


def test_varias_fechas_en_una_celda():
    assert _marca("2026-05-06 2026-06-26", "Corrección") == "varias fechas en una celda"


def test_mes_imposible():
    assert _marca("2025-13-01", "Corrección") == "fecha imposible de leer (mes o día)"


def test_anio_fuera_de_rango_y_posterior_al_documento():
    assert _marca("2006-04-21", "Detección") == "año fuera de rango"
    assert _marca("2076-03-31", "Corrección") == "año posterior al documento"


def test_fecha_bien_formada_del_mismo_rango_no_se_marca():
    """Un plazo incumplido real (fecha válida, mismo año) no se marca nunca."""
    assert _marca("2026-12-30", "Corrección", anio=2026) is None
    assert _marca("2025-03-01", "Detección") is None


def test_codigos():
    assert _marca("RRE-2026-007", "Cambio").startswith("prefijo distinto")
    assert _marca("RFC-2026-05", "Cambio") == "código con otra forma que la columna"
    assert _marca("RFC-2006-190", "Cambio", n=12).startswith("tramo distinto")
    assert _marca("2026-196", "Cambio") == "código mal formado"
    assert _marca("RFC-2026-206 RFC-2026-180", "Cambio") == "varios códigos en una celda"


def test_codigo_inexistente_con_la_forma_de_la_columna_no_se_marca():
    """«RFC-2026-999» (un cambio que no existe: defecto real) tiene la forma de la columna."""
    assert _marca("RFC-2026-999", "Cambio") is None
    assert _marca("—", "Cambio") is None


def test_variante_de_vocabulario():
    assert _marca("Sf", "Verificada", n=12) == "variante de vocabulario"
    assert _marca("No", "Verificada", n=12) is None


def test_numero_atipico_solo_con_confianza_baja():
    assert _marca("8", "Puntuación", conf=0.3) == "número atípico con confianza baja"
    assert _marca("8", "Puntuación", conf=0.99) is None  # DI lo lee seguro: no basta la forma
    assert _marca("8", "Puntuación") is None  # sin confianza (texto nativo): nunca
    assert _marca("45", "Puntuación", conf=0.1) is None  # puntuación baja real: mismas cifras


def test_columna_corta_no_tiene_forma_dominante():
    filas = [["A-1", "RRE-2026-007"], ["A-2", "RFC-2026-001"], ["A-3", "RFC-2026-002"]]
    assert all(m == {} for m in celdas.marcar_tabla(["ID", "Cambio"], filas))


def test_la_primera_columna_no_se_marca():
    filas = _tabla()
    filas[0][0] = "VUL-2O26-001 RECIBIDO"
    assert "ID" not in celdas.marcar_tabla(CAB, filas)[0]


# ---------------------------------------------------------------- confianza por celda (respuesta de DI)


def test_confianza_celdas_ocr_es_la_minima_de_sus_palabras():
    contenido = "RFC-2026-007 Sí Sí"
    res = {
        "content": contenido,
        "pages": [{"pageNumber": 1, "words": [
            {"content": "RFC-2026-007", "span": {"offset": 0, "length": 12}, "confidence": 0.4},
            {"content": "Sí", "span": {"offset": 13, "length": 2}, "confidence": 0.3},
            {"content": "Sí", "span": {"offset": 16, "length": 2}, "confidence": 0.9},
        ]}],
        "tables": [{"cells": [
            {"rowIndex": 1, "columnIndex": 0, "content": "RFC-2026-007", "spans": [{"offset": 0, "length": 12}]},
            {"rowIndex": 1, "columnIndex": 1, "content": "Sí", "spans": [{"offset": 13, "length": 2}]},
            {"rowIndex": 2, "columnIndex": 1, "content": "Sí", "spans": [{"offset": 16, "length": 2}]},
        ]}],
    }
    conf = confianza_celdas_ocr(res)
    assert conf[celdas.clave_confianza("RFC-2026-007")] == 0.4
    assert conf[celdas.clave_confianza("Sí")] == 0.9  # el mismo texto en dos celdas: la más alta


def test_clave_confianza_no_depende_de_guiones_ni_espacios():
    assert celdas.clave_confianza("P. 01") == celdas.clave_confianza("P-01")


# ---------------------------------------------------------------- valor_fiable y la red de seguridad


def _fila(columnas, dudosas=None, id_="VUL-2026-014", doc="REG-VUL-DEMO"):
    return Requisito(id=id_, documento=doc, canal="tabla", tabla="Tabla 1", ubicacion=f"Tabla 1, {id_}",
                     texto=" · ".join(f"{k}: {v}" for k, v in columnas.items()), columnas=columnas,
                     celdas_dudosas=dudosas or {})


def test_valor_fiable():
    r = _fila({"Corrección": "2026883-24", "Detección": "2026-01-14"}, {"Corrección": "fecha mal formada"})
    assert valor_fiable(r, "Corrección") is None
    assert valor_fiable(r, "Detección") == "2026-01-14"
    assert valor_fiable(r, "No existe") is None


def test_campo_opcional_por_defecto_vacio():
    assert Requisito(id="X", texto="x").celdas_dudosas == {}


def _hallazgo(r, literal, justificacion="j"):
    return Hallazgo(id="R-1", tipo=TipoHallazgo.NO_CUMPLE, requisito_ids=[r.id], veredicto=Veredicto.NO_CUMPLE,
                    justificacion=justificacion, confianza=0.9, documento=r.documento, ubicacion=r.ubicacion,
                    citas=[Cita(clausula_id=f"{r.documento} {r.id}", texto_literal=literal,
                                tipo=TipoClausula.DOCUMENTO)], origen="regla", traza=["regla x"])


def test_hallazgo_que_cita_una_celda_dudosa_pasa_a_revision():
    r = _fila({"Cambio": "RRE-2026-007"}, {"Cambio": "prefijo distinto"})
    h = apartar_celdas_dudosas([_hallazgo(r, "Cambio: RRE-2026-007")], [r])[0]
    assert h.veredicto == Veredicto.REVISAR
    assert "celda dudosa del OCR" in h.traza[-1]


def test_hallazgo_que_no_se_apoya_en_la_celda_dudosa_sigue():
    r = _fila({"Cambio": "RRE-2026-007", "Verificada": "No"}, {"Cambio": "prefijo distinto"})
    h = apartar_celdas_dudosas([_hallazgo(r, "Verificada: No")], [r])[0]
    assert h.veredicto == Veredicto.NO_CUMPLE


def test_celda_dudosa_del_registro_cruzado():
    otra = _fila({"Alta de la cuenta": "2021-06-1"}, {"Alta de la cuenta": "fecha mal formada"},
                 id_="u1201", doc="REG-ACC-DEMO")
    r = _fila({"Formación inicial": "2021-06-08"}, id_="E-1201", doc="REG-FOR-DEMO")
    h = _hallazgo(r, "Formación inicial: 2021-06-08",
                  "REG-ACC-DEMO registra el alta de su cuenta el 2021-06-1 (Alta de la cuenta)")
    assert celda_dudosa_citada(h, [otra, r]).startswith("REG-ACC-DEMO u1201")


def test_sin_celdas_dudosas_no_cambia_nada():
    r = _fila({"Cambio": "RFC-2026-999"})
    hs = [_hallazgo(r, "Cambio: RFC-2026-999")]
    assert apartar_celdas_dudosas(hs, [r]) is hs


# ---------------------------------------------------------------- reglas que leen con valor_fiable

PARAM_CRITICA = Parametro(
    clave="correccion_vulnerabilidades_criticas", valor=15, unidad="dias",
    texto="La corrección de una vulnerabilidad de severidad crítica tiene un plazo de prueba de 15 días.",
    fuente="STD (test) §7", clausula="IS.I.OR.210", comparacion="max",
)
DOCS = [Documento(codigo="REG-VUL-DEMO", fecha="2026-09-30")]


def test_plazo_no_toma_una_fecha_ilegible_por_abierta():
    """'2026883-24' no es fecha ni tiene letras: sin la marca, `plazo` la tomaba por «sigue abierta»."""
    cols = {"ID": "VUL-2026-014", "Severidad": "Crítica", "Detección": "2026-01-14", "Corrección": "2026883-24"}
    sin_marca = _fila(cols)
    con_marca = _fila(cols, {"Corrección": "fecha mal formada"})
    assert len(reglas.plazo_registro([sin_marca], [PARAM_CRITICA], DOCS)) == 1
    assert reglas.plazo_registro([con_marca], [PARAM_CRITICA], DOCS) == []


def test_cruce_personal_cuentas_no_da_por_activa_una_revocacion_dudosa():
    per = Requisito(id="E-1140", documento="REG-PER-DEMO", canal="tabla", texto="t",
                    columnas={"Empleado": "E-1140", "Nombre": "A. B.", "Baja o cambio de función": "2026-08-01 18:55"})
    cols = {"Cuenta": "u1140", "Empleado": "E-1140", "Revocación": "RECIBIDO — 3:55", "Estado": "Revocada"}
    assert len(reglas.cruce_personal_cuentas([per, _fila(cols, id_="u1140")])) == 1
    marcada = _fila(cols, {"Revocación": "sello en la celda"}, id_="u1140")
    assert reglas.cruce_personal_cuentas([per, marcada]) == []


def test_sello_al_final_de_un_texto_libre_no_hace_dudosa_la_celda():
    cab = ["Ref.", "Respuesta"]
    filas = [[f"P-{i:02d}", f"Sí; respuesta número {i} con su detalle."] for i in range(1, 9)]
    filas[0][1] = "Habitualmente si op urgencias se usa una conexión por el RECIBIDO"
    filas[1][1] = "RECIBIDO traves de la RMG."
    marcas = celdas.marcar_tabla(cab, filas)
    assert marcas[0] == {} and marcas[1] == {"Respuesta": "sello en la celda"}


def test_un_fragmento_de_codigo_no_casa_dentro_de_otro():
    otra = _fila({"Requisito": "C2L-SEC-"}, {"Requisito": "código mal formado"}, id_="F-1", doc="SRS-DEMO")
    r = _fila({"ID": "C2L-SEC-087"}, id_="C2L-SEC-087", doc="IVS-DEMO")
    h = _hallazgo(r, "ID: C2L-SEC-087", "Se verifica C2L-SEC-087, que no existe en SRS-DEMO")
    assert celda_dudosa_citada(h, [otra]) is None


def test_celda_vacia_en_una_fila_mal_leida():
    filas = _tabla()
    filas[0][CAB.index("Cambio")] = "RFC-2026-05"
    filas[0][CAB.index("Corrección")] = ""
    m = celdas.marcar_tabla(CAB, filas)[0]
    assert m["Corrección"] == "celda vacía en una fila mal leída"
