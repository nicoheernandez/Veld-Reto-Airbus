"""Revisión humana y panel (app.py) · puesto 5. Con AppTest, sin navegador y sin tocar salidas/."""

import csv
import functools
import json
from datetime import datetime

import pytest
from streamlit.testing.v1 import AppTest

from src import config
from src.esquemas import Cita, Documento, Hallazgo, InformeAuditoria, Requisito, SaludDocumento
from src.informe import SIN_FAMILIA, a_filas, familias, generar, indexar, leer_documentos, validar_csv
from src.informe.html import fragmentos, resaltar
from src.informe.revision import aplicar, clave, decidir, guardar, leer, valores

ENTREGA = ":material/send: Entrega"
DOCUMENTOS = ":material/description: Documentos"


def _h(**kw):
    base = dict(id="H", tipo="No cumple", requisito_ids=["R-1"], veredicto="No cumple", justificacion="j", confianza=0.9,
                documento="DOC-A", citas=[Cita(clausula_id="IS.I.OR.210", texto_literal="x", verificada=True)])
    return Hallazgo(**{**base, **kw})


REQ = [Requisito(id="R-1", texto="t", documento="DOC-A", ubicacion="R-1 (§6.4)"),
       Requisito(id="R-2", texto="t", documento="DOC-A", ubicacion="R-2 (§6.5)")]
INDICE = indexar(REQ)


# ---------------------------------------------------------------- Clave estable y decisiones


def test_la_clave_no_depende_del_id_ni_de_la_tipografia():
    k = clave(_h(id="H-001"), INDICE)
    assert k == "DOC-A | R-1 (§6.4) | NO CUMPLE"  # la ubicación sale del requisito si el hallazgo no la dice
    assert k == clave(_h(id="H-777", ubicacion=" r–1 (§ 6.4). "), INDICE)
    assert len({k, clave(_h(tipo="Inconsistencia"), INDICE), clave(_h(requisito_ids=["R-2"]), INDICE),
                clave(_h(documento="DOC-B"), INDICE)}) == 4


def test_aprobar_un_cumple_no_aprueba_el_no_cumple_de_la_misma_ubicacion():
    assert clave(_h(veredicto="Cumple"), INDICE) != clave(_h(), INDICE)
    assert clave(_h(veredicto="Requiere revisión"), INDICE) == clave(_h(), INDICE)


def test_guardar_y_leer_quien_cuando_y_comentario(tmp_path):
    guardar(tmp_path, "A", decidir(_h(), INDICE, "aprobado", " Ana ", " visto "))
    guardar(tmp_path, "B", decidir(_h(requisito_ids=["R-2"]), INDICE, "rechazado", "Luis"))
    d = leer(tmp_path)
    assert (d["A"].estado, d["A"].revisor, d["A"].comentario, d["A"].ubicacion) == ("aprobado", "Ana", "visto", "R-1 (§6.4)")
    assert (d["B"].estado, d["B"].revisor, d["B"].comentario) == ("rechazado", "Luis", None)
    assert datetime.fromisoformat(d["A"].fecha).tzinfo is not None
    # sin temporales ni cerrojos; el registro encadenado va aparte (issue-401)
    assert sorted(f.name for f in tmp_path.iterdir()) == ["revision.json", "revision_registro.jsonl"]


def test_sin_archivo_no_hay_decisiones_y_el_formato_antiguo_se_ignora(tmp_path):
    assert leer(tmp_path) == {}
    (tmp_path / "revision.json").write_text('{"H-001": "aprobado"}', encoding="utf-8")
    assert leer(tmp_path) == {}


@pytest.mark.parametrize("roto", ["{", "[]", '{"A": {"estado": "aprobado"}}', '{"A": 1}'])
def test_un_revision_json_roto_no_se_sobrescribe(tmp_path, roto):
    (tmp_path / "revision.json").write_text(roto, encoding="utf-8")
    with pytest.raises(ValueError, match="revision.json no es válido"):
        guardar(tmp_path, "A", decidir(_h(), INDICE, "aprobado", "Ana"))
    assert (tmp_path / "revision.json").read_text(encoding="utf-8") == roto


