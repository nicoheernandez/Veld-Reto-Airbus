"""Qué PDF hay en lo elegido y cómo se escribe una ruta sin decir nada de la máquina.

`listar_pdf` es la única lista de PDF de una ruta: la usan `grafo.buscar_pdf` (qué se audita, con criba o sin ella) y
`criba.cribar` (qué se criba), así que la criba nunca cambia qué se audita, solo decide sobre lo mismo.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

OCULTO = "oculto: el nombre empieza por punto"


@dataclass(frozen=True)
class Pdf:
    ruta: Path  # tal como se pasa al grafo: lo elegido + lo de dentro
    carpeta: str = ""  # subcarpeta dentro de la carpeta elegida ('' en su raíz o si se eligió el archivo)
    motivo: str = ""  # '' = entra; si no, por qué se deja fuera sin abrirlo


def listar_pdf(rutas: list[str | Path] | str | Path | None, exigir: bool = False) -> list[Pdf]:
    """Los PDF de lo elegido, en el orden en que se auditan.

    - Una carpeta: sus archivos .pdf (con la extensión en mayúsculas o en minúsculas), también en subcarpetas,
      ordenados por la ruta como texto. Los que empiezan por punto ('._x.pdf' de macOS, '.x.pdf') salen con
      `motivo` = OCULTO: no se auditan, pero se dice por qué.
    - Un archivo nombrado entra tal cual (lo que no sea un PDF lo dirá quien lo abra).
    - El mismo archivo dos veces (otra forma de la ruta), una sola.

    `exigir`: FileNotFoundError si una ruta no existe o una carpeta no tiene ningún PDF que entre. Sin `exigir`, lo
    que no existe se salta.
    """
    if rutas is None:
        return []
    if isinstance(rutas, (str, Path)):
        rutas = [rutas]
    out, vistos = [], set()
    for d in rutas:
        p = Path(d)
        if p.is_dir():
            encontrados = [Pdf(x, _carpeta(x, p), OCULTO if x.name.startswith(".") else "")
                           for x in sorted(p.rglob("*"), key=str) if x.suffix.lower() == ".pdf" and x.is_file()]
            if exigir and not any(not x.motivo for x in encontrados):
                raise FileNotFoundError(f"No hay ningún PDF en {d}")
        elif p.is_file():
            encontrados = [Pdf(p)]
        elif exigir:
            raise FileNotFoundError(f"No existe {d}")
        else:
            encontrados = []
        for x in encontrados:
            k = os.path.normcase(os.path.abspath(x.ruta))
            if k not in vistos:
                vistos.add(k)
                out.append(x)
    return out


def ruta_publica(ruta: str | Path, respaldo: str | None = None) -> str:
    """La ruta relativa a la carpeta de trabajo, la del proyecto ('datos/corpus/…'), o, si queda fuera (otra unidad,
    '../…', una ruta de red), `respaldo` (la ruta dentro de lo que se eligió, 'familia/archivo.pdf') o solo el nombre
    del archivo: la carpeta de arriba puede ser la del usuario (~/informe.pdf → 'informe.pdf', no 'pacom/…'). Lo que
    se escribe en una salida no dice nada de la máquina."""
    if not ruta:
        return ""
    try:
        relativa = Path(os.path.relpath(ruta)).as_posix()
    except ValueError:  # otra unidad
        relativa = ".."
    if relativa != ".." and not relativa.startswith("../") and not Path(relativa).is_absolute():
        return relativa
    if respaldo:
        return respaldo
    return re.split(r"[\\/]", str(ruta).rstrip("\\/"))[-1]


def sustituir(tmp: str | Path, destino: str | Path, espera: float = 2.0) -> None:
    """os.replace, reintentando unos instantes si Windows no deja (PermissionError): no se puede sustituir un archivo
    que otro tiene abierto, aunque sea para leerlo un momento (Veld lee progreso.json mientras el grafo lo escribe).
    Si sigue sin poder, lanza el último error y borra el temporal."""
    limite = time.monotonic() + espera
    while True:
        try:
            os.replace(tmp, destino)
            return
        except PermissionError:
            if time.monotonic() >= limite:
                Path(tmp).unlink(missing_ok=True)
                raise
            time.sleep(0.02)


def en_carpeta_oculta(pdf: Pdf) -> bool:
    """El PDF está dentro de una subcarpeta oculta de lo elegido (empieza por punto, '.git/…', o es '__MACOSX'). La CLI
    lo audita; la página de Veld no lo sube (`web.analisis.limpiar_ruta`)."""
    return any(p.startswith(".") or p == "__MACOSX" for p in pdf.carpeta.split("/") if p)


def _carpeta(archivo: Path, raiz: Path) -> str:
    rel = archivo.parent.relative_to(raiz).as_posix()
    return "" if rel == "." else rel
