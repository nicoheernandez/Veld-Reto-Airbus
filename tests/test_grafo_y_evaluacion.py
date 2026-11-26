"""El grafo corre de principio a fin en modo demo y la evaluación funciona."""

import csv
import json
import uuid

import pytest

from evaluacion.evaluar import KIT, evaluar, leer_salida
from src.config import FIXTURES
from src.grafo import construir, reanudar


def _demo(salida, auto=True):
    """Demo en una carpeta temporal: nunca en salidas/, que puede tener una ejecución real a medias (el hook Stop
    lanza pytest al acabar cada respuesta de Claude Code y pisaba respuestas.csv en mitad de una medición)."""
    grafo = construir()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    return grafo, config, grafo.invoke({"demo": True, "auto_aprobar": auto, "salida": str(salida)}, config)


def test_grafo_demo_de_principio_a_fin(tmp_path):
    _, _, final = _demo(tmp_path)
    assert final["informe"]["resumen"]
    assert (tmp_path / "informe.html").exists()
    hallazgos = {h.id: h for h in final["hallazgos"]}
    assert "H-101" in hallazgos  # crítico
    assert any(h.origen == "regla" for h in final["hallazgos"])  # reglas deterministas
    # Bucle de reflexión: el hallazgo de confianza baja se reevalúa y pasa a Requiere revisión
    assert hallazgos["H-003"].rondas_reflexion == 1
    assert hallazgos["H-003"].veredicto == "Requiere revisión"
    assert all(c.verificada for h in final["hallazgos"] for c in h.citas)
    assert all(h.revision_humana == "pendiente" for h in final["hallazgos"])
    filas = list(csv.DictReader(open(tmp_path / "respuestas.csv", encoding="utf-8")))
    assert {f["ubicacion"] for f in filas} == {
        "DEM-SEC-002 (§6.5)", "DEM-SEC-005 (§6.3)", "DEM-SEC-006 (§6.13)", "DEM-SEC-007 (§6.4)", "Tabla 8 (§9), RSK-DEM-01"}


def test_revision_humana_con_interrupt(tmp_path):
    grafo, config, parcial = _demo(tmp_path, auto=False)
    assert "__interrupt__" in parcial  # el grafo espera al humano
    final = reanudar(grafo, config, {"H-002": {"estado": "rechazado", "comentario": "falso positivo"}})
    h = {x.id: x for x in final["hallazgos"]}
    assert h["H-002"].revision_humana == "rechazado"
    assert h["H-002"].comentario_revisor == "falso positivo"


def test_leer_salida_de_puntuar():
    texto = ("Hallazgos presentados: 10 | aciertos: 6 | defectos en la clave: 12\n"
             "Precisión 0.600 | Recall 0.500 | F1 0.545 | cláusula correcta en aciertos: 3/6\n"
             " Recall por canal: prosa 4/8 · tabla 2/4\n")
    r = leer_salida(texto)
    assert (r["precision"], r["recall"], r["f1"], r["clausula_correcta"]) == (0.6, 0.5, 0.545, 0.5)
    assert r["detalle"] == ["Recall por canal: prosa 4/8 · tabla 2/4"]


@pytest.mark.skipif(not (KIT / "puntuar.py").exists(), reason="puntuar.py oficial no está en datos/kit/")
def test_demo_contra_clave_de_ejemplo_con_puntuador_oficial(tmp_path):
    _demo(tmp_path)
    clave = json.loads((FIXTURES / "clave_ejemplo.json").read_text(encoding="utf-8"))
    ruta = tmp_path / "clave.csv"
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(clave[0]))
        w.writeheader()
        w.writerows(clave)
    r = evaluar(ruta, tmp_path / "respuestas.csv", hallazgos=tmp_path / "hallazgos.json")
    # 5 hallazgos: aciertan X01, X02, X03, X04 y X05; X06 (DEM-SEC-003) quedó en Requiere revisión
    assert (r["aciertos"], r["presentados"], r["defectos_clave"]) == (5, 5, 6)
    assert r["no_detectados"] and not r["falsos_positivos"]
    # Reparto por origen (de salidas/hallazgos.json): los 5 aciertos tienen dueño y hay reglas con nombre
    assert sum(c.get("aciertos", 0) for c in r["por_origen"].values()) == 5
    assert "?" not in r["por_origen"]
    assert any(o.startswith("regla:") for o in r["por_origen"])
    assert r["fuera_de_clave"]["hallazgos"] == 0  # el documento demo está en la clave