def test_aprobar_con_cambios_es_corregido_y_solo_guarda_lo_que_cambia():
    campos = valores(_h(), INDICE)
    assert decidir(_h(), INDICE, "aprobado", "Ana", campos=campos).estado == "aprobado"
    d = decidir(_h(), INDICE, "aprobado", "Ana", campos={**campos, "clausula": " IS.I.OR.245 ", "justificacion": "  "})
    assert d.estado == "corregido" and d.correccion.model_dump(exclude_none=True) == {"clausula": "IS.I.OR.245"}
    d = decidir(_h(), INDICE, "rechazado", "Ana", campos={**campos, "clausula": "IS.I.OR.245"})
    assert d.estado == "rechazado" and d.correccion.clausula is None


@pytest.mark.parametrize("campos, motivo", [
    ({"clausula": "210"}, "IS.I.OR.2xx"),
    ({"clausula": "IS.I.OR.205/.210"}, "IS.I.OR.2xx"),
    ({"veredicto": "No cumple"}, "Sin ninguna cita"),
])
def test_una_correccion_que_rompe_el_csv_o_no_tiene_evidencia_no_se_guarda(campos, motivo):
    sin_citas = _h(veredicto="Requiere revisión", citas=[], clausula="IS.I.OR.210")
    with pytest.raises(ValueError, match=motivo):
        decidir(sin_citas, INDICE, "aprobado", "Ana", campos={**valores(sin_citas, INDICE), **campos})


def test_sin_nombre_de_revisor_no_hay_decision():
    with pytest.raises(ValueError, match="revisor"):
        decidir(_h(), INDICE, "aprobado", "  ")


def test_aplicar_no_toca_el_original_y_deja_quien_y_cuando_en_la_traza():
    h = _h()
    d = decidir(h, INDICE, "aprobado", "Ana", "ojo", {**valores(h, INDICE), "ubicacion": "Tabla 2, R-1", "clausula": "—"})
    nuevo = aplicar(h, d)
    assert (h.revision_humana, h.ubicacion, h.traza) == ("pendiente", None, [])
    assert (nuevo.revision_humana, nuevo.comentario_revisor) == ("corregido", "ojo")
    assert nuevo.traza == [f"revisión humana: corregido por Ana ({d.fecha}), corrige ubicacion, clausula"]
    fila, = a_filas([nuevo], REQ)
    assert (fila.ubicacion, fila.clausula) == ("Tabla 2, R-1", "—")
    assert aplicar(h, None) is h


def test_un_dudoso_pasa_al_csv_si_el_revisor_lo_convierte_en_no_cumple():
    dudoso = _h(veredicto="Requiere revisión")
    d = decidir(dudoso, INDICE, "aprobado", "Ana", campos={**valores(dudoso, INDICE), "veredicto": "No cumple", "tipo": "Inconsistencia"})
    assert [f.tipo.value for f in a_filas([aplicar(dudoso, d)], REQ)] == ["Inconsistencia"]
    assert a_filas([aplicar(dudoso, decidir(dudoso, INDICE, "aprobado", "Ana"))], REQ) == []  # aprobado tal cual: sigue dudoso
    ya_sin_citas = _h(veredicto="Requiere revisión", citas=[])
    assert a_filas([aplicar(ya_sin_citas, d)], REQ) == []  # otra ejecución lo trae sin evidencia


def test_solo_lo_aprobado():
    hs = [_h(id="H-1", revision_humana="aprobado"), _h(id="H-2", requisito_ids=["R-2"])]
    assert len(a_filas(hs, REQ)) == 2
    assert [f.ubicacion for f in a_filas(hs, REQ, solo_aprobado=True)] == ["R-1 (§6.4)"]
    corregido = _h(id="H-2", requisito_ids=["R-2"], revision_humana="corregido")
    assert len(a_filas([hs[0], corregido], REQ, solo_aprobado=True)) == 2


def test_de_los_que_senalan_lo_mismo_gana_el_que_aprobo_el_revisor():
    hs = [_h(id="H-1", confianza=0.95, justificacion="máquina"),
          _h(id="H-2", tipo="Inconsistencia", confianza=0.6, justificacion="humano", revision_humana="aprobado")]
    assert [f.justificacion for f in a_filas(hs, REQ)] == ["humano"]


