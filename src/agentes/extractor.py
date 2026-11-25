"""Agente Extractor · puesto 1.

Lee los PDF del corpus y devuelve `Documento` (cabecera) y `Requisito` (unidades auditables)
con la **ubicación exacta** que pide el CSV. Sin ubicación exacta no hay acierto posible.

Corpus (25/11 tarde): 75 PDF (unas 570 páginas) en 11 familias (`00_nucleo` … `10_cumplimiento_normativo`),
algunos escaneados. Solo hay PDF (ya no hay .md ni .docx).

Plan de la versión real:
1. Cabecera → `Documento`: código ('SRS-SEC-C2L'), versión, fecha, familia (carpeta) y si es escaneado
   (sin capa de texto → OCR con Document Intelligence 'prebuilt-layout').
2. LISTA-DOC → marcar `Documento.vigente` y la versión en vigor de cada código (las referencias a
   versiones sustituidas son 'Trazabilidad incorrecta').
3. STD-SEC-001 → `Clausula` (tipo estandar) por apartado y `Parametro` por cada valor numérico
   (plazos, longitudes, periodos). Es la referencia de casi todos los defectos 'cruzado'.
4. Prosa: un `Requisito` por ID (patrones tipo `XXX-SEC-nnn`, `SEC-REQ-nnn`, `REQ-SUP-nn`, `DIR-nn`) con
   `ubicacion` = 'C2L-SEC-025 (§6.4)' y `clausula_declarada`; documentos sin IDs → uno por apartado ('§13').
5. Tablas (PyMuPDF `find_tables` o Document Intelligence): **una fila = un Requisito**, `columnas`
   = {cabecera: valor}, `ubicacion` = 'Tabla N (§x), <ID de fila>' (P-03, VUL-2026-071, cuenta u1005,
   R-17, RSK-C2L-01, H-01-07…). Las tablas que continúan en otra página se unen.
6. Figuras: `figuras.describir()` → `Requisito` con `canal="figura"`, ubicación 'Figura N (§x)'.
7. Remisiones a otros IDs o documentos → `referencias`.
Criterio de éxito: todas las ubicaciones de `clave_desarrollo.csv` aparecen en la extracción
(script del puesto 4).

Notas de implementación
- `find_tables().extract()` desordena los caracteres en los PDF de LibreOffice ('30\\n.' por '3.0'); por eso
  el texto de cada celda se lee con `page.get_text(clip=bbox_celda)`, que respeta el orden de lectura.
- Nada de este archivo depende de un documento concreto: todo sale de la estructura común de la plantilla
  (tabla de cabecera clave–valor, historial de revisiones, «Tabla N. …», «Figura N. …», apartados numerados).
"""


from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from src.agentes.comun import cargar_fixture
from src.esquemas import Documento, Nivel, Parametro, Requisito

# ---------------------------------------------------------------- Constantes

# Página sin capa de texto: menos caracteres que esto y al menos una imagen → escaneada.
MIN_CARACTERES_TEXTO = 30
RE_FECHA = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_ISO = r"(\d{4}-\d{2}-\d{2})"
RE_FECHA_CORTE = re.compile(r"fecha de corte[^:]{0,30}:\s*" + _ISO, re.IGNORECASE)
RE_FECHA_EMISION = re.compile(r"\bfecha(?: de (?:emisi[oó]n|edici[oó]n|aprobaci[oó]n))?\s*:?\s*" + _ISO, re.IGNORECASE)
RE_PERIODO = re.compile(r"\bper[ií]odo\b[^.]{0,40}?" + _ISO + r"\s*(?:a|al|hasta|–|—|-)\s*(?:el\s+)?" + _ISO, re.IGNORECASE)
RE_PIE_TABLA = re.compile(r"^\s*Tabla \d+\.", re.MULTILINE)
RE_NUM_PAGINA = re.compile(r"^(p[aá]gina|p[aá]g\.)\s*\d+(\s*(de|/)\s*\d+)?$", re.IGNORECASE)
# Claves de la tabla de cabecera de la portada, en el orden en que aparecen en la plantilla. El valor de cada
# una es el texto hasta la siguiente clave (o hasta el aviso «Documento de ejemplo…» / el historial).
CLAVES_CABECERA = ["Documento", "Versión", "Clasificación", "Organización", "Proveedor", "Contratante",
                   "Tipo de documento", "Marco normativo", "Marco de referencia"]
FIN_CABECERA = re.compile(r"^(Documento de ejemplo|Historial de revisiones|Control del documento|Aprobaciones|1\.\s)")
RE_FAMILIA = re.compile(r"^\d{2}_")
# Nombre de fichero del corpus: 'Doc_016_STD-SEC-001_estandar_….pdf' → 'STD-SEC-001'.
RE_CODIGO_FICHERO = re.compile(r"^Doc_\d+_([A-Z0-9](?:[A-Z0-9-]*[A-Z0-9])?)_")
# Código con aspecto de identificador documental (letras y cifras con guiones, en mayúsculas).
RE_CODIGO = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")

# Palabras clave → nivel. Se busca primero en «Tipo de documento» y, si no hay, en el título.
# El orden importa: lo más específico primero.
NIVEL_POR_PALABRA: list[tuple[str, Nivel]] = [
    ("lista maestra", "lista_maestra"),
    ("estandar", "estandar"),
    ("especificacion", "especificacion"),
    ("control de interfaz", "especificacion"),
    ("procedimiento", "procedimiento"),
    ("politica", "politica"),
    ("manual", "politica"),
    ("anexo", "politica"),
    ("registro", "registro"),
    ("inventario", "registro"),
    ("declaracion", "registro"),
    ("informe", "registro"),
    ("acta", "registro"),
    ("matriz", "registro"),
]

# Claves de la tabla de cabecera (normalizadas, sin tildes ni mayúsculas).
CAB_CODIGO = "documento"
CAB_VERSION = "version"
CAB_TIPO = "tipo de documento"


# ---------------------------------------------------------------- Lectura del PDF


@dataclass
class Tabla:
    """Tabla detectada por PyMuPDF con el texto de cada celda ya limpio."""

    pagina: int  # 1-based
    bbox: tuple[float, float, float, float]
    filas: list[list[str]]
    sin_bordes: bool = False  # filas reconstruidas por separación vertical (tablas sin bordes)


@dataclass
class Linea:
    """Una línea de texto fuera de tablas, cabeceras y pies de página, con su estilo."""

    pagina: int  # 1-based
    y0: float
    y1: float
    x0: float
    texto: str
    tam: float  # tamaño de letra del primer fragmento
    negrita: bool  # el primer fragmento va en negrita
    inicio_negrita: str = ""  # texto inicial en negrita (para reconocer «ID —»)
    cursiva: bool = False
    x1: float = 0.0


@dataclass
class Pdf:
    ruta: Path
    paginas: int
    textos: list[str]  # texto de cada página (orden de lectura)
    tablas: list[Tabla] = field(default_factory=list)
    escaneado: bool = False
    lineas: list[Linea] = field(default_factory=list)  # cuerpo del documento en orden de lectura
    alto: float = 842.0
    margenes: set[str] = field(default_factory=set)  # cabeceras y pies de página quitados (texto literal)
    ocr: bool = False  # el texto viene de Document Intelligence (sin estilos de letra fiables)


def limpiar(texto: str | None) -> str:
    """Une líneas y espacios: 'ISMS-POL-\\nNIMBUS' → 'ISMS-POL-NIMBUS'; 'a \\n b' → 'a b'."""
    if not texto:
        return ""
    texto = re.sub(r"-\s*\n\s*", "-", texto)
    return " ".join(texto.split())


def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower().strip()


@dataclass
class _LineaCar:
    bbox: tuple[float, float, float, float]
    chars: list[tuple[str, float, float, float, float]]  # (carácter, x0, y0, x1, y1)
    spans: list[dict]  # {text, size, flags, font}
    horizontal: bool


class IndicePagina:
    """Caracteres de una página con su caja, extraídos **una sola vez** (rawdict).

    De aquí salen el texto de la página, las líneas de prosa y el texto de cualquier celda (`texto_en`), sin crear
    una página de texto nueva por celda (`get_text(clip=…)` lo hacía y era el 70 % del tiempo).
    """

    def __init__(self, page):
        import pymupdf

        # Ligaduras expandidas ('ﬁ' → 'fi'): el texto tiene que casar con las citas que se verifican en código.
        flags = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES
        raw = page.get_textpage(flags=flags).extractRAWDICT(sort=True)
        self.lineas: list[_LineaCar] = []
        for b in raw["blocks"]:
            for l in b.get("lines", []):
                spans, chars = [], []
                for s in l["spans"]:
                    spans.append({"text": "".join(ch["c"] for ch in s["chars"]), "size": s["size"],
                                  "flags": s["flags"], "font": s["font"]})
                    chars.extend((ch["c"], *ch["bbox"]) for ch in s["chars"])
                self.lineas.append(_LineaCar(tuple(l["bbox"]), chars, spans, abs(l["dir"][0] - 1) < 0.01))

    def texto(self) -> str:
        return "\n".join("".join(s["text"] for s in l.spans) for l in self.lineas)

    def texto_en(self, rect) -> str:
        """Texto cuyo centro de carácter cae dentro de `rect`, línea a línea y en orden de lectura."""
        x0, y0, x1, y1 = rect
        trozos = []
        for l in self.lineas:
            b = l.bbox
            if b[3] < y0 or b[1] > y1 or b[2] < x0 or b[0] > x1:
                continue
            # Un espacio cuenta por su comienzo: el de final de renglón (que marca un salto normal) suele quedar
            # medio fuera de la celda y no debe perderse.
            s = "".join(c for c, a, bb, cc, d in l.chars
                        if x0 <= (a if c == " " else (a + cc) / 2) <= x1 and y0 <= (bb + d) / 2 <= y1)
            if s.strip():
                trozos.append((round(b[1], 0), b[0], s))
        return "\n".join(s for _, _, s in sorted(trozos))


def texto_celda(bruto: str, espacio_final: bool = False) -> str:
    """Limpia el texto de una celda partida en renglones.

    - 'INC-2026-\\n001' → 'INC-2026-001' (guion al final del renglón: se une sin espacio).
    - Con `espacio_final` (PDF que dejan un espacio al final de cada renglón en un salto normal, p. ej. LibreOffice),
      un salto **sin** espacio entre dos letras es una palabra cortada: 'Descripció\\nn' → 'Descripción'.
    """
    if not bruto:
        return ""
    if espacio_final:
        bruto = re.sub(r"(?<=[^\W\d_])\n(?=[a-záéíóúñü])", "", bruto)
    return limpiar(bruto)


