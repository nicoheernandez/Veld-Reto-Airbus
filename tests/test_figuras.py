"""Figuras con visión simulada: sin red ni Azure."""

import json
import logging
import shutil

import pytest

from src.agentes import figuras
from src.agentes.figuras import FiguraDescrita, describir
from src.config import FIXTURES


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
    assert flujo.texto == "Pasos: Solicitud → Alta → Registro"
    assert flujo.seccion == "§3.1" and flujo.pagina == 7
    assert reqs["Figura 1 (§2.3)"].texto.startswith("Elementos: Red externa")  # sin pasos: elementos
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
    assert len(reqs) == 2 and all(r.canal == "figura" and r.texto.startswith("Pasos:") for r in reqs)
    assert figuras.nodo({"demo": True, "requisitos": []})["requisitos"] == reqs


def test_el_prompt_lleva_dos_ejemplos_inventados():
    assert figuras.PROMPT_SISTEMA.count("(inventado)") == 2
