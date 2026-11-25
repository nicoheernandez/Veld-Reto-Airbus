"""Diagnóstico de la extracción · puesto 1 (acordado con el puesto 4).

¿Cuántas ubicaciones de la clave de desarrollo tienen un `Requisito` extraído que las case? Si una ubicación no
está en la extracción, ningún agente podrá acertarla. Se empareja **igual que el puntuador oficial**: se importa
`claves()` de `datos/kit/puntuar.py` y se aplica su regla (mismo documento y mismo identificador específico; si una
de las dos ubicaciones no tiene identificador específico, coincidencia de claves genéricas: tabla, figura, §…).

Clasificación de cada ubicación de la clave:
- exacta: un requisito comparte el ID específico o contiene todas las claves genéricas de la clave.
- parcial: solo comparte parte de las claves genéricas (el puntuador podría emparejarlo, pero es frágil).
- falta: ningún requisito la casa.
- no extraíble: ninguna clave reconocible por el puntuador ('Documento') o el ID de la clave no aparece en el texto
  del documento (filas que faltan, p. ej. 'Tabla 1 (falta E-1242)'): solo la puede generar un agente. No cuenta en el
  denominador del objetivo, pero se lista.

Uso:
    python -m src.agentes.diagnostico_extraccion [--sin-nucleo] [--requisitos salidas/extraccion/requisitos.json]
    python -m src.agentes.diagnostico_extraccion --extraer datos/corpus   # extrae en el momento
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from src.config import DATOS, SALIDAS
from src.esquemas import Requisito

KIT = DATOS / "kit"
NUCLEO = "00_nucleo"
OBJETIVO = 0.95
# Claves genéricas del puntuador que describen y no ubican: no se exigen para considerar una coincidencia exacta.
DESCRIPTORES = {"documento completo", "procedimiento completo"}


def cargar_puntuador(ruta: Path = KIT / "puntuar.py"):
    spec = importlib.util.spec_from_file_location("puntuar_oficial", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@dataclass
class Resultado:
    gold: dict
    estado: str  # exacta | parcial | falta | no_extraible
    casa_con: str | None = None
    motivo: str = ""  # por qué falta (o es parcial / no extraíble)


def motivo(r: Resultado, reqs: list[Requisito], claves, texto_doc: str | None) -> str:
    """Explicación de una ubicación que no casa, para saber dónde mirar."""
    ge, gg = claves(r.gold["ubicacion"])
    if r.estado == "no_extraible":
        return ("la ubicación no tiene ninguna clave que reconozca el puntuador" if not ge and not gg
                else "el ID no aparece en el texto del documento: solo lo puede generar un agente")
    if r.estado == "parcial":
        return f"solo comparte parte de las claves genéricas con «{r.casa_con}»"
    if not reqs:
        if not texto_doc:
            return "documento sin texto: escaneado sin OCR o PDF no extraído"
        return "ningún requisito con ese código de documento (¿código de portada mal leído?)"
    if ge:
        if texto_doc and any(x in texto_doc for x in ge):
            return f"{', '.join(sorted(ge))} está en el texto pero ningún requisito lo lleva en la ubicación"
        return f"{', '.join(sorted(ge))} no se encuentra en el texto (¿OCR?)"
    tienen = set().union(*(claves(x.ubicacion or x.id)[1] for x in reqs))
    faltan = sorted(gg - DESCRIPTORES - tienen)
    return f"ningún requisito con {', '.join(faltan) or 'esas claves juntas'}"


def clasificar(gold: dict, reqs: list[Requisito], claves, texto_doc: str | None = None) -> Resultado:
    ge, gg = claves(gold["ubicacion"])
    if not ge and not gg:
        return Resultado(gold, "no_extraible")
    # Cada lado de '↔' es una ubicación completa; basta con casar uno. Los descriptores no son ubicación.
    lados = [gen - DESCRIPTORES for lado in gold["ubicacion"].split("↔") for gen in [claves(lado)[1]]]
    lados = [x for x in lados if x] or [gg - DESCRIPTORES]
    parcial = None
    for r in reqs:
        u = r.ubicacion or r.id
        e, g = claves(u)
        if e & ge:
            return Resultado(gold, "exacta", u)
        if not (e and ge) and g & gg:
            if any(lado <= g for lado in lados):
                return Resultado(gold, "exacta", u)
            parcial = parcial or u
    if parcial:
        return Resultado(gold, "parcial", parcial)
    # Solo se puede afirmar que el ID no está en el documento si el documento tiene texto (un escaneado sin OCR no).
    if ge and texto_doc and len(texto_doc) > 500 and not any(x in texto_doc for x in ge):
        return Resultado(gold, "no_extraible")
    return Resultado(gold, "falta")


def diagnosticar(requisitos: list[Requisito], clave: Path = KIT / "clave_desarrollo.csv", sin_nucleo: bool = False,
                 textos: dict[str, str] | None = None, documentos: set[str] | None = None) -> list[Resultado]:
    """Clasifica cada fila de la clave. `textos` = {código: texto completo} para detectar IDs ausentes del documento.
    `documentos`: limitar a estos códigos (p. ej. los extraídos)."""
    claves = cargar_puntuador(clave.parent / "puntuar.py").claves
    gold = list(csv.DictReader(clave.open(encoding="utf-8-sig")))
    if sin_nucleo:
        gold = [g for g in gold if g["familia"] != NUCLEO]
    if documentos is not None:
        gold = [g for g in gold if g["doc"] in documentos]
    por_doc: dict[str, list[Requisito]] = defaultdict(list)
    for r in requisitos:
        por_doc[r.documento or ""].append(r)
    out = []
    for g in gold:
        reqs, texto = por_doc.get(g["doc"], []), (textos or {}).get(g["doc"])
        r = clasificar(g, reqs, claves, texto)
        if r.estado != "exacta":
            r.motivo = motivo(r, reqs, claves, texto)
        out.append(r)
    return out


def _pct(a: int, b: int) -> str:
    return f"{100 * a / b:5.1f} %" if b else "   — "


def informe(resultados: list[Resultado], detalle: bool = True) -> str:
    lineas = []
    validas = [r for r in resultados if r.estado != "no_extraible"]
    ok = sum(r.estado == "exacta" for r in validas)
    parc = sum(r.estado == "parcial" for r in validas)
    lineas.append(f"Ubicaciones de la clave: {len(resultados)} · extraíbles: {len(validas)} · exactas: {ok} "
                  f"({_pct(ok, len(validas)).strip()}) · parciales: {parc} · faltan: {len(validas) - ok - parc} "
                  f"· objetivo > {OBJETIVO:.0%}: {'CUMPLIDO' if validas and ok / len(validas) > OBJETIVO else 'no'}")
    for campo, nombre in (("familia", "familia"), ("canal", "canal"), ("doc", "documento")):
        grupos: dict[str, list[Resultado]] = defaultdict(list)
        for r in resultados:
            grupos[r.gold[campo]].append(r)
        lineas.append(f"\nPor {nombre}:")
        filas = []
        for k, rs in grupos.items():
            v = [r for r in rs if r.estado != "no_extraible"]
            e = sum(r.estado == "exacta" for r in v)
            filas.append((e / len(v) if v else 1, k, e, sum(r.estado == "parcial" for r in v), len(v), len(rs) - len(v)))
        for frac, k, e, p, n, ne in sorted(filas):
            lineas.append(f"  {k:28} {e:3}/{n:<3} {_pct(e, n)}  parciales {p:2}  no extraíbles {ne}")
    if detalle:
        for estado in ("falta", "parcial", "no_extraible"):
            rs = [r for r in resultados if r.estado == estado]
            if rs:
                lineas.append(f"\n{estado.replace('_', ' ').capitalize()} ({len(rs)}):")
                for r in rs:
                    extra = f"  ~ {r.casa_con}" if r.casa_con else ""
                    lineas.append(f"  {r.gold['doc']:20} {r.gold['canal']:8} {r.gold['ubicacion']}{extra}")
                    if r.motivo:
                        lineas.append(f"  {'':20} motivo: {r.motivo}")
    return "\n".join(lineas)


def texto_documento(ruta: str | Path) -> str:
    """Texto completo de un PDF sin volver a extraerlo: la capa de texto o, en un escaneado, el contenido de su caché
    de OCR ("" si no hay)."""
    import pymupdf

    from src.agentes import extractor as ex

    try:
        if ex.es_escaneado(ruta):
            f = ex._cache_ocr(ex.sha256_archivo(ruta))
            return ex.limpiar(json.loads(f.read_text(encoding="utf-8"))["resultado"].get("content", "")) if f.exists() else ""
        with pymupdf.open(ruta) as doc:
            return ex.limpiar("\n".join(p.get_text() for p in doc))
    except Exception:  # noqa: BLE001 - es un diagnóstico: un PDF ilegible cuenta como sin texto
        return ""


def _textos_corpus(docs) -> dict[str, str]:
    return {d.codigo: texto_documento(d.ruta) for d in docs if d.ruta and Path(d.ruta).exists()}


def cobertura(requisitos: list[Requisito], documentos, clave: Path = KIT / "clave_desarrollo.csv",
              sin_nucleo: bool = True) -> tuple[int, int, list[Resultado]]:
    """(exactas, extraíbles, resultados que no son exactos). Lo usa el test de no regresión."""
    res = diagnosticar(requisitos, clave, sin_nucleo, _textos_corpus(documentos))
    validas = [r for r in res if r.estado != "no_extraible"]
    return sum(r.estado == "exacta" for r in validas), len(validas), [r for r in res if r.estado != "exacta"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sin-nucleo", action="store_true", help="Excluye los 5 documentos de 00_nucleo (evaluación final)")
    ap.add_argument("--requisitos", type=Path, default=SALIDAS / "extraccion" / "requisitos.json")
    ap.add_argument("--extraer", nargs="*", default=None, metavar="RUTA", help="Extrae en el momento de estas rutas")
    ap.add_argument("--clave", type=Path, default=KIT / "clave_desarrollo.csv")
    ap.add_argument("--solo-extraidos", action="store_true", help="Solo los documentos presentes en la extracción")
    ap.add_argument("--resumen", action="store_true", help="Sin la lista de ubicaciones que faltan")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    textos, solo = None, None
    if a.extraer is not None:
        from src.agentes import extractor

        docs = extractor.documentos(a.extraer or ["datos/corpus"])
        reqs = extractor.extraer([d.ruta for d in docs])
        textos = _textos_corpus(docs)
        solo = {d.codigo for d in docs}
    else:
        reqs = [Requisito.model_validate(x) for x in json.loads(a.requisitos.read_text(encoding="utf-8"))]
        docs_json = a.requisitos.parent / "documentos.json"
        if docs_json.exists():
            from src.esquemas import Documento

            textos = _textos_corpus([Documento.model_validate(x) for x in json.loads(docs_json.read_text(encoding="utf-8"))])
    if a.solo_extraidos and solo is None:
        solo = {r.documento for r in reqs}
    print(informe(diagnosticar(reqs, a.clave, a.sin_nucleo, textos, solo), detalle=not a.resumen))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