def _con_bordes(page) -> bool:
    """¿Hay trazos dibujados en la página? Sin trazos no puede haber una tabla con bordes."""
    try:
        return bool(page.get_cdrawings())
    except Exception:  # pragma: no cover - versiones sin get_cdrawings
        return bool(page.get_drawings())


def _rejilla(t) -> tuple[list[float], list[float]]:
    """Límites de columna (x0 de cada una y x1 final) de una tabla de PyMuPDF."""
    fila = max(t.rows, key=lambda r: sum(c is not None for c in r.cells))
    xs = sorted({round(c[0], 1) for c in fila.cells if c is not None})
    return xs, [*xs[1:], t.bbox[2] + 40]  # la última columna llega al margen (el modelo recorta la caja)


def _filas_con_bordes(t, idx: IndicePagina, ef: bool) -> list[list[str]]:
    """Filas de una tabla con bordes. Las celdas unidas (None en PyMuPDF) heredan el texto de la celda que las cubre."""
    xs0, xs1 = _rejilla(t)
    celdas = [c for c in t.cells if c is not None]
    textos = {tuple(c): texto_celda(idx.texto_en((c[0] + 0.5, c[1], c[2] - 0.5, c[3])), ef) for c in celdas}
    filas = []
    for fila in t.rows:
        cy = (fila.bbox[1] + fila.bbox[3]) / 2
        valores = []
        for x0, x1 in zip(xs0, xs1):
            cx = (x0 + x1) / 2
            cubre = next((c for c in celdas if c[0] - 1 <= cx <= c[2] + 1 and c[1] - 1 <= cy <= c[3] + 1), None)
            valores.append(textos[tuple(cubre)] if cubre is not None else "")
        filas.append(valores)
    return filas


def _filas_sin_bordes(t, idx: IndicePagina, ef: bool) -> tuple[list[list[str]], tuple]:
    """Reconstruye las filas de una tabla sin bordes por separación vertical.

    Dentro de una celda los renglones van a interlineado normal; entre filas hay además el relleno de la celda.
    Las columnas salen de la rejilla del modelo de layout; las filas, de agrupar renglones con salto ≤ 1,15 ×
    interlineado. Se incluye un renglón por encima de la caja (cabeceras de dos líneas que el modelo recorta),
    sin el pie «Tabla N.».
    """
    xs0, xs1 = _rejilla(t)
    x0t, y0t, x1t, y1t = t.bbox
    renglones: dict[float, list[float]] = {}  # y0 → [y0, y1]
    tams: list[float] = []
    for l in idx.lineas:
        b = l.bbox
        texto = "".join(s["text"] for s in l.spans).strip()
        cy = (b[1] + b[3]) / 2
        if not texto or not l.horizontal or b[2] < x0t or b[0] > x1t or not (y0t - 16 <= cy <= y1t + 2):
            continue
        if RE_PIE.match(texto):
            continue
        tam = max(s["size"] for s in l.spans if s["text"].strip())
        if cy < y0t and (any(_es_negrita(s) for s in l.spans if s["text"].strip()) and RE_APARTADO.match(texto)):
            continue  # el título del apartado justo encima de la tabla no es su cabecera
        tams.append(tam)
        clave = next((k for k in renglones if abs(k - b[1]) <= 2), b[1])
        r = renglones.setdefault(clave, [b[1], b[3]])
        r[0], r[1] = min(r[0], b[1]), max(r[1], b[3])
    ys = sorted(renglones.values())
    if not ys:
        return [], t.bbox
    # Interlineado sencillo ≈ 1,17 × cuerpo de letra; entre filas se suma el relleno de la celda (≥ 3 pt).
    interlineado = sorted(tams)[len(tams) // 2] * 1.17
    grupos = [[ys[0]]]
    for a, b in zip(ys, ys[1:]):
        if b[0] - a[0] > interlineado * 1.15:
            grupos.append([b])
        else:
            grupos[-1].append(b)
    filas = []
    for g in grupos:
        gy0, gy1 = g[0][0] - 0.5, g[-1][1] + 0.5
        filas.append([texto_celda(idx.texto_en((x0 - 2, gy0, x1 - 2, gy1)), ef) for x0, x1 in zip(xs0, xs1)])
    return filas, (x0t, ys[0][0], x1t, ys[-1][1])


def _tablas_pagina(page, num: int, idx: IndicePagina, ef: bool, sin_bordes: bool) -> list[Tabla]:
    out = []
    for t in page.find_tables().tables:
        if sin_bordes:
            filas, bbox = _filas_sin_bordes(t, idx, ef)
        else:
            filas, bbox = _filas_con_bordes(t, idx, ef), tuple(t.bbox)
        filas = [f for f in filas if any(f)]
        if filas:
            out.append(Tabla(pagina=num, bbox=bbox, filas=filas, sin_bordes=sin_bordes))
    return out


def _tablas_documento(doc, indices: list[IndicePagina | None], textos: list[str], ef: bool) -> list[Tabla]:
    """Tablas de todas las páginas con texto.

    Primero con la estrategia de líneas (rápida), solo en páginas con trazos dibujados. Si en todo el documento no
    sale ninguna tabla pero hay pies «Tabla N.», las tablas no tienen bordes (p. ej. PDF de LibreOffice) y se repite
    con el modelo de layout de pymupdf (~1,5 s/página) en las páginas con pie de tabla y la siguiente.
    """
    import pymupdf

    def pasada(layout: bool, paginas: set[int]) -> list[Tabla]:
        anterior = getattr(pymupdf, "_layout_enabled", None)
        pymupdf._layout_enabled = layout  # interruptor de pymupdf.layout (el público está en pymupdf4llm)
        try:
            return [t for i, page in enumerate(doc, start=1) if i in paginas and indices[i - 1] is not None
                    for t in _tablas_pagina(page, i, indices[i - 1], ef, sin_bordes=layout)]
        finally:
            if anterior is not None:
                pymupdf._layout_enabled = anterior

    tablas = pasada(False, {i for i, page in enumerate(doc, start=1) if _con_bordes(page)})
    con_pie = {i for i, t in enumerate(textos, start=1) if RE_PIE_TABLA.search(t)}
    if not tablas and con_pie:
        tablas = pasada(True, con_pie | {i + 1 for i in con_pie})
    return tablas


def _es_negrita(span: dict) -> bool:
    return bool(span["flags"] & 16) or "bold" in span["font"].lower()


def _es_cursiva(span: dict) -> bool:
    return bool(span["flags"] & 2) or any(k in span["font"].lower() for k in ("italic", "oblique"))


def _dentro(bbox, cajas, margen: float = 1.0) -> bool:
    cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
    return any(c[0] - margen <= cx <= c[2] + margen and c[1] - margen <= cy <= c[3] + margen for c in cajas)


def _lineas_pagina(idx: IndicePagina, num: int, cajas_tabla: list) -> list[Linea]:
    out = []
    for l in idx.lineas:
        if not l.horizontal:  # texto girado (marcas de agua, rótulos verticales)
            continue
        spans = [s for s in l.spans if s["text"].strip()]
        if not spans or _dentro(l.bbox, cajas_tabla):
            continue
        texto = "".join(s["text"] for s in l.spans).strip()
        inicio = ""
        for s in l.spans:
            if s["text"].strip() and not _es_negrita(s):
                break
            inicio += s["text"]
        out.append(Linea(pagina=num, y0=l.bbox[1], y1=l.bbox[3], x0=l.bbox[0], x1=l.bbox[2],
                         texto=texto, tam=round(spans[0]["size"], 1), negrita=_es_negrita(spans[0]),
                         inicio_negrita=inicio.strip(), cursiva=_es_cursiva(spans[0])))
    return unir_misma_linea(out)


def unir_misma_linea(lineas: list[Linea], tolerancia: float = 1.5) -> list[Linea]:
    """Une fragmentos de una misma línea visual (misma altura, uno a continuación del otro) que el PDF guarda por
    separado, p. ej. el ID en negrita y el resto del enunciado. Conserva el estilo del primero."""
    out: list[Linea] = []
    for l in sorted(lineas, key=lambda x: (round(x.y0 / tolerancia), x.x0)):
        p = out[-1] if out else None
        if p and abs(l.y0 - p.y0) <= tolerancia and l.x0 >= p.x1 - 1 and l.x0 - p.x1 < 3 * p.tam:
            hueco = "" if p.texto.endswith(" ") else " "
            if p.inicio_negrita == p.texto and l.negrita:
                p.inicio_negrita = (p.texto + hueco + l.inicio_negrita).strip()
            p.texto = (p.texto + hueco + l.texto).strip()
            p.x1 = l.x1
            p.y1 = max(p.y1, l.y1)
        else:
            out.append(l)
    return out


def quitar_cabeceras_y_pies(lineas: list[Linea], alto: float, paginas: int) -> list[Linea]:
    """Quita las líneas de margen que se repiten en varias páginas (con los números normalizados) y «Página N de M».

    Margen = 8 % superior o inferior de la página. Repetida = en al menos la mitad de las páginas (mínimo 2).
    """
    def margen(l: Linea) -> bool:
        return l.y1 < alto * 0.08 or l.y0 > alto * 0.92

    clave = lambda l: re.sub(r"\d+", "#", l.texto)  # noqa: E731
    paginas_por_clave: dict[str, set[int]] = {}
    for l in lineas:
        if margen(l):
            paginas_por_clave.setdefault(clave(l), set()).add(l.pagina)
    umbral = max(2, paginas // 2)
    return [l for l in lineas if not (margen(l) and (len(paginas_por_clave[clave(l)]) >= umbral or RE_NUM_PAGINA.match(l.texto)))]


def espacio_al_final(textos: list[str]) -> bool:
    """¿El generador deja un espacio al final de cada renglón partido? (LibreOffice sí; Chromium no). Permite
    distinguir un salto normal ('de \\nla') de una palabra cortada sin guion ('Descripció\\nn')."""
    con = sum(t.count(" \n") for t in textos)
    total = sum(t.count("\n") for t in textos)
    return total > 0 and con / total > 0.25


@lru_cache(maxsize=128)
def _leer_cache(ruta: str, mtime: float, con_ocr: bool = True) -> Pdf:
    import pymupdf

    if con_ocr and es_escaneado(ruta) and (resultado := ocr(ruta)) is not None:
        return pdf_desde_ocr(resultado, Path(ruta))
    doc = pymupdf.open(ruta)
    indices: list[IndicePagina | None] = [IndicePagina(page) for page in doc]
    textos = [i.texto() for i in indices]
    con_texto = [len(t.strip()) >= MIN_CARACTERES_TEXTO or not page.get_images() for t, page in zip(textos, doc)]
    indices = [i if c else None for i, c in zip(indices, con_texto)]
    escaneado = doc.page_count > 0 and con_texto.count(False) * 2 >= doc.page_count
    ef = espacio_al_final(textos)
    tablas = [] if escaneado else _tablas_documento(doc, indices, textos, ef)
    lineas: list[Linea] = []
    alto = doc[0].rect.height if doc.page_count else 842.0
    if not escaneado:
        for i, idx in enumerate(indices, start=1):
            if idx is not None:
                lineas.extend(_lineas_pagina(idx, i, [t.bbox for t in tablas if t.pagina == i]))
        cuerpo = quitar_cabeceras_y_pies(lineas, alto, doc.page_count)
        margenes = {l.texto for l in lineas} - {l.texto for l in cuerpo}
        lineas = cuerpo
    else:
        margenes = set()
    pdf = Pdf(ruta=Path(ruta), paginas=doc.page_count, textos=textos, tablas=tablas, escaneado=escaneado,
              lineas=lineas, alto=alto, margenes=margenes)
    doc.close()
    return pdf


def leer(ruta: str | Path) -> Pdf:
    """Lee un PDF (texto por página y tablas); los escaneados, con OCR. Se cachea en memoria por ruta y fecha."""
    p = Path(ruta).resolve()
    return _leer_cache(str(p), p.stat().st_mtime, OCR_ACTIVO)


# ---------------------------------------------------------------- 5. OCR de escaneados (Document Intelligence)

OCR_ACTIVO = True  # False: no se llama al servicio (los tests lo apagan); la caché en disco se sigue usando
MODELO_OCR = "prebuilt-layout"
ROLES_MARGEN = {"pageHeader", "pageFooter", "pageNumber"}
ROLES_TITULO = {"title", "sectionHeading"}
_log = __import__("logging").getLogger(__name__)


def sha256_archivo(ruta: str | Path) -> str:
    import hashlib

    return hashlib.sha256(Path(ruta).read_bytes()).hexdigest()


def es_escaneado(ruta: str | Path) -> bool:
    """Sin capa de texto en al menos la mitad de las páginas (y con imágenes): necesita OCR."""
    import pymupdf

    with pymupdf.open(ruta) as doc:
        vacias = sum(1 for p in doc if len(p.get_text("text").strip()) < MIN_CARACTERES_TEXTO and p.get_images())
        return doc.page_count > 0 and vacias * 2 >= doc.page_count


def _analizar(datos: bytes) -> dict:
    """Llamada real a Document Intelligence ('prebuilt-layout', contenido en markdown con tablas HTML)."""
    from azure.ai.documentintelligence.models import AnalyzeDocumentRequest

    from src.config import cliente_ocr

    poller = cliente_ocr().begin_analyze_document(MODELO_OCR, AnalyzeDocumentRequest(bytes_source=datos),
                                                  output_content_format="markdown")
    return poller.result().as_dict()


def _cache_ocr(sha: str) -> Path:
    from src.config import RAIZ

    return RAIZ / "cache" / "ocr" / f"{sha}.json"


def ocr(ruta: str | Path) -> dict | None:
    """Resultado de Document Intelligence para un PDF, cacheado en `cache/ocr/<sha256 del PDF>.json`.

    Si no hay caché y el OCR está apagado, faltan las credenciales o el servicio falla, devuelve None y el documento
    sigue como escaneado sin texto (la ejecución no se para)."""
    import json

    sha = sha256_archivo(ruta)
    f = _cache_ocr(sha)
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))["resultado"]
    if not OCR_ACTIVO:
        return None
    try:
        resultado = _analizar(Path(ruta).read_bytes())
    except Exception as e:  # sin credenciales, sin red o error del servicio: se sigue sin OCR
        _log.warning("OCR no disponible para %s: %s", Path(ruta).name, e)
        return None
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"modelo": MODELO_OCR, "sha256": sha, "archivo": Path(ruta).name, "resultado": resultado},
                            ensure_ascii=False), encoding="utf-8")
    return resultado


