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
import re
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


# ---------------------------------------------------------------- Cobertura sin clave (generalización)
#
# Sin mirar la clave: en el texto de cada PDF se busca todo lo que tiene forma de ubicación y se comprueba que algún
# Requisito lo cubre. Sirve para el corpus oculto, que tiene la misma estructura y otros defectos.
#   - ID de requisito al principio de una línea de prosa ('C2L-SEC-025 — …') → Requisito con ese id (canal prosa).
#   - ID en una celda de tabla ('RSK-C2L-01', 'P-07') → Requisito de fila con ese id o con él en la ubicación.
#   - Pie «Tabla N.» / «Figura N.» → Requisito de esa tabla / figura.
#   - Título de apartado numerado (línea en negrita y más grande que el cuerpo) → Requisito '§n.m'.
#   - Fila de tabla → Requisito de fila cuyas columnas contienen sus celdas.

RE_ID_GENERICO = re.compile(r"(?<![A-Za-z0-9-])([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d{1,5}[A-Z]?)(?![A-Za-z0-9-])")


@dataclass
class Candidato:
    documento: str
    tipo: str  # id_prosa | id_tabla | tabla | figura | apartado | fila
    valor: str
    pagina: int | None
    cubierto: bool = False
    motivo: str = ""


def _norm(v: str) -> str:
    return " ".join((v or "").split()).lower()