# ---------------------------------------------------------------- Cobertura de la extracción (puesto 1)

def _claves_simuladas(u):
    """Como puntuar.claves, reducido a lo que usan estos tests: IDs 'XXX-SEC-000' y apartados '§x'."""
    import re
    return set(re.findall(r"[A-Z0-9]{2,4}-SEC-\d{3}", u)), set(re.findall(r"§\d+(?:\.\d+)*", u))


def test_casa_como_el_puntuador():
    from evaluacion.cobertura_extraccion import casa
    assert casa(_claves_simuladas, "C2L-SEC-025 (§6.4)", "C2L-SEC-025 (§6.4)")
    assert not casa(_claves_simuladas, "C2L-SEC-026 (§6.4)", "C2L-SEC-025 (§6.4)")  # IDs distintos: no basta el §
    assert casa(_claves_simuladas, "§6.4", "C2L-SEC-025 (§6.4)")  # sin ID en un lado: basta el apartado
    assert not casa(_claves_simuladas, "§6.5", "§13")


def test_cobertura_detecta_huecos_y_documentos_mal_nombrados():
    from evaluacion.cobertura_extraccion import cobertura
    clave = [
        {"doc": "SRS-SEC-X", "ubicacion": "XXX-SEC-001 (§2)", "canal": "prosa", "familia": "01", "dificultad": "M", "tipo": "No cumple"},
        {"doc": "SRS-SEC-X", "ubicacion": "XXX-SEC-002 (§2)", "canal": "prosa", "familia": "01", "dificultad": "D", "tipo": "No cumple"},
        {"doc": "REG-Y", "ubicacion": "§13", "canal": "tabla", "familia": "05", "dificultad": "D", "tipo": "Inconsistencia"},
    ]
    requisitos = [
        {"id": "XXX-SEC-001", "documento": "SRS-SEC-X", "ubicacion": "XXX-SEC-001 (§2)"},
        {"id": "§13", "documento": "reg_y.pdf", "ubicacion": "§13"},  # nombre de archivo en vez de código de portada
    ]
    r = cobertura(requisitos, clave, _claves_simuladas)
    assert (r["cubiertas"], r["total"]) == (1, 3)
    assert r["por_canal"] == {"prosa": (1, 2), "tabla": (0, 1)}
    assert r["docs_sin_extraccion"] == ["REG-Y"]
    assert any("XXX-SEC-002" in x for x in r["faltan"])


@pytest.mark.skipif(not (KIT / "puntuar.py").exists(), reason="puntuar.py oficial no está en datos/kit/")
def test_cobertura_de_los_fixtures_con_el_puntuador_oficial():
    from evaluacion.cobertura_extraccion import cargar_requisitos, cobertura
    from evaluacion.evaluar import cargar_puntuador
    clave = json.loads((FIXTURES / "clave_ejemplo.json").read_text(encoding="utf-8"))
    r = cobertura(cargar_requisitos(FIXTURES / "requisitos_ejemplo.json"), clave, cargar_puntuador().claves)
    assert (r["cubiertas"], r["total"]) == (6, 6) and not r["faltan"]


# ---------------------------------------------------------------- Origen, sobreajuste y medida

def test_origen_de_fila_por_ubicacion_o_id_de_requisito():
    from evaluacion.evaluar import origen_de
    mapa = {("D", "Tabla 8 (§9), RSK-DEM-01"): "regla:pxi", ("D", "DEM-SEC-002"): "auditor"}
    assert origen_de(mapa, "D", "Tabla 8 (§9), RSK-DEM-01") == "regla:pxi"
    assert origen_de(mapa, "D", "DEM-SEC-002 (§6.5)") == "auditor"
    assert origen_de(mapa, "D", "DEM-SEC-0021 (§6.5)") == "?"  # no confunde IDs que empiezan igual
    assert origen_de(mapa, "OTRO", "DEM-SEC-002 (§6.5)") == "?"


