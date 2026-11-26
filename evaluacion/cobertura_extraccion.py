"""Cobertura de la extracción · puesto 4 (es la medida principal del puesto 1).

Pregunta: de las ubicaciones de la clave, ¿cuántas tienen al menos un requisito extraído que
casaría con ellas según el puntuador oficial? Si una ubicación no aparece en la extracción,
ningún agente podrá acertarla después: esta cifra es el techo del recall.

"Casar" se decide igual que en `puntuar.py` (y con su propia función `claves()`, para que no haya
dos definiciones que diverjan): mismo documento (código de portada) y mismo identificador más
específico (ID de requisito o de fila); si alguno de los dos no tiene identificador específico,
basta con compartir tabla, figura o apartado.

Es una cota superior: un mismo requisito (por ejemplo, un apartado «§13») puede cubrir varias
ubicaciones de la clave, mientras que en el puntuador cada hallazgo se empareja una sola vez.

Objetivo del plan: más del 60 % el miércoles y más del 85 % el jueves.

Uso:
  python -m evaluacion.cobertura_extraccion                       # salidas/extraccion/requisitos.json
  python -m evaluacion.cobertura_extraccion --sin-nucleo --faltan 40
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from evaluacion.evaluar import KIT, RAIZ, _csv, cargar_puntuador

REQUISITOS = RAIZ / "salidas" / "extraccion" / "requisitos.json"
OBJETIVOS = {"miércoles": 0.60, "jueves": 0.85}


def casa(claves, ubicacion_requisito: str, ubicacion_clave: str) -> bool:
    """True si el puntuador emparejaría esta ubicación extraída con la de la clave (mismo documento aparte)."""
    esp, gen = claves(ubicacion_requisito)
    esp_c, gen_c = claves(ubicacion_clave)
    if esp & esp_c:
        return True
    return not (esp and esp_c) and bool(gen & gen_c)


def cargar_requisitos(ruta: str | Path) -> list[dict]:
    """Lee la salida del extractor: una lista de Requisito (también acepta {"requisitos": [...]})."""
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    return datos.get("requisitos", []) if isinstance(datos, dict) else datos


def cobertura(requisitos: list, clave: list[dict], claves) -> dict:
    """Cuántas ubicaciones de la clave quedan cubiertas por la extracción, con reparto y lista de las que faltan."""
    por_doc: dict[str, list[str]] = {}
    for r in requisitos:
        r = r if isinstance(r, dict) else r.model_dump()
        doc = (r.get("documento") or "").strip()
        por_doc.setdefault(doc, []).append(r.get("ubicacion") or r.get("id") or "")

    cubiertas, faltan = [], []
    for g in clave:
        ok = any(casa(claves, u, g["ubicacion"]) for u in por_doc.get(g["doc"], []))
        (cubiertas if ok else faltan).append(g)

    def reparto(campo: str) -> dict[str, tuple[int, int]]:
        total, ok = Counter(g[campo] for g in clave), Counter(g[campo] for g in cubiertas)
        return {k: (ok[k], total[k]) for k in sorted(total)}

    docs_clave = sorted({g["doc"] for g in clave})
    return {
        "total": len(clave),
        "cubiertas": len(cubiertas),
        "pct": len(cubiertas) / len(clave) if clave else 0.0,
        "por_familia": reparto("familia"),
        "por_canal": reparto("canal"),
        "por_dificultad": reparto("dificultad"),
        "faltan": [f"{g['doc']} · {g['ubicacion']} ({g['canal']}, {g['tipo']})" for g in faltan],
        # Documentos de la clave sin ningún requisito: casi siempre es que Requisito.documento no lleva
        # el código de portada (lleva el nombre del archivo, o va vacío).
        "docs_sin_extraccion": [d for d in docs_clave if d not in por_doc],
        "requisitos": len(requisitos),
        "documentos_extraidos": len([d for d in por_doc if d]),
    }


def _linea(nombre: str, reparto: dict[str, tuple[int, int]]) -> str:
    return f"  {nombre}: " + " · ".join(f"{k} {a}/{t}" for k, (a, t) in reparto.items())


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="% de ubicaciones de la clave que aparecen en la extracción")
    p.add_argument("--requisitos", default=str(REQUISITOS))
    p.add_argument("--clave", default=str(KIT / "clave_desarrollo.csv"))
    p.add_argument("--puntuar", default=str(KIT / "puntuar.py"))
    p.add_argument("--sin-nucleo", action="store_true", help="Sin los 5 documentos del núcleo, como la nota final")
    p.add_argument("--faltan", type=int, default=30, help="Cuántas ubicaciones no cubiertas listar (0 = todas)")
    args = p.parse_args(argv)

    if not Path(args.requisitos).exists():
        print(f"No está {args.requisitos}. Lo genera el puesto 1 con: python -m src.agentes.extractor datos/corpus")
        return 1
    mod = cargar_puntuador(args.puntuar)
    clave = _csv(args.clave)
    if args.sin_nucleo:
        clave = [g for g in clave if g.get("familia") != "00_nucleo"]
    r = cobertura(cargar_requisitos(args.requisitos), clave, mod.claves)

    objetivos = " · ".join(f"{d} {v:.0%} {'✓' if r['pct'] > v else '✗'}" for d, v in OBJETIVOS.items())
    print(f"Cobertura de la extracción{' (sin núcleo)' if args.sin_nucleo else ''}: "
          f"{r['cubiertas']}/{r['total']} = {r['pct']:.1%}   (objetivo {objetivos})")
    print(f"  {r['requisitos']} requisitos extraídos de {r['documentos_extraidos']} documentos")
    for nombre in ("por_canal", "por_familia", "por_dificultad"):
        print(_linea(nombre.replace("_", " "), r[nombre]))
    if r["docs_sin_extraccion"]:
        print(f"\nDocumentos de la clave sin ningún requisito ({len(r['docs_sin_extraccion'])}): "
              + ", ".join(r["docs_sin_extraccion"]))
        print("  → revisa que Requisito.documento sea el código de portada, no el nombre del archivo")
    if r["faltan"]:
        lista = r["faltan"] if args.faltan == 0 else r["faltan"][: args.faltan]
        print(f"\nUbicaciones de la clave sin requisito que case ({len(r['faltan'])}, se muestran {len(lista)}):")
        for x in lista:
            print(f"  - {x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
