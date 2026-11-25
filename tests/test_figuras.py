"""Figuras con visión simulada: sin red ni Azure."""

import json
import logging
import shutil

import pytest

from src.agentes import figuras
from src.agentes.figuras import FiguraDescrita, completar, describir
from src.config import FIXTURES
from src.esquemas import Documento, Requisito


@pytest.fixture
def carpeta(tmp_path):
    """figuras.json del fixture + dos «PNG» cuyos bytes dan exactamente los sha256 del fixture."""
    shutil.copy(FIXTURES / "figuras_ejemplo.json", tmp_path / "figuras.json")
    (tmp_path / "a.png").write_bytes(b"figura-demo-1")
    (tmp_path / "otro_nombre.png").write_bytes(b"figura-demo-2")  # el nombre da igual: se busca por sha256
    return tmp_path


class VisionSimulada:
    def __init__(self, falla_en: str | None = None):
        self.llamadas, self.falla_en = [], falla_en

    def __call__(self, png, figura):
        self.llamadas.append((png, figura.ubicacion))
        if figura.ubicacion == self.falla_en:
            raise TimeoutError("visión caída")
        if figura.ubicacion.startswith("Figura 1"):
            return FiguraDescrita(tipo="arquitectura", elementos=["Red externa", "Zona operativa", "Red externa → Zona operativa"])
        return FiguraDescrita(tipo="flujo", elementos=["Solicitante"], pasos=["Solicitud", "Alta", "Registro"])


def test_cada_figura_es_un_requisito_con_su_ubicacion(carpeta, tmp_path):
    vision = VisionSimulada()
    reqs = {r.ubicacion: r for r in describir(carpeta / "figuras.json", vision=vision, cache=tmp_path / "c.json")}
    assert set(reqs) == {"Figura 1 (§2.3)", "Figura 2 (§3.1)"}
    flujo = reqs["Figura 2 (§3.1)"]
    assert flujo.canal == "figura" and flujo.documento == "SRS-SEC-DEMO" and flujo.tabla == "Figura 2"
    assert flujo.texto == "Figura 2. Flujo de alta y aprobación de accesos — Pasos: Solicitud → Alta → Registro"
    assert flujo.seccion == "§3.1" and flujo.pagina == 7
    assert "— Elementos: Red externa" in reqs["Figura 1 (§2.3)"].texto  # sin pasos: elementos
    assert sorted(png for png, _ in vision.llamadas) == [b"figura-demo-1", b"figura-demo-2"]  # su PNG, por sha256


def test_la_cache_evita_repetir_la_vision(carpeta, tmp_path):
    cache = tmp_path / "c.json"
    describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=cache)
    segunda = VisionSimulada()
    reqs = describir(carpeta / "figuras.json", vision=segunda, cache=cache)
    assert len(reqs) == 2 and segunda.llamadas == []
    assert set(json.loads(cache.read_text(encoding="utf-8"))) == {e["sha256"] for e in
                                                                    json.loads((carpeta / "figuras.json").read_text(encoding="utf-8"))}


def test_si_falla_una_figura_sigue_con_las_demas(carpeta, tmp_path, caplog):
    with caplog.at_level(logging.ERROR, logger=figuras.__name__):
        reqs = describir(carpeta / "figuras.json", vision=VisionSimulada(falla_en="Figura 1 (§2.3)"), cache=tmp_path / "c.json")
    assert [r.ubicacion for r in reqs] == ["Figura 2 (§3.1)"]
    assert "Figura 1 (§2.3)" in caplog.text and "TimeoutError" in caplog.text
    # La que falló no se queda en caché: se reintentará la próxima vez
    assert len(json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))) == 1


def test_figura_sin_png_se_salta_y_se_apunta(carpeta, tmp_path, caplog):
    (carpeta / "a.png").unlink()
    with caplog.at_level(logging.ERROR, logger=figuras.__name__):
        reqs = describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=tmp_path / "c.json")
    assert [r.ubicacion for r in reqs] == ["Figura 2 (§3.1)"]
    assert "no hay PNG" in caplog.text


def test_entrada_no_valida_no_para_el_resto(carpeta, tmp_path):
    datos = json.loads((carpeta / "figuras.json").read_text(encoding="utf-8"))
    datos.append({"documento": "SRS-SEC-DEMO", "pie": "Figura 9. Sin ubicación"})  # faltan ubicacion y sha256
    (carpeta / "figuras.json").write_text(json.dumps(datos), encoding="utf-8")
    assert len(describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=tmp_path / "c.json")) == 2


def test_sin_figuras_json_devuelve_lista_vacia(tmp_path):
    assert describir(tmp_path / "no_existe.json", vision=VisionSimulada(), cache=None) == []


def test_modo_demo_sin_red(monkeypatch):
    def sin_azure(*_):
        raise AssertionError("el modo demo no debe llamar a Azure")
    monkeypatch.setattr(figuras, "vision_azure", sin_azure)
    reqs = describir(demo=True)
    assert len(reqs) == 2 and all(r.canal == "figura" and "— Pasos:" in r.texto for r in reqs)
    assert figuras.nodo({"demo": True, "requisitos": []})["requisitos"] == reqs