def test_fuera_de_clave_compara_densidades():
    from evaluacion.evaluar import fuera_de_clave
    clave = [{"doc": "A"}, {"doc": "B"}]
    resp = [{"documento": d} for d in ("A", "A", "B", "C", "D", "D", "D")]
    r = fuera_de_clave(clave, resp)
    assert (r["hallazgos"], r["documentos"]) == (4, 2)
    assert (r["densidad_dentro"], r["densidad_fuera"]) == (1.5, 2.0)


def test_inventario_cuenta_pies_de_figura(tmp_path):
    import pymupdf
    from evaluacion.inventario_figuras import estimacion, inventariar
    (tmp_path / "01_especificaciones").mkdir()
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((72, 72), "Texto del apartado §2.3 con una figura.\nFigura 1. Arquitectura de red\nFigura 2: Flujo de altas")
    p.draw_rect(pymupdf.Rect(72, 200, 300, 300))
    doc.new_page().insert_text((72, 72), "Una página sin figuras, que menciona la Figura 1 en mitad de la frase.")
    doc.save(tmp_path / "01_especificaciones" / "demo.pdf")
    c = inventariar(tmp_path)["01_especificaciones"]
    assert (c["pdf"], c["paginas"], c["con_pie"], c["figuras"], c["con_vectorial"], c["escaneadas"]) == (1, 2, 1, 2, 1, 0)
    assert "4 a la vez: ~0.1 min" in estimacion(2, 12)


def test_anotar_en_notas_respeta_las_secciones(tmp_path):
    from evaluacion.medir import PENDIENTE, SECCION, anotar
    notas = tmp_path / "NOTAS.md"
    notas.write_text(f"# Notas\n\n{SECCION}\n(formato)\n{PENDIENTE}\n\n## Hecho\n- algo\n", encoding="utf-8")
    anotar("- 2026-11-25 21:30 · main-2130 (abc1234) · F1 0.500", notas)
    texto = notas.read_text(encoding="utf-8")
    assert PENDIENTE not in texto
    assert texto.index("main-2130") < texto.index("## Hecho")
    assert "\n\n## Hecho" in texto  # sigue habiendo una línea en blanco antes de la sección siguiente


def test_leer_log_separa_etapas_caidas_errores_y_tiempos(tmp_path):
    from evaluacion.medir import leer_log
    log = tmp_path / "ejecucion.log"
    log.write_text(
        "10:00:00 INFO extractor: empieza\n"
        "10:00:30 INFO extractor: 30.0 s · 120 requisitos · 0 hallazgos\n"
        "10:00:30 INFO auditor: empieza\n"
        "10:01:00 ERROR auditor: RateLimitError: Error code: 429\n"
        "10:01:00 INFO auditor: 30.5 s · 120 requisitos · 0 hallazgos\n"
        "10:01:01 ERROR H-003 no sale en el CSV: le falta la ubicación\n"
        "10:01:02 INFO informe: 0.2 s · 120 requisitos · 3 hallazgos\n"
        "10:02:00 INFO informe: 0.3 s · 120 requisitos · 3 hallazgos\n",  # tras reanudar se repite
        encoding="utf-8")
    r = leer_log(log)
    assert r["etapas_caidas"] == ["auditor"]
    assert r["errores"] == ["H-003 no sale en el CSV: le falta la ubicación"]
    assert r["tiempos"] == {"extractor": 30.0, "auditor": 30.5, "informe": 0.5}
    assert leer_log(tmp_path / "no_existe.log") == {"etapas_caidas": [], "errores": [], "avisos": [], "tiempos": {}}


def test_csv_de_esta_ejecucion_acepta_el_renombrado_y_no_uno_viejo(tmp_path):
    import os
    import time
    from evaluacion.medir import csv_de_esta_ejecucion
    respuestas = tmp_path / "respuestas.csv"
    respuestas.write_text("viejo", encoding="utf-8")
    os.utime(respuestas, (time.time() - 3600, time.time() - 3600))
    inicio = time.time() - 1
    assert csv_de_esta_ejecucion(inicio, respuestas) is None  # solo hay uno de hace una hora
    bloqueado = tmp_path / "respuestas_101500.csv"  # el informe lo escribe así si Excel tiene abierto el otro
    bloqueado.write_text("nuevo", encoding="utf-8")
    assert csv_de_esta_ejecucion(inicio, respuestas) == bloqueado


