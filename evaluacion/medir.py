"""Medida de integración en un solo comando · puesto 4.

1. Ejecuta el grafo sobre una carpeta (salvo con --solo-evaluar) y cronometra cuánto tarda.
2. Comprueba que `salidas/respuestas.csv` es de esta ejecución: nunca se mide un CSV viejo.
3. Evalúa con el puntuador oficial con y sin núcleo, igual que `evaluacion.evaluar`.
4. Imprime la línea para `evaluacion/NOTAS.md` y, con --anotar, la añade en «Referencia en main».

Uso:
  python -m evaluacion.medir datos/corpus --version main-2130 --anotar
  python -m evaluacion.medir --solo-evaluar --version auditor-v2
  python -m evaluacion.medir datos/corpus --args-grafo "--lote"      # argumentos extra para src.grafo
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from evaluacion.evaluar import KIT, RAIZ, evaluar, registrar

RESPUESTAS = RAIZ / "salidas" / "respuestas.csv"
NOTAS = Path(__file__).parent / "NOTAS.md"
SECCION = "## Referencia en main"
PENDIENTE = "- (sin medición real todavía)"


def version_git() -> str:
    """Hash corto del commit medido (o '?' si git no responde, p. ej. por safe.directory)."""
    try:
        r = subprocess.run(["git", "-c", f"safe.directory={RAIZ.as_posix()}", "rev-parse", "--short", "HEAD"],
                           cwd=RAIZ, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or "?"
    except Exception:
        return "?"


def ejecutar_grafo(carpeta: str, extra: list[str]) -> float:
    """Lanza `python -m src.grafo <carpeta>` y devuelve los segundos. Si falla, aborta sin evaluar."""
    inicio = time.time()
    proc = subprocess.run([sys.executable, "-m", "src.grafo", carpeta, *extra], cwd=RAIZ)
    duracion = time.time() - inicio
    if proc.returncode != 0:
        raise SystemExit(f"El grafo terminó con error (código {proc.returncode}) tras {duracion:.0f} s: no se mide.")
    if not RESPUESTAS.exists() or RESPUESTAS.stat().st_mtime < inicio:
        raise SystemExit(f"El grafo no ha escrito {RESPUESTAS} en esta ejecución: no se mide un CSV viejo.")
    return duracion


def linea_notas(version: str, commit: str, con: dict, sin: dict, segundos: float | None) -> str:
    def m(r: dict) -> str:
        return (f"F1 {r['f1']:.3f} · P {r['precision']:.3f} · R {r['recall']:.3f} · "
                f"cláusula {r['clausula_correcta']:.0%} · {r['aciertos']}/{r['defectos_clave']}")
    f = sin["fuera_de_clave"]
    partes = [datetime.now().strftime("%Y-%m-%d %H:%M"), f"{version} ({commit})", f"sin núcleo: {m(sin)}",
              f"con núcleo: {m(con)}", f"fuera de clave {f['hallazgos']} hallazgos en {f['documentos']} docs"]
    if segundos is not None:
        partes.append(f"grafo {segundos:.0f} s")
    return "- " + " · ".join(partes)


def anotar(linea: str, notas: Path = NOTAS) -> None:
    """Añade la línea al final de la sección «Referencia en main» (quita el marcador de «sin medición»)."""
    lineas = notas.read_text(encoding="utf-8").splitlines()
    if SECCION not in lineas:
        lineas += ["", SECCION]
    inicio = lineas.index(SECCION)
    fin = next((i for i in range(inicio + 1, len(lineas)) if lineas[i].startswith("## ")), len(lineas))
    while fin > inicio + 1 and not lineas[fin - 1].strip():  # deja la línea en blanco antes de la sección siguiente
        fin -= 1
    lineas.insert(fin, linea)
    lineas = [l for l in lineas if l.strip() != PENDIENTE]
    notas.write_text("\n".join(lineas) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Ejecuta el grafo y mide con el puntuador oficial, con y sin núcleo")
    p.add_argument("carpeta", nargs="?", default="datos/corpus", help="PDF o carpeta que se audita")
    p.add_argument("--version", default="sin-etiqueta", help="Etiqueta: 'main-2130', 'auditor-v2'…")
    p.add_argument("--solo-evaluar", action="store_true", help="No ejecuta el grafo: mide el respuestas.csv que haya")
    p.add_argument("--args-grafo", default="", help="Argumentos extra para src.grafo, entre comillas")
    p.add_argument("--anotar", action="store_true", help="Añade la línea a evaluacion/NOTAS.md")
    args = p.parse_args(argv)

    segundos = None if args.solo_evaluar else ejecutar_grafo(args.carpeta, shlex.split(args.args_grafo))
    if not RESPUESTAS.exists():
        print(f"No está {RESPUESTAS}: ejecuta antes el grafo.")
        return 1
    clave = KIT / "clave_desarrollo.csv"
    resultados = {}
    for sin_nucleo in (True, False):
        r = evaluar(clave, RESPUESTAS, sin_nucleo=sin_nucleo)
        registrar(r, args.version, sin_nucleo)
        resultados[sin_nucleo] = r

    linea = linea_notas(args.version, version_git(), resultados[False], resultados[True], segundos)
    print(linea)
    print("\nFallos para repartir por puesto: python -m evaluacion.evaluar --sin-nucleo")
    if args.anotar:
        anotar(linea)
        print(f"Anotado en {NOTAS.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