def test_el_prompt_lleva_dos_ejemplos_inventados():
    assert figuras.PROMPT_SISTEMA.count("(inventado)") == 2


# ---------------------------------------------------------------- Encaje con el extractor (puesto 1)

def req_extractor(numero: int, seccion: str, documento: str = "SRS-SEC-DEMO") -> Requisito:
    """Como `_figuras_requisitos` del extractor: un Requisito por pie, con el texto del pie."""
    return Requisito(id=f"Figura {numero}", texto=f"Figura {numero}. Pie del extractor", documento=documento,
                     ubicacion=f"Figura {numero} (§{seccion})", canal="figura", tabla=f"Figura {numero}",
                     seccion=seccion, referencias=["REF-01"])


def test_completar_no_duplica_y_conserva_lo_del_extractor(carpeta, tmp_path):
    descritas = describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=None)
    prosa = Requisito(id="SRS-01", texto="El acceso requiere aprobación.", documento="SRS-SEC-DEMO")
    otra = req_extractor(2, "3.1", documento="OTRO-DOC")  # misma figura en otro documento: no se toca
    reqs = completar([prosa, req_extractor(2, "3.1"), otra], descritas)
    claves = [(r.documento, r.id) for r in reqs]
    assert len(claves) == len(set(claves))  # el informe indexa por (documento, id)
    figura2 = next(r for r in reqs if (r.documento, r.id) == ("SRS-SEC-DEMO", "Figura 2"))
    assert figura2.texto.endswith("Pasos: Solicitud → Alta → Registro") and figura2.figuras
    assert figura2.referencias == ["REF-01"]  # lo que puso el extractor se queda
    assert next(r for r in reqs if r.documento == "OTRO-DOC").texto == "Figura 2. Pie del extractor"
    # La Figura 1 no la tenía el extractor: se añade al final
    assert reqs[-1].ubicacion == "Figura 1 (§2.3)" and reqs[:2] == [prosa, reqs[1]]


def test_completar_empareja_por_id_si_la_ubicacion_difiere(carpeta):
    descritas = describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=None)
    sin_apartado = req_extractor(2, "3.1").model_copy(update={"ubicacion": "Figura 2"})
    reqs = completar([sin_apartado], descritas)
    assert [r.id for r in reqs] == ["Figura 2", "Figura 1"] and "Pasos:" in reqs[0].texto


def test_solo_las_figuras_de_los_documentos_de_esta_ejecucion(carpeta):
    assert describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=None, documentos={"OTRO"}) == []
    assert len(describir(carpeta / "figuras.json", vision=VisionSimulada(), cache=None, documentos={"SRS-SEC-DEMO"})) == 2


def test_las_llamadas_a_la_vision_van_en_paralelo(carpeta):
    import threading
    juntas = threading.Barrier(2, timeout=5)  # en serie, la primera llamada esperaría a la segunda para siempre

    def vision(png, figura):
        juntas.wait()
        return FiguraDescrita(tipo="otro", elementos=["x"])

    reqs = describir(carpeta / "figuras.json", vision=vision, cache=None, paralelo=2)
    assert [r.ubicacion for r in reqs] == ["Figura 1 (§2.3)", "Figura 2 (§3.1)"]  # y en el orden de figuras.json


def test_nodo_genera_figuras_json_con_la_funcion_del_extractor(carpeta, tmp_path, monkeypatch):
    from src.agentes import extractor
    llamada = {}

    def exportar_figuras(docs, destino):  # simula la del puesto 1: escribe figuras.json y los PNG
        llamada["docs"] = [d.codigo for d in docs]
        shutil.copytree(carpeta, destino)
        return json.loads((destino / "figuras.json").read_text(encoding="utf-8"))

    monkeypatch.setattr(extractor, "exportar_figuras", exportar_figuras, raising=False)
    monkeypatch.setattr(figuras, "vision_azure", VisionSimulada())
    monkeypatch.setattr(figuras, "CACHE", tmp_path / "cache.json")
    estado = {"salida": str(tmp_path / "salidas"), "requisitos": [req_extractor(2, "3.1")],
              "documentos_info": [Documento(codigo="SRS-SEC-DEMO", ruta="demo.pdf"), Documento(codigo="SIN-RUTA")]}
    reqs = figuras.nodo(estado)["requisitos"]
    assert llamada["docs"] == ["SRS-SEC-DEMO"]  # solo los que tienen PDF
    assert (tmp_path / "salidas" / "figuras" / "figuras.json").exists()
    assert [r.id for r in reqs] == ["Figura 2", "Figura 1"] and "Pasos:" in reqs[0].texto


def test_nodo_sin_exportar_figuras_ni_figuras_json_no_cambia_nada(tmp_path, monkeypatch):
    from src.agentes import extractor
    monkeypatch.delattr(extractor, "exportar_figuras", raising=False)
    monkeypatch.setattr(figuras, "FIGURAS_JSON", tmp_path / "no_existe.json")
    estado = {"requisitos": [req_extractor(1, "2.3")], "documentos_info": [Documento(codigo="X", ruta="x.pdf")]}
    assert figuras.nodo(estado) == {}