def candidatos_documento(pdf, doc, reqs: list[Requisito], codigos: set[str]) -> list[Candidato]:
    """Ubicaciones que se ven en el PDF (texto y tablas leídos por el extractor) y si algún Requisito las cubre."""
    from src.agentes import extractor as ex

    out: list[Candidato] = []
    ids = {r.id for r in reqs}
    ubics = [r.ubicacion or r.id for r in reqs]
    prosa_ids = {r.id for r in reqs if r.canal == "prosa"}
    tablas = {r.tabla for r in reqs if r.tabla}
    secciones = {r.id for r in reqs if r.id.startswith("§")}

    def es_codigo_doc(x: str) -> bool:
        return x in codigos or ex.RE_SUFIJO_VERSION.sub("", x) in codigos

    def donde_esta(x: str) -> str:
        dentro = next((r.ubicacion or r.id for r in reqs if x in (r.texto or "")), None)
        return f"aparece dentro del texto de «{dentro}»" if dentro else "no está en ningún Requisito"

    vistos: set[tuple[str, str]] = set()

    def anadir(tipo: str, valor: str, pagina, cubierto: bool, motivo: str = ""):
        if (tipo, valor) in vistos:
            return
        vistos.add((tipo, valor))
        out.append(Candidato(doc.codigo, tipo, valor, pagina, cubierto, "" if cubierto else motivo))

    cuerpo = ex._tam_cuerpo(pdf.lineas) if pdf.lineas else 10.0
    nivel_actual = 0  # primer nivel del último apartado: una numeración que retrocede es una lista, no un apartado
    for l in pdf.lineas:
        t = l.texto.strip()
        if m := re.match(rf"^[•·▪–-]?\s*({RE_ID_GENERICO.pattern})\s*[—–:]\s", t):
            x = m.group(1)
            if not es_codigo_doc(x):
                anadir("id_prosa", x, l.pagina, x in prosa_ids, donde_esta(x))
        if m := ex.RE_PIE.match(t):
            nombre = f"{m.group(1)} {m.group(2)}"
            anadir(m.group(1).lower(), nombre, l.pagina, nombre in tablas or any(nombre in u for u in ubics),
                   f"hay un pie «{nombre}» pero ningún Requisito de esa {m.group(1).lower()}")
        if (m := ex.RE_APARTADO.match(t)) and (l.negrita or pdf.ocr) and l.tam >= cuerpo and len(t) < 120 \
                and not t.endswith(".") and not ex.RE_PIE.match(t):
            num = f"§{m.group(1)}"
            primero = int(m.group(1).split(".")[0])
            if "." not in m.group(1) and primero < nivel_actual:
                continue
            nivel_actual = max(nivel_actual, primero)
            anadir("apartado", num, l.pagina, num in secciones, f"título «{t[:60]}» sin Requisito {num}")
    apartados = ex.recorrer(pdf)[0]
    inicio = (apartados[0].pagina, apartados[0].y0) if apartados else (0, 0.0)
    for tabla in pdf.tablas:
        if len(tabla.filas) < 2 or (tabla.pagina, tabla.bbox[1]) < inicio or es_preliminar(tabla.filas):
            continue  # portada, historial y aprobaciones: no son ubicaciones
        cab = [_norm(c) for c in tabla.filas[0]]
        # Columnas con identificadores propios: la primera y las de cabecera «ID», «Código», «Nº», «#» (una «Ref.»
        # apunta a otro registro: no es ubicación de esta fila).
        cols_id = {0} | {j for j, c in enumerate(cab) if re.fullmatch(r"(id|c[oó]digo|n[ºo°]\.?|#)( .*)?", c)}
        for fila in tabla.filas[1:]:
            for j, celda in enumerate(fila):
                if j not in cols_id:
                    continue
                for x in RE_ID_GENERICO.findall(celda):
                    if celda.strip() == x and not es_codigo_doc(x):
                        anadir("id_tabla", x, tabla.pagina, x in ids or any(x in u for u in ubics), donde_esta(x))
            celdas = [_norm(c) for c in fila if c.strip()]
            if not celdas:
                continue
            clave = " · ".join(celdas)[:80]
            cubre = any(r.columnas and all(any(c in _norm(v) for v in r.columnas.values()) for c in celdas) for r in reqs)
            # La fila de cabecera repetida en cada página no es una fila.
            es_cabecera = [_norm(c) for c in fila] == [_norm(c) for c in tabla.filas[0]]
            if not es_cabecera:
                anadir("fila", clave, tabla.pagina, cubre, "ninguna fila extraída contiene todas sus celdas")
    # Comprobaciones independientes del montaje: sobre el texto crudo del PDF (o del OCR), no sobre lo que leyó el
    # extractor. Cada ID del texto debe estar en algún Requisito (id, ubicación, valor de una fila o dentro de un
    # texto, si es una cita); cada título «n.m Título» (con subnúmero, para no confundirlo con una lista), en su §.
    valores = {_norm(v) for r in reqs for v in r.columnas.values()}
    textos = " ".join(r.texto or "" for r in reqs if r.canal != "tabla")  # la tabla entera copia filas: no cuenta
    for n, linea in lineas_crudas(doc.ruta):
        t = linea.strip()
        if t in pdf.margenes:
            continue
        for x in RE_ID_GENERICO.findall(t):
            if es_codigo_doc(x):
                continue
            anadir("id_texto", x, n, x in ids or any(x in u for u in ubics) or any(x.lower() in v for v in valores)
                   or x in textos, "está en el PDF pero en ningún Requisito (¿tabla o párrafo perdido?)")
        if (m := re.match(r"^(\d{1,2}(?:\.\d{1,2}){1,4})\.?\s+([A-ZÁÉÍÓÚÑ][^.]{2,100})$", t)) and not ex.RE_PIE.match(t):
            num = f"§{m.group(1)}"
            if num not in secciones and not any(num in u for u in ubics):
                anadir("titulo_texto", num, n, False, f"línea «{t[:60]}» con forma de título sin Requisito {num}")
            else:
                anadir("titulo_texto", num, n, True)
    return out


def es_preliminar(filas: list[list[str]]) -> bool:
    """Tabla de la portada (clave–valor), historial de revisiones o aprobaciones, por su contenido."""
    from src.agentes import extractor as ex

    cab = {ex._sin_tildes(c).strip() for c in filas[0]}
    if {"version", "fecha"} <= cab and cab & {"autor", "cambios"} and len(cab) <= 5:  # historial de revisiones
        return True
    if {"rol", "nombre", "fecha"} <= cab and len(cab) <= 4:  # aprobaciones (no un registro de personal)
        return True
    claves = {ex._sin_tildes(c) for c in ex.CLAVES_CABECERA}
    primera = [ex._sin_tildes(f[0]).strip() for f in filas if f]
    return sum(c in claves for c in primera) * 2 > len(primera)


