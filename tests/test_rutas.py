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


@pytest.mark.parametrize("carpeta, oculta", [("", False), ("01_x", False), (".git", True), ("01_x/.copia", True),
                                             ("__MACOSX", True), ("a.b", False)])
def test_en_carpeta_oculta(carpeta, oculta):
    assert en_carpeta_oculta(Pdf(Path("x.pdf"), carpeta)) is oculta
