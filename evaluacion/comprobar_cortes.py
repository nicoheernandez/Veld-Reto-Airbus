"""Comprueba los cortes de columnas fundidas por el OCR contra el PDF limpio (issue-64). Solo para medir: usa el corpus
limpio, que en el corpus oculto no existe, así que nunca va dentro del grafo.

Para cada escaneado degradado («<original>_ESCANEADO.pdf») cuyo original está en el corpus limpio, lee sus tablas del
OCR en caché, las parte con `partir_columnas_fundidas` y, para cada tabla partida, busca su gemela en el original
(misma página; entre las de esa página, la de cabeceras más parecidas, que es su orden). Un corte es correcto si la
tabla partida tiene el mismo número de columnas y las mismas cabeceras (casefold y espacios) que la gemela. Si solo
difieren letras de alguna cabecera (parecido ≥ 0,6), es «cabecera mal leída», no un corte incorrecto.

Uso: python -m evaluacion.comprobar_cortes <corpus limpio> <nombre>=<corpus degradado> ...
"""

from __future__ import annotations

import sys
from difflib import SequenceMatcher
from pathlib import Path

from src.agentes import extractor as ex

PARECIDO_MIN = 0.6


def _norm(c: str) -> str:
    return " ".join(c.split()).casefold()


def _parecido(a: list[str], b: list[str]) -> float:
    return SequenceMatcher(None, " | ".join(map(_norm, a)), " | ".join(map(_norm, b))).ratio()


def tablas_ocr(ruta: Path) -> list[tuple[ex.Tabla, list[str]]]:
    """(tabla ya partida, cabecera antes del corte) de un escaneado, con el OCR de la caché."""
    res = ex.ocr(str(ruta))
    if res is None:
        return []
    factor = {p["pageNumber"]: 72.0 for p in res.get("pages", []) if isinstance(p, dict)}
    tablas = [t for t in (ex._tabla_ocr(t, res.get("content", ""), factor, {}) for t in res.get("tables", [])) if t]
    antes = [list(t.filas[0]) if t.filas else [] for t in tablas]
    ex.partir_columnas_fundidas(tablas)
    return list(zip(tablas, antes))


def gemela(tabla: ex.Tabla, limpias: list[ex.Tabla]) -> ex.Tabla | None:
    candidatas = [t for t in limpias if t.pagina == tabla.pagina and t.filas] or [t for t in limpias if t.filas]
    return max(candidatas, key=lambda t: _parecido(t.filas[0], tabla.filas[0]), default=None)


def comprobar(limpio: Path, degradado: Path) -> list[dict]:
    originales = {p.name: p for p in ex.rutas_pdf(limpio)}
    out = []
    for ruta in ex.rutas_pdf(degradado):
        original = originales.get(ruta.name.replace("_ESCANEADO.pdf", ".pdf"))
        if original is None or original.name == ruta.name or not ex.es_escaneado(str(ruta)):
            continue
        limpias = ex._leer_cache(str(original), original.stat().st_mtime).tablas
        for tabla, antes in tablas_ocr(ruta):
            despues = tabla.filas[0]
            if despues == antes:
                continue
            g = gemela(tabla, limpias)
            cab_limpia = g.filas[0] if g else []
            if len(despues) != len(cab_limpia):
                veredicto = "incorrecto"
            elif list(map(_norm, despues)) == list(map(_norm, cab_limpia)):
                veredicto = "correcto"
            elif all(SequenceMatcher(None, _norm(a), _norm(b)).ratio() >= PARECIDO_MIN or len(a) <= 2 >= len(b)
                     for a, b in zip(despues, cab_limpia)):  # «1» por «I»: una o dos letras no dan parecido
                veredicto = "cabecera mal leída"
            else:
                veredicto = "incorrecto"
            out.append({"documento": ruta.name.split("_")[2], "pagina": tabla.pagina, "antes": antes, "despues": despues,
                        "limpio": cab_limpia, "veredicto": veredicto, "cortes": len(despues) - len(antes)})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ex.OCR_ACTIVO = True
    limpio = Path(sys.argv[1])
    for arg in sys.argv[2:]:
        nombre, carpeta = arg.split("=", 1)
        filas = comprobar(limpio, Path(carpeta))
        bien = sum(f["veredicto"] == "correcto" for f in filas)
        mal_leida = sum(f["veredicto"] == "cabecera mal leída" for f in filas)
        print(f"== {nombre}: {bien} tablas partidas como en el limpio + {mal_leida} con cabecera mal leída, "
              f"de {len(filas)}")
        for f in filas:
            if f["veredicto"] != "correcto":
                print(f"   [{f['veredicto']}] {f['documento']} p.{f['pagina']}: {f['antes']} → {f['despues']} "
                      f"· limpio: {f['limpio']}")
