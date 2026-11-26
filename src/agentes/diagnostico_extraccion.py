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
    corregido_de: dict[str, str] = {}  # celda leída por el OCR → como la escribe el extractor ('h4-03-12' → 'h-03-12')
    for tabla in pdf.tablas:
        if len(tabla.filas) < 2 or (tabla.pagina, tabla.bbox[1]) < inicio or es_preliminar(tabla.filas):
            continue  # portada, historial y aprobaciones: no son ubicaciones
        cab = [_norm(c) for c in tabla.filas[0]]
        # Columnas con identificadores propios: la primera y las de cabecera «ID», «Código», «Nº», «#» (una «Ref.»
        # apunta a otro registro: no es ubicación de esta fila).
        cols_id = {0} | {j for j, c in enumerate(cab) if re.fullmatch(r"(id|c[oó]digo|n[ºo°]\.?|#)( .*)?", c)}
        datos = tabla.filas[1:]
        if pdf.ocr:  # las mismas correcciones por columna que hace el extractor con la tabla ya unida
            ids0 = ex.normalizar_ids_columna([f[0] if f else "" for f in datos])
            corregidas = ex.corregir_columnas_ocr([[ids0[i], *f[1:]] if f else f for i, f in enumerate(datos)])
        else:
            corregidas = datos
        for fila, corregida in zip(datos, corregidas):
            for a, b in zip(fila, corregida):
                if _norm(a) != _norm(b):
                    corregido_de[_norm(a)] = _norm(b)
            for j, (celda, buena) in enumerate(zip(fila, corregida)):
                if j not in cols_id:
                    continue
                for x in RE_ID_GENERICO.findall(celda):
                    if celda.strip() == x and not es_codigo_doc(x):
                        y = buena.strip() if buena.strip() != x else None  # 'H4-03-12' lo guarda como 'H-03-12'
                        anadir("id_tabla", x, tabla.pagina, any(z and (z in ids or any(z in u for u in ubics))
                                                               for z in (x, y)), donde_esta(x))
            celdas = [_norm(c) for c in fila if c.strip()]
            if not celdas:
                continue
            clave = " · ".join(celdas)[:80]
            # Un ID que el OCR deformó ('p. 01') se compara por su forma normalizada ('p-01'), como lo guarda el extractor.
            # Y una celda que el extractor corrige por columna ('h4-03-12', "nc'menor"), por su forma corregida.
            formas = [{c, corregido_de.get(c, c)} | ({_norm(f"{m.group(1)}-{m.group(2)}")}
                                                     if pdf.ocr and (m := ex.RE_ID_DEFORMADO.fullmatch(c)) else set())
                      for c in celdas]
            cubre = any(r.columnas and all(any(x in _norm(v) for x in fs for v in r.columnas.values()) for fs in formas)
                        for r in reqs)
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
        if t in pdf.margenes or (pdf.ocr and ex.normalizar_ocr(t) in pdf.margenes):
            continue  # cabecera o pie de página (el extractor guarda su texto ya normalizado)
        for x in RE_ID_GENERICO.findall(t):
            if es_codigo_doc(x):
                continue
            y = corregido_de.get(x.lower(), x.lower())  # ID que el extractor corrigió en su celda: cuenta el corregido
            anadir("id_texto", x, n, x in ids or any(x in u for u in ubics) or any(x.lower() in v for v in valores)
                   or x in textos or (y != x.lower() and any(y in v for v in valores)),
                   "está en el PDF pero en ningún Requisito (¿tabla o párrafo perdido?)")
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

# ---------------------------------------------------------------- Escaneados sintéticos (texto → imagen → OCR)
#
# Un PDF de texto se convierte en un PDF de solo imágenes (como un escaneado) y se pasa por el OCR real. Su extracción
# se compara con la de la versión de texto, que hace de referencia: así se mide el OCR con documentos de cualquier
# familia, no solo con los 13 escaneados del corpus. Las imágenes y el informe van a cache/ (nunca al repo).

CARPETA_SINTETICOS = Path(__file__).resolve().parents[2] / "cache" / "escaneados_sinteticos"