# ---------------------------------------------------------------- Texto resaltado y familias


@pytest.mark.parametrize("texto, fragmento, esperado", [
    ("revocar en 30 días", "30 días", "revocar en <mark>30 días</mark>"),
    ("en 30\n  días", "30 DÍAS", "en <mark>30\n  días</mark>"),
    ("en 130 días o 30 díasx", "30 días", "en 130 días o 30 díasx"),
    ("IS–I “uno”", 'is-i "uno"', "<mark>IS–I “uno”</mark>"),
    ("Cuenta: u1005 · Alta: hoy · Plazo: 30 días", "u1005 · 30 días",
     "Cuenta: <mark>u1005</mark> · Alta: hoy · Plazo: <mark>30 días</mark>"),
    ("a <b> & c", "<b>", "a <mark>&lt;b&gt;</mark> &amp; c"),
    ("sin nada", "otra cosa", "sin nada"),
    ("1 de 1", "1", "1 de 1"),
])
def test_resaltar(texto, fragmento, esperado):
    assert resaltar(texto, [fragmento]) == esperado


def test_resaltar_fragmentos_que_se_pisan_o_se_repiten():
    assert resaltar("uno dos tres", ["uno dos", "dos tres", "uno dos", ""]) == "<mark>uno dos</mark><mark> tres</mark>"


def test_se_resaltan_el_texto_que_incumple_y_las_citas_del_documento():
    h = _h(texto_resaltado="30 días", citas=[Cita(clausula_id="IS.I.OR.210", texto_literal="norma"),
                                             Cita(clausula_id="DOC-A R-1", texto_literal="cita", tipo="documento")])
    assert fragmentos(h) == ["30 días", "cita"]


def test_las_cabeceras_van_a_un_archivo_aparte_y_dan_la_familia(tmp_path):
    docs = [Documento(codigo="A", familia="01_especificaciones"), Documento(codigo="B", ruta="datos/corpus/05_registros/b.pdf"),
            Documento(codigo="C"), Documento(codigo="A", familia="otra")]
    assert leer_documentos(tmp_path) == []
    generar({"salida": str(tmp_path), "requisitos": REQ, "hallazgos": [], "documentos_info": docs})
    assert leer_documentos(tmp_path) == docs
    assert "familia" not in (tmp_path / "informe.json").read_text(encoding="utf-8")
    assert familias(docs) == {"A": "01_especificaciones", "B": "05_registros", "C": SIN_FAMILIA}


# ---------------------------------------------------------------- Panel

REQUISITOS = [
    Requisito(id="§3", texto="Se revoca en 30 días [ver *nota*] <b>", documento="DOC-A", ubicacion="§3 (A)", pagina=4),
    Requisito(id="§3", texto="Texto de B", documento="DOC-B", ubicacion="§3 (B)"),
    Requisito(id="u1005", texto="Cuenta: u1005 · Plazo: 45 días", documento="DOC-B", ubicacion="Tabla 1, u1005", canal="tabla"),
]
HALLAZGOS = [
    _h(id="H-1", requisito_ids=["§3"], texto_resaltado="30 días", justificacion="30 días > 24 horas"),
    _h(id="H-2", requisito_ids=["§3"], documento="DOC-B", tipo="Inconsistencia", confianza=0.8, documentos=["DOC-A"],
       citas=[Cita(clausula_id="STD-SEC-001 §4.2", texto_literal="24 horas", tipo="estandar")]),
    _h(id="H-3", requisito_ids=["u1005"], documento="DOC-B", clausula="IS.I.OR.245",
       citas=[Cita(clausula_id="DOC-B Tabla 1, u1005", texto_literal="u1005 · 45 días", tipo="documento", verificada=True)]),
    _h(id="H-4", requisito_ids=["u1005"], documento="DOC-B", veredicto="Requiere revisión", tipo="No verificable", citas=[]),
    _h(id="H-5", requisito_ids=["§3"], documento="DOC-B", veredicto="Cumple"),
]
FAMILIAS = [Documento(codigo="DOC-A", familia="01_especificaciones"), Documento(codigo="DOC-B", familia="05_registros")]


