"""Vigilancia del sobreajuste en evaluar: densidad por familia y orígenes que solo disparan con clave."""

import json

from evaluacion.evaluar import familias, sobreajuste

CLAVE = [{"doc": "REG-A", "familia": "05_registros_operativos"}, {"doc": "REG-B", "familia": "05_registros_operativos"},
         {"doc": "SRS-A", "familia": "01_especificaciones"}, {"doc": "NUC", "familia": "00_nucleo"}]
FAMILIA = {"REG-A": "05_registros_operativos", "REG-B": "05_registros_operativos", "REG-X": "05_registros_operativos",
           "REG-Y": "05_registros_operativos", "SRS-A": "01_especificaciones", "SRS-X": "01_especificaciones",
           "NUC": "00_nucleo"}


def fila(doc, ubic):
    return {"documento": doc, "ubicacion": ubic}


def test_familia_con_ceros_fuera_de_la_clave_da_alarma_y_los_nombra():
    resp = [fila("REG-A", f"R-{i}") for i in range(6)] + [fila("REG-B", f"R-{i}") for i in range(4)] + \
           [fila("REG-X", "R-1")] + [fila("SRS-A", "S-1"), fila("SRS-X", "S-1")] + [fila("NUC", "N-1")] * 9
    s = sobreajuste(CLAVE, resp, {}, FAMILIA)
    reg = s["por_familia"]["05_registros_operativos"]
    assert (reg["con"], reg["sin"], reg["ratio"]) == (5.0, 0.5, 0.1)  # REG-Y sin hallazgos también cuenta
    assert reg["sin_hallazgos"] == ["REG-Y"]
    assert s["familias_alarma"] == ["05_registros_operativos"]
    assert s["por_familia"]["01_especificaciones"]["ratio"] == 1.0
    assert "00_nucleo" not in s["por_familia"]  # el núcleo no cuenta


def test_origen_que_solo_dispara_con_clave():
    mapa = {("REG-A", "R-1"): "regla:cruce_x", ("REG-B", "R-1"): "regla:cruce_x", ("REG-A", "R-2"): "regla:plazo",
            ("REG-X", "R-1"): "regla:plazo", ("SRS-A", "S-1"): "regla:una_vez"}
    resp = [fila("REG-A", "R-1"), fila("REG-B", "R-1"), fila("REG-A", "R-2"), fila("REG-X", "R-1"), fila("SRS-A", "S-1")]
    s = sobreajuste(CLAVE, resp, mapa, FAMILIA)
    assert s["solo_con_clave"] == ["regla:cruce_x"]  # plazo dispara fuera; una_vez no llega al mínimo
    assert s["filas_solo_con_clave"] == 2
    assert s["por_origen"]["regla:plazo"] == {"con": 1, "sin": 1}


def test_familias_desde_documentos_info(tmp_path):
    (tmp_path / "documentos_info.json").write_text(json.dumps(
        [{"codigo": "REG-A", "familia": "05_registros_operativos"}, {"codigo": "X"}]), encoding="utf-8")
    assert familias(tmp_path / "hallazgos.json") == {"REG-A": "05_registros_operativos", "X": "?"}
    assert familias(tmp_path / "otra" / "hallazgos.json") == {}
