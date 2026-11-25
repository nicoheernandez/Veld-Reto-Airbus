"""Evaluación con el puntuador oficial · puesto 4.

La organización da el kit de desarrollo (`06_kit_desarrollo_equipos`): `puntuar.py` (el mismo
programa de la nota final) y `clave_desarrollo.csv` (213 defectos en 19 de los 75 documentos).
Ninguno de los dos se sube al repo: van en `datos/kit/` (ignorado).

Este módulo:
- ejecuta el `puntuar.py` oficial sobre `salidas/respuestas.csv` y lee P, R, F1 y cláusulas acertadas;
- añade la lista de fallos (defectos no encontrados y hallazgos sobrantes) usando la misma función
  de emparejamiento del puntuador (`claves`), para convertirlos en issues;
- guarda la medición en `evaluacion/registro.jsonl`;
- reparte aciertos y falsos positivos por origen (qué regla o agente los produjo), leyendo
  `salidas/hallazgos.json`, para saber a qué puesto va cada fallo;
- cuenta los hallazgos en documentos que no están en la clave (los 56 restantes): si ahí salen
  muchos menos (o muchos más) por documento que en los 19 con clave, es señal de sobreajuste.

La nota final usa otro corpus y `--sin-nucleo` (sin los 5 documentos originales): medid con y sin.

Uso:
  python -m evaluacion.evaluar                        # datos/kit/clave_desarrollo.csv vs salidas/respuestas.csv
  python -m evaluacion.evaluar --sin-nucleo --version auditor-v2
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import io
import json
import re
from collections import Counter
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
KIT = RAIZ / "datos" / "kit"
HALLAZGOS = RAIZ / "salidas" / "hallazgos.json"
RE_TOTAL = re.compile(r"Hallazgos presentados: (\d+) \| aciertos: (\d+) \| defectos en la clave: (\d+)")
RE_MET = re.compile(r"Precisi[oó]n ([\d.]+) \| Recall ([\d.]+) \| F1 ([\d.]+) \| cl[aá]usula correcta en aciertos: (\d+)/(\d+)")


def cargar_puntuador(ruta: str | Path = KIT / "puntuar.py"):
    ruta = Path(ruta)
    if not ruta.exists():
        raise FileNotFoundError(f"No está {ruta}. Copia ahí puntuar.py y clave_desarrollo.csv del kit de desarrollo.")
    spec = importlib.util.spec_from_file_location("puntuar_oficial", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def leer_salida(texto: str) -> dict:
    """Saca las métricas del texto que imprime puntuar.py."""
    t, m = RE_TOTAL.search(texto), RE_MET.search(texto)
    if not (t and m):
        raise ValueError(f"No entiendo la salida de puntuar.py:\n{texto}")
    aciertos = int(t.group(2))
    return {
        "presentados": int(t.group(1)), "aciertos": aciertos, "defectos_clave": int(t.group(3)),
        "precision": float(m.group(1)), "recall": float(m.group(2)), "f1": float(m.group(3)),
        "clausula_correcta": round(int(m.group(4)) / aciertos, 3) if aciertos else 0.0,
        "detalle": [l.strip() for l in texto.splitlines() if l.strip().startswith("Recall por")],
    }


def _csv(ruta) -> list[dict]:
    return list(csv.DictReader(open(ruta, encoding="utf-8-sig")))


def origenes(ruta: str | Path | None = HALLAZGOS) -> dict[tuple[str, str], str]:
    """(documento, ubicación o ID de requisito) → quién produjo el hallazgo: 'regla:pxi', 'auditor', 'critico'…

    El CSV oficial no lleva el origen, así que se recupera de `salidas/hallazgos.json` (lo escribe el informe).
    Ese archivo trae todos los hallazgos, no solo los del CSV: se descartan los que no salen en él (veredicto
    distinto de No cumple o rechazados en la revisión) y, si varios señalan lo mismo, se queda el de más
    confianza, como hace el informe al quitar duplicados.
    """
    if not ruta or not Path(ruta).exists():
        return {}
    mejores: dict[tuple[str, str], tuple[float, str]] = {}
    for h in json.loads(Path(ruta).read_text(encoding="utf-8")):
        if h.get("veredicto", "No cumple") != "No cumple" or h.get("revision_humana") == "rechazado":
            continue
        origen = h.get("origen") or "?"
        if origen == "regla":  # las reglas dejan 'regla <nombre>' en la traza
            nombre = next((t.split()[1] for t in h.get("traza", []) if t.startswith("regla ") and len(t.split()) > 1), "")
            origen = f"regla:{nombre}" if nombre else origen
        doc = (h.get("documento") or "").strip()
        confianza = float(h.get("confianza") or 0.0)
        for u in [h.get("ubicacion"), *(h.get("requisito_ids") or [])]:
            if u and ((doc, u.strip()) not in mejores or confianza > mejores[doc, u.strip()][0]):
                mejores[doc, u.strip()] = (confianza, origen)
    return {k: origen for k, (_, origen) in mejores.items()}


def origen_de(mapa: dict[tuple[str, str], str], documento: str, ubicacion: str) -> str:
    """Origen de una fila del CSV. Si el hallazgo no traía ubicación, la fila lleva la del requisito,
    que contiene su ID ('DEM-SEC-002 (§6.5)' contiene 'DEM-SEC-002')."""
    if (documento, ubicacion) in mapa:
        return mapa[(documento, ubicacion)]
    for (d, u), o in mapa.items():
        if d == documento and re.search(rf"(?<![\w-]){re.escape(u)}(?![\w-])", ubicacion):
            return o
    return "?"


def fallos(mod, clave: list[dict], resp: list[dict], mapa_origen: dict | None = None) -> dict:
    """Empareja como puntuar.py (mismo documento + identificador más específico) y lista lo que falla."""
    mapa_origen = mapa_origen or {}
    docs = {g["doc"] for g in clave}
    resp = [r for r in resp if r.get("documento", "").strip() in docs]
    libres = {g["id"]: g for g in clave}
    sobrantes, mal_clausula = [], []
    por_origen: dict[str, Counter] = {}
    for r in resp:
        origen = origen_de(mapa_origen, r.get("documento", "").strip(), r.get("ubicacion", "").strip()) if mapa_origen else "?"
        cuenta = por_origen.setdefault(origen, Counter())
        e, gen = mod.claves(r.get("ubicacion", ""))
        mejor = None
        for g in libres.values():
            if g["doc"] != r.get("documento", "").strip():
                continue
            ge, gg = mod.claves(g["ubicacion"])
            if e & ge:
                mejor = g
                break
            if not (e and ge) and len(gen & gg) > (len(mod.claves(mejor["ubicacion"])[1] & gen) if mejor else 0):
                mejor = g
        if mejor:
            del libres[mejor["id"]]
            cuenta["aciertos"] += 1
            if r.get("clausula", "").strip() != mejor["clausula"]:
                cuenta["clausula_incorrecta"] += 1
                mal_clausula.append(f"{r['documento']} · {r['ubicacion']}: dice {r.get('clausula')}, clave {mejor['clausula']}"
                                    + (f" [{origen}]" if mapa_origen else ""))
        else:
            cuenta["falsos_positivos"] += 1
            sobrantes.append(f"{r['documento']} · {r['ubicacion']} ({r.get('tipo', '')})" + (f" [{origen}]" if mapa_origen else ""))
    no_encontrados = [f"{g['doc']} · {g['ubicacion']} ({g['tipo']}, {g['canal']}, {g['dificultad']})" for g in libres.values()]
    return {"falsos_positivos": sobrantes, "no_detectados": no_encontrados, "clausula_incorrecta": mal_clausula,
            "por_origen": {o: dict(c) for o, c in sorted(por_origen.items())}}


def fuera_de_clave(clave_completa: list[dict], resp: list[dict]) -> dict:
    """Hallazgos en documentos sin clave (no puntúan): sirven para vigilar el sobreajuste.

    Se compara la densidad (hallazgos por documento con hallazgos) dentro y fuera de la clave.
    """
    docs_clave = {g["doc"] for g in clave_completa}
    fuera = Counter(r.get("documento", "").strip() for r in resp if r.get("documento", "").strip() not in docs_clave)
    dentro = Counter(r.get("documento", "").strip() for r in resp if r.get("documento", "").strip() in docs_clave)
    return {
        "hallazgos": sum(fuera.values()),
        "documentos": len(fuera),
        "por_documento": dict(fuera.most_common()),
        "densidad_fuera": round(sum(fuera.values()) / len(fuera), 2) if fuera else 0.0,
        "densidad_dentro": round(sum(dentro.values()) / len(dentro), 2) if dentro else 0.0,
    }


def evaluar(clave: str | Path, respuestas: str | Path, puntuar: str | Path = KIT / "puntuar.py",
            sin_nucleo: bool = False, hallazgos: str | Path | None = HALLAZGOS) -> dict:
    mod = cargar_puntuador(puntuar)
    salida = io.StringIO()
    with redirect_stdout(salida):
        mod.main(str(clave), str(respuestas), sin_nucleo=sin_nucleo)
    r = leer_salida(salida.getvalue())  # P, R, F1 y cláusulas: siempre los del puntuador oficial
    gold_completo = _csv(clave)
    gold = [g for g in gold_completo if g.get("familia") != "00_nucleo"] if sin_nucleo else gold_completo
    resp = _csv(respuestas)
    r.update(fallos(mod, gold, resp, origenes(hallazgos)))
    r["fuera_de_clave"] = fuera_de_clave(gold_completo, resp)
    return r


def registrar(resultado: dict, etiqueta: str, sin_nucleo: bool) -> None:
    """Añade la medición a evaluacion/registro.jsonl para ver la evolución (y enseñarla en el pitch)."""
    linea = {"fecha": datetime.now().isoformat(timespec="minutes"), "version": etiqueta, "sin_nucleo": sin_nucleo,
             **{k: resultado[k] for k in ("precision", "recall", "f1", "clausula_correcta", "presentados", "aciertos")}}
    with open(Path(__file__).parent / "registro.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(linea, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--pred", default="salidas/respuestas.csv")
    p.add_argument("--clave", default=str(KIT / "clave_desarrollo.csv"))
    p.add_argument("--puntuar", default=str(KIT / "puntuar.py"))
    p.add_argument("--sin-nucleo", action="store_true", help="Como la nota final: sin los 5 documentos originales")
    p.add_argument("--version", default="sin-etiqueta", help="Etiqueta para el registro (p. ej. 'auditor-v2')")
    args = p.parse_args()
    r = evaluar(args.clave, args.pred, args.puntuar, args.sin_nucleo)
    registrar(r, args.version, args.sin_nucleo)
    print(f"F1 {r['f1']:.3f} · precisión {r['precision']:.3f} · recall {r['recall']:.3f} · "
          f"cláusula correcta {r['clausula_correcta']:.0%} · {r['aciertos']}/{r['defectos_clave']} defectos")
    for linea in r["detalle"]:
        print("  " + linea)
    if set(r["por_origen"]) - {"?"}:
        print("\nPor origen (aciertos · falsos positivos · cláusula incorrecta):")
        for o, c in r["por_origen"].items():
            print(f"  {o}: {c.get('aciertos', 0)} · {c.get('falsos_positivos', 0)} · {c.get('clausula_incorrecta', 0)}")
    f = r["fuera_de_clave"]
    print(f"\nFuera de la clave (sobreajuste): {f['hallazgos']} hallazgos en {f['documentos']} documentos sin clave · "
          f"{f['densidad_fuera']} por documento frente a {f['densidad_dentro']} en los de la clave")
    for nombre in ("falsos_positivos", "no_detectados", "clausula_incorrecta"):
        if r[nombre]:
            print(f"\n{nombre.replace('_', ' ').capitalize()} ({len(r[nombre])}):")
            for x in r[nombre][:60]:
                print(f"  - {x}")