@pytest.fixture
def salidas(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SALIDAS", tmp_path)
    return tmp_path


def escribir(carpeta, hallazgos=HALLAZGOS, requisitos=REQUISITOS):
    generar({"salida": str(carpeta), "requisitos": requisitos, "hallazgos": hallazgos, "documentos_info": FAMILIAS,
             "clausulas_sin_cubrir": ["IS.I.OR.255"]})


@pytest.fixture
def panel(salidas):
    escribir(salidas)
    return abrir()


@pytest.fixture(scope="module", autouse=True)
def componentes_una_vez():
    """Cada AppTest nueva busca componentes en todos los paquetes instalados (más que lo que tarda el panel) y siempre
    encuentra lo mismo: se busca una vez por módulo. Cada test sigue con su AppTest y su sesión limpia."""
    escaner = pytest.importorskip("streamlit.components.v2.manifest_scanner")
    original = getattr(escaner, "scan_component_manifests", None)
    if original is None:  # otra versión de Streamlit: los tests valen igual, solo más lentos
        yield
        return
    escaner.scan_component_manifests = functools.cache(original)
    try:
        yield
    finally:
        escaner.scan_component_manifests = original


def abrir(**estado):
    at = AppTest.from_file(str(config.RAIZ / "app.py"), default_timeout=60)
    for k, v in estado.items():
        at.session_state[k] = v
    at.run()
    assert not at.exception, at.exception
    return at


def run(que):
    """Ejecuta el panel (o el widget que se acaba de tocar) y comprueba que no ha fallado."""
    at = que.run()
    assert not at.exception, at.exception
    return at


def ids(at):
    """Ubicación y veredicto de las filas de la tabla."""
    return [tuple(f) for f in at.dataframe(key="tabla").value[["ubicacion", "veredicto"]].itertuples(index=False)]


def metrica(at, nombre):
    return next(m.value for m in at.metric if m.label == nombre)


def html(at):
    return " ".join(h.value for h in at.html)


def ir_a(at, ubicacion, veredicto="No cumple"):
    """Avanza hasta el hallazgo con el botón «Siguiente», como haría el revisor."""
    for _ in ids(at):
        posicion = at.session_state["tabla"]["selection"]["rows"][0]
        if ids(at)[posicion] == (ubicacion, veredicto):
            return run(at)
        run(at.button(key="siguiente").click())
    raise AssertionError(f"No está {ubicacion}")


def decidir_en_panel(at, estado, revisor="Ana Prueba", **campos):
    run(at.text_input(key="revisor").set_value(revisor))
    n = at.session_state["actual"]
    for campo, valor in campos.items():
        elementos = {"comentario": at.text_area, "justificacion": at.text_area, "veredicto": at.selectbox, "tipo": at.selectbox}
        elementos.get(campo, at.text_input)(key=f"{campo}-{n}").set_value(valor)
    return run(at.button(key=f"{estado}-{n}").click())


def entrega(at, modo=None):
    at.session_state["pestana"] = ENTREGA
    run(at)
    if modo:
        run(at.segmented_control(key="modo").set_value(modo))
    return at


def ubicaciones(carpeta):
    with open(carpeta / "respuestas.csv", encoding="utf-8", newline="") as f:
        return {fila["ubicacion"] for fila in csv.DictReader(f)}


def test_totales_y_tabla_sin_los_que_cumplen(panel):
    assert [metrica(panel, m) for m in ("No cumple", "Requiere revisión", "Cumple", "Cláusulas sin cubrir", "Revisados")] == [
        "3", "1", "1", "1", "0 de 4"]
    assert ids(panel) == [("§3 (A)", "No cumple"), ("§3 (B)", "No cumple"), ("Tabla 1, u1005", "No cumple"),
                          ("Tabla 1, u1005", "Requiere revisión")]


@pytest.mark.parametrize("filtro, valor, esperado", [
    ("f_familia", ["05_registros"], {"§3 (B)", "Tabla 1, u1005"}),
    ("f_documento", ["DOC-A"], {"§3 (A)"}),
    ("f_tipo", ["Inconsistencia", "No verificable"], {"§3 (B)", "Tabla 1, u1005"}),
    ("f_canal", ["tabla"], {"Tabla 1, u1005"}),
    ("f_canal", ["cruzado"], {"§3 (B)"}),
    ("f_regla", ["IS.I.OR.245"], {"Tabla 1, u1005"}),
    ("f_regla", ["STD-SEC-001 §4.2"], {"§3 (B)"}),
    ("f_revision", ["aprobado"], set()),
])
def test_filtros(panel, filtro, valor, esperado):
    tipo = panel.multiselect if filtro in ("f_familia", "f_documento", "f_regla") else panel.pills
    run(tipo(key=filtro).set_value(valor))
    if esperado:
        assert {u for u, _ in ids(panel)} == esperado
    else:
        assert "Ningún hallazgo" in panel.info[0].value


def test_filtro_de_veredicto(panel):
    run(panel.pills(key="f_veredicto").set_value(["Cumple"]))
    assert ids(panel) == [("§3 (B)", "Cumple")]
    run(panel.pills(key="f_veredicto").set_value([]))  # sin elegir nada, todos
    assert len(ids(panel)) == 5


def test_los_documentos_del_filtro_son_los_de_la_familia(panel):
    run(panel.multiselect(key="f_familia").set_value(["05_registros"]))
    assert panel.multiselect(key="f_documento").options == ["DOC-B"]


def test_evidencia_literal_y_resaltada_del_documento_del_hallazgo(panel):
    assert "Se revoca en <mark>30 días</mark> [ver *nota*] &lt;b&gt;" in html(panel) and "Texto de B" not in html(panel)
    ir_a(panel, "§3 (B)")
    assert "Texto de B" in html(panel) and "Se revoca" not in html(panel)  # el mismo ID es de dos documentos
    assert any("sin verificar" in m.value for m in panel.markdown)
    ir_a(panel, "Tabla 1, u1005")
    assert "Cuenta: <mark>u1005</mark><br>Plazo: <mark>45 días</mark>" in html(panel)  # una celda por línea


def test_el_texto_del_llm_no_se_interpreta_como_markdown(panel):
    assert any(r"30 días \> 24 horas" in m.value for m in panel.markdown)


def test_anterior_y_siguiente_dan_la_vuelta(panel):
    run(panel.button(key="anterior").click())
    assert panel.session_state["tabla"]["selection"]["rows"] == [3]
    run(panel.button(key="siguiente").click())
    assert panel.session_state["tabla"]["selection"]["rows"] == [0]


def test_sin_revisor_no_se_puede_decidir(panel, salidas):
    n = panel.session_state["actual"]
    assert all(panel.button(key=f"{e}-{n}").disabled for e in ("aprobado", "rechazado", "pendiente"))
    run(panel.text_input(key="revisor").set_value("   "))
    assert panel.button(key=f"aprobado-{n}").disabled and not (salidas / "revision.json").exists()


def test_aprobar_guarda_quien_cuando_y_comentario(panel, salidas):
    decidir_en_panel(panel, "aprobado", comentario="Visto en la página 4")
    guardada, = json.loads((salidas / "revision.json").read_text(encoding="utf-8")).values()
    assert (guardada["estado"], guardada["revisor"], guardada["comentario"]) == ("aprobado", "Ana Prueba", "Visto en la página 4")
    assert (guardada["documento"], guardada["ubicacion"], guardada["tipo"]) == ("DOC-A", "§3 (A)", "No cumple")
    assert metrica(panel, "Revisados") == "1 de 4" and panel.toast
    assert any("Aprobado por Ana Prueba" in c.value for c in panel.caption)


def test_la_decision_sobrevive_a_otra_ejecucion_con_otros_ids(panel, salidas):
    decidir_en_panel(panel, "rechazado")
    escribir(salidas, [h.model_copy(update={"id": f"H-9{n}"}) for n, h in enumerate(reversed(HALLAZGOS))])
    otro = abrir()
    assert list(otro.dataframe(key="tabla").value["revision"]) == ["rechazado", "pendiente", "pendiente", "pendiente"]


def test_rechazar_quita_la_fila_al_regenerar(panel, salidas):
    assert ubicaciones(salidas) == {"§3 (A)", "§3 (B)", "Tabla 1, u1005"}
    decidir_en_panel(panel, "rechazado")
    run(entrega(panel).button(key="regenerar").click())
    assert ubicaciones(salidas) == {"§3 (B)", "Tabla 1, u1005"} and "2 filas, formato OK" in panel.success[0].value.replace("\\", "")


def test_corregir_cambia_la_fila_del_csv(panel, salidas):
    decidir_en_panel(panel, "aprobado", clausula="IS.I.OR.245", justificacion="Corregida")
    run(entrega(panel, "Solo lo aprobado").button(key="regenerar").click())
    with open(salidas / "respuestas.csv", encoding="utf-8", newline="") as f:
        fila, = csv.DictReader(f)
    assert (fila["ubicacion"], fila["clausula"], fila["justificacion"]) == ("§3 (A)", "IS.I.OR.245", "Corregida")
    assert validar_csv(salidas / "respuestas.csv") == []


def test_una_correccion_invalida_se_explica_y_no_se_guarda(panel, salidas):
    decidir_en_panel(panel, "aprobado", clausula="210")
    assert "no tiene el formato" in panel.error[0].value and not (salidas / "revision.json").exists()


def test_convertir_un_dudoso_en_no_cumple_pide_evidencia(panel, salidas):
    ir_a(panel, "Tabla 1, u1005", "Requiere revisión")
    decidir_en_panel(panel, "aprobado", veredicto="No cumple")
    assert "Sin ninguna cita" in panel.error[0].value and not (salidas / "revision.json").exists()


def test_solo_lo_aprobado_sin_nada_aprobado_no_vacia_la_entrega(panel, salidas):
    antes = (salidas / "respuestas.csv").read_bytes()
    assert entrega(panel, "Solo lo aprobado").button(key="regenerar").disabled
    assert (salidas / "respuestas.csv").read_bytes() == antes


def test_un_hallazgo_decidido_que_sale_del_filtro_deja_paso_al_siguiente(panel):
    run(panel.pills(key="f_revision").set_value(["pendiente"]))
    ir_a(panel, "§3 (B)")
    decidir_en_panel(panel, "rechazado")
    assert ids(panel)[panel.session_state["tabla"]["selection"]["rows"][0]] == ("Tabla 1, u1005", "No cumple")
    assert len(ids(panel)) == 3


def test_decisiones_rotas_o_de_otra_ejecucion(panel, salidas):
    decidir_en_panel(panel, "aprobado")
    escribir(salidas, HALLAZGOS[1:])
    assert any("1 decisiones guardadas no corresponden" in c.value for c in entrega(abrir()).caption)
    (salidas / "revision.json").write_text("{", encoding="utf-8")
    roto = abrir(revisor="Ana")
    assert "no es válido" in roto.error[0].value and roto.button(key=f"aprobado-{roto.session_state['actual']}").disabled
    assert (salidas / "revision.json").read_text(encoding="utf-8") == "{"


def test_avisa_de_los_documentos_que_no_se_han_podido_leer(panel, salidas):
    assert not panel.warning
    generar({"salida": str(salidas), "requisitos": REQUISITOS, "hallazgos": HALLAZGOS,
             "documentos_info": [*FAMILIAS, Documento(codigo="ESCANEADO", familia="09_auditorias")]})
    at = abrir()
    assert "Sin auditar" in at.warning[0].value and "ESCANEADO" in at.warning[0].value
    assert any(c.value.startswith("3 documentos") for c in at.caption)


def test_dos_hallazgos_con_la_misma_clave_comparten_decision(salidas):
    escribir(salidas, [HALLAZGOS[0], HALLAZGOS[0].model_copy(update={"id": "H-2", "confianza": 0.5})])
    at = abrir()
    assert any("la decisión vale para todos" in c.value for c in at.caption)
    decidir_en_panel(at, "aprobado")
    assert list(at.dataframe(key="tabla").value["revision"]) == ["aprobado", "aprobado"]


# ---------------------------------------------------------------- Salud por documento (semáforo)

SALUD = [SaludDocumento(archivo="DOC-A.pdf", codigo="DOC-A", estado="rojo", motivos=["portada ilegible", "sin LISTA-DOC"]),
         SaludDocumento(archivo="DOC-B.pdf", estado="ambar", motivos=["versión sustituida"]),  # sin código: por el PDF
         SaludDocumento(archivo="DOC-C.pdf", codigo="DOC-C", estado="verde")]  # sin hallazgos: sale en la lista igual
FICHAS = [Documento(codigo="DOC-A", familia="01_especificaciones"),
          Documento(codigo="DOC-B", familia="05_registros", ruta="corpus/05_registros/DOC-B.pdf")]


@pytest.fixture
def con_salud(salidas):
    generar({"salida": str(salidas), "requisitos": REQUISITOS, "hallazgos": HALLAZGOS, "documentos_info": FICHAS,
             "salud": SALUD})
    return abrir()


def documentos_en(at):
    at.session_state["pestana"] = DOCUMENTOS
    run(at)
    # AppTest solo encuentra por clave los dataframes seleccionables: la lista se reconoce por su columna de motivos
    return next(d.value for d in at.dataframe if "motivos" in d.value.columns)


def test_semaforo_en_la_lista_de_documentos_con_sus_motivos(con_salud):
    lista = documentos_en(con_salud)
    assert list(zip(lista["documento"], lista["salud"])) == [("DOC-A", "🔴 rojo"), ("DOC-B", "🟠 ámbar"), ("DOC-C", "🟢 verde")]
    assert list(lista["motivos"]) == ["portada ilegible · sin LISTA-DOC", "versión sustituida", ""]
    assert any("🔴 rojo: 1" in c.value and "🟠 ámbar: 1" in c.value and "🟢 verde: 1" in c.value for c in con_salud.caption)


def test_filtro_por_salud_en_hallazgos_y_documentos(con_salud):
    run(con_salud.pills(key="f_salud").set_value(["ambar"]))
    assert {u for u, _ in ids(con_salud)} == {"§3 (B)", "Tabla 1, u1005"}
    assert set(con_salud.dataframe(key="tabla").value["salud"]) == {"🟠 ámbar"}
    assert list(documentos_en(con_salud)["documento"]) == ["DOC-B"]


def test_aviso_de_salud_en_el_detalle_del_documento(con_salud):
    assert "portada ilegible; sin LISTA-DOC" in con_salud.error[0].value.replace("\\", "")  # DOC-A está en rojo
    ir_a(con_salud, "§3 (B)")
    assert "versión sustituida" in con_salud.warning[0].value and not con_salud.error


def test_sin_salud_no_hay_filtro_ni_columna_y_la_lista_lo_dice(panel):
    assert not [p for p in panel.pills if p.key == "f_salud"]
    assert "salud" not in panel.dataframe(key="tabla").value.columns or not any(
        c == "salud" for c in panel.dataframe(key="tabla").proto.column_order)
    lista = documentos_en(panel)
    assert set(lista["salud"]) == {"⚪ sin dato"}
    assert any("no trae semáforo" in c.value for c in panel.caption)


def test_la_salud_no_cambia_el_csv(salidas):
    escribir(salidas)
    sin = (salidas / "respuestas.csv").read_bytes()
    generar({"salida": str(salidas), "requisitos": REQUISITOS, "hallazgos": HALLAZGOS, "documentos_info": FAMILIAS,
             "salud": SALUD})
    assert (salidas / "respuestas.csv").read_bytes() == sin


def test_sin_informe_o_con_un_informe_roto_lo_dice(salidas):
    assert "No hay informe" in abrir().info[0].value
    (salidas / "informe.json").write_text("{", encoding="utf-8")
    assert "no es válido" in abrir().error[0].value


def test_sin_hallazgos_ni_familias(salidas):
    inf = InformeAuditoria(documento="d", sha256_documento="", normativa="n", requisitos=[], hallazgos=[])
    (salidas / "informe.json").write_text(inf.model_dump_json(), encoding="utf-8")
    (salidas / "documentos_info.json").write_text("{", encoding="utf-8")  # sin familias se puede revisar igual
    at = abrir()
    assert "Ningún hallazgo" in at.info[0].value
    assert "0 filas" in " ".join(c.value for c in entrega(at).caption)
