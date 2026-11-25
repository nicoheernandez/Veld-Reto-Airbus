"""El grafo corre de principio a fin en modo demo y la evaluación funciona."""

import csv
import json
import uuid

import pytest

from evaluacion.evaluar import KIT, evaluar, leer_salida
from src.config import FIXTURES, SALIDAS
from src.grafo import construir, reanudar


def _demo(auto=True):
    grafo = construir()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    return grafo, config, grafo.invoke({"demo": True, "auto_aprobar": auto}, config)


def test_grafo_demo_de_principio_a_fin():
    _, _, final = _demo()
    assert final["informe"]["resumen"]
    assert (SALIDAS / "informe.html").exists()
    hallazgos = {h.id: h for h in final["hallazgos"]}
    assert "H-101" in hallazgos  # crítico
    assert any(h.origen == "regla" for h in final["hallazgos"])  # reglas deterministas
    # Bucle de reflexión: el hallazgo de confianza baja se reevalúa y pasa a Requiere revisión
    assert hallazgos["H-003"].rondas_reflexion == 1
    assert hallazgos["H-003"].veredicto == "Requiere revisión"
    assert all(c.verificada for h in final["hallazgos"] for c in h.citas)
    assert all(h.revision_humana == "pendiente" for h in final["hallazgos"])
    filas = list(csv.DictReader(open(SALIDAS / "respuestas.csv", encoding="utf-8")))
    assert {f["ubicacion"] for f in filas} == {
        "DEM-SEC-002 (§6.5)", "DEM-SEC-005 (§6.3)", "DEM-SEC-006 (§6.13)", "DEM-SEC-007 (§6.4)", "Tabla 8 (§9), RSK-DEM-01"}


def test_revision_humana_con_interrupt():
    grafo, config, parcial = _demo(auto=False)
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
    _demo()
    clave = json.loads((FIXTURES / "clave_ejemplo.json").read_text(encoding="utf-8"))
    ruta = tmp_path / "clave.csv"
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(clave[0]))
        w.writeheader()
        w.writerows(clave)
    r = evaluar(ruta, SALIDAS / "respuestas.csv")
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
