"""Cruces tabla ↔ requisito y verificación ↔ especificación (src/agentes/cruces.py) con datos sintéticos: sin red."""

from __future__ import annotations

from src.agentes import cruces as crz
from src.esquemas import Requisito, TipoHallazgo

ESP = "ESP-QQ-01"  # especificación inventada
INF = "INF-QQ-01"  # informe de verificación inventado
METODOS = ["Prueba técnica", "Inspección", "Revisión documental"]


def req(ident: str, texto: str, verif: str | None = "Prueba técnica", clausula: str = "IS.I.OR.215",
        doc: str = ESP) -> Requisito:
    cola = f" Tipo: Tratamiento · {clausula}" + (f" · Verif.: {verif}." if verif else ".")
    return Requisito(id=ident, texto=f"{ident} — {texto}{cola}", documento=doc, canal="prosa",
                     ubicacion=f"{ident} (§6.1)", clausula_declarada=clausula)


def fila(doc: str, tabla: str, seccion: str, clave: str, columnas: dict[str, str]) -> Requisito:
    return Requisito(id=clave, texto=" · ".join(columnas.values()), documento=doc, canal="tabla", tabla=tabla,
                     seccion=seccion, ubicacion=f"{tabla} (§{seccion}), {clave}", columnas=columnas)


def tabla(doc: str, nombre: str, seccion: str) -> Requisito:
    return Requisito(id=nombre, texto=nombre, documento=doc, canal="tabla", tabla=nombre, seccion=seccion,
                     ubicacion=f"{nombre} (§{seccion})")


def especificacion(n: int = 8) -> list[Requisito]:
    """n requisitos con métodos de catálogo (cada uno se repite al menos 3 veces)."""
    return [req(f"QQ-REQ-{i:03d}", f"El sistema deberá cumplir la medida {i}.", METODOS[i % 3]) for i in range(1, n + 1)]


def ubicaciones(hs) -> list[str]:
    return [h.ubicacion for h in hs]


# ---------------------------------------------------------------- tabla de valores ↔ requisito


def test_valor_de_la_tabla_distinto_del_requisito():
    reqs = [req("QQ-REQ-020", "Las copias deberán conservarse durante un mínimo de 18 meses.", clausula="IS.I.OR.245"),
            req("QQ-REQ-021", "Las sesiones deberán bloquearse tras 10 minutos de inactividad."),
            tabla(ESP, "Tabla 4", "3"),
            fila(ESP, "Tabla 4", "3", "«Conservación»", {"Parámetro": "Conservación", "Valor": "6 meses",
                                                          "Requisito": "QQ-REQ-020"}),
            fila(ESP, "Tabla 4", "3", "«Bloqueo»", {"Parámetro": "Bloqueo", "Valor": "10 minutos",
                                                     "Requisito": "QQ-REQ-021"})]
    hs = crz.aplicar(reqs)
    assert ubicaciones(hs) == ["Tabla 4 (§3) ↔ QQ-REQ-020"]  # los dos lados, como la clave
    h = hs[0]
    assert (h.tipo, h.clausula) == (TipoHallazgo.INCONSISTENCIA, "IS.I.OR.245")  # la del requisito citado
    assert [c.texto_literal for c in h.citas] == [
        "Valor: 6 meses", "QQ-REQ-020 — Las copias deberán conservarse durante un mínimo de 18 meses."]


def test_valor_sin_numeros_o_con_los_mismos_numeros_no_se_emite():
    reqs = [req("QQ-REQ-030", "Las respuestas deberán iniciarse en 4 horas (alta), 24 horas (media) y 72 horas (baja)."),
            req("QQ-REQ-031", "Debe realizarse una copia diaria."),
            fila(ESP, "Tabla 4", "3", "«Respuesta»", {"Parámetro": "Respuesta", "Valor": "4 h / 24 h / 72 h",
                                                       "Requisito": "QQ-REQ-030"}),
            fila(ESP, "Tabla 4", "3", "«Copias»", {"Parámetro": "Copias", "Valor": "Diaria", "Requisito": "QQ-REQ-031"})]
    assert crz.aplicar(reqs) == []


def test_numeros_no_cuentan_los_de_ids_ni_clausulas():
    assert crz.numeros("QQ-REQ-075 — corregir en 5 días · IS.I.OR.210") == {"5"}
    assert crz.numeros("TLS 1.3 o 30 / 90 / 180 días") == {"1.3", "30", "90", "180"}


# ---------------------------------------------------------------- matriz de verificación


def matriz(doc: str, filas: list[tuple[str, str]]) -> list[Requisito]:
    return [tabla(doc, "Tabla 7", "9")] + [
        fila(doc, "Tabla 7", "9", ident, {"Requisito": ident, "Método": metodo, "Resultado": "Conforme"})
        for ident, metodo in filas]


def test_matriz_del_propio_documento_sin_metodo_es_no_cumple():
    esp = especificacion()
    filas = [(r.id, crz.verif(r)) for r in esp]
    filas[1] = (filas[1][0], "N/A")
    hs = crz.aplicar(esp + matriz(ESP, filas))
    assert ubicaciones(hs) == ["Tabla 7 (§9), QQ-REQ-002"]
    assert hs[0].tipo == TipoHallazgo.NO_CUMPLE and hs[0].clausula == "IS.I.OR.215"
    assert {c.texto_literal for c in hs[0].citas} >= {"Método: N/A"}


