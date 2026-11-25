"""Evaluación contra el gold · puesto 4.

Mide lo que puntúa el jurado (README del dataset oficial, 25/11):
- Detección (30 %): precisión, recall y F1 de los defectos (filas "No cumple") frente al gold.
  **Un acierto solo cuenta si además cita la cláusula IS.I.OR correcta** → `f1` (oficial).
  También se da `f1_deteccion` (sin mirar la cláusula) para separar fallos de detección de
  fallos de enlace.
- Trazabilidad (20 %): de los defectos detectados, % con la cláusula correcta (`enlazado_correcto`).
- Los requisitos sin defecto deben quedar Cumple: un "No cumple" que no está en el gold es falso positivo.

Formato (el de entrega oficial, `salidas/entrega.json`): lista de filas
  {"requisito_id", "veredicto", "clausula", "justificacion", ...}
También acepta, por compatibilidad, `salidas/hallazgos.json` (lista de Hallazgo) y el gold
antiguo de `fixtures/gold_ejemplo.json` ({"tipo", "requisito_ids", "veredicto", "clausula_id"}).

Las cláusulas se comparan por punto de la norma: 'AMC1 IS.I.OR.245(a)' cuenta como 'IS.I.OR.245'.
Los IDs, sin mayúsculas ni espacios de más.

Uso:
  python -m evaluacion.evaluar --pred salidas/entrega.json --gold evaluacion/gold_practica.json
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from src.agentes.comun import normalizar_id, punto_norma

POSITIVO = "No cumple"
REVISAR = "Requiere revisión"


def _filas(datos: list[dict]) -> list[dict]:
    """Convierte cualquier formato admitido a filas {requisito_id, veredicto, clausula}."""
    filas = []
    for d in datos:
        veredicto = REVISAR if d["veredicto"] == "Revisar" else d["veredicto"]
        if "requisito_id" in d:
            ids, clausulas = [d["requisito_id"]], [d.get("clausula")]
        else:  # Hallazgo o gold antiguo
            ids = d["requisito_ids"]
            clausulas = [c["clausula_id"] for c in d.get("citas", [])] or [d.get("clausula_id")]
        clausula = next((p for p in map(punto_norma, clausulas) if p), None)
        filas += [{"requisito_id": normalizar_id(i), "veredicto": veredicto, "clausula": clausula} for i in ids]
    return filas


def cargar(ruta: str | Path) -> list[dict]:
    return json.loads(Path(ruta).read_text(encoding="utf-8"))


cargar_gold = cargar_pred = cargar


def evaluar(pred: list[dict], gold: list[dict]) -> dict:
    gold_f, pred_f = _filas(gold), _filas(pred)
    # Por requisito: conjunto de cláusulas aceptadas en el gold y citadas en la predicción
    gold_pos: dict[str, set] = {}
    for g in gold_f:
        if g["veredicto"] == POSITIVO:
            gold_pos.setdefault(g["requisito_id"], set()).add(g["clausula"])
    pred_pos: dict[str, set] = {}
    for p in pred_f:
        if p["veredicto"] == POSITIVO:
            pred_pos.setdefault(p["requisito_id"], set()).add(p["clausula"])

    detectados = gold_pos.keys() & pred_pos.keys()
    bien = {k for k in detectados if (gold_pos[k] - {None}) & pred_pos[k] or gold_pos[k] == {None}}
    fp = pred_pos.keys() - gold_pos.keys()
    fn = gold_pos.keys() - pred_pos.keys()

    def prf(vp: int) -> tuple[float, float, float]:
        p = vp / len(pred_pos) if pred_pos else 0.0
        r = vp / len(gold_pos) if gold_pos else 0.0
        return p, r, (2 * p * r / (p + r) if p + r else 0.0)

    precision, recall, f1 = prf(len(bien))
    _, recall_det, f1_det = prf(len(detectados))
    con_clausula = {k for k in detectados if gold_pos[k] - {None}}
    enlazado = len(bien & con_clausula) / len(con_clausula) if con_clausula else 0.0

    return {
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
        "f1_deteccion": round(f1_det, 3),
        "recall_deteccion": round(recall_det, 3),
        "enlazado_correcto": round(enlazado, 3),
        "verdaderos_positivos": len(bien),
        "falsos_positivos": sorted(fp),
        "no_detectados": sorted(fn),
        "mal_enlazados": sorted(
            f"{k}: dice {sorted(map(str, pred_pos[k]))}, gold {sorted(map(str, gold_pos[k]))}" for k in detectados - bien
        ),
        "en_revisar": sorted({p["requisito_id"] for p in pred_f if p["veredicto"] == REVISAR}),
    }


def registrar(resultado: dict, etiqueta: str) -> None:
    """Añade la medición a evaluacion/registro.jsonl para ver la evolución (y enseñarla en el pitch)."""
    linea = {"fecha": datetime.now().isoformat(timespec="minutes"), "version": etiqueta,
             **{k: resultado[k] for k in ("precision", "recall", "f1", "f1_deteccion", "enlazado_correcto")}}
    with open(Path(__file__).parent / "registro.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(linea, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--pred", default="salidas/entrega.json")
    p.add_argument("--gold", default="evaluacion/gold_practica.json")
    p.add_argument("--version", default="sin-etiqueta", help="Etiqueta para el registro (p. ej. 'auditor-v2')")
    args = p.parse_args()
    r = evaluar(cargar_pred(args.pred), cargar_gold(args.gold))
    registrar(r, args.version)
    print(f"F1 {r['f1']:.3f} (oficial, con cláusula) · precisión {r['precision']:.3f} · recall {r['recall']:.3f} · "
          f"F1 detección {r['f1_deteccion']:.3f} · enlazado correcto {r['enlazado_correcto']:.0%}")
    for nombre in ("falsos_positivos", "no_detectados", "mal_enlazados", "en_revisar"):
        if r[nombre]:
            print(f"\n{nombre.replace('_', ' ').capitalize()}:")
            for x in r[nombre]:
                print(f"  - {x}")
