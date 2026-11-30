"""src/rutas.py: qué ruta se escribe en una salida sin decir nada de la máquina."""

import os
from pathlib import Path

import pytest

from src.rutas import Pdf, en_carpeta_oculta, ruta_publica


def test_dentro_de_la_carpeta_de_trabajo_queda_relativa():
    assert ruta_publica(Path.cwd() / "datos" / "corpus" / "a.pdf") == "datos/corpus/a.pdf"
    assert ruta_publica("datos/corpus/a.pdf") == "datos/corpus/a.pdf"
    assert ruta_publica(Path.cwd() / "..informe.pdf") == "..informe.pdf"  # un nombre con puntos no es «salir»


def test_fuera_de_la_carpeta_del_proyecto_solo_el_nombre_del_archivo():
    """La carpeta de arriba puede ser la del usuario: ~/informe.pdf no puede dar «<usuario>/informe.pdf»."""
    casa = Path.home() / "informe.pdf"
    assert ruta_publica(casa) == "informe.pdf"
    assert Path.home().name not in ruta_publica(casa)
    assert ruta_publica(Path.cwd().parent / "Juan Garcia" / "doc.pdf") == "doc.pdf"


@pytest.mark.skipif(os.name != "nt", reason="rutas de red de Windows")
def test_una_ruta_de_red_da_solo_el_nombre():
    assert ruta_publica(r"\\servidor\compartido\Juan Garcia\doc.pdf") == "doc.pdf"
    assert ruta_publica(r"D:\Users\Juan Garcia\doc.pdf" if Path.cwd().drive.upper() != "D:"
                        else r"E:\Users\Juan Garcia\doc.pdf") == "doc.pdf"


def test_con_respaldo_vale_el_respaldo():
    """El respaldo es la ruta dentro de lo que se eligió ('familia/archivo'): lo da quien llama."""
    assert ruta_publica(Path.home() / "corpus" / "01_x" / "a.pdf", "01_x/a.pdf") == "01_x/a.pdf"


def _abierto(archivo: Path, segundos: float):
    """Abre `archivo` para leer (como Veld en /api/ejecucion) y lo cierra a los `segundos`, en otro hilo."""
    import threading

    f = open(archivo, "rb")
    hilo = threading.Timer(segundos, f.close)
    hilo.start()
    return hilo


@pytest.mark.skipif(os.name != "nt", reason="en Windows no se puede sustituir un archivo abierto")
def test_progreso_json_se_escribe_aunque_alguien_lo_este_leyendo(tmp_path):
    """Antes, el último progreso.json («terminado») se perdía si Veld lo estaba leyendo justo entonces, y una
    auditoría que había ido bien salía como «error» en la página."""
    import json

    from src import grafo

    estado = {"salida": str(tmp_path), "documentos": ["a.pdf"]}
    grafo.escribir_progreso(estado, "extractor")
    hilo = _abierto(tmp_path / grafo.PROGRESO, 0.3)
    grafo.escribir_progreso(estado, "informe", grafo.TERMINADO)
    hilo.join()
    assert json.loads((tmp_path / grafo.PROGRESO).read_text(encoding="utf-8"))["estado"] == grafo.TERMINADO
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.skipif(os.name != "nt", reason="en Windows no se puede sustituir un archivo abierto")
def test_sustituir_se_rinde_y_borra_el_temporal(tmp_path):
    from src.rutas import sustituir

    destino, tmp = tmp_path / "x.json", tmp_path / "x.tmp"
    destino.write_text("viejo", encoding="utf-8")
    tmp.write_text("nuevo", encoding="utf-8")
    hilo = _abierto(destino, 1.0)
    with pytest.raises(PermissionError):
        sustituir(tmp, destino, espera=0.2)
    hilo.join()
    assert destino.read_text(encoding="utf-8") == "viejo" and not tmp.exists()


@pytest.mark.parametrize("carpeta, oculta", [("", False), ("01_x", False), (".git", True), ("01_x/.copia", True),
                                             ("__MACOSX", True), ("a.b", False)])
def test_en_carpeta_oculta(carpeta, oculta):
    assert en_carpeta_oculta(Pdf(Path("x.pdf"), carpeta)) is oculta