def lineas_crudas(ruta) -> list[tuple[int, str]]:
    """(página, línea) del PDF tal cual: capa de texto de PyMuPDF o, en un escaneado, las líneas de su caché de OCR."""
    import pymupdf

    from src.agentes import extractor as ex

    if ex.es_escaneado(ruta):
        f = ex._cache_ocr(ex.sha256_archivo(ruta))
        if not f.exists():
            return []
        res = json.loads(f.read_text(encoding="utf-8"))["resultado"]
        return [(p["pageNumber"], l["content"]) for p in res.get("pages", []) for l in p.get("lines", [])]
    with pymupdf.open(ruta) as doc:
        return [(i, l) for i, page in enumerate(doc, start=1) for l in page.get_text().splitlines()]


def sin_clave(rutas) -> list[Candidato]:
    from src.agentes import extractor as ex

    docs = ex.documentos(rutas)
    codigos = {d.codigo for d in docs if d.codigo}
    out: list[Candidato] = []
    for d in docs:
        if not d.codigo:
            continue
        try:
            pdf = ex.leer(d.ruta)
            out += candidatos_documento(pdf, d, ex.requisitos_documento(d.ruta, d), codigos)
        except Exception as e:  # noqa: BLE001 - un diagnóstico no se para
            out.append(Candidato(d.codigo, "documento", Path(d.ruta).name, None, False, ex.motivo_error(e, d.ruta)))
    return out


def informe_sin_clave(cands: list[Candidato], detalle: bool = True, max_por_doc: int = 15) -> str:
    total, ok = len(cands), sum(c.cubierto for c in cands)
    lineas = [f"Ubicaciones vistas en los PDF: {total} · cubiertas: {ok} ({_pct(ok, total).strip()}) · faltan: {total - ok}"]
    por_tipo: dict[str, list[Candidato]] = defaultdict(list)
    por_doc: dict[str, list[Candidato]] = defaultdict(list)
    for c in cands:
        por_tipo[c.tipo].append(c)
        por_doc[c.documento].append(c)
    lineas.append("\nPor tipo:")
    for t, cs in sorted(por_tipo.items()):
        e = sum(c.cubierto for c in cs)
        lineas.append(f"  {t:12} {e:5}/{len(cs):<5} {_pct(e, len(cs))}")
    lineas.append("\nPor documento (solo los que tienen algo sin cubrir):")
    for d, cs in sorted(por_doc.items(), key=lambda kv: sum(c.cubierto for c in kv[1]) / len(kv[1])):
        faltan = [c for c in cs if not c.cubierto]
        if not faltan:
            continue
        lineas.append(f"  {d:22} {len(cs) - len(faltan):5}/{len(cs):<5} {_pct(len(cs) - len(faltan), len(cs))}")
        if detalle:
            for c in faltan[:max_por_doc]:
                lineas.append(f"      {c.tipo:9} p.{c.pagina or '?':<3} {c.valor[:70]}  · {c.motivo}")
            if len(faltan) > max_por_doc:
                lineas.append(f"      … y {len(faltan) - max_por_doc} más")
    return "\n".join(lineas)

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sin-nucleo", action="store_true", help="Excluye los 5 documentos de 00_nucleo (evaluación final)")
    ap.add_argument("--requisitos", type=Path, default=SALIDAS / "extraccion" / "requisitos.json")
    ap.add_argument("--extraer", nargs="*", default=None, metavar="RUTA", help="Extrae en el momento de estas rutas")
    ap.add_argument("--clave", type=Path, default=KIT / "clave_desarrollo.csv")
    ap.add_argument("--solo-extraidos", action="store_true", help="Solo los documentos presentes en la extracción")
    ap.add_argument("--resumen", action="store_true", help="Sin la lista de ubicaciones que faltan")
    ap.add_argument("--sin-clave", nargs="*", default=None, metavar="RUTA",
                    help="Sin la clave: busca en el texto de cada PDF lo que parece una ubicación y si algún Requisito lo cubre")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if a.sin_clave is not None:
        print(informe_sin_clave(sin_clave(a.sin_clave or ["datos/corpus"]), detalle=not a.resumen))
        return 0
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
