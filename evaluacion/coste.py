"""Coste de Azure de una ejecución del grafo · puesto 4.

Cuenta, por pieza (auditor, figuras, extractor, servicios), las llamadas a Azure OpenAI y sus tokens (entrada,
entrada cacheada por Azure, salida y razonamiento), y las páginas que pasan por el OCR de Document Intelligence.
No toca el código de nadie: envuelve, solo durante la medida, los tres puntos por los que pasa todo
(`chat.completions.create`, `chat.completions.parse` y `begin_analyze_document`) y ejecuta el grafo en este proceso.

Con `--frio` aparta antes las cachés (`cache/` y `datos/cache/`) a una carpeta de copia fuera del repo: es el coste
del corpus oculto, donde no hay caché. Sin `--frio`, lo que ya esté en caché no se llama y no cuesta.

Los euros salen solo si se dan los precios (por millón de tokens y por mil páginas): no los inventamos.

Uso:
  python -m evaluacion.coste datos/corpus --frio
  python -m evaluacion.coste datos/corpus --precio-entrada 1.1 --precio-cacheada 0.28 --precio-salida 4.4 --precio-ocr 9.2
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from evaluacion.evaluar import RAIZ

DATOS = RAIZ / "datos"
CAMPOS = ("llamadas", "entrada", "cacheada", "salida", "razonamiento")
uso: dict[str, Counter] = defaultdict(Counter)
_cerrojo = threading.Lock()


def quien() -> str:
    """El módulo de `src` que ha hecho la llamada ('auditor', 'figuras', 'extractor', 'servicios'…)."""
    marco = sys._getframe(2)
    while marco is not None:
        modulo = marco.f_globals.get("__name__", "")
        if modulo.startswith("src."):
            return modulo.split(".")[-1]
        marco = marco.f_back
    return "otro"


def apuntar(pieza: str, respuesta) -> None:
    u = getattr(respuesta, "usage", None)
    detalle_e = getattr(u, "prompt_tokens_details", None)
    detalle_s = getattr(u, "completion_tokens_details", None)
    with _cerrojo:
        c = uso[pieza]
        c["llamadas"] += 1
        c["entrada"] += getattr(u, "prompt_tokens", 0) or 0
        c["salida"] += getattr(u, "completion_tokens", 0) or 0
        c["cacheada"] += getattr(detalle_e, "cached_tokens", 0) or 0
        c["razonamiento"] += getattr(detalle_s, "reasoning_tokens", 0) or 0


def apuntar_ocr(paginas: int) -> None:
    with _cerrojo:
        uso["ocr"]["llamadas"] += 1
        uso["ocr"]["paginas"] += paginas


def instrumentar() -> None:
    """Envuelve los tres puntos de llamada. Una llamada que falla no se cuenta (no se cobra… o no lo sabemos)."""
    from openai.resources.chat.completions import Completions

    for nombre in ("create", "parse"):
        original = getattr(Completions, nombre)
        if getattr(original, "_medido", False):
            continue

        def envoltura(self, *a, _original=original, **k):
            pieza = quien()
            respuesta = _original(self, *a, **k)
            apuntar(pieza, respuesta)
            return respuesta

        envoltura._medido = True
        setattr(Completions, nombre, envoltura)

    try:
        from azure.ai.documentintelligence import DocumentIntelligenceClient
    except ImportError:
        return
    original = DocumentIntelligenceClient.begin_analyze_document
    if getattr(original, "_medido", False):
        return

    def analizar(self, *a, **k):
        poller = original(self, *a, **k)
        resultado = poller.result

        def contar(*ra, **rk):
            r = resultado(*ra, **rk)
            apuntar_ocr(len(getattr(r, "pages", None) or []))
            return r

        poller.result = contar
        return poller

    analizar._medido = True
    DocumentIntelligenceClient.begin_analyze_document = analizar


def apartar_caches(destino: Path) -> list[str]:
    """Mueve `cache/` y `datos/cache/` a `destino` (fuera del repo). Devuelve qué se ha movido."""
    movidas = []
    for origen, nombre in ((RAIZ / "cache", "cache"), (DATOS / "cache", "datos_cache")):
        if origen.exists():
            destino.mkdir(parents=True, exist_ok=True)
            origen.rename(destino / nombre)
            movidas.append(f"{origen.relative_to(RAIZ)} → {destino / nombre}")
    return movidas


def euros(datos: dict[str, Counter], precios: dict[str, float | None]) -> float | None:
    """€ con precios por millón de tokens (entrada sin cachear, cacheada, salida) y por mil páginas de OCR."""
    if any(precios[p] is None for p in ("entrada", "cacheada", "salida")):
        return None
    total = 0.0
    for pieza, c in datos.items():
        if pieza == "ocr":
            continue
        total += ((c["entrada"] - c["cacheada"]) * precios["entrada"] + c["cacheada"] * precios["cacheada"]
                  + c["salida"] * precios["salida"]) / 1e6
    if datos.get("ocr", {}).get("paginas"):
        if precios.get("ocr") is None:
            return None
        total += datos["ocr"]["paginas"] * precios["ocr"] / 1000
    return total


def tabla(datos: dict[str, Counter], documentos: int) -> list[str]:
    lineas = ["| Pieza | Llamadas | Tokens entrada | De ellos cacheados por Azure | Tokens salida | De ellos razonamiento |",
              "| --- | --- | --- | --- | --- | --- |"]
    total = Counter()
    for pieza in sorted(p for p in datos if p != "ocr"):
        c = datos[pieza]
        total.update({k: c[k] for k in CAMPOS})
        lineas.append(f"| {pieza} | {c['llamadas']} | {c['entrada']:,} | {c['cacheada']:,} | {c['salida']:,} | "
                      f"{c['razonamiento']:,} |".replace(",", "."))
    lineas.append(f"| **total** | {total['llamadas']} | {total['entrada']:,} | {total['cacheada']:,} | "
                  f"{total['salida']:,} | {total['razonamiento']:,} |".replace(",", "."))
    if "ocr" in datos:
        lineas.append(f"\nOCR (Document Intelligence): {datos['ocr']['llamadas']} documentos, {datos['ocr']['paginas']} páginas.")
    if documentos:
        lineas.append(f"Por documento ({documentos} PDF): {total['entrada'] / documentos:,.0f} tokens de entrada y "
                      f"{total['salida'] / documentos:,.0f} de salida.".replace(",", "."))
    return lineas


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Tokens, páginas de OCR y coste de Azure de una ejecución del grafo")
    p.add_argument("carpeta", nargs="?", default="datos/corpus")
    p.add_argument("--frio", action="store_true", help="Aparta antes cache/ y datos/cache/ (coste del corpus oculto)")
    p.add_argument("--salida", help="Carpeta de salida del grafo (por defecto, una temporal: no pisa salidas/)")
    p.add_argument("--precio-entrada", type=float, help="€ por millón de tokens de entrada sin cachear")
    p.add_argument("--precio-cacheada", type=float, help="€ por millón de tokens de entrada cacheados por Azure")
    p.add_argument("--precio-salida", type=float, help="€ por millón de tokens de salida (incluye razonamiento)")
    p.add_argument("--precio-ocr", type=float, help="€ por mil páginas de Document Intelligence (prebuilt-layout)")
    args = p.parse_args(argv)

    if args.frio:
        copia = RAIZ.parent / f"cache_respaldo_coste_{datetime.now():%d%m_%H%M}"
        for m in apartar_caches(copia):
            print(f"Caché apartada: {m}")
    instrumentar()
    from src import grafo

    salida = args.salida or tempfile.mkdtemp(prefix="coste_")
    inicio = time.perf_counter()
    codigo = grafo.main([args.carpeta, "--salida", salida])
    segundos = time.perf_counter() - inicio
    documentos = len(list(Path(args.carpeta).rglob("*.pdf"))) if Path(args.carpeta).is_dir() else 1
    precios = {"entrada": args.precio_entrada, "cacheada": args.precio_cacheada, "salida": args.precio_salida,
               "ocr": args.precio_ocr}
    coste = euros(uso, precios)

    print(f"\nCoste de Azure de esta ejecución ({'en frío' if args.frio else 'con la caché que hubiera'}, "
          f"{documentos} PDF, {segundos:.0f} s, código {codigo}):\n")
    print("\n".join(tabla(uso, documentos)))
    if coste is not None:
        print(f"\nCoste: {coste:.2f} € por ejecución · {coste / documentos * 100:.1f} céntimos por documento.")
    else:
        print("\nSin precios no se calculan euros (--precio-entrada, --precio-cacheada, --precio-salida, --precio-ocr).")
    registro = {"fecha": datetime.now().isoformat(timespec="seconds"), "frio": args.frio, "documentos": documentos,
                "segundos": round(segundos), "codigo": codigo, "uso": {k: dict(v) for k, v in uso.items()},
                "precios": precios, "euros": coste}
    (Path(salida) / "coste.json").write_text(json.dumps(registro, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Detalle en {Path(salida) / 'coste.json'}")
    return codigo


if __name__ == "__main__":
    sys.exit(main())