def precargar_ocr(rutas: list[Path], hilos: int = 4) -> None:
    """Lanza en paralelo el OCR de los escaneados que no estén en caché (el servicio es asíncrono y lento)."""
    from concurrent.futures import ThreadPoolExecutor

    if not OCR_ACTIVO:
        return
    pendientes = [r for r in rutas if es_escaneado(r) and not _cache_ocr(sha256_archivo(r)).exists()]
    if pendientes:
        with ThreadPoolExecutor(max_workers=hilos) as ex_:
            list(ex_.map(ocr, pendientes))


class _ParserTablas(__import__("html.parser").parser.HTMLParser):
    """Tablas HTML del markdown de Document Intelligence → celdas (texto, filas que ocupa, columnas que ocupa)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tablas: list[list[list[tuple[str, int, int]]]] = []
        self._celda: list[str] | None = None
        self._span = (1, 1)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self.tablas.append([])
        elif tag == "tr" and self.tablas:
            self.tablas[-1].append([])
        elif tag in ("td", "th"):
            self._celda = []
            self._span = (int(a.get("rowspan") or 1), int(a.get("colspan") or 1))
        elif tag == "br" and self._celda is not None:
            self._celda.append("\n")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._celda is not None and self.tablas and self.tablas[-1]:
            self.tablas[-1][-1].append(("".join(self._celda), *self._span))
            self._celda = None

    def handle_data(self, data):
        if self._celda is not None:
            self._celda.append(data)


def tablas_html(html: str) -> list[list[list[str]]]:
    """Limpia las tablas HTML a filas de celdas de texto, como las del paso 3. Las celdas unidas (rowspan/colspan)
    repiten su valor en cada posición que ocupan; las marcas de casilla (':selected:') se quitan."""
    p = _ParserTablas()
    p.feed(html)
    out = []
    for filas in p.tablas:
        rejilla: dict[tuple[int, int], str] = {}
        for i, fila in enumerate(filas):
            j = 0
            for texto, rs, cs in fila:
                while (i, j) in rejilla:
                    j += 1
                limpio = limpiar(re.sub(r":(un)?selected:", "", texto))
                for di in range(rs):
                    for dj in range(cs):
                        rejilla[(i + di, j + dj)] = limpio
                j += cs
        if not rejilla:
            continue
        n_filas = max(i for i, _ in rejilla) + 1
        n_cols = max(j for _, j in rejilla) + 1
        out.append([[rejilla.get((i, j), "") for j in range(n_cols)] for i in range(n_filas)])
    return out


def _caja(poligono: list[float], factor: float) -> tuple[float, float, float, float]:
    xs, ys = poligono[0::2], poligono[1::2]
    return (min(xs) * factor, min(ys) * factor, max(xs) * factor, max(ys) * factor)


def pdf_desde_ocr(res: dict, ruta: Path) -> Pdf:
    """Convierte el resultado de Document Intelligence en la misma estructura `Pdf` que sale de PyMuPDF, para que
    cabecera, prosa, tablas y figuras de los escaneados pasen por el mismo código.

    - Renglones (`pages[].lines`) → `Linea`; los de rol pageHeader/pageFooter/pageNumber se quitan y los que caen
      dentro de una tabla, también. Títulos: rol title/sectionHeading, o renglón corto numerado sin punto final.
    - Tablas: el HTML de cada tabla (por su `span` en el contenido) se limpia con `tablas_html`; la caja y la página
      salen de `boundingRegions` (en pulgadas en los PDF → × 72).
    """
    contenido = res.get("content", "")
    paginas = res.get("pages", [])
    factor = {p["pageNumber"]: (72.0 if p.get("unit", "inch") == "inch" else 1.0) for p in paginas}
    alto = paginas[0]["height"] * factor[paginas[0]["pageNumber"]] if paginas else 842.0
    roles = sorted((s["offset"], s["offset"] + s["length"], p.get("role"))
                   for p in res.get("paragraphs", []) if p.get("role") for s in p.get("spans", []))

    def rol(offset: int) -> str | None:
        return next((r for a, b, r in roles if a <= offset < b), None)

    tablas: list[Tabla] = []
    exclusiones: dict[int, list[tuple]] = {}
    for t in res.get("tables", []):
        regiones = t.get("boundingRegions") or []
        if not regiones:
            continue
        for reg in regiones:
            n = reg["pageNumber"]
            exclusiones.setdefault(n, []).append(_caja(reg["polygon"], factor.get(n, 72.0)))
        html = "".join(contenido[s["offset"]:s["offset"] + s["length"]] for s in t.get("spans", []))
        filas = next(iter(tablas_html(html)), None)
        if filas is None:  # sin HTML: rejilla desde las celdas
            n_f, n_c = t.get("rowCount", 0), t.get("columnCount", 0)
            filas = [["" for _ in range(n_c)] for _ in range(n_f)]
            for c in t.get("cells", []):
                filas[c["rowIndex"]][c["columnIndex"]] = limpiar(c.get("content", ""))
        filas = [f for f in filas if any(f)]
        if filas:
            n = regiones[0]["pageNumber"]
            tablas.append(Tabla(pagina=n, bbox=_caja(regiones[0]["polygon"], factor.get(n, 72.0)), filas=filas))
    textos, lineas, de_margen = [], [], set()
    for p in paginas:
        n, f = p["pageNumber"], factor[p["pageNumber"]]
        textos.append("\n".join(l["content"] for l in p.get("lines", [])))
        for l in p.get("lines", []):
            off = l["spans"][0]["offset"] if l.get("spans") else -1
            r = rol(off)
            caja = _caja(l["polygon"], f)
            if r in ROLES_MARGEN:
                de_margen.add(l["content"].strip())
                continue
            if _dentro(caja, exclusiones.get(n, [])):
                continue
            texto = l["content"].strip()
            titulo = r in ROLES_TITULO or bool(RE_APARTADO.match(texto) and len(texto) < 90 and not texto.endswith("."))
            lineas.append(Linea(pagina=n, y0=caja[1], y1=caja[3], x0=caja[0], x1=caja[2], texto=texto,
                                tam=12.0 if titulo else 10.0, negrita=titulo, inicio_negrita=texto if titulo else ""))
    lineas.sort(key=lambda l: (l.pagina, round(l.y0), l.x0))
    cuerpo = quitar_cabeceras_y_pies(lineas, alto, len(paginas))
    return Pdf(ruta=ruta, paginas=len(paginas), textos=textos, tablas=sorted(tablas, key=lambda t: (t.pagina, t.bbox[1])),
               escaneado=True, lineas=cuerpo, alto=alto,
               margenes=de_margen | ({l.texto for l in lineas} - {l.texto for l in cuerpo}), ocr=True)


def rutas_pdf(rutas: list[str] | str | Path | None) -> list[Path]:
    """Expande carpetas (recursivo) y devuelve los PDF ordenados por familia y nombre."""
    if rutas is None:
        return []
    if isinstance(rutas, (str, Path)):
        rutas = [rutas]
    out: list[Path] = []
    for r in rutas:
        p = Path(r)
        if p.is_dir():
            out.extend(sorted(p.rglob("*.pdf")))
        elif p.suffix.lower() == ".pdf":
            out.append(p)
    vistos, unicos = set(), []
    for p in out:
        k = p.resolve()
        if k not in vistos:
            vistos.add(k)
            unicos.append(p)
    return unicos


# ---------------------------------------------------------------- 1. Cabecera → Documento


def cabecera(texto_portada: str) -> tuple[str, dict[str, str]]:
    """Título y pares clave–valor de la portada a partir de su texto (vale igual para PyMuPDF y para OCR).

    La tabla de cabecera no siempre tiene bordes, así que no se depende de `find_tables`: en el texto cada clave
    ocupa su propia línea y le sigue su valor. Devuelve (título, {clave normalizada: valor}).
    """
    lineas = [l.strip() for l in texto_portada.splitlines()]
    claves = {_sin_tildes(c): c for c in CLAVES_CABECERA}
    titulo, pares, actual, valor = [], {}, None, []
    for linea in lineas:
        if not linea:
            continue
        k = _sin_tildes(linea)
        if k in claves and (actual is not None or k == CAB_CODIGO):
            if actual is not None:
                pares[actual] = limpiar("\n".join(valor))
            actual, valor = k, []
        elif actual is None:
            titulo.append(linea)
        elif FIN_CABECERA.match(linea):
            break
        else:
            valor.append(linea)
    if actual is not None:
        pares[actual] = limpiar("\n".join(valor))
    return limpiar("\n".join(titulo)), pares


def _historial(pdf: Pdf) -> list[dict[str, str]]:
    """Filas del historial de revisiones / control del documento (tablas con columnas Versión y Fecha)."""
    for t in pdf.tablas:
        if t.pagina > 2:
            break
        cab = [_sin_tildes(c) for c in t.filas[0]]
        if CAB_VERSION in cab and "fecha" in cab:
            return [dict(zip(cab, f)) for f in t.filas[1:]]
    return []


def _aprobaciones(pdf: Pdf) -> dict[str, str]:
    """{rol: fecha} de la tabla de aprobaciones (Rol, Nombre, Fecha)."""
    for t in pdf.tablas:
        if t.pagina > 2:
            break
        cab = [_sin_tildes(c) for c in t.filas[0]]
        if cab[:1] == ["rol"] and "fecha" in cab:
            j = cab.index("fecha")
            return {_sin_tildes(f[0]): f[j] for f in t.filas[1:] if len(f) > j}
    return {}


def _fecha(pdf: Pdf, version: str | None, nivel: Nivel) -> str | None:
    """Fecha del documento; el puesto 3 la usa como **fecha de corte** de los registros.

    Prioridad: 1) fecha de corte explícita («Fecha de corte del registro: …»); 2) fila del historial de la versión
    actual; 3) fecha de aprobación; 4) fecha de emisión / «Fecha:» de la portada; 5) fin de un periodo explícito
    («periodo: … a …»); 6) solo en registros, la fecha de la última entrada. None si no hay ninguna.
    """
    texto = limpiar("\n".join(pdf.textos))
    if m := RE_FECHA_CORTE.search(texto):
        return m.group(1)
    hist = _historial(pdf)
    for fila in hist:
        if version and fila.get(CAB_VERSION, "").strip() == version and (m := RE_FECHA.search(fila.get("fecha", ""))):
            return m.group(0)
    if m := RE_FECHA.search(_aprobaciones(pdf).get("aprobado", "")):
        return m.group(0)
    fechas_hist = sorted(m.group(0) for f in hist if (m := RE_FECHA.search(f.get("fecha", ""))))
    if fechas_hist:
        return fechas_hist[-1]
    if m := RE_FECHA_EMISION.search(limpiar(pdf.textos[0] if pdf.textos else "")):
        return m.group(1)
    if m := RE_PERIODO.search(texto):
        return m.group(2)
    if nivel == "registro":
        fechas = sorted({m.group(0) for m in RE_FECHA.finditer(texto) if _fecha_valida(m)})
        return fechas[-1] if fechas else None
    return None


def _fecha_valida(m: re.Match) -> bool:
    return 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31


def _nivel(tipo: str, titulo: str) -> Nivel:
    for texto in (tipo, titulo):
        t = _sin_tildes(texto)
        for palabra, nivel in NIVEL_POR_PALABRA:
            if palabra in t:
                return nivel
    return "otro"


def _familia(ruta: Path) -> str | None:
    for parte in reversed(ruta.parent.parts):
        if RE_FAMILIA.match(parte):
            return parte
    return None


def _codigo_fichero(ruta: Path) -> str | None:
    m = RE_CODIGO_FICHERO.match(ruta.name)
    return m.group(1) if m else None


def documento(ruta: str | Path) -> Documento:
    """Cabecera de un PDF → `Documento` (sin `vigente`: eso lo pone `documentos()` con LISTA-DOC)."""
    ruta = Path(ruta)
    pdf = leer(ruta)
    portada = "\n".join(l for l in (pdf.textos[0] if pdf.textos else "").splitlines() if l.strip() not in pdf.margenes)
    titulo, cab = cabecera(portada)
    codigo = cab.get(CAB_CODIGO, "").replace(" ", "")
    if not RE_CODIGO.match(codigo):
        codigo = _codigo_fichero(ruta) or ruta.stem
    version = cab.get(CAB_VERSION) or None
    nivel = _nivel(cab.get(CAB_TIPO, ""), titulo or ruta.stem.replace("_", " "))
    return Documento(
        codigo=codigo,
        titulo=titulo,
        version=version,
        fecha=_fecha(pdf, version, nivel),
        familia=_familia(ruta),
        nivel=nivel,
        ruta=str(ruta),
        vigente=None,
        escaneado=pdf.escaneado,
    )


def documentos(rutas: list[str] | str | Path | None, demo: bool = False) -> list[Documento]:
    """Un `Documento` por PDF (carpetas incluidas), con `vigente` según LISTA-DOC si está entre las rutas."""
    if demo:
        return cargar_fixture("documentos_ejemplo", Documento)
    pdfs = rutas_pdf(rutas)
    precargar_ocr(pdfs)
    docs = [documento(r) for r in pdfs]
    marcar_vigentes(docs, lista_maestra(docs))
    return docs


# ---------------------------------------------------------------- 4a. LISTA-DOC → vigente

RE_SUFIJO_VERSION = re.compile(r"-V\d+$", re.IGNORECASE)


def _version(v: str | None) -> str:
    """'v3.0', 'versión 3', '3' → '3.0'."""
    m = re.search(r"(\d+)(?:\.(\d+))?", v or "")
    return f"{m.group(1)}.{m.group(2) or 0}" if m else ""


def lista_maestra(docs: list[Documento]) -> dict[str, list[dict]]:
    """{código: [{version, estado, vigente, fecha, titulo}, …]} según la lista maestra (nivel 'lista_maestra').

    La tabla se reconoce por sus cabeceras (código, versión, estado), no por su número. Vacío si no hay lista.
    """
    out: dict[str, list[dict]] = {}
    for d in docs:
        if d.nivel != "lista_maestra" or not d.ruta:
            continue
        for r in requisitos_documento(d.ruta, d):
            if not r.columnas:
                continue
            col = {_sin_tildes(k): v for k, v in r.columnas.items()}
            codigo = col.get("codigo") or col.get("documento")
            estado = col.get("estado", "")
            if not codigo or "version" not in col:
                continue
            out.setdefault(codigo.replace(" ", ""), []).append({
                "version": _version(col["version"]), "estado": estado, "fecha": col.get("fecha"),
                "titulo": col.get("titulo", ""), "vigente": _sin_tildes(estado).startswith("vigente"),
            })
    return out


def version_vigente(lista: dict[str, list[dict]], codigo: str) -> str | None:
    filas = lista.get(codigo) or lista.get(RE_SUFIJO_VERSION.sub("", codigo)) or []
    return next((f["version"] for f in filas if f["vigente"]), None)


def marcar_vigentes(docs: list[Documento], lista: dict[str, list[dict]]) -> None:
    """`Documento.vigente`: True si su versión es la vigente en LISTA-DOC, False si es otra (sustituida o no
    listada para ese código), None si el código no aparece. Admite el sufijo de versión en el código ('X-V2')."""
    if not lista:
        return
    for d in docs:
        filas = lista.get(d.codigo) or lista.get(RE_SUFIJO_VERSION.sub("", d.codigo))
        if not filas or not d.version:  # sin versión (p. ej. escaneado aún sin OCR) no se puede decidir
            continue
        propia = next((f for f in filas if f["version"] == _version(d.version)), None)
        d.vigente = bool(propia and propia["vigente"])


# ---------------------------------------------------------------- 2. Prosa → Requisito

# Identificador de requisito o directriz al principio de la línea, seguido de raya: 'C2L-SEC-025 —', 'DIR-05 —',
# 'SEC-REQ-004 –', 'REQ-SUP-01 —'. Forma genérica: bloques en mayúsculas/cifras unidos por guiones, terminando en número.
_ID = r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d{1,4}[A-Z]?"
RE_INICIO_REQ = re.compile(rf"^({_ID})\s*[—–]\s*")
# Apartado numerado: '6.4 Identidad…', '5. Clasificación…', '6.4.2 Revocación…'.
RE_APARTADO = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,4})\.?\s+(\S.*)$")
RE_PIE = re.compile(r"^(Tabla|Figura)\s+(\d+)\s*[.:—–-]\s*(.*)$")
# Marcadores de lista dentro de un requisito o apartado: '1.', '2)', 'a)', '–', '•'.
RE_LISTA = re.compile(r"^(\d{1,2}[.)]|[a-z][.)]|[-–•·▪◦])(\s|$)")
RE_CLAUSULA_DECL = re.compile(r"IS\.(?:I\.OR|D\.OR|AR)\.\d{3}(?:\s*\([a-z0-9]+\))*((?:\s*(?:/|,|y)\s*\.\d{3})*)")
# Referencias a otros IDs o documentos (con versión opcional): 'PR-SEC-025', 'STD-SEC-001 v2.0', 'C2L-SEC-021'.
RE_REFERENCIA = re.compile(r"\b([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)\b(?:\s*\(?\s*(?:v|versi[oó]n\s*)(\d+(?:\.\d+)*)\)?)?")
TIPO_POR_PALABRA = [  # «Tipo: …» del requisito → TipoRequisito
    ("gobern", "organizativo"), ("organiz", "organizativo"), ("formaci", "organizativo"), ("personal", "organizativo"),
    ("riesgo", "proceso"), ("incident", "proceso"), ("proceso", "proceso"), ("registro", "proceso"),
    ("interfaz", "interfaz"), ("funcional", "funcional"),
    ("tratamiento", "seguridad"), ("seguridad", "seguridad"), ("técnic", "seguridad"), ("tecnic", "seguridad"),
]
RE_FIN_DOCUMENTO = re.compile(r"^Fin del (documento|extracto)\b", re.IGNORECASE)
# Salto de párrafo: separación vertical mayor que este múltiplo del interlineado normal.
FACTOR_PARRAFO = 1.45


@dataclass
class _Apartado:
    num: str
    titulo: str
    pagina: int
    y0: float = 0.0
    parrafos: list[str] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)
    subapartados: int = 0


@dataclass
class _Bloque:
    """Requisito con ID en construcción."""

    id: str
    seccion: str | None
    pagina: int
    parrafos: list[list[str]]


@dataclass
class Pie:
    """Pie de tabla o figura ('Tabla 3. Registro de riesgos') con su apartado."""

    tipo: str  # 'Tabla' | 'Figura'
    numero: int
    texto: str
    pagina: int
    y0: float
    seccion: str | None
    y1: float = 0.0


def _tam_cuerpo(lineas: list[Linea]) -> float:
    pesos: dict[float, int] = {}
    for l in lineas:
        pesos[l.tam] = pesos.get(l.tam, 0) + len(l.texto)
    return max(pesos, key=pesos.get) if pesos else 10.0


def _interlineado(lineas: list[Linea], cuerpo: float) -> float:
    saltos: dict[float, int] = {}
    for a, b in zip(lineas, lineas[1:]):
        if a.pagina == b.pagina and a.tam == cuerpo == b.tam and 0 < b.y0 - a.y0 < cuerpo * 3:
            k = round(b.y0 - a.y0, 0)
            saltos[k] = saltos.get(k, 0) + 1
    return max(saltos, key=saltos.get) if saltos else cuerpo * 1.35


def _num_tupla(num: str) -> tuple[int, ...]:
    return tuple(int(x) for x in num.split("."))


def es_apartado(l: Linea, cuerpo: float) -> re.Match | None:
    """Encabezado de apartado: empieza por numeración, va en negrita y no es más pequeño que el cuerpo."""
    if not l.negrita or l.tam < cuerpo - 0.6 or len(l.texto) > 160:
        return None
    m = RE_APARTADO.match(l.texto)
    if not m or RE_INICIO_REQ.match(l.texto):
        return None
    return m


def _inicio_req(l: Linea, exigir_negrita: bool = True) -> str | None:
    m = RE_INICIO_REQ.match(l.texto)
    if not m:
        return None
    if exigir_negrita and not (l.negrita and l.inicio_negrita.startswith(m.group(1))):
        return None
    return m.group(1)


def clausula_declarada(texto: str) -> str | None:
    """Cláusula que cita el propio texto: 'Tipo: Riesgo · IS.I.OR.205 / .210 · …' → 'IS.I.OR.205 / IS.I.OR.210'.

    Si hay un «Tipo: …», manda la cláusula que va detrás; si no, la primera del texto.
    """
    tramo = texto[texto.rfind("Tipo:"):] if "Tipo:" in texto else texto
    m = RE_CLAUSULA_DECL.search(tramo) or RE_CLAUSULA_DECL.search(texto)
    if not m:
        return None
    base = re.sub(r"\s+", "", m.group(0).split("/")[0].split(",")[0])
    base = re.sub(r"\(.*$", "", base) if "(" in base else base
    raiz = base.rsplit(".", 1)[0]
    extra = [f"{raiz}{x}" for x in re.findall(r"\.\d{3}", m.group(1) or "")]
    return " / ".join([base, *extra])


def _tipo_requisito(texto: str) -> str:
    m = re.search(r"Tipo:\s*([^·.]+)", texto)
    if m:
        t = m.group(1).strip().lower()
        for palabra, tipo in TIPO_POR_PALABRA:
            if palabra in t:
                return tipo
    return "otro"


def referencias(texto: str, propio: str | None = None, codigo_doc: str | None = None) -> list[str]:
    """IDs y documentos citados en el texto, en orden y sin repetir; con versión si se indica ('STD-SEC-001 v2.0').

    Solo tokens con al menos un dígito o tres bloques (descarta siglas sueltas). Los de dos bloques ('DIR-05',
    'AES-256') se filtran después en `extraer()` contra los prefijos de ID que existen de verdad en el corpus.
    """
    out: list[str] = []
    for m in RE_REFERENCIA.finditer(texto):
        token = m.group(1).rstrip("-")
        if token in (propio, codigo_doc) or token.startswith("IS."):
            continue
        partes = token.split("-")
        if len(partes) < 3 and not re.search(r"\d", token):
            continue
        ref = f"{token} v{m.group(2)}" if m.group(2) else token
        if ref not in out:
            out.append(ref)
    return out


def _cerrar_parrafo(lineas: list[str]) -> str:
    """Une las líneas de un párrafo. Cada elemento de lista empieza en su propia línea ('1. …\\n2. …'); un marcador
    suelto en su línea ('1.') se une con el texto que le sigue."""
    trozos: list[list[str]] = []
    for linea in lineas:
        marcador_suelto = bool(trozos) and RE_LISTA.fullmatch(" ".join(trozos[-1]).strip()) is not None
        if not trozos or (RE_LISTA.match(linea) and not marcador_suelto):
            trozos.append([linea])
        else:
            trozos[-1].append(linea)
    return "\n".join(limpiar("\n".join(t)) for t in trozos)


def recorrer(pdf: Pdf, exigir_negrita: bool | None = None) -> tuple[list[_Apartado], list[_Bloque], list[Pie]]:
    """Recorre las líneas del cuerpo en orden y las reparte en apartados, requisitos con ID y pies de tabla/figura.

    - Apartado: `es_apartado` (numeración + negrita + tamaño ≥ cuerpo) con numeración creciente en el primer nivel.
    - Requisito: línea que empieza por «ID —» (en negrita). Sigue hasta el siguiente requisito, apartado o pie, o
      hasta un salto de párrafo (separación > FACTOR_PARRAFO × interlineado) que no sea un elemento de lista.
      Entre páginas continúa si la línea anterior no terminaba en punto.
    - El texto que no es requisito queda como párrafos del apartado.
    Con OCR no hay negrita fiable: el «ID —» basta para abrir un requisito.
    """
    if exigir_negrita is None:
        exigir_negrita = not pdf.ocr
    lineas = pdf.lineas
    cuerpo = _tam_cuerpo(lineas)
    salto = _interlineado(lineas, cuerpo) * FACTOR_PARRAFO
    apartados: list[_Apartado] = []
    bloques: list[_Bloque] = []
    pies: list[Pie] = []
    actual: _Apartado | None = None
    req: _Bloque | None = None
    parrafo: list[str] = []  # párrafo en curso (de req o de apartado)
    previa: Linea | None = None
    ultimo_titulo: Linea | None = None
    ultimo_pie: Linea | None = None

    def volcar():
        nonlocal parrafo
        if parrafo:
            if req is not None:
                req.parrafos.append(parrafo)
            elif actual is not None:
                actual.parrafos.append(_cerrar_parrafo(parrafo))
        parrafo = []

    def cerrar_req():
        nonlocal req
        volcar()
        if req is not None:
            bloques.append(req)
        req = None

    for l in lineas:
        nuevo_parrafo = previa is None or (
            (l.pagina == previa.pagina and l.y0 - previa.y0 > salto)
            or (l.pagina != previa.pagina and re.search(r"[.:;]$", previa.texto) is not None)
        )
        m_ap = es_apartado(l, cuerpo)
        if m_ap and actual and "." not in m_ap.group(1) and _num_tupla(m_ap.group(1))[0] < _num_tupla(actual.num)[0]:
            m_ap = None  # numeración que retrocede en el primer nivel: es una lista en negrita, no un apartado
        if m_ap:
            cerrar_req()
            actual = _Apartado(num=m_ap.group(1), titulo=m_ap.group(2).strip(), pagina=l.pagina, y0=l.y0)
            padre = actual.num.rsplit(".", 1)[0] if "." in actual.num else None
            for a in reversed(apartados):
                if a.num == padre:
                    a.subapartados += 1
                    break
            apartados.append(actual)
            previa = ultimo_titulo = l
            continue
        # Título de apartado partido en dos líneas: misma letra en negrita, justo debajo.
        if ultimo_titulo is previa and previa is not None and actual and l.negrita and l.tam == previa.tam \
                and l.pagina == previa.pagina and l.y0 - previa.y0 <= salto and not _inicio_req(l, exigir_negrita):
            actual.titulo = limpiar(actual.titulo + "\n" + l.texto)
            previa = ultimo_titulo = l
            continue
        if m_pie := RE_PIE.match(l.texto):
            cerrar_req()
            pies.append(Pie(tipo=m_pie.group(1), numero=int(m_pie.group(2)), texto=limpiar(l.texto), pagina=l.pagina,
                            y0=l.y0, seccion=actual.num if actual else None, y1=l.y1))
            previa = ultimo_pie = l
            continue
        # Pie partido en dos renglones: mismo estilo, justo debajo y sin cerrar en punto.
        if ultimo_pie is previa and previa is not None and pies and l.pagina == previa.pagina \
                and l.y0 - previa.y0 <= salto and (l.cursiva, l.negrita, l.tam) == (previa.cursiva, previa.negrita, previa.tam) \
                and not previa.texto.rstrip().endswith("."):
            pies[-1].texto = limpiar(pies[-1].texto + "\n" + l.texto)
            pies[-1].y1 = l.y1
            previa = ultimo_pie = l
            continue
        if actual is None or RE_FIN_DOCUMENTO.match(l.texto):  # portada e historial; marca final de plantilla
            previa = l
            continue
        if ident := _inicio_req(l, exigir_negrita):
            cerrar_req()
            req = _Bloque(id=ident, seccion=actual.num, pagina=l.pagina, parrafos=[])
            actual.ids.append(ident)
            parrafo = [l.texto]
            previa = l
            continue
        if nuevo_parrafo:
            if req is not None and not RE_LISTA.match(l.texto):
                cerrar_req()
            else:
                volcar()
        parrafo.append(l.texto)
        previa = l
    cerrar_req()
    return apartados, bloques, pies


def _prosa(pdf: Pdf, doc: Documento, recorrido=None) -> list[Requisito]:
    apartados, bloques, _ = recorrido or recorrer(pdf)
    out: list[Requisito] = []
    for b in bloques:
        texto = "\n".join(_cerrar_parrafo(p) for p in b.parrafos)
        out.append(Requisito(
            id=b.id, texto=texto, tipo=_tipo_requisito(texto), seccion=b.seccion, pagina=b.pagina,
            documento=doc.codigo, ubicacion=f"{b.id} (§{b.seccion})" if b.seccion else b.id, canal="prosa",
            clausula_declarada=clausula_declarada(texto), referencias=referencias(texto, b.id, doc.codigo),
        ))
    for a in apartados:
        texto = "\n".join(a.parrafos) or a.titulo
        nivel_superior = "." not in a.num
        ubic = f"Capítulo {a.num} (§{a.num})" if nivel_superior and a.subapartados else f"§{a.num}"
        refs = [*a.ids, *[r for r in referencias(texto, None, doc.codigo) if r not in a.ids]]
        out.append(Requisito(
            id=f"§{a.num}", texto=texto, seccion=a.num, pagina=a.pagina, documento=doc.codigo, ubicacion=ubic,
            canal="prosa", clausula_declarada=clausula_declarada(a.titulo), referencias=refs,
        ))
    return out


# ---------------------------------------------------------------- 3. Tablas → Requisito (una fila = un Requisito)

# Máximo de filas que se copian en el texto del Requisito de tabla completa (las filas van además una a una).
MAX_FILAS_TEXTO_TABLA = 80


@dataclass
class TablaLogica:
    """Tabla del documento ya unida entre páginas, con su número, pie y apartado."""

    numero: int | None
    pie: str
    seccion: str | None
    pagina: int
    cabecera: list[str]
    filas: list[list[str]]
    paginas: list[int] = field(default_factory=list)


def _norm(fila: list[str]) -> list[str]:
    return [_sin_tildes(c) for c in fila]


def _seccion_en(apartados: list[_Apartado], pagina: int, y: float) -> _Apartado | None:
    previo = None
    for a in apartados:
        if (a.pagina, a.y0) <= (pagina, y):
            previo = a
        else:
            break
    return previo


def _hay_texto_entre(pdf: Pdf, desde: tuple[int, float], hasta: tuple[int, float]) -> bool:
    return any(desde < (l.pagina, l.y0) < hasta for l in pdf.lineas)


def es_resto_de_fila(anterior: list[str], fila: list[str]) -> bool:
    """¿Es `fila` (primera de una página de continuación) el final de la última fila de la página anterior?

    Sí si su primera celda está vacía, si la clave anterior quedó cortada en un guion ('INC-2026-' + '004'), o si
    deja vacías al menos la mitad de las celdas que la fila anterior sí tenía (solo sigue el texto de algunas)."""
    if not fila or not fila[0].strip():
        return True
    if anterior and anterior[0].rstrip().endswith("-"):
        return True
    llenas = [j for j, v in enumerate(anterior) if v.strip() and j < len(fila)]
    vacias = [j for j in llenas if not fila[j].strip()]
    return bool(llenas) and len(vacias) * 2 >= len(llenas)


def _unir_celdas(a: str, b: str) -> str:
    if not b.strip():
        return a
    if not a.strip():
        return b
    return limpiar(f"{a}\n{b}") if a.rstrip().endswith("-") else limpiar(f"{a} {b}")


def tablas_logicas(pdf: Pdf, apartados: list[_Apartado], pies: list[Pie]) -> list[TablaLogica]:
    """Asocia cada tabla a su pie «Tabla N.» (el anterior sin usar) y une las que continúan en otra página.

    - Continuación: tabla sin pie propio en una página posterior, con el mismo número de columnas y sin texto del
      cuerpo entre el final de la anterior y su comienzo. Si repite la cabecera, se quita; si su primera fila no tiene
      clave (la primera celda vacía), es el resto de la última fila de la página anterior y se le une.
    - Las tablas anteriores al primer apartado (portada, historial, aprobaciones) no son auditables y se omiten.
    """
    eventos: list[tuple[int, float, int, object]] = [(p.pagina, p.y0, 0, p) for p in pies if p.tipo == "Tabla"]
    eventos += [(t.pagina, t.bbox[1], 1, t) for t in pdf.tablas]
    primero = (apartados[0].pagina, apartados[0].y0) if apartados else (10 ** 6, 0)
    out: list[TablaLogica] = []
    pendiente: Pie | None = None
    fin_anterior: tuple[int, float] | None = None
    for pagina, y, tipo, obj in sorted(eventos, key=lambda e: (e[0], e[1], e[2])):
        if tipo == 0:
            pendiente = obj
            continue
        t: Tabla = obj
        if (pagina, y) < primero:
            continue
        previa = out[-1] if out else None
        if pendiente is None and previa and pagina > previa.paginas[-1] and len(t.filas[0]) == len(previa.cabecera) \
                and fin_anterior and not _hay_texto_entre(pdf, fin_anterior, (pagina, y)):
            filas = t.filas[1:] if _norm(t.filas[0]) == _norm(previa.cabecera) else t.filas
            if filas and previa.filas and es_resto_de_fila(previa.filas[-1], filas[0]):
                previa.filas[-1] = [_unir_celdas(a, b) for a, b in zip(previa.filas[-1], filas[0])]
                filas = filas[1:]
            previa.filas.extend(filas)
            previa.paginas.append(pagina)
        else:
            ap = _seccion_en(apartados, pagina, y)
            seccion = pendiente.seccion if pendiente else (ap.num if ap else None)
            out.append(TablaLogica(numero=pendiente.numero if pendiente else None, pie=pendiente.texto if pendiente else "",
                                   seccion=seccion, pagina=pagina, cabecera=t.filas[0], filas=t.filas[1:],
                                   paginas=[pagina]))
            pendiente = None
        fin_anterior = (pagina, t.bbox[3])
    return out


def _es_fecha(v: str) -> bool:
    return bool(RE_FECHA.match(v.strip()))


def _es_numero(v: str) -> bool:
    return bool(re.fullmatch(r"[\d\s.,%+\-–—/()h]*\d[\d\s.,%+\-–—/()h]*", v.strip()))


def es_codigo(v: str) -> bool:
    """Valor con forma de identificador: sin espacios y con cifras, guiones o en mayúsculas ('P-03', 'u1005',
    'adm-turno-a', 'VUL-2026-071', 'C2L', 'MPS')."""
    v = v.strip()
    return bool(v) and " " not in v and len(v) <= 30 and (bool(re.search(r"[\d-]", v)) or (v.isupper() and len(v) <= 8))


# Columnas de fecha que remiten a otra fila o a otro momento: no identifican la fila.
RE_FECHA_AJENA = re.compile(r"anterior|previ[ao]|pr[oó]xim[ao]|siguiente|caducidad|vencimiento|l[ií]mite|plazo", re.I)


def _valores(t: TablaLogica, j: int) -> list[str]:
    return [f[j].strip() if j < len(f) else "" for f in t.filas]


def _candidatas_clave(t: TablaLogica) -> list[int]:
    """Columnas que pueden identificar la fila: casi siempre con valor y que no son fechas ni números."""
    n = max(len(t.filas), 1)
    out = []
    for j in range(len(t.cabecera)):
        vals = _valores(t, j)
        buenos = sum(1 for v in vals if v and v not in "—-" and not _es_fecha(v) and not _es_numero(v))
        if buenos / n >= 0.8:
            out.append(j)
    return out


def _columnas_fecha(t: TablaLogica) -> list[int]:
    n = max(len(t.filas), 1)
    fechas = [j for j in range(len(t.cabecera)) if sum(_es_fecha(v) for v in _valores(t, j)) / n >= 0.8]
    return sorted(fechas, key=lambda j: bool(RE_FECHA_AJENA.search(t.cabecera[j])))


def _unica(t: TablaLogica, cols: list[int]) -> bool:
    combos = [tuple(f[j].strip() if j < len(f) else "" for j in cols) for f in t.filas]
    return len(set(combos)) == len(combos)


def _mostrar(v: str) -> str:
    """Código tal cual; texto entre comillas latinas (sin comillas latinas dentro, que romperían la ubicación)."""
    return v if es_codigo(v) else "«" + v.replace("«", "").replace("»", "") + "»"


def columnas_clave(t: TablaLogica) -> list[int]:
    """Columnas que forman la clave de fila.

    1. La primera candidata si sus valores no se repiten.
    2. Si se repiten y es texto (una categoría: 'Entrada', 'Salida'), otra candidata con valores únicos.
    3. Si no, la primera candidata más lo que desempate: una fecha de la propia fila ('C2L (2026-05-11)') o, si no
       hay, otra columna ('MSG-01 (resumen_criptográfico)').
    """
    cands = _candidatas_clave(t) or [0]
    j0 = cands[0]
    if _unica(t, [j0]):
        return [j0]
    codigos = sum(es_codigo(v) for v in _valores(t, j0)) * 2 >= max(len(t.filas), 1)
    unicas = [j for j in cands[1:] if _unica(t, [j])]
    if not codigos and unicas:
        return [unicas[0]]
    for k in [*_columnas_fecha(t), *cands[1:]]:
        if k != j0 and _unica(t, [j0, k]):
            return [j0, k]
    return [j0]


def claves_de_fila(t: TablaLogica) -> list[tuple[str, str]]:
    """(id, texto para la ubicación) de cada fila: 'R-17', '«Datos de misión»', 'C2L (2026-05-11)'.

    Si ni con la clave compuesta la fila es única, se añade su número ('(fila 3)')."""
    cols = columnas_clave(t)
    claves = []
    for f in t.filas:
        vals = [f[j].strip() if j < len(f) else "" for j in cols]
        ident = vals[0] + "".join(f" ({v})" for v in vals[1:])
        claves.append((ident, _mostrar(vals[0]) + "".join(f" ({v})" for v in vals[1:])))
    cuenta: dict[str, int] = {}
    for v, _ in claves:
        cuenta[v] = cuenta.get(v, 0) + 1
    return [(f"{v} (fila {i})".strip(), f"{u} (fila {i})".strip()) if cuenta[v] > 1 or not v else (v, u)
            for i, (v, u) in enumerate(claves, start=1)]


def _cabeceras_unicas(cabecera: list[str]) -> list[str]:
    out: list[str] = []
    for j, h in enumerate(cabecera):
        h = h.strip() or f"Columna {j + 1}"
        base, k = h, 2
        while h in out:
            h, k = f"{base} ({k})", k + 1
        out.append(h)
    return out


def _ubic_tabla(t: TablaLogica) -> str:
    if t.numero is None:
        return f"§{t.seccion}" if t.seccion else "Tabla"
    return f"Tabla {t.numero} (§{t.seccion})" if t.seccion else f"Tabla {t.numero}"


def _tablas(pdf: Pdf, doc: Documento, apartados: list[_Apartado], pies: list[Pie]) -> list[Requisito]:
    out: list[Requisito] = []
    for t in tablas_logicas(pdf, apartados, pies):
        cab = _cabeceras_unicas(t.cabecera)
        ubic = _ubic_tabla(t)
        nombre = f"Tabla {t.numero}" if t.numero is not None else None
        lineas = [" · ".join(cab)] + [" · ".join(f) for f in t.filas[:MAX_FILAS_TEXTO_TABLA]]
        if len(t.filas) > MAX_FILAS_TEXTO_TABLA:
            lineas.append(f"(… {len(t.filas) - MAX_FILAS_TEXTO_TABLA} filas más, una por Requisito)")
        texto_tabla = "\n".join(x for x in [t.pie, *lineas] if x)
        out.append(Requisito(
            id=nombre or ubic, texto=texto_tabla, seccion=t.seccion, pagina=t.pagina, documento=doc.codigo,
            ubicacion=ubic, canal="tabla", tabla=nombre, clausula_declarada=clausula_declarada(t.pie),
            referencias=referencias(t.pie, None, doc.codigo),
        ))
        for (ident, clave), fila in zip(claves_de_fila(t), t.filas):
            columnas = {h: v for h, v in zip(cab, fila)}
            texto = " · ".join(f"{h}: {v}" for h, v in columnas.items())
            out.append(Requisito(
                id=ident, texto=texto, seccion=t.seccion, pagina=t.pagina, documento=doc.codigo,
                ubicacion=f"{ubic}, {clave}" if t.numero is not None or t.seccion else clave,
                canal="tabla", tabla=nombre, columnas=columnas, clausula_declarada=clausula_declarada(texto),
                referencias=referencias(texto, ident, doc.codigo),
            ))
    return out


# ---------------------------------------------------------------- 6. Figuras (recortes para el puesto 4)

ZOOM_FIGURA = 2.0  # 144 ppp: suficiente para leer las etiquetas de los diagramas con el VLM
DISTANCIA_PIE = 60  # pt máximos entre el borde de la imagen y su pie


def _ubic_figura(p: Pie) -> str:
    return f"Figura {p.numero} (§{p.seccion})" if p.seccion else f"Figura {p.numero}"


def _figuras_requisitos(doc: Documento, pies: list[Pie]) -> list[Requisito]:
    """Un `Requisito` (canal figura) por pie «Figura N.»: la figura existe en la extracción aunque aún no se haya
    descrito con el VLM; el puesto 4 completa `figuras` emparejando por documento y ubicación."""
    return [Requisito(id=f"Figura {p.numero}", texto=p.texto, seccion=p.seccion, pagina=p.pagina, documento=doc.codigo,
                      ubicacion=_ubic_figura(p), canal="figura", tabla=f"Figura {p.numero}",
                      referencias=referencias(p.texto, None, doc.codigo)) for p in pies if p.tipo == "Figura"]


def caja_figura(page, pie: Pie, lineas: list[Linea]) -> tuple[float, float, float, float]:
    """Zona de la figura de un pie: la imagen más cercana por encima (o, si no hay, por debajo) del pie; si es un
    dibujo vectorial, la franja entre el último renglón de texto anterior y el pie."""
    imagenes = [tuple(i["bbox"]) for i in page.get_image_info() if i["bbox"][2] - i["bbox"][0] > 40]
    encima = [b for b in imagenes if b[3] <= pie.y0 + 3 and pie.y0 - b[3] <= DISTANCIA_PIE]
    if encima:
        return max(encima, key=lambda b: b[3])
    debajo = [b for b in imagenes if b[1] >= pie.y1 - 3 and b[1] - pie.y1 <= DISTANCIA_PIE]
    if debajo:
        return min(debajo, key=lambda b: b[1])
    previas = [l.y1 for l in lineas if l.pagina == pie.pagina and l.y1 <= pie.y0 - 1]
    tope = max(previas) if previas else page.rect.height * 0.06
    return (page.rect.width * 0.06, tope + 2, page.rect.width * 0.94, pie.y0 - 1)


def exportar_figuras(docs: list[Documento], carpeta: Path) -> list[dict]:
    """PNG recortado de cada figura + metadatos para el puesto 4 (documento, página, pie, apartado, ubicación,
    sha256 de la imagen). Escribe `carpeta/figuras.json` y devuelve la lista."""
    import hashlib
    import json

    import pymupdf

    carpeta.mkdir(parents=True, exist_ok=True)
    out = []
    for d in docs:
        if not d.ruta or d.escaneado:
            continue
        pdf = leer(d.ruta)
        pies = [p for p in recorrer(pdf)[2] if p.tipo == "Figura"]
        if not pies:
            continue
        doc = pymupdf.open(d.ruta)
        for p in pies:
            page = doc[p.pagina - 1]
            caja = caja_figura(page, p, pdf.lineas)
            png = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM_FIGURA, ZOOM_FIGURA), clip=pymupdf.Rect(caja)).tobytes("png")
            nombre = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{d.codigo}_figura_{p.numero}.png")
            (carpeta / nombre).write_bytes(png)
            out.append({"documento": d.codigo, "pagina": p.pagina, "pie": p.texto,
                        "apartado": f"§{p.seccion}" if p.seccion else None, "ubicacion": _ubic_figura(p),
                        "sha256": hashlib.sha256(png).hexdigest(), "archivo": nombre,
                        "bbox": [round(x, 1) for x in caja]})
        doc.close()
    (carpeta / "figuras.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


# ---------------------------------------------------------------- 4b. Estándar → Parametro y Clausula

_UNIDADES = [  # (patrón, unidad del contrato, factor)
    (r"segundos?|s\b", "minutos", 1 / 60), (r"minutos?|min\b", "minutos", 1), (r"horas?|h\b", "horas", 1),
    (r"d[ií]as?(?: (?:laborables|naturales|h[aá]biles))?", "dias", 1), (r"semanas?", "dias", 7),
    (r"mes(?:es)?", "meses", 1), (r"a[ñn]os?", "anios", 1), (r"caracteres", "caracteres", 1),
    (r"%|por ciento", "porcentaje", 1), (r"intentos?(?: fallidos)?(?: consecutivos)?", "otro", 1),
]
RE_VALOR = re.compile(r"(\d+(?:[.,]\d+)?)\s*(" + "|".join(p for p, _, _ in _UNIDADES) + r")", re.IGNORECASE)
RE_VERSION_PROTOCOLO = re.compile(r"\b(TLS|SSH|SSL)\s*v?(\d+(?:\.\d+)?)", re.IGNORECASE)
RE_UMBRAL = re.compile(r"(?:≥|>=)\s*(\d+)\s+([A-Za-zÁÉÍÓÚáéíóú]+)|(\d+)\s*[–-]\s*\d+\s+([A-Za-zÁÉÍÓÚáéíóú]+)")
PERIODICIDAD = {"diaria": (1, "dias"), "semanal": (7, "dias"), "mensual": (1, "meses"), "trimestral": (3, "meses"),
                "semestral": (6, "meses"), "anual": (12, "meses")}
# Cabeceras genéricas de la columna de valor: en esas tablas la clave es solo el nombre del parámetro.
CABECERA_VALOR = {"valor", "valores", "parametro", "requisito", "criterio"}
# Punto de Part-IS por tema (estructura de IS.I.OR, igual en cualquier corpus). Lo más específico primero.
CLAUSULA_POR_TEMA = [
    ("autoridad competente", "IS.I.OR.230"), ("hallazgo", "IS.I.OR.225"),
    ("proveedor", "IS.I.OR.235"), ("subcontrat", "IS.I.OR.235"), ("contratad", "IS.I.OR.235"),
    ("incidente", "IS.I.OR.220"), ("respuesta", "IS.I.OR.220"), ("recuperaci", "IS.I.OR.220"),
    ("formaci", "IS.I.OR.240"), ("competencia", "IS.I.OR.240"), ("personal", "IS.I.OR.240"),
    ("conservaci", "IS.I.OR.245"), ("retenci", "IS.I.OR.245"), ("registro", "IS.I.OR.245"),
    ("sincronizaci", "IS.I.OR.245"),
    # Medidas técnicas: son tratamiento del riesgo (IS.I.OR.210).
    ("acceso", "IS.I.OR.210"), ("revoca", "IS.I.OR.210"), ("contrase", "IS.I.OR.210"), ("sesi[oó]n", "IS.I.OR.210"), ("cuenta", "IS.I.OR.210"),
    ("cifrado", "IS.I.OR.210"), ("clave", "IS.I.OR.210"), ("cript", "IS.I.OR.210"), ("vulnerab", "IS.I.OR.210"),
    ("parche", "IS.I.OR.210"), ("copia", "IS.I.OR.210"), ("restauraci", "IS.I.OR.210"), ("excepci", "IS.I.OR.210"),
    ("manual", "IS.I.OR.250"), ("cambio", "IS.I.OR.255"),
    ("auditor", "IS.I.OR.260"), ("revisi[oó]n por la direcci", "IS.I.OR.260"), ("correctiva", "IS.I.OR.260"),
    ("evaluaci[oó]n de riesgos", "IS.I.OR.205"), ("nivel", "IS.I.OR.205"), ("riesgo", "IS.I.OR.210"),
    ("pol[ií]ticas", "IS.I.OR.200"),
]


def _slug(texto: str, max_palabras: int = 8) -> str:
    palabras = re.findall(r"[a-z0-9]+", _sin_tildes(texto))
    return "_".join(palabras[:max_palabras])


def _comparacion(contexto: str) -> str:
    """'max' (plazos, periodicidades: no se puede superar) o 'min' (conservación, longitud, puntuación)."""
    c = _sin_tildes(contexto)
    if re.search(r"minim|como poco|no inferior|al menos(?! cada)|longitud", c):
        return "min"
    return "max"


def _clausula_tema(citas: list[str], *textos: str) -> str | None:
    """Punto de Part-IS de un parámetro: el que citen su celda de valor o su columna «Origen» (`citas`); si no, por
    tema, mirando los textos en orden (nombre del parámetro, título del apartado): manda el primero reconocible."""
    for texto in citas:
        if m := RE_CLAUSULA_DECL.search(texto or ""):
            return m.group(0).split("/")[0].strip()
    for texto in textos:
        t = _sin_tildes(texto or "")
        for patron, clausula in CLAUSULA_POR_TEMA:
            if re.search(_sin_tildes(patron), t):
                return clausula
    return None


def valores(texto: str, nombre: str = "") -> list[tuple[str, float, str, str]]:
    """Valores de un texto: [(etiqueta, valor, unidad, comparación)].

    'Máximo 24 horas' → [('', 24, 'horas', 'max')]; 'Mayor: 30 días; menor: 90 días' → etiquetas 'mayor'/'menor';
    'Al menos 24 meses' → 'min'; 'TLS 1.2 o superior' → ('tls', 1.2, 'version', 'min');
    '≥15 Alto; 8–14 Medio; <8 Bajo' → umbrales inferiores ('alto', 15, 'otro', 'min'), ('medio', 8, …).
    """
    out: list[tuple[str, float, str, str]] = []
    umbrales = RE_UMBRAL.findall(texto)
    if umbrales:
        for a, et_a, b, et_b in umbrales:
            out.append((_slug(et_a or et_b), float(a or b), "otro", "min"))
        return out
    for m in RE_VERSION_PROTOCOLO.finditer(texto):
        out.append((_slug(m.group(1)), float(m.group(2)), "version", "min"))
    for trozo in re.split(r";", texto):
        etiqueta = _slug(trozo.split(":")[0], 3) if ":" in trozo else ""
        for m in RE_VALOR.finditer(trozo):
            if RE_VERSION_PROTOCOLO.search(trozo[max(0, m.start() - 6):m.end()]):
                continue
            unidad, factor = next((u, f) for p, u, f in _UNIDADES if re.fullmatch(p, m.group(2), re.IGNORECASE))
            valor = float(m.group(1).replace(",", ".")) * factor
            out.append((etiqueta, valor, unidad, _comparacion(f"{nombre} {trozo}")))
        if not RE_VALOR.search(trozo):
            for palabra, (v, u) in PERIODICIDAD.items():
                if re.search(rf"\b{palabra}\b", _sin_tildes(trozo)):
                    out.append((etiqueta, float(v), u, "max"))
    return out


def estandar_vigente(docs: list[Documento]) -> Documento | None:
    """El estándar de rango superior en vigor: nivel 'estandar' y vigente según LISTA-DOC (si no hay lista, el de
    versión más alta cuya cabecera no lo declare sustituido)."""
    estandares = [d for d in docs if d.nivel == "estandar" and d.ruta]
    if not estandares:
        return None
    vigentes = [d for d in estandares if d.vigente] or \
        [d for d in estandares if d.vigente is None and "sustitu" not in _sin_tildes(d.titulo)] or estandares
    return max(vigentes, key=lambda d: tuple(int(x) for x in re.findall(r"\d+", d.version or "0")[:2]))


def parametros_documento(doc: Documento) -> list[Parametro]:
    """Un `Parametro` por cada valor numérico de las tablas y de la prosa del estándar."""
    fuente_base = f"{doc.codigo} v{doc.version}" if doc.version else doc.codigo
    out: list[Parametro] = []
    vistos: dict[str, int] = {}

    def anadir(clave: str, valor: float, unidad: str, comp: str, texto: str, seccion: str | None,
               citas: list[str], *temas: str):
        if not clave:
            return
        n = vistos.get(clave, 0)
        vistos[clave] = n + 1
        clave = clave if n == 0 else f"{clave}_{n + 1}"
        out.append(Parametro(clave=clave, valor=valor, unidad=unidad, texto=texto, comparacion=comp,
                             fuente=f"{fuente_base} §{seccion}" if seccion else fuente_base,
                             clausula=_clausula_tema(citas, *temas)))

    reqs = requisitos_documento(doc.ruta, doc)
    titulos = {r.seccion: r.texto for r in reqs if r.id.startswith("§")}
    for r in reqs:
        if r.columnas:  # fila de una tabla del estándar
            cab = list(r.columnas)
            etiqueta = r.columnas[cab[0]]
            for h in cab[1:]:
                nombre = etiqueta if _sin_tildes(h) in CABECERA_VALOR else f"{h} {etiqueta}"
                origen = [v for k, v in r.columnas.items() if _sin_tildes(k) in ("origen", "fuente", "referencia")]
                for et, valor, unidad, comp in valores(r.columnas[h], nombre):
                    anadir("_".join(x for x in (_slug(nombre), et) if x), valor, unidad, comp,
                           f"{etiqueta}: {r.columnas[h]}", r.seccion, [r.columnas[h], *origen], nombre,
                           titulos.get(r.seccion, ""))
        elif r.id.startswith("§"):  # prosa: frases con un valor y una cota («máximo», «al menos»…)
            for frase in re.split(r"(?<=[.;])\s+", r.texto):
                if not re.search(r"m[aá]xim|m[ií]nim|al menos|como mucho|no (?:puede|podr[aá]) superar", frase, re.I):
                    continue
                for et, valor, unidad, comp in valores(frase, frase):
                    anadir(_slug(frase, 6), valor, unidad, comp, frase, r.seccion, [frase], frase,
                           titulos.get(r.seccion, ""))
    return out


def parametros(rutas: list[str] | str | Path | None, demo: bool = False) -> list[Parametro]:
    """`Parametro` del estándar vigente (STD-SEC-001 en el corpus) encontrado entre las rutas."""
    if demo:
        return cargar_fixture("parametros_ejemplo", Parametro)
    doc = estandar_vigente(documentos(rutas))
    return parametros_documento(doc) if doc else []


def clausulas_estandar(rutas: list[str] | str | Path | None) -> list:
    """Una `Clausula` (tipo estandar) por apartado del estándar vigente, con el texto de sus tablas (para el índice
    del puesto 2)."""
    doc = estandar_vigente(documentos(rutas))
    return clausulas_documento(doc) if doc else []


def clausulas_documento(doc: Documento) -> list:
    from src.esquemas import Clausula, TipoClausula

    reqs = requisitos_documento(doc.ruta, doc)
    tablas = {}
    for r in reqs:
        if r.canal == "tabla" and not r.columnas:
            tablas.setdefault(r.seccion, []).append(r.texto)
    out = []
    pdf = leer(doc.ruta)
    titulos = {a.num: a.titulo for a in recorrer(pdf)[0]}
    for r in reqs:
        if not r.id.startswith("§"):
            continue
        cuerpo = "\n".join(x for x in [r.texto if r.texto != titulos.get(r.seccion) else "", *tablas.get(r.seccion, [])] if x)
        out.append(Clausula(id=f"{doc.codigo} {r.id}", titulo=titulos.get(r.seccion, r.id), texto=cuerpo or r.texto,
                            tipo=TipoClausula.ESTANDAR, parte="STD", fuente=f"{doc.codigo} v{doc.version}"))
    return out


def requisitos_documento(ruta: str | Path, doc: Documento | None = None) -> list[Requisito]:
    """Requisitos de un PDF: prosa (por ID y por apartado) y tablas (una fila = un Requisito, más la tabla entera)."""
    pdf = leer(ruta)
    doc = doc or documento(ruta)
    recorrido = recorrer(pdf)
    apartados, _, pies = recorrido
    return _prosa(pdf, doc, recorrido) + _tablas(pdf, doc, apartados, pies) + _figuras_requisitos(doc, pies)


def _filtrar_referencias(requisitos: list[Requisito], codigos: set[str]) -> None:
    """Quita referencias de dos bloques que no son IDs reales ('AES-256', 'SHA-1'): se conservan solo si su prefijo
    es el de algún ID extraído o si son un código de documento del corpus."""
    prefijos = {r.id.rsplit("-", 1)[0] for r in requisitos if "-" in r.id and not r.id.startswith("§")}
    for r in requisitos:
        r.referencias = [x for x in r.referencias
                         if len(x.split(" ")[0].split("-")) >= 3 or x.split(" ")[0] in codigos
                         or x.split(" ")[0].rsplit("-", 1)[0] in prefijos]


def extraer(rutas: list[str] | str | None, demo: bool = False) -> list[Requisito]:
    """Extrae los requisitos de uno o varios documentos (carpetas incluidas)."""
    if demo:
        return cargar_fixture("requisitos_ejemplo", Requisito)
    docs = documentos(rutas)
    out: list[Requisito] = []
    for d in docs:
        out.extend(requisitos_documento(d.ruta, d))
    _filtrar_referencias(out, {d.codigo for d in docs})
    return out


def nodo(estado: dict) -> dict:
    rutas = estado.get("documentos") or estado.get("documento")
    requisitos = extraer(rutas, demo=estado.get("demo", False))
    return {"requisitos": requisitos}


# ---------------------------------------------------------------- Ejecución


def guardar(rutas, carpeta: Path | None = None) -> dict[str, int]:
    """Extrae todo y guarda salidas/extraccion/{requisitos,documentos,parametros}.json. Devuelve los recuentos."""
    import json

    from src.config import SALIDAS

    carpeta = carpeta or SALIDAS / "extraccion"
    carpeta.mkdir(parents=True, exist_ok=True)
    docs = documentos(rutas)
    reqs: list[Requisito] = []
    for d in docs:
        reqs.extend(requisitos_documento(d.ruta, d))
    _filtrar_referencias(reqs, {d.codigo for d in docs})
    std = estandar_vigente(docs)
    salidas = {"documentos": docs, "requisitos": reqs,
               "parametros": parametros_documento(std) if std else [],
               "clausulas_estandar": clausulas_documento(std) if std else []}
    for nombre, objetos in salidas.items():
        (carpeta / f"{nombre}.json").write_text(
            json.dumps([o.model_dump(mode="json") for o in objetos], ensure_ascii=False, indent=1), encoding="utf-8")
    (carpeta / "lista_doc.json").write_text(json.dumps(lista_maestra(docs), ensure_ascii=False, indent=1),
                                            encoding="utf-8")
    n = {k: len(v) for k, v in salidas.items()}
    n["figuras"] = len(exportar_figuras(docs, carpeta / "figuras"))
    return n


if __name__ == "__main__":
    import argparse
    import sys
    import time

    ap = argparse.ArgumentParser(description="Extrae Documento, Requisito y Parametro de los PDF del corpus.")
    ap.add_argument("rutas", nargs="*", default=["datos/corpus"], help="PDF o carpetas (por defecto datos/corpus)")
    ap.add_argument("--salida", type=Path, default=None, help="Carpeta de salida (por defecto salidas/extraccion)")
    a = ap.parse_args()
    t0 = time.time()
    n = guardar(a.rutas, a.salida)
    sys.stderr.reconfigure(encoding="utf-8")
    print(f"{n['documentos']} documentos, {n['requisitos']} requisitos, {n['parametros']} parámetros, "
          f"{n['clausulas_estandar']} apartados del estándar, {n['figuras']} figuras en {time.time() - t0:.1f} s",
          file=sys.stderr)
