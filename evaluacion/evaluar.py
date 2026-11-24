"""Evaluación contra el gold · puesto 4.

Mide lo que puntúa el jurado:
- Detección (30 %): precisión, recall y F1 de los hallazgos positivos
  (incumplimientos e inconsistencias) frente al gold.
- Trazabilidad (20 %): de los incumplimientos detectados, % enlazados a la cláusula correcta.
Y lista los fallos concretos para repartirlos como issues.

El formato del gold real se confirma el miércoles; adapta `cargar_gold` si cambia.
Formato propio (fixtures/gold_ejemplo.json): lista de
  {"tipo", "requisito_ids", "veredicto", "clausula_id"}

Uso:
  python -m evaluacion.evaluar --pred salidas/hallazgos.json --gold fixtures/gold_ejemplo.json
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

POSITIVO = "No cumple"


def _clave(tipo: str, requisitos: list[str]) -> tuple[str, frozenset[str]]:
    return tipo, frozenset(requisitos)


def cargar_gold(ruta: str | Path) -> list[dict]:
    return json.loads(Path(ruta).read_text(encoding="utf-8"))


def cargar_pred(ruta: str | Path) -> list[dict]:
    return json.loads(Path(ruta).read_text(encoding="utf-8"))


def evaluar(pred: list[dict], gold: list[dict]) -> dict:
    gold_pos = {_clave(g["tipo"], g["requisito_ids"]): g for g in gold if g["veredicto"] == POSITIVO}
    pred_pos = {_clave(p["tipo"], p["requisito_ids"]): p for p in pred if p["veredicto"] == POSITIVO}

    vp = gold_pos.keys() & pred_pos.keys()
    fp = pred_pos.keys() - gold_pos.keys()
    fn = gold_pos.keys() - pred_pos.keys()

    precision = len(vp) / len(pred_pos) if pred_pos else 0.0
    recall = len(vp) / len(gold_pos) if gold_pos else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    # Trazabilidad: solo hallazgos de cumplimiento acertados con cláusula esperada
    con_clausula = [k for k in vp if gold_pos[k].get("clausula_id")]
    bien_enlazados = [
        k for k in con_clausula
        if gold_pos[k]["clausula_id"] in {c["clausula_id"] for c in pred_pos[k].get("citas", [])}
    ]
    enlazado = len(bien_enlazados) / len(con_clausula) if con_clausula else 0.0

    revisar = [p for p in pred if p["veredicto"] == "Revisar"]
    fmt = lambda k: f"{k[0]} {sorted(k[1])}"
    return {
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
        "enlazado_correcto": round(enlazado, 3),
        "verdaderos_positivos": len(vp),
        "falsos_positivos": [fmt(k) for k in sorted(fp, key=fmt)],
        "no_detectados": [fmt(k) for k in sorted(fn, key=fmt)],
        "mal_enlazados": [fmt(k) for k in sorted(set(con_clausula) - set(bien_enlazados), key=fmt)],
        "en_revisar": [f"{p['tipo']} {p['requisito_ids']}" for p in revisar],
    }


def registrar(resultado: dict, etiqueta: str) -> None:
    """Añade la medición a evaluacion/registro.jsonl para ver la evolución (y enseñarla en el pitch)."""
    linea = {"fecha": datetime.now().isoformat(timespec="minutes"), "version": etiqueta,
             **{k: resultado[k] for k in ("precision", "recall", "f1", "enlazado_correcto")}}
    with open(Path(__file__).parent / "registro.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(linea, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--pred", default="salidas/hallazgos.json")
    p.add_argument("--gold", default="fixtures/gold_ejemplo.json")
    p.add_argument("--version", default="sin-etiqueta", help="Etiqueta para el registro (p. ej. 'auditor-v2')")
    args = p.parse_args()
    r = evaluar(cargar_pred(args.pred), cargar_gold(args.gold))
    registrar(r, args.version)
    print(f"F1 {r['f1']:.3f} · precisión {r['precision']:.3f} · recall {r['recall']:.3f} · "
          f"enlazado correcto {r['enlazado_correcto']:.0%}")
    for nombre in ("falsos_positivos", "no_detectados", "mal_enlazados", "en_revisar"):
        if r[nombre]:
            print(f"\n{nombre.replace('_', ' ').capitalize()}:")
            for x in r[nombre]:
                print(f"  - {x}")