def test_linea_de_notas_marca_las_etapas_caidas():
    from evaluacion.medir import linea_notas
    r = {"f1": 0.5, "precision": 0.5, "recall": 0.5, "clausula_correcta": 0.8, "aciertos": 1, "defectos_clave": 2,
         "fuera_de_clave": {"hallazgos": 0, "documentos": 0}}
    assert "cayeron" not in linea_notas("v", "abc", r, r, 10)
    assert linea_notas("v", "abc", r, r, 10, ["auditor"]).endswith("⚠ cayeron: auditor")


def test_origenes_solo_de_lo_que_sale_en_el_csv_y_el_de_mas_confianza(tmp_path):
    from evaluacion.evaluar import origenes
    h = lambda origen, conf, **k: {"documento": "D", "ubicacion": "R-01", "requisito_ids": ["R-01"], "origen": origen,
                                   "confianza": conf, "veredicto": "No cumple", "revision_humana": "pendiente", **k}
    hallazgos = [
        h("auditor", 0.6),
        h("regla", 0.9, traza=["regla plazos"]),  # el mismo defecto con más confianza: gana
        h("critico", 0.99, veredicto="Requiere revisión"),  # no sale en el CSV
        h("humano", 1.0, revision_humana="rechazado"),  # tampoco
    ]
    ruta = tmp_path / "hallazgos.json"
    ruta.write_text(json.dumps(hallazgos), encoding="utf-8")
    assert origenes(ruta) == {("D", "R-01"): "regla:plazos"}


def test_degradada_por_servicio_que_no_conecta_o_figuras_sin_revisar(tmp_path):
    from evaluacion.medir import degradaciones, leer_log, linea_notas
    log = tmp_path / "ejecucion.log"
    log.write_text("10:00:00 WARNING figuras: 12 de 59 figuras sin revisar (falla la visión o falta su PNG; …)\n"
                   "10:00:01 WARNING figuras desactivadas por opción\n"  # --sin-figuras es a propósito: no degrada
                   "10:00:02 WARNING SUP-SEC-HAL: código tomado del nombre del archivo\n", encoding="utf-8")
    consola = ("Servicios de Azure: chat configurado · visión configurado · OCR SIN CONFIGURAR (falta AZURE_DOCINTEL_KEY)\n"
               "  chat: conecta (1.2 s)\n  visión: NO CONECTA: 401\n")
    d = degradaciones(consola, leer_log(log)["avisos"])
    assert d == ["OCR sin servicio", "visión sin servicio", "figuras: 12 de 59 figuras sin revisar"]
    assert degradaciones("Servicios de Azure: chat configurado\n  chat: conecta (1 s)\n", []) == []
    r = {"f1": 0.5, "precision": 0.5, "recall": 0.5, "clausula_correcta": 0.8, "aciertos": 1, "defectos_clave": 2,
         "fuera_de_clave": {"hallazgos": 0, "documentos": 0}}
    assert linea_notas("v", "abc", r, r, 10, [], d).endswith("⚠ degradada: OCR sin servicio; visión sin servicio; "
                                                             "figuras: 12 de 59 figuras sin revisar")


def test_la_linea_anota_la_semilla_y_el_grafo_la_recibe(monkeypatch, tmp_path):
    from evaluacion import medir
    r = {"f1": 0.5, "precision": 0.5, "recall": 0.5, "clausula_correcta": 0.8, "aciertos": 1, "defectos_clave": 2,
         "fuera_de_clave": {"hallazgos": 0, "documentos": 0}}
    assert "· semilla 0" in medir.linea_notas("v", "abc", r, r, 10, semilla="0")
    visto = {}

    class Proceso:  # sustituye al grafo: guarda el entorno y escribe un CSV «de esta ejecución»
        def __init__(self, orden, env, **_):
            visto["semilla"] = env["PYTHONHASHSEED"]
            (tmp_path / "respuestas.csv").write_text("documento\n", encoding="utf-8")
            self.stdout, self.returncode = iter(["Servicios de Azure: chat configurado\n"]), 0

        def wait(self):
            return 0

    monkeypatch.setattr(medir.subprocess, "Popen", Proceso)
    monkeypatch.setattr(medir, "RESPUESTAS", tmp_path / "respuestas.csv")
    _, ruta, consola = medir.ejecutar_grafo("datos/corpus", [], "7")
    assert visto["semilla"] == "7" and ruta == tmp_path / "respuestas.csv" and "Servicios" in consola


