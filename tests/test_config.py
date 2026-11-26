"""src/config.py: el .env manda sobre las variables que ya tenga la sesión · puesto 5.

Se ejecuta una copia de src/config.py junto a un .env de prueba: su RAIZ es tmp_path y no lee el .env de verdad.
"""

import runpy
import shutil

import src.config as config


def test_el_env_manda_sobre_las_variables_de_la_sesion(tmp_path, monkeypatch):
    """Una terminal abierta antes de cambiar el .env guarda los AZURE_* viejos: se quedan los del .env."""
    (tmp_path / "src").mkdir()
    shutil.copy(config.__file__, tmp_path / "src" / "config.py")
    (tmp_path / ".env").write_text("AZURE_OPENAI_DEPLOYMENT_CHAT=nuevo\n", encoding="utf-8")
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT_CHAT", "viejo")  # monkeypatch deja la de antes al acabar
    monkeypatch.setenv("AZURE_SEARCH_INDEX", "solo en la sesión")

    copia = runpy.run_path(str(tmp_path / "src" / "config.py"))

    assert copia["RAIZ"] == tmp_path
    assert copia["despliegue"]("chat") == "nuevo"
    assert copia["var"]("AZURE_SEARCH_INDEX") == "solo en la sesión"  # lo que el .env no dice no se toca


def test_sin_env_valen_las_variables_de_la_sesion(tmp_path, monkeypatch):
    """En una máquina sin .env (p. ej. un job con las variables puestas) no se borra nada."""
    (tmp_path / "src").mkdir()
    shutil.copy(config.__file__, tmp_path / "src" / "config.py")
    monkeypatch.setenv("AZURE_OPENAI_DEPLOYMENT_CHAT", "de la sesión")

    copia = runpy.run_path(str(tmp_path / "src" / "config.py"))

    assert copia["despliegue"]("chat") == "de la sesión"