@dataclass(frozen=True)
class Degradacion:
    """Cómo se estropea un escaneado sintético: resolución, giro (grados, alterno por página), ruido (desviación en
    niveles de gris), desenfoque (radio gaussiano en píxeles), JPEG (calidad) y un sello más una mancha encima del
    texto. Determinista: la semilla sale del nombre del archivo y de la página."""

    ppp: int = 170
    rotacion: float = 0.0
    ruido: float = 0.0
    desenfoque: float = 0.0
    jpeg: int | None = None
    sello: bool = False

    def nombre(self) -> str:
        partes = [f"{self.ppp}ppp"]
        partes += [f"rot{self.rotacion:g}"] if self.rotacion else []
        partes += [f"ruido{self.ruido:g}"] if self.ruido else []
        partes += [f"blur{self.desenfoque:g}"] if self.desenfoque else []
        partes += [f"jpeg{self.jpeg}"] if self.jpeg else []
        partes += ["sello"] if self.sello else []
        return "_".join(partes)

    @property
    def limpia(self) -> bool:
        return not (self.rotacion or self.ruido or self.desenfoque or self.jpeg or self.sello)


# De menos a más: lo que se ve en un escaneado de oficina normal (n1–n2) hasta uno malo de verdad (n4).
NIVELES = {
    "limpio": Degradacion(),
    "n1": Degradacion(170, rotacion=1.0),
    "n2": Degradacion(150, rotacion=2.0, ruido=8, desenfoque=0.6),
    "n3": Degradacion(150, rotacion=2.5, ruido=12, desenfoque=0.9, jpeg=35, sello=True),
    "n4": Degradacion(100, rotacion=3.0, ruido=15, desenfoque=1.0, jpeg=25, sello=True),
}


