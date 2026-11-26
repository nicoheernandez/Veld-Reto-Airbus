"""Inventario de figuras del corpus · puesto 4 (dimensiona la visión del nivel 4).

Recorre los PDF con PyMuPDF y cuenta, por familia (carpeta):
- páginas con imágenes incrustadas y páginas con dibujos vectoriales (ojo: los bordes de las
  tablas también son dibujos vectoriales, así que es una cota superior);
- pies de figura («Figura N.» o «Figura N:» al principio de línea) = figuras que hay que describir;
- páginas que parecen escaneadas (casi sin texto y con imagen): van a OCR (puesto 1), no a visión.

Con los pies estima las llamadas a la visión (una por figura) y el tiempo con 4 y 8 llamadas a la
vez. No recorta ni guarda imágenes: eso es del puesto 1.

Uso:
  python -m evaluacion.inventario_figuras                 # datos/corpus, latencia supuesta 8 s
  python -m evaluacion.inventario_figuras --latencia 5.5  # con la latencia medida de la visión
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

import pymupdf as fitz  # PyMuPDF (el nombre «fitz» está obsoleto)

from evaluacion.evaluar import RAIZ

PIE = re.compile(r"(?m)^\s*Figura\s+(\d+)\s*[.:]")
MIN_TEXTO = 50  # mismo umbral que el extractor para marcar «escaneado»


def inventariar_pdf(ruta: Path) -> dict:
    c = {"pdf": 1, "paginas": 0, "con_imagen": 0, "con_vectorial": 0, "con_pie": 0, "figuras": 0, "escaneadas": 0}
    with fitz.open(ruta) as doc:
        for pagina in doc:
            texto = pagina.get_text()
            imagenes = len(pagina.get_images(full=True))
            pies = set(PIE.findall(texto))
            c["paginas"] += 1
            c["con_imagen"] += imagenes > 0
            c["con_vectorial"] += len(pagina.get_drawings()) > 0
            c["con_pie"] += bool(pies)
            c["figuras"] += len(pies)
            c["escaneadas"] += len(texto.strip()) < MIN_TEXTO and imagenes > 0
    return c


def inventariar(corpus: Path) -> dict[str, dict]:
    familias: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    for pdf in sorted(corpus.rglob("*.pdf")):
        familia = pdf.relative_to(corpus).parts[0] if len(pdf.relative_to(corpus).parts) > 1 else "(raíz)"
        try:
            for k, v in inventariar_pdf(pdf).items():
                familias[familia][k] += v
        except Exception as e:  # un PDF roto no para el inventario
            print(f"  ! {pdf.name}: {type(e).__name__}: {e}", file=sys.stderr)
            familias[familia]["errores"] += 1
    return {f: dict(c) for f, c in sorted(familias.items())}


def tabla_markdown(familias: dict[str, dict]) -> str:
    cols = ["pdf", "paginas", "con_imagen", "con_vectorial", "con_pie", "figuras", "escaneadas"]
    cab = ["Familia", "PDF", "Páginas", "Con imagen", "Con dibujo vectorial", "Con pie de figura", "Figuras", "Escaneadas"]
    filas = ["| " + " | ".join(cab) + " |", "|" + " --- |" * len(cab)]
    total = defaultdict(int)
    for f, c in familias.items():
        filas.append(f"| {f} | " + " | ".join(str(c.get(k, 0)) for k in cols) + " |")
        for k in cols:
            total[k] += c.get(k, 0)
    filas.append("| **Total** | " + " | ".join(f"**{total[k]}**" for k in cols) + " |")
    return "\n".join(filas)


def estimacion(figuras: int, latencia: float) -> str:
    lineas = [f"Llamadas a la visión: {figuras} (una por figura con pie). Latencia supuesta por llamada: {latencia:g} s."]
    for paralelo in (1, 4, 8):
        lineas.append(f"- {paralelo} a la vez: ~{figuras * latencia / paralelo / 60:.1f} min")
    return "\n".join(lineas)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Inventario de figuras del corpus y coste estimado de la visión")
    p.add_argument("corpus", nargs="?", default=str(RAIZ / "datos" / "corpus"))
    p.add_argument("--latencia", type=float, default=8.0, help="Segundos por llamada de visión (estimación)")
    args = p.parse_args(argv)
    corpus = Path(args.corpus)
    if not corpus.exists():
        print(f"No está {corpus}: copia ahí el corpus (03_corpus_trabajo_NIMBUS).")
        return 1
    inicio = time.time()
    familias = inventariar(corpus)
    print(tabla_markdown(familias))
    print()
    print(estimacion(sum(c.get("figuras", 0) for c in familias.values()), args.latencia))
    print(f"\n(inventario en {time.time() - inicio:.0f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