def test_ensayo_de_entrega_con_salida_propia_y_alarma(monkeypatch, tmp_path):
    from evaluacion import medir
    salida = tmp_path / "ensayo"
    visto = {}

    def grafo_simulado(carpeta, extra, semilla="0", respuestas=None):
        visto["extra"], visto["respuestas"] = extra, respuestas
        salida.mkdir()
        (salida / "ejecucion.log").write_text(
            "10:00:00 INFO auditor: 1900.0 s · 10 requisitos · 3 hallazgos\n"
            "10:31:40 ERROR Tiempo agotado (--tiempo-max 38 min) durante «auditor»: se cierra con lo que había\n",
            encoding="utf-8")
        respuestas.write_text("documento,ubicacion,tipo,clausula,justificacion\n", encoding="utf-8")
        return 1900.0, respuestas, ""

    monkeypatch.setattr(medir, "ejecutar_grafo", grafo_simulado)
    monkeypatch.setattr(medir, "evaluar", lambda *a, **k: {
        "f1": 0.5, "precision": 0.5, "recall": 0.5, "clausula_correcta": 0.8, "aciertos": 1, "defectos_clave": 2,
        "fuera_de_clave": {"hallazgos": 0, "documentos": 0}})
    monkeypatch.setattr(medir, "registrar", lambda *a, **k: None)
    impreso = []
    monkeypatch.setattr("builtins.print", lambda *a, **k: impreso.append(" ".join(map(str, a))))
    assert medir.main(["datos/corpus", "--salida", str(salida), "--args-grafo", "--tiempo-max 38"]) == 0
    assert visto["extra"] == ["--tiempo-max", "38", "--salida", str(salida.resolve())]
    assert visto["respuestas"] == salida.resolve() / "respuestas.csv"
    linea = next(l for l in impreso if l.startswith("- 20"))
    assert "auditor 1900 s" in linea and "⚠ ALARMA: más de 30 min" in linea
    assert "⚠ degradada: Tiempo agotado (--tiempo-max 38 min) durante «auditor»" in linea


def test_apartar_caches_mueve_sin_borrar(monkeypatch, tmp_path):
    from evaluacion import medir
    raiz = tmp_path / "repo"
    (raiz / "cache" / "ocr").mkdir(parents=True)
    (raiz / "cache" / "ocr" / "x.json").write_text("{}", encoding="utf-8")
    (raiz / "datos" / "cache" / "auditor").mkdir(parents=True)
    monkeypatch.setattr(medir, "RAIZ", raiz)
    movidas = medir.apartar_caches(tmp_path / "copia")
    assert len(movidas) == 2 and not (raiz / "cache").exists() and not (raiz / "datos" / "cache").exists()
    assert (tmp_path / "copia" / "cache" / "ocr" / "x.json").exists()
    assert (tmp_path / "copia" / "datos_cache" / "auditor").is_dir()
    assert medir.apartar_caches(tmp_path / "otra") == []  # sin cachés, nada que mover


def test_proteger_salida_evita_que_el_aviso_tumbe_una_salida_cp1252(monkeypatch):
    import io
    import sys
    from evaluacion.evaluar import proteger_salida
    estricta = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    with pytest.raises(UnicodeEncodeError):  # sin proteger: lo que pasaba al redirigir evaluar a un archivo
        estricta.write("⚠ aviso")
    bytes_out, bytes_err = io.BytesIO(), io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(bytes_out, encoding="cp1252"))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(bytes_err, encoding="cp1252"))
    proteger_salida()
    print("⚠ alarma ↔ 30 min")
    print("⚠ error", file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    assert bytes_out.getvalue().startswith(b"? alarma ? 30 min")
    assert bytes_err.getvalue().startswith(b"? error")


def test_medir_protege_la_salida_al_arrancar(monkeypatch, tmp_path):
    from evaluacion import medir
    llamadas = []
    monkeypatch.setattr(medir, "proteger_salida", lambda: llamadas.append(1))
    assert medir.main(["--solo-evaluar", "--salida", str(tmp_path / "no_existe")]) == 1  # sale pronto: no hay CSV
    assert llamadas == [1]