def degradar_imagen(img, d: Degradacion, semilla: int):
    """Imagen en gris (PIL, modo L) estropeada según `d`. Devuelve (bytes, extensión)."""
    import io

    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    rng = np.random.default_rng(semilla)
    w, h = img.size
    if d.sello:  # un sello circular con texto y una mancha, encima del cuerpo del texto
        capa = Image.new("LA", img.size, (255, 0))
        dib = ImageDraw.Draw(capa)
        r = int(min(w, h) * 0.11)
        cx, cy = int(w * rng.uniform(0.45, 0.75)), int(h * rng.uniform(0.3, 0.7))
        dib.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(70, 200), width=max(3, r // 12))
        dib.ellipse((cx - r * 0.78, cy - r * 0.78, cx + r * 0.78, cy + r * 0.78), outline=(70, 170), width=max(2, r // 20))
        dib.text((cx - r * 0.6, cy - r * 0.12), "RECIBIDO", fill=(60, 210), font_size=max(10, r // 3))
        mx, my = int(w * rng.uniform(0.1, 0.4)), int(h * rng.uniform(0.15, 0.85))
        dib.ellipse((mx, my, mx + int(w * 0.16), my + int(h * 0.05)), fill=(150, 110))
        capa = capa.rotate(rng.uniform(-20, 20), resample=Image.BICUBIC, center=(cx, cy), fillcolor=(255, 0))
        img = Image.alpha_composite(img.convert("RGBA"), capa.convert("RGBA")).convert("L")
    if d.rotacion:
        signo = 1 if semilla % 2 else -1
        img = img.rotate(signo * d.rotacion * rng.uniform(0.7, 1.0), resample=Image.BICUBIC, expand=False, fillcolor=255)
    if d.desenfoque:
        img = img.filter(ImageFilter.GaussianBlur(d.desenfoque))
    if d.ruido:
        a = np.asarray(img, dtype=np.float32) + rng.normal(0, d.ruido, (h, w))
        img = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), "L")
    buf = io.BytesIO()
    if d.jpeg:
        img.save(buf, "JPEG", quality=d.jpeg)
        return buf.getvalue(), "jpeg"
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue(), "png"


def rasterizar(ruta: Path, destino: Path, ppp: int = 170, degradacion: Degradacion | None = None) -> Path:
    """Copia de `ruta` con cada página convertida en una imagen de `ppp` puntos por pulgada (sin capa de texto) y,
    si se pide, degradada (`Degradacion`). Si ya existe y es más reciente que el original, se reutiliza: así el hash
    no cambia y no se vuelve a pagar el OCR."""
    import zlib

    import pymupdf
    from PIL import Image

    if destino.exists() and destino.stat().st_mtime >= Path(ruta).stat().st_mtime:
        return destino
    destino.parent.mkdir(parents=True, exist_ok=True)
    d = degradacion
    with pymupdf.open(ruta) as src, pymupdf.open() as out:
        for i, page in enumerate(src):
            pix = page.get_pixmap(dpi=d.ppp if d else ppp, colorspace=pymupdf.csGRAY)
            nueva = out.new_page(width=page.rect.width, height=page.rect.height)
            if d is None or d.limpia:
                nueva.insert_image(nueva.rect, pixmap=pix)
                continue
            img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            datos, _ = degradar_imagen(img, d, zlib.crc32(f"{Path(ruta).name}:{i}".encode()))
            nueva.insert_image(nueva.rect, stream=datos)
        out.save(destino, deflate=True)
    return destino


def _txt(v) -> str:
    return " ".join(str(v or "").split())


def comparar_extracciones(ref, ocr, params_ref=None, params_ocr=None) -> dict:
    """Coincidencia de la extracción de un escaneado (`ocr`) con la de su versión de texto (`ref`), por partes:
    documento, IDs, ubicaciones, filas (misma ubicación y mismas columnas) y parámetros. Devuelve {parte: (iguales,
    total, [diferencias])}."""
    def ids(e):
        return {r.id for r in e.requisitos if not r.id.startswith(("§", "Tabla", "Figura"))}

    def ubics(e):
        return {r.ubicacion or r.id for r in e.requisitos}

    def filas(e):
        return {r.ubicacion: {_txt(k): _txt(v) for k, v in r.columnas.items()} for r in e.requisitos if r.columnas}

    out = {}
    campos = ("codigo", "version", "fecha", "nivel", "titulo")
    dif = [f"{c}: «{getattr(ref.documento, c)}» ≠ «{getattr(ocr.documento, c)}»" for c in campos
           if _txt(getattr(ref.documento, c)) != _txt(getattr(ocr.documento, c))]
    out["documento"] = (len(campos) - len(dif), len(campos), dif)
    for nombre, f in (("ids", ids), ("ubicaciones", ubics)):
        a, b = f(ref), f(ocr)
        out[nombre] = (len(a & b), len(a), [f"falta {x}" for x in sorted(a - b)] + [f"sobra {x}" for x in sorted(b - a)])
    fa, fb = filas(ref), filas(ocr)
    dif = []
    for u, cols in fa.items():
        if u not in fb:
            dif.append(f"falta la fila {u}")
        elif cols != fb[u]:
            distintas = [f"{k}: «{v}» ≠ «{fb[u].get(k)}»" for k, v in cols.items() if fb[u].get(k) != v][:3]
            dif.append(f"{u}: " + "; ".join(distintas or [f"cabeceras {list(cols)} ≠ {list(fb[u])}"]))
    out["filas"] = (len(fa) - len(dif), len(fa), dif)
    if params_ref is not None:
        pa = {p.clave: (p.valor, p.unidad, p.clausula) for p in params_ref}
        pb = {p.clave: (p.valor, p.unidad, p.clausula) for p in params_ocr or []}
        dif = [f"{k}: {v} ≠ {pb.get(k)}" for k, v in pa.items() if pb.get(k) != v]
        dif += [f"sobra {k}" for k in pb if k not in pa]
        out["parametros"] = (sum(pb.get(k) == v for k, v in pa.items()), len(pa), dif)
    return out


def escaneados_sinteticos(rutas: list[Path], ppp: int = 170, degradacion: Degradacion | None = None,
                          pares_salida: list | None = None) -> list[dict]:
    """Rasteriza (y degrada, si se pide), pasa por el OCR real (en paralelo, con caché) y compara cada documento con su
    versión de texto. `pares_salida`, si llega, recibe los pares (original, escaneado sintético)."""
    from src.agentes import extractor as ex

    d = degradacion or Degradacion(ppp=ppp)
    pares = []
    for r in rutas:
        r = Path(r)
        familia = r.parent.name
        pares.append((r, rasterizar(r, CARPETA_SINTETICOS / d.nombre() / familia / f"{r.stem}_ESCANEADO.pdf", d.ppp, d)))
    if pares_salida is not None:
        pares_salida.extend(pares)
    ppp = d.ppp
    ex.precargar_ocr([s for _, s in pares])
    out = []
    for r, s in pares:
        ref, ocr = ex.extraer_pdf(r), ex.extraer_pdf(s)
        params = (None, None)
        if ref.documento.nivel == "estandar":
            params = (ex.parametros_documento(ref.documento), ex.parametros_documento(ocr.documento))
        res = comparar_extracciones(ref, ocr, *params)
        iguales = sum(v[0] for v in res.values())
        total = sum(v[1] for v in res.values())
        out.append({"documento": ref.documento.codigo, "ocr": ocr.documento.escaneado and not any(
            "OCR no disponible" in a for a in ocr.avisos), "coincidencia": iguales / total if total else 1.0,
            "partes": {k: {"iguales": v[0], "total": v[1], "diferencias": v[2]} for k, v in res.items()},
            "avisos": ocr.avisos})
    f = CARPETA_SINTETICOS / f"comparacion_{d.nombre()}.json"
    f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def documentos_de_la_clave(corpus: Path = Path("datos/corpus"), clave: Path = KIT / "clave_desarrollo.csv",
                           sin_nucleo: bool = True) -> list[Path]:
    """Rutas de los PDF del corpus que tienen defectos en la clave (sin el núcleo, si se pide)."""
    from src.agentes import extractor as ex

    gold = list(csv.DictReader(clave.open(encoding="utf-8-sig")))
    codigos = {g["doc"] for g in gold if not (sin_nucleo and g["familia"] == NUCLEO)}
    return sorted(Path(d.ruta) for d in ex.documentos(sorted(str(p) for p in corpus.rglob("*.pdf")))
                  if d.codigo in codigos and d.ruta)


def niveles_degradacion(rutas: list[Path], niveles: list[str], corpus: Path = Path("datos/corpus"),
                        clave: Path = KIT / "clave_desarrollo.csv") -> list[dict]:
    """Por cada nivel de `NIVELES`: coincidencia media con la versión de texto, cobertura de las ubicaciones de la clave
    (mismo emparejamiento que el puntuador) y si proveedores y cruces sacan los mismos hallazgos que con el corpus
    limpio. Para los módulos, el corpus entero es el limpio salvo estos documentos, que van degradados."""
    from src.agentes import cruces, extractor as ex, proveedores

    todos = sorted(str(p) for p in corpus.rglob("*.pdf"))
    docs_limpios = ex.documentos(todos)
    reqs_limpios = ex.extraer(todos)
    params = ex.parametros(todos)
    propios = {Path(r).resolve() for r in rutas}
    codigos = {d.codigo for d in docs_limpios if d.ruta and Path(d.ruta).resolve() in propios}

    def modulos(reqs, docs):
        hs = proveedores.aplicar(reqs, params, docs) + cruces.aplicar(reqs, params, docs)
        return {(h.documento, h.ubicacion) for h in hs if h.documento in codigos}

    base = modulos(reqs_limpios, docs_limpios)
    out = []
    for nombre in niveles:
        pares: list = []
        comp = escaneados_sinteticos(rutas, degradacion=NIVELES[nombre], pares_salida=pares)
        sint = [ex.extraer_pdf(s) for _, s in pares]
        reqs_sint = [r for e in sint for r in e.requisitos]
        docs_sint = [e.documento for e in sint]
        leidos = {d.codigo for d in docs_sint}
        res = diagnosticar(reqs_sint, clave, sin_nucleo=True, documentos=codigos)
        exactas = sum(r.estado == "exacta" for r in res)
        validas = sum(r.estado != "no_extraible" for r in res)
        reqs_mix = [r for r in reqs_limpios if r.documento not in codigos] + reqs_sint
        docs_mix = [d for d in docs_limpios if d.codigo not in codigos] + docs_sint
        hs = modulos(reqs_mix, docs_mix)
        out.append({
            "nivel": nombre, "degradacion": NIVELES[nombre].nombre(),
            "coincidencia": sum(c["coincidencia"] for c in comp) / len(comp) if comp else 1.0,
            "codigos_mal_leidos": sorted(codigos - leidos),
            "clave": {"exactas": exactas, "total": validas,
                      "por_documento": {c: [sum(r.estado == "exacta" for r in res if r.gold["doc"] == c),
                                            sum(r.gold["doc"] == c and r.estado != "no_extraible" for r in res)]
                                        for c in sorted(codigos)},
                      "faltan": [f"{r.gold['doc']} · {r.gold['ubicacion']}" for r in res if r.estado not in
                                 ("exacta", "no_extraible")]},
            "modulos": {"iguales": len(base & hs), "total": len(base), "faltan": sorted(base - hs),
                        "sobran": sorted(hs - base)},
            "por_documento": {c["documento"]: round(c["coincidencia"], 3) for c in comp},
        })
    (CARPETA_SINTETICOS / "niveles.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=list),
                                                      encoding="utf-8")
    return out


# ---------------------------------------------------------------- Variantes de estructura (generalización de los módulos)
#
# Copias de documentos sin clave con otro número de tabla, otro prefijo de IDs y otra redacción en algunas celdas (mismo
# sentido): proveedores y cruces tienen que sacar lo mismo, traducido. Sin OCR ni red: sobre la extracción.

def renombrar(r: Requisito, cambios: list[tuple[str, str]]) -> Requisito:
    """Copia de `r` con cada (antes, después) aplicado a todos sus textos: id, texto, ubicación, tabla, columnas…"""
    def c(s):
        if not isinstance(s, str):
            return s
        for a, b in cambios:
            s = re.sub(a, b, s)
        return s

    return r.model_copy(update={
        "id": c(r.id), "texto": c(r.texto), "ubicacion": c(r.ubicacion), "tabla": c(r.tabla), "seccion": r.seccion,
        "columnas": {c(k): c(v) for k, v in r.columnas.items()}, "referencias": [c(x) for x in r.referencias],
        "clausula_declarada": r.clausula_declarada})


VARIANTES = {
    # documento(s): [(patrón, sustitución)] — número de tabla (uno que no exista ya en el documento), prefijo de IDs
    # y redacción de tres celdas
    ("SUP-SEC-DAT",): [
        (r"\bTabla 5\b", "Tabla 18"), (r"\bP-(\d{2})\b", r"Q-\1"),
        (r"^Sí; no existen cuentas compartidas\.$", "SÍ, no hay ninguna cuenta compartida"),
        (r"^No se realizan análisis periódicos\.$", "No realizamos análisis de forma periódica."),
        (r"^Sí; con AES-256, incluidos los equipos portátiles\.$", "Sí. Con AES-256, también en los portátiles."),
    ],
    ("SRS-SEC-XIG",): [
        (r"\bTabla 5\b", "Tabla 15"), (r"\bTabla 9\b", "Tabla 19"), (r"\bXIG-SEC-(\d{3})\b", r"XGW-REQ-\1"),
        (r"^Cada 24 meses$", "Una vez cada 24 meses"), (r"^N/A$", "No aplica"), (r"^5 minutos$", "5 min"),
    ],
    ("IVS-SEC-IAM", "SRS-SEC-IAM"): [
        (r"\bTabla 3\b", "Tabla 13"), (r"\bIAM-SEC-(\d{3})\b", r"IDM-REQ-\1"),
        (r"^Revisión documental$", "Revisión Documental"), (r"^Inspección$", "INSPECCIÓN"), (r"^Conforme$", "Conforme."),
    ],
}


def variantes_estructura(corpus: Path = Path("datos/corpus")) -> list[dict]:
    """Por cada variante: hallazgos de proveedores y cruces en el original y en la copia (traducida de vuelta)."""
    from src.agentes import cruces, extractor as ex, proveedores

    todos = sorted(str(p) for p in corpus.rglob("*.pdf"))
    reqs, docs, params = ex.extraer(todos), ex.documentos(todos), ex.parametros(todos)

    def hallazgos(rs, codigos):
        hs = proveedores.aplicar(rs, params, docs) + cruces.aplicar(rs, params, docs)
        return {(h.documento, h.ubicacion, h.tipo.value, h.clausula) for h in hs if h.documento in codigos}

    out = []
    for codigos, cambios in VARIANTES.items():
        antes = hallazgos(reqs, codigos)
        copia = [renombrar(r, cambios) if r.documento in codigos else r for r in reqs]
        despues = hallazgos(copia, codigos)
        ida = [(a, b) for a, b in cambios if "\\1" in b or not a.startswith("^")]  # tabla y prefijo, no la redacción
        traducido = {(d, renombrar(Requisito(id="x", texto=u, ubicacion=u), ida).ubicacion, t, c) for d, u, t, c in antes}
        out.append({"documentos": list(codigos), "antes": len(antes), "despues": len(despues),
                    "iguales": len(traducido & despues), "faltan": sorted(traducido - despues),
                    "sobran": sorted(despues - traducido)})
    return out


def informe_variantes(res: list[dict]) -> str:
    lineas = []
    for v in res:
        lineas.append(f"{' + '.join(v['documentos']):28} original {v['antes']:>3} · variante {v['despues']:>3} · "
                      f"iguales {v['iguales']}/{v['antes']}")
        lineas += [f"   falta: {x}" for x in v["faltan"]] + [f"   sobra: {x}" for x in v["sobran"]]
    return "\n".join(lineas)


def informe_niveles(res: list[dict], max_dif: int = 12) -> str:
    lineas = [f"{'Nivel':8} {'degradación':40} {'coincid.':>8} {'clave':>9} {'módulos':>9}"]
    for n in res:
        c, m = n["clave"], n["modulos"]
        lineas.append(f"{n['nivel']:8} {n['degradacion']:40} {100 * n['coincidencia']:7.1f}% "
                      f"{c['exactas']:>4}/{c['total']:<4} {m['iguales']:>4}/{m['total']:<4}"
                      + (f"  códigos mal leídos: {', '.join(n['codigos_mal_leidos'])}" if n["codigos_mal_leidos"] else ""))
    for n in res:
        difs = [f"clave: {x}" for x in n["clave"]["faltan"]] + [f"módulo falta: {d} · {u}" for d, u in n["modulos"]["faltan"]] \
            + [f"módulo sobra: {d} · {u}" for d, u in n["modulos"]["sobran"]]
        if difs:
            lineas.append(f"\n{n['nivel']} ({len(difs)}):")
            lineas += [f"  {x[:150]}" for x in difs[:max_dif]] + ([f"  … y {len(difs) - max_dif} más"] if len(difs) > max_dif else [])
    return "\n".join(lineas)


def informe_sinteticos(res: list[dict], max_dif: int = 8) -> str:
    lineas = [f"{'Documento':22} {'total':>7}  " + "  ".join(f"{p:>12}" for p in ("documento", "ids", "ubicaciones", "filas", "parametros"))]
    for d in res:
        celdas = []
        for p in ("documento", "ids", "ubicaciones", "filas", "parametros"):
            v = d["partes"].get(p)
            celdas.append(f"{v['iguales']:>5}/{v['total']:<5}" if v else f"{'—':>12}")
        lineas.append(f"{d['documento']:22} {100 * d['coincidencia']:6.1f}%  " + "  ".join(f"{c:>12}" for c in celdas))
    for d in res:
        difs = [f"{p}: {x}" for p, v in d["partes"].items() for x in v["diferencias"]]
        if difs:
            lineas.append(f"\n{d['documento']} ({len(difs)} diferencias):")
            lineas += [f"  {x[:160]}" for x in difs[:max_dif]] + ([f"  … y {len(difs) - max_dif} más"] if len(difs) > max_dif else [])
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
    ap.add_argument("--escaneados-sinteticos", nargs="+", default=None, metavar="PDF",
                    help="Convierte estos PDF de texto en imágenes, los pasa por el OCR real y compara (cache/)")
    ap.add_argument("--ppp", type=int, default=170, help="Resolución de los escaneados sintéticos")
    ap.add_argument("--rotacion", type=float, default=0.0, help="Giro en grados (alterno por página)")
    ap.add_argument("--ruido", type=float, default=0.0, help="Ruido gaussiano (desviación en niveles de gris)")
    ap.add_argument("--desenfoque", type=float, default=0.0, help="Desenfoque gaussiano (radio en píxeles)")
    ap.add_argument("--jpeg", type=int, default=None, help="Calidad JPEG (p. ej. 30)")
    ap.add_argument("--sello", action="store_true", help="Sello y mancha encima del texto")
    ap.add_argument("--niveles", nargs="*", default=None, metavar="NIVEL",
                    help=f"Recorre estos niveles ({', '.join(NIVELES)}; todos si no se dice) sobre los documentos de la "
                         "clave sin núcleo, o sobre los de --escaneados-sinteticos")
    ap.add_argument("--variantes", action="store_true",
                    help="Copias de documentos sin clave con otra tabla, otro prefijo y otra redacción: ¿mismos hallazgos?")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if a.variantes:
        print(informe_variantes(variantes_estructura()))
        return 0
    if a.niveles is not None:
        rutas = [Path(x) for x in a.escaneados_sinteticos] if a.escaneados_sinteticos else documentos_de_la_clave()
        print(informe_niveles(niveles_degradacion(rutas, a.niveles or list(NIVELES))))
        return 0
    if a.escaneados_sinteticos:
        d = Degradacion(a.ppp, a.rotacion, a.ruido, a.desenfoque, a.jpeg, a.sello)
        print(informe_sinteticos(escaneados_sinteticos([Path(x) for x in a.escaneados_sinteticos], degradacion=d)))
        return 0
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