def test_informe_que_verifica_otro_documento():
    esp = especificacion()
    filas = [(r.id, crz.verif(r)) for r in esp]
    filas[2] = (filas[2][0], "Revisión documental" if crz.verif(esp[2]) != "Revisión documental" else "Inspección")
    filas.append(("QQ-REQ-917", "Prueba técnica"))  # no existe en la especificación
    informe = [Requisito(id="§1", texto=f"Este informe verifica los requisitos definidos en {ESP}.", documento=INF,
                         canal="prosa", ubicacion="§1")] + matriz(INF, filas)
    hs = crz.aplicar(esp + informe)
    por_ubic = {h.ubicacion: h for h in hs}
    assert set(por_ubic) == {"Tabla 7 (§9), QQ-REQ-003", "Tabla 7 (§9), QQ-REQ-917"}
    assert por_ubic["Tabla 7 (§9), QQ-REQ-003"].tipo == TipoHallazgo.INCONSISTENCIA
    traza = por_ubic["Tabla 7 (§9), QQ-REQ-917"]
    assert traza.tipo == TipoHallazgo.TRAZABILIDAD and traza.clausula == crz.CLAUSULA_POR_PATRON["matriz"]
    assert any(ESP in c.texto_literal for c in traza.citas)  # la frase del informe que nombra lo verificado
    assert all(h.documento == INF and ESP in h.documentos for h in hs)


def test_metodo_que_no_es_de_catalogo_no_se_compara():
    esp = especificacion() + [req("QQ-REQ-050", "El sistema registrará los accesos.", "revisión de registros")]
    filas = [(r.id, crz.verif(r)) for r in esp[:-1]] + [("QQ-REQ-050", "Inspección")]
    assert crz.aplicar(esp + matriz(ESP, filas)) == []


def test_metodo_parecido_no_es_distinto_y_sin_verif_no_se_juzga():
    esp = especificacion() + [req("QQ-REQ-060", "El sistema cifrará las copias.", verif=None)]
    filas = [(r.id, "Prueba" if crz.verif(r) == "Prueba técnica" else crz.verif(r)) for r in esp[:-1]]
    filas.append(("QQ-REQ-060", "Inspección"))
    assert crz.aplicar(esp + matriz(ESP, filas)) == []  # 'Prueba' ~ 'Prueba técnica'; sin Verif. no hay referencia


def test_id_con_otra_forma_no_es_trazabilidad_incorrecta():
    esp = especificacion()
    filas = [(r.id, crz.verif(r)) for r in esp] + [("OTRO-XY-001", "Inspección")]
    assert crz.aplicar(esp + matriz(ESP, filas)) == []


# ---------------------------------------------------------------- cobertura


def test_informe_que_deja_fuera_requisitos_es_cobertura_faltante():
    esp = especificacion(10)
    filas = [(r.id, crz.verif(r)) for r in esp if r.id not in {"QQ-REQ-004", "QQ-REQ-009"}]
    informe = [Requisito(id="§1", texto=f"Cada requisito de {ESP} se ha verificado.", documento=INF, canal="prosa",
                         ubicacion="§1")] + matriz(INF, filas)
    hs = crz.aplicar(esp + informe)
    assert ubicaciones(hs) == ["Tabla 7 (§9), documento completo"]
    h = hs[0]
    assert h.tipo == TipoHallazgo.COBERTURA and h.clausula == crz.CLAUSULA_POR_PATRON["cobertura"]
    assert "QQ-REQ-004, QQ-REQ-009" in h.justificacion and "8 de los 10" in h.justificacion
    assert h.citas[0].texto_literal == f"Cada requisito de {ESP} se ha verificado."


def test_informe_parcial_no_es_cobertura_faltante_ni_la_matriz_propia():
    esp = especificacion(10)
    parcial = matriz(INF, [(r.id, crz.verif(r)) for r in esp[:6]])  # 60 %: no pretende cubrirlo todo
    assert crz.aplicar(esp + parcial) == []
    propia = matriz(ESP, [(r.id, crz.verif(r)) for r in esp[:9]])  # la matriz del propio documento no cuenta
    assert crz.aplicar(esp + propia) == []


# ---------------------------------------------------------------- salida


def test_salida_ordenada_sin_duplicados_y_nodo():
    esp = especificacion()
    filas = [(r.id, "N/A") for r in esp[:2]] + [(r.id, crz.verif(r)) for r in esp[2:]]
    reqs = esp + matriz(ESP, filas) + matriz(ESP, filas[:1])  # la primera fila, repetida
    hs = crz.aplicar(reqs)
    assert ubicaciones(hs) == ["Tabla 7 (§9), QQ-REQ-001", "Tabla 7 (§9), QQ-REQ-002"]
    assert [h.id for h in hs] == ["CRZ-001", "CRZ-002"] and all(len(h.citas) == 2 for h in hs)
    assert crz.nodo({"hallazgos": hs, "requisitos": reqs})["hallazgos"] == hs


def test_id_citado_con_cifra_mal_leida_por_el_ocr():
    r = Requisito(id="Tabla 3, x", texto="x", canal="tabla", columnas={"Requisito": "IAM-SEC-O51", "Método": "Prueba"})
    assert crz._id_citado(r) == "IAM-SEC-051"
    assert crz.id_ocr("LOG-INC-2025-S2") == "LOG-INC-2025-S2" and crz.id_ocr("C2L-SEC-0l5") == "C2L-SEC-015"
