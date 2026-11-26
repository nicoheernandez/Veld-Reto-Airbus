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

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from src.agentes import celdas as _celdas
from src.agentes.comun import cargar_fixture
from src.esquemas import Documento, Nivel, Parametro, Requisito

# ---------------------------------------------------------------- Prompt (plan B de visión para escaneados)

PROMPT_VISION = """Eres un transcriptor de documentos escaneados. Recibes la imagen de UNA página y devuelves su texto
literal, sin resumir, corregir ni traducir. Responde solo con JSON: {"markdown": "<texto de la página>"}.

Reglas:
- Copia cada palabra, cifra, fecha e identificador tal cual aparece (P-03, H-01-07, IS.I.OR.235, 2026-03-20).
- Los títulos de apartado numerados van en su propia línea precedidos de '## ' ('## 3. Certificaciones').
- Los pies de tabla y figura van en su propia línea tal cual ('Tabla 5. Respuestas al cuestionario.').
- Cada tabla va en HTML (<table><tr><th>…</th></tr><tr><td>…</td></tr></table>), una fila por fila de la tabla,
  con las celdas unidas como rowspan/colspan. No conviertas tablas en listas.
- Omite cabeceras y pies de página repetidos (código del documento, «Página N de M»).
- Si algo es ilegible, escribe [ilegible] en su lugar; nunca lo inventes.

Ejemplo 1 (párrafo y título):
{"markdown": "## 2. Objeto\\nEl proveedor presta servicios de mantenimiento del GCS."}

Ejemplo 2 (tabla con su pie):
{"markdown": "Tabla 1. Respuestas del proveedor.\\n<table><tr><th>#</th><th>Pregunta</th><th>Respuesta</th></tr><tr><td>P-01</td><td>¿Cifra los datos en tránsito?</td><td>Sí, TLS 1.2</td></tr></table>"}
"""


class TranscripcionPagina(BaseModel):
    """Salida estructurada del modelo de visión (plan B del OCR)."""

    markdown: str = Field(description="Texto literal de la página; títulos con '## ', tablas en HTML")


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
# Código con forma de identificador documental dentro del nombre de un archivo: bloques en mayúsculas y cifras unidos
# por guiones ('Doc_037_SUP-SEC-HAL_declaracion.pdf' → 'SUP-SEC-HAL'). Patrón genérico, sin listas de nombres.
RE_CODIGO_FICHERO = re.compile(r"(?<![A-Za-z0-9-])([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)(?![A-Za-z0-9-])")
# 'Documento: X' o 'Documento X' en un mismo renglón (portadas leídas con OCR).
RE_CODIGO_PORTADA = re.compile(r"^Documento\s*[:|]?\s+([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)\s*$", re.MULTILINE)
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
    ocr: bool = False  # el texto viene de Document Intelligence o de visión (sin estilos de letra fiables)
    avisos: list[str] = field(default_factory=list)  # p. ej. páginas transcritas con el plan B de visión
    # Solo con OCR: confianza de cada celda de tabla de DI (la mínima de sus palabras), por `celdas.clave_confianza`
    # de su texto. Si el mismo texto sale en varias celdas, la más alta (no se sabe cuál es): no marca de más.
    confianza_celdas: dict[str, float] = field(default_factory=dict)


class PdfIlegible(Exception):
    """Un PDF que no se puede leer (dañado, cifrado, sin páginas, no es un PDF): no se audita, el resto sigue."""


def motivo_error(e: BaseException, ruta: str | Path | None = None) -> str:
    """Motivo corto de un error, apto para avisos: sin rutas internas ni secretos."""
    if isinstance(e, PdfIlegible):
        return str(e)
    t = str(e)
    if ruta is not None:
        r = Path(ruta)
        for x in sorted({str(r), str(r.resolve()), str(r.parent), str(r.resolve().parent), r.name}, key=len, reverse=True):
            if x and x != ".":
                t = t.replace(x, "")
    t = re.sub(r"(?:[A-Za-z]:[\\/]|(?<![\w.])/)[^\s'\"]*", "", t)  # cualquier otra ruta absoluta
    t = re.sub(r"\s*(?:''|\"\"|\(\))", "", t)  # comillas o paréntesis que han quedado vacíos al quitar la ruta
    t = _sin_secretos(t).strip(" :;,.'\"()")
    return f"{type(e).__name__}: {t}" if t else type(e).__name__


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


def _con_bordes_seguro(page) -> bool:
    try:
        return _con_bordes(page)
    except Exception:  # noqa: BLE001 - sin dibujos legibles: se prueba como si no tuviera bordes
        return False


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
            cx = (x0 + min(x1, t.bbox[2])) / 2  # la última columna se alarga para el texto, no para buscar su celda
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


def _tablas_pagina(page, num: int, idx: IndicePagina, ef: bool, sin_bordes: bool,
                   avisos: list[str] | None = None) -> list[Tabla]:
    """Tablas de una página. Si `find_tables` falla en ella, se pierden las tablas de esa página (con aviso)."""
    try:
        return _tablas_pagina_(page, num, idx, ef, sin_bordes)
    except Exception as e:  # noqa: BLE001
        if avisos is not None:
            avisos.append(f"página {num}: tablas no legibles ({motivo_error(e)}); se pierden las de esa página")
        return []


def _tablas_pagina_(page, num: int, idx: IndicePagina, ef: bool, sin_bordes: bool) -> list[Tabla]:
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


def _tablas_documento(doc, indices: list[IndicePagina | None], textos: list[str], ef: bool,
                      avisos: list[str] | None = None) -> list[Tabla]:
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
                    for t in _tablas_pagina(page, i, indices[i - 1], ef, sin_bordes=layout, avisos=avisos)]
        finally:
            if anterior is not None:
                pymupdf._layout_enabled = anterior

    tablas = pasada(False, {i for i, page in enumerate(doc, start=1) if _con_bordes_seguro(page)})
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


def quitar_cabeceras_y_pies(lineas: list[Linea], alto: float, paginas: int, difuso: bool = False,
                            conocidos: set[str] | None = None) -> list[Linea]:
    """Quita las líneas de margen que se repiten en varias páginas (con los números normalizados) y «Página N de M».

    Margen = 8 % superior o inferior de la página. Repetida = en al menos la mitad de las páginas (mínimo 2).
    Con `difuso` (texto de OCR, que lee la misma cabecera con pequeñas diferencias en cada página: 'IndesIAhack' /
    'IndeslAhack'), dos líneas de margen son la misma si se parecen en un 80 % o más.
    """
    from difflib import SequenceMatcher

    def margen(l: Linea) -> bool:
        return l.y1 < alto * 0.08 or l.y0 > alto * 0.92

    representantes: list[str] = []
    conocidas = [re.sub(r"[^a-z#]", "", _sin_tildes(re.sub(r"\d+", "#", c))) for c in conocidos or ()]

    def conocida(l: Linea) -> bool:
        letras = re.sub(r"[^a-z#]", "", _sin_tildes(re.sub(r"\d+", "#", l.texto)))
        return any(SequenceMatcher(None, letras, c).ratio() >= 0.8 for c in conocidas if c)

    def clave(l: Linea) -> str:
        k = re.sub(r"\d+", "#", l.texto)
        if not difuso:
            return k
        letras = re.sub(r"[^a-z#]", "", _sin_tildes(k))
        for r in representantes:
            if SequenceMatcher(None, letras, r).ratio() >= 0.8:
                return r
        representantes.append(letras)
        return letras

    paginas_por_clave: dict[str, set[int]] = {}
    for l in lineas:
        if margen(l):
            paginas_por_clave.setdefault(clave(l), set()).add(l.pagina)
    umbral = max(2, paginas // 2)
    return [l for l in lineas if not (margen(l) and (len(paginas_por_clave[clave(l)]) >= umbral
                                                      or RE_NUM_PAGINA.match(l.texto) or (difuso and conocida(l))))]


# ---- Correcciones del texto que viene del OCR (genéricas: no dependen de ningún documento)
# En los PDF de texto del corpus el guion nunca va entre espacios (la raya sí, 1882 veces): con OCR, « - » es « — ».
# El OCR también mete un espacio tras el guion de un identificador o una fecha ('AMN- 01', '2026- 07-08').
RE_GUION_ESPACIO = re.compile(r"(?<=[A-Za-z0-9])- (?=[A-Z0-9])")
RE_GUION_SUELTO = re.compile(r"(?<=\S) - (?=\S)")
# Confusiones letra ↔ cifra del OCR que se pueden deshacer cuando la columna dice qué forma tiene el valor.
A_CIFRA = {"l": "1", "I": "1", "|": "1", "O": "0", "o": "0", "S": "5", "B": "8", "Z": "2"}


# Cláusula de Part-IS que el OCR deforma ('IS.I.OR 210', 'IS.I.OR:240', 'IS.LOR.220', '15.1.OR.245', 'ISJ.OR.245'):
# I/1/l/J/L por la I, 5 por la S y cualquier separador. IS.D.OR (con D) no casa y no se toca.
RE_CLAUSULA_OCR = re.compile(r"(?<![\w.])[I1l][S5]\s?[.,:]?\s?[IL1lJ|]\s?[.,:]?\s?OR\s?[.,:]?\s?(\d{3})(?!\d)")
# «ISO/IEC» con la barra leída como letra o espacio y la I como 1, l, L o | ('ISOAEC', 'ISO/1EC', 'ISO IEC', 'ISO/lEC').
RE_ISO_IEC_OCR = re.compile(r"\bIS[O0]\s?(?:[/|\\]\s?[I1lL|]|[AI1l|])\s?EC\b")
# En los PDF de texto no hay espacio antes de un signo de puntuación salvo en '/ .230' (listas de cláusulas).
RE_ESPACIO_PUNTUACION = re.compile(r"(?<=[^\W_])[ \t]+(?=[.,;:](?!\d))")
# Número con una O, l o I en lugar de una cifra ('1O', '2O26-07-08', 'IAM-SEC-O51', '3l días'): token entero de cifras y
# esas letras, con al menos una de cada. Una palabra o un código con otras letras ('C2L', 'OR', 'S2') no casa.
RE_CIFRA_OCR = re.compile(r"(?<![A-Za-z0-9])(?=[\dOolI]*\d)(?=[\dOolI]*[OolI])[\dOolI]{2,}(?![A-Za-z0-9])")
CIFRA_OCR = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1"})
# El español no lleva acento grave ni estos símbolos: en un escaneado son ruido ('à sistemas', 'Tipo®').
SIN_ACENTO_GRAVE = str.maketrans({"à": "a", "è": "e", "ì": "i", "ò": "o", "ù": "u", "À": "A", "È": "E", "Ì": "I",
                                  "Ò": "O", "Ù": "U", "®": None, "©": None, "™": None})


def normalizar_ocr(texto: str) -> str:
    t = RE_GUION_SUELTO.sub(" — ", RE_GUION_ESPACIO.sub("-", texto))
    t = re.sub(r"^(\s*)- (?=\S)", r"\1— ", t)  # '- (turno de operación)' al principio de una celda o línea
    t = t.replace("...", "…")  # en los PDF de texto nunca hay tres puntos (sí la elipsis, 160 veces)
    # Ni espacio antes de un signo de puntuación ('Verif .:' → 'Verif.:'), salvo el de las listas de cláusulas
    # ('/ .230'), que va detrás de una barra y antes de una cifra.
    t = RE_ESPACIO_PUNTUACION.sub("", t)
    t = RE_CIFRA_OCR.sub(lambda m: m.group(0).translate(CIFRA_OCR), t)
    t = RE_ISO_IEC_OCR.sub("ISO/IEC", RE_CLAUSULA_OCR.sub(r"IS.I.OR.\1", t.translate(SIN_ACENTO_GRAVE)))
    return "—" if t.strip() in ("-", "--") else t


RE_NOMBRE_OCR = re.compile(r"([A-ZÁÉÍÓÚÑ])\s?[:.,]?\s((?:[A-ZÁÉÍÓÚÑ][a-záéíóúñü]+)(?:[ -][A-ZÁÉÍÓÚÑ][a-záéíóúñü]+)?)")
RE_SI_OCR = re.compile(r"^(?:Si|SI|si)(?=\s*[;:.,¿]|\s*$)")
# «Sí» deformado por el OCR al principio de una respuesta ('S1;', '5í', 'Sl:', 'Sú', 'Số'): S o 5 seguida de una vocal
# con tilde, 1, l o |. 'Si', 'Se', 'Su' (palabras de verdad) no casan.
RE_SI_DEFORMADO = re.compile(r"^(?:[S5][1l|íìúùóòốÍÚÓ]|5[iI])(?=[\s;:.,¿]|$)")


def limpiar_celda_ocr(celda: str, cabecera: bool = False) -> str:
    """Una celda de tabla leída por OCR, sin la puntuación que el OCR pega o cambia y que en los PDF de texto no
    aparece nunca: nombre con dos puntos, coma o sin punto tras la inicial ('R: Ferrer', 'L, Garrido', 'K Vidal' →
    'R. Ferrer', 'L. Garrido', 'K. Vidal'), puntuación suelta al principio o al final ('No:', 'Observación,', 'G. Rivas.', 'EV-AUD-478.') y el
    'Sí' de una respuesta sin tilde ('Si;', 'SI;', 'Si.'; el 'Si' condicional, 'Si puede…', no se toca). En la
    cabecera el punto final se queda: es de una abreviatura ('Ref.', 'P res.')."""
    c = celda.strip()
    if not c or c == "—":
        return celda
    c = re.sub(r"^[.,:;]+\s*(?=\w)", "", c)
    c = re.sub(r"\s*[,:;]+$", "", c)
    if not cabecera and len(c.split()) <= 3 and c.endswith(".") and len(re.sub(r"\W", "", c.split()[-1])) >= 4:
        c = c[:-1]  # 'G. Rivas.', 'EV-AUD-478.'; una frase de varias palabras conserva su punto
    if m := RE_NOMBRE_OCR.fullmatch(c):
        c = f"{m.group(1)}. {m.group(2)}"
    return RE_SI_OCR.sub("Sí", c if cabecera else RE_SI_DEFORMADO.sub("Sí", c))


def _forma(v: str) -> str:
    return re.sub(r"[A-Za-z]", "a", re.sub(r"\d", "9", v))


def corregir_columna(valores: list[str]) -> list[str]:
    """En una columna de identificadores ('u1005', 'adm1122', 'E-1000'), un valor con una letra donde casi todos
    llevan cifra ('ul111') se corrige si así toma la forma de la mayoría. Las demás columnas no se tocan."""
    con = [v for v in valores if v and " " not in v.strip() and re.search(r"\d", v)]
    if len(con) < 5:
        return valores
    formas = Counter(_forma(v) for v in con)
    dominantes = {f for f, n in formas.items() if n * 5 >= len(con)}
    if not dominantes or sum(formas[f] for f in dominantes) * 10 < len(con) * 7:
        return valores  # la columna no tiene una forma clara: no se arriesga
    out = []
    for v in valores:
        nuevo = v
        if v and _forma(v) not in dominantes and " " not in v.strip():
            for f in dominantes:
                if len(f) == len(v):
                    cand = "".join(A_CIFRA.get(c, c) if fc == "9" and not c.isdigit() else c for c, fc in zip(v, f))
                    if _forma(cand) == f:
                        nuevo = cand
                        break
        out.append(nuevo)
    return out


def _unir_filas_partidas(filas: list[list[str]]) -> list[list[str]]:
    """Document Intelligence a veces parte una celda larga en varias filas ('IF-' / 'MPS-' / '01'): si la clave de
    una fila termina en guion, la fila siguiente es su continuación (celda a celda; lo repetido no se duplica)."""
    out: list[list[str]] = []
    for f in filas:
        prev = out[-1] if len(out) > 1 else None
        # Fragmento suelto: su clave es el final de la de arriba y no trae nada que no esté ya en ella.
        if prev and f and f[0].strip() and f[0].strip() != prev[0].strip() and prev[0].strip().endswith(f[0].strip()) \
                and all(not c.strip() or c.strip() in a for c, a in zip(f, prev)):
            continue
        # Continuación: la clave de arriba quedó cortada en un guion, o es la misma clave (celda unida que DI repite)
        # y esta fila completa una celda que arriba terminaba en guion ('AES-' + '256').
        cortada = prev is not None and (prev[0].rstrip().endswith("-") or (  # 'IF-' / 'MPS-01'
            re.fullmatch(r"[A-Za-z]{1,6}\s*[.:-]?", prev[0].strip() or "-") is not None and f[0].strip()[:1].isdigit()))  # 'P.' / '21'

        # o una celda de dos renglones que DI parte en dos filas con la misma clave: cada celda nueva está vacía, es
        # igual a la de arriba o la continúa (arriba no termina en signo de cierre y aquí empieza en minúscula).
        def sigue(a: str, b: str) -> bool:
            return not b.strip() or b.strip() == a.strip() or (
                a.strip() and not re.search(r"[.?!;:)»]$", a.strip()) and b.strip()[:1].islower())

        misma = prev is not None and f and f[0].strip() == prev[0].strip() and (any(
            a.rstrip().endswith("-") and b.strip() and b.strip() != a.strip() for a, b in zip(prev, f))
            or (all(sigue(a, b) for a, b in zip(prev[1:], f[1:])) and any(
                b.strip() and b.strip() != a.strip() for a, b in zip(prev[1:], f[1:]))))
        if prev is not None and f and f[0].strip() and (cortada or misma):
            prev = out[-1]
            out[-1] = [a if (b.strip() and a.rstrip().endswith(b.strip())) else _unir_celdas(a, b)
                       for a, b in zip(prev, f + [""] * (len(prev) - len(f)))]
            continue
        out.append(f)
    return out


RE_ID_CANONICO = re.compile(r"([A-Z]{1,6})-(\d{1,5})")
RE_ID_DEFORMADO = re.compile(r"([A-Za-z]{1,6})\s*[.\-:+_,]{0,2}\s*(\d{1,5})\.?")


def normalizar_ids_columna(valores: list[str]) -> list[str]:
    """Columna de IDs casi uniforme ('P-02', 'P-03'…) en la que el OCR leyó algunos con otro separador o con la letra
    cambiada ('P. 01', 'P+ 16', 'R 07', 'p. 28', 'P. 32.'): se escriben como la mayoría. Solo si al menos 3 valores
    tienen ya la forma canónica, el 80 % de ellos comparte prefijo y número de cifras, y el 80 % de toda la columna tiene
    ese aspecto (prefijo igual o con una letra cambiada, cualquier separador, mismas cifras): es una columna de IDs."""
    llenos = [v.strip() for v in valores if v.strip()]
    canon = [m for v in llenos if (m := RE_ID_CANONICO.fullmatch(v))]
    if len(canon) < 3:
        # Escaneado malo: casi ninguno bien leído ('P. 01', 'P 04', 'P: 06'…). La forma la da la mayoría de los
        # deformados si son al menos 5, el 80 % de la columna con el mismo prefijo corto en mayúsculas (≤ 3 letras:
        # 'Fase 1' o 'Tabla 2' no son IDs) y las mismas cifras, y alguno lleva separador de verdad ('.', ':', '-').
        defo = [m for v in llenos if (m := RE_ID_DEFORMADO.fullmatch(v))]
        if len(defo) < 5:
            return valores
        (pref, n_pref), = Counter(m.group(1) for m in defo).most_common(1)
        (cifras, n_cif), = Counter(len(m.group(2)) for m in defo).most_common(1)
        if (len(pref) > 3 or not pref.isupper() or n_pref * 10 < len(llenos) * 8 or n_cif * 10 < len(llenos) * 8
                or not any(re.search(r"[A-Za-z]\s*[.:\-]", v) for v in llenos)):
            return valores
    else:
        (pref, n_pref), = Counter(m.group(1) for m in canon).most_common(1)
        (cifras, n_cif), = Counter(len(m.group(2)) for m in canon).most_common(1)
        if n_pref * 10 < len(canon) * 8 or n_cif * 10 < len(canon) * 8:
            return valores

    def parecido(v: str) -> bool:
        m = RE_ID_DEFORMADO.fullmatch(v)
        letras = m.group(1).upper() if m else ""
        return bool(m) and len(m.group(2)) == cifras and len(letras) == len(pref) and sum(
            a != b for a, b in zip(letras, pref)) <= 1

    if sum(parecido(v) for v in llenos) * 10 < len(llenos) * 8:
        return valores
    out = []
    for v in valores:
        m = RE_ID_DEFORMADO.fullmatch(v.strip())
        if m and not RE_ID_CANONICO.fullmatch(v.strip()) and len(m.group(2)) == cifras:
            letras = m.group(1).upper()
            if letras == pref or (len(letras) == len(pref) and sum(a != b for a, b in zip(letras, pref)) == 1):
                v = f"{pref}-{m.group(2)}"
        out.append(v)
    return out


VACIAS = {"", "—", "-", "–", "n/a", "N/A"}
RE_ID_PARTES = re.compile(r"[A-Z]+(?:-[A-Z]+)*(?:-\d+)+")


def normalizar_forma_columna(valores: list[str]) -> list[str]:
    """Columna de IDs de una o varias partes ('H-01-01', 'ARD-2025-01', 'EV-AUD-654') en la que el OCR cambió un
    separador, metió un carácter de más o pegó puntuación ('Ho01-11', 'H4-03-12', 'ARD-2024:05', 'H-03-01:',
    'EVIAUD-836', 'p.2 15'): se escriben con la forma de la mayoría (mismas letras y mismo número de cifras en cada
    grupo). Solo si al menos 3 valores ya tienen esa forma, son el 70 % de los que tienen forma de ID y el 80 % de los
    valores llenos casa con ella: es una columna de IDs."""
    llenos = [v.strip() for v in valores if v.strip() not in VACIAS]
    canon = [v for v in llenos if RE_ID_PARTES.fullmatch(v)]
    if len(canon) < 3:
        return valores
    def forma(v: str) -> tuple[tuple[str, ...], tuple[int, ...]]:
        return tuple(re.findall(r"[A-Z]+", v)), tuple(len(d) for d in re.findall(r"\d+", v))

    formas = Counter(forma(v) for v in canon)
    ((letras, cifras), n), = formas.most_common(1)
    if n < 3 or n * 10 < len(canon) * 7:
        return valores
    hueco = r"[^A-Za-z0-9]{0,2}.?[^A-Za-z0-9]{0,2}"  # un separador cambiado o un carácter de más
    patron = re.compile(r"[^A-Za-z0-9]*" + hueco.join(re.escape(l) for l in letras) + hueco
                        + r"[^0-9]{1,2}".join(rf"(\d{{{c}}})" for c in cifras) + r"[^A-Za-z0-9]*", re.IGNORECASE)
    if sum(bool(patron.fullmatch(v)) for v in llenos) * 10 < len(llenos) * 8:
        return valores
    out = []
    for v in valores:
        m = patron.fullmatch(v.strip()) if v.strip() not in VACIAS else None
        buena = RE_ID_PARTES.fullmatch(v.strip()) and forma(v.strip()) == (letras, cifras)
        out.append("-".join([*letras, *m.groups()]) if m and not buena else v)
    return out


RE_FECHA_SUELTA = re.compile(r"(\d{4})[-./](\d{2})[-./](\d{2})(\s.*)?")


def normalizar_fechas_columna(valores: list[str]) -> list[str]:
    """Columna de fechas ISO en la que el OCR cambió algún guion por un punto o una barra ('2026.03-12',
    '2026/04-13'): se escriben en ISO. Solo si al menos 3 ya son ISO y el 80 % de los valores llenos son fechas."""
    llenos = [v.strip() for v in valores if v.strip() not in VACIAS]
    iso = [v for v in llenos if re.fullmatch(r"\d{4}-\d{2}-\d{2}(\s.*)?", v)]
    if len(iso) < 3 or sum(bool(RE_FECHA_SUELTA.fullmatch(v)) for v in llenos) * 10 < len(llenos) * 8:
        return valores
    return [f"{m.group(1)}-{m.group(2)}-{m.group(3)}{m.group(4) or ''}" if (m := RE_FECHA_SUELTA.fullmatch(v.strip()))
            else v for v in valores]


def normalizar_categorias_columna(valores: list[str]) -> list[str]:
    """Columna de pocas categorías ('NC menor', 'Observación', 'Sí') en la que un valor suelto solo se distingue de
    una categoría repetida por la puntuación o los espacios que metió el OCR ('NC'menor', 'Observación,'): se escribe
    como la categoría. Un valor con otras letras ('NC mayor', 'NC merior') no se toca: podría ser otro de verdad."""
    llenos = [v.strip() for v in valores if v.strip()]
    cuenta = Counter(llenos)
    if len(llenos) < 5:
        return valores
    clave = lambda v: re.sub(r"[\W_]", "", v.lower())  # noqa: E731
    por_clave: dict[str, list[str]] = {}
    for v, n in cuenta.items():
        if n >= 2:
            por_clave.setdefault(clave(v), []).append(v)
    out = []
    for v in valores:
        cands = por_clave.get(clave(v.strip()), []) if v.strip() and cuenta[v.strip()] == 1 else []
        out.append(cands[0] if len(cands) == 1 else v)
    return out


def quitar_filas_fragmento(filas: list[list[str]]) -> list[list[str]]:
    """Filas que el OCR repite al partir una celda (en la misma página o entre páginas): una fila contigua con la misma
    clave cuyas celdas llenas son todas iguales a las de su vecina y que tiene menos celdas llenas no añade nada y se
    quita ('P. 22 · ¿Plan…? · Sí; probado… · Informe' seguida de 'P. 22 · ¿Plan…? ·  · Informe'). Un duplicado exacto
    se queda: puede ser un ID repetido de verdad."""
    def llenas(f: list[str]) -> int:
        return sum(bool(c.strip()) for c in f)

    def contenida(a: list[str], b: list[str]) -> bool:  # a no aporta nada que no esté en b
        return all(not x.strip() or x.strip() == (b[j].strip() if j < len(b) else "") for j, x in enumerate(a))

    out: list[list[str]] = []
    for f in filas:
        prev = out[-1] if out else None
        if prev and f and prev and f[0].strip() and f[0].strip() == prev[0].strip():
            if llenas(f) < llenas(prev) and contenida(f, prev):
                continue  # el fragmento va detrás
            if llenas(prev) < llenas(f) and contenida(prev, f):
                out[-1] = f  # el fragmento iba delante
                continue
        out.append(f)
    return out


def corregir_columnas_ocr(filas: list[list[str]]) -> list[list[str]]:
    """IDs, fechas y categorías de cada columna de una tabla de OCR ya unida entre páginas (sin la cabecera)."""
    if len(filas) < 3:
        return filas
    n = max(len(f) for f in filas)
    cols = [[f[j] if j < len(f) else "" for f in filas] for j in range(n)]
    cols = [normalizar_categorias_columna(normalizar_fechas_columna(normalizar_forma_columna(c))) for c in cols]
    return [[cols[j][i] for j in range(len(f))] for i, f in enumerate(filas)]


def _corregir_tabla_ocr(filas: list[list[str]]) -> list[list[str]]:
    filas = _unir_filas_partidas([[normalizar_ocr(c) for c in f] for f in filas])
    filas = [[limpiar_celda_ocr(c, cabecera=i == 0) for c in f] for i, f in enumerate(filas)]
    if len(filas) < 3:
        return filas
    n = max(len(f) for f in filas)
    cols = [corregir_columna([f[j] if j < len(f) else "" for f in filas[1:]]) for j in range(n)]
    return [filas[0]] + [[cols[j][i] for j in range(len(f))] for i, f in enumerate(filas[1:])]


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
    doc = abrir_pdf(ruta)
    avisos: list[str] = []
    indices: list[IndicePagina | None] = [_indice_pagina(page, i, avisos) for i, page in enumerate(doc, start=1)]
    textos = [i.texto() if i else "" for i in indices]
    con_texto = [i is not None and (len(t.strip()) >= MIN_CARACTERES_TEXTO or not _imagenes(page))
                 for i, t, page in zip(indices, textos, doc)]
    indices = [i if c else None for i, c in zip(indices, con_texto)]
    escaneado = con_texto.count(False) * 2 >= doc.page_count and any(_imagenes(page) for page in doc)
    ef = espacio_al_final(textos)
    tablas = [] if escaneado else _tablas_documento(doc, indices, textos, ef, avisos)
    lineas: list[Linea] = []
    alto = doc[0].rect.height if doc.page_count else 842.0
    if not escaneado:
        for i, idx in enumerate(indices, start=1):
            if idx is not None:
                try:
                    lineas.extend(_lineas_pagina(idx, i, [t.bbox for t in tablas if t.pagina == i]))
                except Exception as e:  # noqa: BLE001 - se pierde esa página, no el documento
                    avisos.append(f"página {i}: texto no legible ({motivo_error(e)}); se pierde esa página")
        cuerpo = quitar_cabeceras_y_pies(lineas, alto, doc.page_count)
        margenes = {l.texto for l in lineas} - {l.texto for l in cuerpo}
        lineas = cuerpo
    else:
        margenes = set()
    pdf = Pdf(ruta=Path(ruta), paginas=doc.page_count, textos=textos, tablas=tablas, escaneado=escaneado,
              lineas=lineas, alto=alto, margenes=margenes, avisos=avisos)
    doc.close()
    return pdf


def abrir_pdf(ruta: str | Path):
    """Abre un PDF o lanza `PdfIlegible` con un motivo claro: no es un PDF o está dañado, cifrado, sin páginas."""
    import pymupdf

    try:
        doc = pymupdf.open(ruta, filetype="pdf")
    except Exception as e:  # noqa: BLE001
        raise PdfIlegible(f"no es un PDF válido o está dañado: {motivo_error(e, ruta)}") from None
    if doc.needs_pass and not doc.authenticate(""):
        doc.close()
        raise PdfIlegible("PDF cifrado con contraseña")
    if doc.page_count == 0:
        doc.close()
        raise PdfIlegible("PDF sin páginas")
    return doc


def _imagenes(page) -> bool:
    try:
        return bool(page.get_images())
    except Exception:  # noqa: BLE001
        return False


def _indice_pagina(page, num: int, avisos: list[str]) -> IndicePagina | None:
    """Índice de caracteres de una página; si la página está dañada se pierde ella sola (con aviso)."""
    try:
        return IndicePagina(page)
    except Exception as e:  # noqa: BLE001
        avisos.append(f"página {num}: texto no legible ({motivo_error(e)}); se pierde esa página")
        return None


def leer(ruta: str | Path) -> Pdf:
    """Lee un PDF (texto por página y tablas); los escaneados, con OCR. Se cachea en memoria por ruta y fecha."""
    p = Path(ruta).resolve()
    return _leer_cache(str(p), p.stat().st_mtime, OCR_ACTIVO)


# ---------------------------------------------------------------- 5. OCR de escaneados (Document Intelligence)

# OCR de escaneados (Document Intelligence + plan B de visión). Encendido por defecto; los tests lo apagan y con la
# variable de entorno EXTRACTOR_OCR=0 también se apaga (no se llama a ningún servicio ni se lee la caché de OCR).
# Si Azure no responde o faltan las claves, se sigue sin OCR con un aviso: la ejecución nunca se cae por el OCR.
OCR_ACTIVO = __import__("os").getenv("EXTRACTOR_OCR", "1").strip().lower() not in ("0", "no", "false")
MODELO_OCR = "prebuilt-layout"
MAX_HILOS_AZURE = 4  # llamadas simultáneas a Document Intelligence / visión
REINTENTOS_AZURE = 5  # ante 429 (límite de peticiones)
ESPERA_AZURE = 2.0  # segundos de la primera espera; se duplica en cada reintento
ZOOM_VISION = 2.0  # resolución de la página que se envía al modelo de visión (144 ppp)
ESPERA_MAX_OCR = 240  # segundos como mucho por documento en Document Intelligence (el análisis es asíncrono)
FALLOS_SEGUIDOS_MAX = 3  # tras tantos fallos seguidos de un servicio (sin red, caído…), se deja de llamarlo
ROLES_MARGEN = {"pageHeader", "pageFooter", "pageNumber"}
ROLES_TITULO = {"title", "sectionHeading"}
_log = __import__("logging").getLogger(__name__)
_ocr_fallidos: set[str] = set()  # PDF (sha256) cuyo OCR ya falló en este proceso: no se reintenta
_ocr_estado = {"sin_credenciales": False, "vision_sin_credenciales": False}  # servicio desactivado en este proceso
_ocr_motivo: dict[str, str] = {}  # servicio → por qué se desactivó (sin secretos), para los avisos
_ocr_fallos: dict[str, int] = {}  # servicio → fallos seguidos
# PyMuPDF no admite varios hilos a la vez: el hilo del OCR y el principal se turnan con este candado (el principal lo
# toma por PDF; el del OCR, solo para contar páginas y rasterizar las del plan B).
PYMUPDF = __import__("threading").RLock()


class ErrorConfiguracionAzure(RuntimeError):
    """401 o 404 de Azure: credenciales o recurso mal configurados. La ejecución se para (no tiene arreglo
    reintentando ni con el plan B)."""


def _estado_http(e: Exception) -> int | None:
    return getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)


def _sin_secretos(texto: str) -> str:
    """Mensaje de error apto para logs: sin claves (por si el SDK las repitiera) y corto."""
    import os

    for var in ("AZURE_DOCINTEL_KEY", "AZURE_OPENAI_API_KEY"):
        if v := os.getenv(var):
            texto = texto.replace(v, "***")
    return " ".join(texto.split())[:300]


def _espera_indicada(e: Exception) -> float | None:
    cab = getattr(getattr(e, "response", None), "headers", None) or {}
    try:
        return float(cab.get("Retry-After") or cab.get("retry-after"))
    except (TypeError, ValueError):
        return None


def con_reintentos(fn, *args, servicio: str = "Azure"):
    """Llama a `fn(*args)`; ante 429 espera (Retry-After o 2, 4, 8… s) y reintenta; ante 401/404 para."""
    import time

    for intento in range(REINTENTOS_AZURE + 1):
        try:
            return fn(*args)
        except Exception as e:
            estado = _estado_http(e)
            if estado in (401, 404):
                raise ErrorConfiguracionAzure(f"{servicio} respondió {estado}: {_sin_secretos(str(e))}") from None
            if estado == 429 and intento < REINTENTOS_AZURE:
                time.sleep(_espera_indicada(e) or ESPERA_AZURE * 2 ** intento)
                continue
            raise


def en_paralelo(fn, elementos: list, hilos: int | None = None) -> list:
    """`[fn(x) for x in elementos]` con hasta `hilos` llamadas a la vez (MAX_HILOS_AZURE); mismo orden que en serie.
    Un `ErrorConfiguracionAzure` en cualquier hilo se propaga y para la ejecución."""
    from concurrent.futures import ThreadPoolExecutor

    hilos = max(1, hilos or MAX_HILOS_AZURE)
    if hilos == 1 or len(elementos) <= 1:
        return [fn(x) for x in elementos]
    with ThreadPoolExecutor(max_workers=hilos) as pool:
        return list(pool.map(fn, elementos))


def sha256_archivo(ruta: str | Path) -> str:
    import hashlib

    return hashlib.sha256(Path(ruta).read_bytes()).hexdigest()


def es_escaneado(ruta: str | Path) -> bool:
    """Sin capa de texto en al menos la mitad de las páginas (y con imágenes): necesita OCR. Cacheado por ruta,
    fecha y tamaño del archivo (se pregunta varias veces por PDF)."""
    p = Path(ruta).resolve()
    st = p.stat()
    return _es_escaneado(str(p), st.st_mtime, st.st_size)


@lru_cache(maxsize=1024)
def _es_escaneado(ruta: str, mtime: float, tam: int) -> bool:
    import pymupdf

    try:
        with PYMUPDF, pymupdf.open(ruta, filetype="pdf") as doc:
            return _contar_escaneado(doc)
    except Exception:  # noqa: BLE001 - un PDF dañado no es «escaneado»: lo dirá `leer`
        return False


def _contar_escaneado(doc) -> bool:
    if doc.needs_pass:
        return False
    n, vacias, llenas = doc.page_count, 0, 0
    for page in doc:  # una página sin imágenes no es escaneada: no hace falta leer su texto
        if page.get_images() and len(page.get_text("text").strip()) < MIN_CARACTERES_TEXTO:
            vacias += 1
        else:
            llenas += 1
        if vacias * 2 >= n or llenas * 2 > n:  # ya se sabe la respuesta
            break
    return n > 0 and vacias * 2 >= n


def _analizar(datos: bytes) -> dict:
    """Llamada real a Document Intelligence ('prebuilt-layout', contenido en markdown con tablas HTML)."""
    from azure.ai.documentintelligence.models import AnalyzeDocumentRequest

    from src.config import cliente_ocr

    _sin_red_en_tests("Document Intelligence")
    poller = cliente_ocr().begin_analyze_document(MODELO_OCR, AnalyzeDocumentRequest(bytes_source=datos),
                                                  output_content_format="markdown")
    resultado = poller.result(timeout=ESPERA_MAX_OCR)
    if resultado is None:  # el poller devuelve None si el análisis no acaba a tiempo
        raise TimeoutError(f"Document Intelligence no terminó en {ESPERA_MAX_OCR} s")
    return resultado.as_dict()


def _cache_ocr(sha: str) -> Path:
    from src.config import RAIZ

    return RAIZ / "cache" / "ocr" / f"{sha}.json"


def _desactivar(clave: str, servicio: str, motivo: str) -> None:
    """Deja de llamar a un servicio en este proceso (una sola vez en el log)."""
    if not _ocr_estado[clave]:
        _log.warning("%s desactivado: %s", servicio, motivo)
    _ocr_estado[clave] = True
    _ocr_motivo.setdefault(clave, motivo)


def _fallo(clave: str, servicio: str, e: Exception, donde: str) -> None:
    """Registra un fallo de un servicio. Claves que faltan o 401/404 lo desactivan ya; otros fallos (sin red,
    tiempo agotado, 5xx), tras FALLOS_SEGUIDOS_MAX seguidos."""
    motivo = _sin_secretos(str(e)) or type(e).__name__
    if isinstance(e, ErrorConfiguracionAzure) or "Falta la variable" in str(e):
        _desactivar(clave, servicio, motivo)
        return
    _ocr_fallos[clave] = _ocr_fallos.get(clave, 0) + 1
    _log.warning("%s falló en %s: %s", servicio, donde, motivo)
    if _ocr_fallos[clave] >= FALLOS_SEGUIDOS_MAX:
        _desactivar(clave, servicio, f"{_ocr_fallos[clave]} fallos seguidos (último: {type(e).__name__})")


def motivo_sin_ocr() -> str:
    """Por qué un escaneado se ha quedado sin texto, para su aviso."""
    if not OCR_ACTIVO:
        return "OCR apagado"
    partes = [f"{s}: {_ocr_motivo[c]}" for c, s in (("sin_credenciales", "Document Intelligence"),
                                                      ("vision_sin_credenciales", "visión")) if c in _ocr_motivo]
    return "; ".join(["OCR no disponible", *partes])


def _sin_red_en_tests(servicio: str) -> None:
    """Red de seguridad: ningún test llama a Azure aunque se olvide apagar el OCR (los tests simulan `_analizar` y
    `_vision_png`)."""
    import os

    if os.getenv("PYTEST_CURRENT_TEST"):
        raise RuntimeError(f"{servicio}: los tests no llaman a servicios externos")


def _di(ruta: Path) -> dict | None:
    """Document Intelligence con reintentos ante 429. None si no está disponible (sin claves, 401/404, sin red, error
    del servicio): entonces entra el plan B. Nunca lanza."""
    sha = sha256_archivo(ruta)
    if sha in _ocr_fallidos or _ocr_estado["sin_credenciales"]:
        return None
    try:
        res = con_reintentos(_analizar, ruta.read_bytes(), servicio="Document Intelligence")
    except Exception as e:  # noqa: BLE001 - el OCR nunca para la ejecución
        _ocr_fallidos.add(sha)
        _fallo("sin_credenciales", "Document Intelligence", e, ruta.name)
        return None
    _ocr_fallos["sin_credenciales"] = 0
    return res


def ocr(ruta: str | Path) -> dict | None:
    """Texto de un PDF escaneado, cacheado en `cache/ocr/<sha256 del PDF>.json`.

    1. Document Intelligence 'prebuilt-layout'. Las páginas que devuelve sin texto se transcriben con visión.
    2. Plan B: si Document Intelligence no está disponible o falla en el documento, todas las páginas con el
       despliegue de visión (AZURE_OPENAI_DEPLOYMENT_VISION). Lo que se haga con visión queda en `_avisos`.
    None si no hay ni una cosa ni otra (el documento sigue como escaneado sin texto y la ejecución no se para).
    Nunca lanza: 401/404, claves que faltan o un servicio caído desactivan ese servicio con un aviso."""
    try:
        return _ocr(Path(ruta))
    except Exception as e:  # noqa: BLE001 - p. ej. un PDF que no se puede rasterizar
        _log.warning("OCR de %s no disponible: %s", Path(ruta).name, _sin_secretos(str(e)))
        return None


def _ocr(ruta: Path) -> dict | None:
    import json
    import os
    import threading

    sha = sha256_archivo(ruta)
    f = _cache_ocr(sha)
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))["resultado"]
        except (OSError, ValueError, KeyError):
            pass  # caché corrupta: se vuelve a pedir
    if not OCR_ACTIVO:
        return None
    resultado = _di(ruta)
    if resultado is not None:
        resultado = _completar_con_vision(resultado, ruta)
    else:
        resultado = vision_documento(ruta, motivo="Document Intelligence no disponible")
    if resultado is None:
        return None
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp")  # atómico: varios hilos pueden coincidir
    tmp.write_text(json.dumps({"modelo": MODELO_OCR, "sha256": sha, "archivo": ruta.name, "resultado": resultado},
                              ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)
    return resultado


def precargar_ocr(rutas: list[Path], hilos: int | None = None) -> None:
    """OCR de los escaneados que no estén en caché, con hasta MAX_HILOS_AZURE llamadas a la vez (el servicio es lento
    y asíncrono). El primero va solo: si faltan las credenciales, no se lanzan los demás."""
    if not OCR_ACTIVO:
        return
    try:
        pendientes = [r for r in rutas if es_escaneado(r) and not _cache_ocr(_sha(Path(r))).exists()]
        if not pendientes:
            return
        ocr(pendientes[0])
        en_paralelo(ocr, pendientes[1:], hilos)
    except Exception as e:  # noqa: BLE001 - lo que falte se pedirá (o no) al leer cada PDF
        _log.warning("Precarga del OCR interrumpida: %s", _sin_secretos(str(e)))


# ---------------------------------------------------------------- 5b. Plan B: transcripción con el modelo de visión


def _vision_png(png: bytes) -> str:
    """Transcribe una página con el despliegue de visión. Salida JSON validada con `TranscripcionPagina`; si no
    valida, se reintenta una vez."""
    import base64

    from src.config import cliente_llm, despliegue

    _sin_red_en_tests("Visión")
    mensajes = [{"role": "system", "content": PROMPT_VISION},
                {"role": "user", "content": [
                    {"type": "text", "text": "Transcribe esta página."},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}}]}]
    for _ in range(2):
        r = con_reintentos(lambda: _crear_vision(cliente_llm(), despliegue("vision"), mensajes),
                           servicio="Visión (Azure OpenAI)")
        try:
            return TranscripcionPagina.model_validate_json(r.choices[0].message.content or "").markdown
        except ValidationError:
            continue
    raise ValueError("la salida del modelo de visión no es un JSON válido de TranscripcionPagina")


# Parámetros que el despliegue de visión rechaza (algunos modelos solo admiten la temperatura por defecto): se
# aprenden en la primera llamada y no se vuelven a mandar.
_vision_sin: set[str] = set()


def _crear_vision(cliente, modelo: str, mensajes: list):
    """Llamada al modelo de visión con temperatura 0 y salida JSON; si el despliegue rechaza alguno de los dos
    (400 que lo nombra), se repite sin él."""
    opcionales = {"temperature": 0, "response_format": {"type": "json_object"}}
    while True:
        kw = {k: v for k, v in opcionales.items() if k not in _vision_sin}
        try:
            return cliente.chat.completions.create(model=modelo, messages=mensajes, **kw)
        except Exception as e:
            rechazado = next((k for k in kw if _estado_http(e) == 400 and k in str(e)), None)
            if rechazado is None:
                raise
            _log.info("El despliegue de visión no admite '%s': se llama sin él", rechazado)
            _vision_sin.add(rechazado)


def _cache_vision(sha_png: str) -> Path:
    from src.config import RAIZ

    return RAIZ / "cache" / "vision" / f"{sha_png}.json"


def _vision_pagina(png: bytes) -> str | None:
    """Transcripción de una página (cacheada por sha256 de la imagen). None si la visión no está disponible."""
    import hashlib
    import json

    f = _cache_vision(hashlib.sha256(png).hexdigest())
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))["markdown"]
    if not OCR_ACTIVO or _ocr_estado["vision_sin_credenciales"]:
        return None
    try:
        md = _vision_png(png)
    except Exception as e:  # noqa: BLE001 - el plan B tampoco para la ejecución
        _fallo("vision_sin_credenciales", "Visión (Azure OpenAI)", e, "una página")
        return None
    _ocr_fallos["vision_sin_credenciales"] = 0
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"markdown": md}, ensure_ascii=False), encoding="utf-8")
    return md


def vision_paginas(ruta: Path, paginas: list[int]) -> dict[int, str]:
    """{página: markdown} de las páginas pedidas (1-based), con las llamadas en paralelo y en orden."""
    import pymupdf

    with PYMUPDF, pymupdf.open(ruta) as doc:
        pngs = [doc[n - 1].get_pixmap(matrix=pymupdf.Matrix(ZOOM_VISION, ZOOM_VISION)).tobytes("png") for n in paginas]
    textos = en_paralelo(_vision_pagina, pngs)
    return {n: md for n, md in zip(paginas, textos) if md}


def resultado_desde_markdown(paginas_md: dict[int, str], ancho: float = 8.5, alto: float = 11.0) -> dict:
    """Convierte el markdown de la visión en un resultado con la forma de Document Intelligence (content, pages con
    lines y polígonos en pulgadas, paragraphs con roles, tables con spans), para pasar por `pdf_desde_ocr`.
    Las posiciones son sintéticas: un renglón cada 0,2 in y un hueco extra en cada línea en blanco (párrafo)."""
    contenido, paginas, parrafos, tablas = "", [], [], []
    for n in sorted(paginas_md):
        y, lineas = 0.6, []
        for trozo in re.split(r"(<table.*?</table>)", paginas_md[n], flags=re.S | re.I):
            if trozo.lower().startswith("<table"):
                filas = max(1, trozo.lower().count("<tr"))
                tablas.append({"spans": [{"offset": len(contenido), "length": len(trozo)}],
                               "boundingRegions": [{"pageNumber": n, "polygon": [0.6, y, ancho - 0.6, y, ancho - 0.6,
                                                                                 y + 0.2 * filas, 0.6, y + 0.2 * filas]}]})
                contenido += trozo + "\n"
                y += 0.2 * filas + 0.2
                continue
            for linea in trozo.splitlines():
                t = linea.strip()
                if not t:
                    y += 0.15
                    continue
                titulo = t.startswith("#")
                t = re.sub(r"^#+\s*", "", t).replace("**", "").strip()
                if not t:
                    continue
                span = {"offset": len(contenido), "length": len(t)}
                contenido += t + "\n"
                lineas.append({"content": t, "polygon": [0.6, y, ancho - 0.6, y, ancho - 0.6, y + 0.15, 0.6, y + 0.15],
                               "spans": [span]})
                parrafos.append({"content": t, "spans": [span], **({"role": "sectionHeading"} if titulo else {})})
                y += 0.2
        paginas.append({"pageNumber": n, "unit": "inch", "width": ancho, "height": alto, "lines": lineas})
    return {"content": contenido, "pages": paginas, "paragraphs": parrafos, "tables": tablas}


def _num_paginas(ruta: Path) -> int:
    import pymupdf

    with PYMUPDF, pymupdf.open(ruta) as d:
        return d.page_count


def vision_documento(ruta: Path, motivo: str) -> dict | None:
    """Plan B completo: todas las páginas con visión. None si la visión tampoco está disponible."""
    paginas = list(range(1, _num_paginas(ruta) + 1))
    md = vision_paginas(ruta, paginas)
    if not md:
        return None
    res = resultado_desde_markdown(md)
    faltan = [n for n in paginas if n not in md]
    res["_avisos"] = [f"{motivo}; texto transcrito con visión (plan B)"
                      + (f", salvo las páginas {faltan}" if faltan else "")]
    return res


def _completar_con_vision(res: dict, ruta: Path) -> dict:
    """Las páginas que Document Intelligence devuelve sin texto (o no devuelve) se transcriben con visión y se
    añaden al resultado (desplazando los offsets del contenido)."""
    total = _num_paginas(ruta)
    con_texto = {p["pageNumber"] for p in res.get("pages", []) if p.get("lines")}
    vacias = [n for n in range(1, total + 1) if n not in con_texto]
    if not vacias:
        return res
    md = vision_paginas(ruta, vacias)
    avisos = list(res.get("_avisos", []))
    if md:
        vis = resultado_desde_markdown(md)
        base = len(res.get("content", ""))
        for x in [*(l for p in vis["pages"] for l in p["lines"]), *vis["paragraphs"], *vis["tables"]]:
            for s in x["spans"]:
                s["offset"] += base
        res = {**res, "content": res.get("content", "") + vis["content"],
               "pages": sorted([p for p in res.get("pages", []) if p["pageNumber"] not in md] + vis["pages"],
                               key=lambda p: p["pageNumber"]),
               "paragraphs": res.get("paragraphs", []) + vis["paragraphs"],
               "tables": res.get("tables", []) + vis["tables"]}
        avisos.append(f"páginas {sorted(md)} sin texto en Document Intelligence: transcritas con visión (plan B)")
    sin = [n for n in vacias if n not in md]
    if sin:
        avisos.append(f"páginas {sin} sin texto (ni Document Intelligence ni visión)")
    res["_avisos"] = avisos
    return res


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


def _caja(poligono: list[float], factor: float, giro: tuple[float, float, float] | None = None
          ) -> tuple[float, float, float, float]:
    """Caja (x0, y0, x1, y1) en puntos. `giro` = (ángulo de la página en grados, ancho, alto), como lo da Document
    Intelligence: el polígono se endereza antes, para que una página escaneada torcida no agrande las cajas (la de una
    tabla girada 2° se come el pie «Tabla N.» que tiene encima)."""
    if giro and giro[0]:
        poligono = enderezar(poligono, *giro)
    xs, ys = poligono[0::2], poligono[1::2]
    return (min(xs) * factor, min(ys) * factor, max(xs) * factor, max(ys) * factor)


def enderezar(poligono: list[float], angulo: float, ancho: float, alto: float) -> list[float]:
    """Gira el polígono −`angulo` grados alrededor del centro de la página. En Document Intelligence el ángulo es
    positivo cuando el texto baja hacia la derecha (y crece hacia abajo)."""
    a = math.radians(angulo)
    c, s, cx, cy = math.cos(a), math.sin(a), ancho / 2, alto / 2
    out: list[float] = []
    for x, y in zip(poligono[0::2], poligono[1::2]):
        dx, dy = x - cx, y - cy
        out += [cx + dx * c + dy * s, cy - dx * s + dy * c]
    return out


RE_VALOR_Y_MARCA = re.compile(r"^(.+?)\s+(\S{1,3})$")
FUSION_MIN_CELDAS, FUSION_MAX_MARCAS = 2, 3


def _cabecera_conocida(cabecera: str, otras: list[list[str]]) -> tuple[str, str] | None:
    """Dos cabeceras seguidas de otra tabla del mismo documento que juntas dan exactamente el texto fundido
    («Corregida» + «Copia repetida»). El extractor no tiene un vocabulario de cabeceras propio: solo el documento."""
    clave = " ".join(cabecera.split()).casefold()
    for cab in otras:
        for a, b in zip(cab, cab[1:]):
            if a.strip() and b.strip() and " ".join(f"{a} {b}".split()).casefold() == clave:
                return a.strip(), b.strip()
    return None


def _forma_doble(cabecera: str, celdas: list[str]) -> bool:
    """TODAS las celdas no vacías (y al menos 2: nunca por una sola) son «<valor> <marca>» con el valor de la misma
    forma (cifras → 9, letras → a) y la marca de ≤ 3 caracteres con ≤ 3 valores distintos (Sí/No), y la cabecera
    tiene ≥ 2 palabras. «Fallo de verificación» no lo es: su última palabra es larga y varía."""
    llenas = [c.strip() for c in celdas if c.strip()]
    if len(cabecera.split()) < 2 or len(llenas) < FUSION_MIN_CELDAS:
        return False
    partes = [m.groups() for c in llenas if (m := RE_VALOR_Y_MARCA.match(c))]
    return (len(partes) == len(llenas) and len({m for _, m in partes}) <= FUSION_MAX_MARCAS
            and len({_forma(v) for v, _ in partes}) == 1)


def partir_columnas_fundidas(tablas: list[Tabla]) -> int:
    """Parte en dos las columnas que el OCR ha fundido (Document Intelligence a veces da 4 columnas donde hay 5, sin
    columnSpan: cabecera «Corregida Copia repetida» y celdas «2026-01-06 08:43 Sí»). Solo tablas de OCR; cambia las
    filas en su sitio y devuelve cuántas columnas ha partido. Se parte si (a) la cabecera es exactamente la unión de
    dos cabeceras seguidas de otra tabla del documento, o (b) todas las celdas no vacías tienen la misma forma doble;
    en (b) sin cabeceras conocidas, la primera palabra va al valor y el resto a la marca (`docs/decisiones.md`).
    Las celdas sin la forma doble se quedan enteras en la primera columna."""
    partidas = 0
    for t in tablas:
        if len(t.filas) < 2:
            continue
        otras = [o.filas[0] for o in tablas if o is not t and o.filas]
        cab = t.filas[0]
        j = 0
        while j < len(cab):
            # Dos columnas seguidas con la misma cabecera son una celda con columnSpan = 2 que el HTML repite: se
            # reparte en ese mismo par (solo las filas repetidas), sin añadir columnas.
            doble = j + 1 < len(cab) and " ".join(cab[j].split()).casefold() == " ".join(cab[j + 1].split()).casefold()
            if doble:
                celdas = [f[j] for f in t.filas[1:] if j + 1 < len(f) and f[j] == f[j + 1]]
            else:
                celdas = [f[j] if j < len(f) else "" for f in t.filas[1:]]
            par = _cabecera_conocida(cab[j], otras)
            if (par or _forma_doble(cab[j], celdas)) and doble:
                a, b = par or tuple(cab[j].split(maxsplit=1))
                partidas += 1
                nuevas = [cab[:j] + [a, b] + cab[j + 2:]]
                for f in t.filas[1:]:
                    m = RE_VALOR_Y_MARCA.match(f[j].strip()) if j + 1 < len(f) and f[j] == f[j + 1] else None
                    nuevas.append(f[:j] + list(m.groups()) + f[j + 2:] if m else f)
                t.filas = nuevas
                cab = t.filas[0]
                j += 2
                continue
            if par or _forma_doble(cab[j], celdas):
                a, b = par or tuple(cab[j].split(maxsplit=1))
                partidas += 1
                nuevas = [cab[:j] + [a, b] + cab[j + 1:]]
                for f in t.filas[1:]:
                    if j >= len(f):
                        nuevas.append(f)
                        continue
                    m = RE_VALOR_Y_MARCA.match(f[j].strip())
                    valor, marca = m.groups() if m else (f[j], "")
                    nuevas.append(f[:j] + [valor, marca] + f[j + 1:])
                t.filas = nuevas
                cab = t.filas[0]
                j += 1
            j += 1
    return partidas


def pdf_desde_ocr(res: dict, ruta: Path) -> Pdf:
    """Convierte el resultado de Document Intelligence en la misma estructura `Pdf` que sale de PyMuPDF, para que
    cabecera, prosa, tablas y figuras de los escaneados pasen por el mismo código.

    - Renglones (`pages[].lines`) → `Linea`; los de rol pageHeader/pageFooter/pageNumber se quitan y los que caen
      dentro de una tabla, también. Títulos: rol title/sectionHeading, o renglón corto numerado sin punto final.
    - Tablas: el HTML de cada tabla (por su `span` en el contenido) se limpia con `tablas_html`; la caja y la página
      salen de `boundingRegions` (en pulgadas en los PDF → × 72).
    """
    contenido = res.get("content", "")
    paginas = [p for p in res.get("pages", []) if isinstance(p, dict) and isinstance(p.get("pageNumber"), int)]
    factor = {p["pageNumber"]: (72.0 if p.get("unit", "inch") == "inch" else 1.0) for p in paginas}
    giros = {p["pageNumber"]: (float(p.get("angle") or 0.0), float(p.get("width") or 0.0), float(p.get("height") or 0.0))
             for p in paginas}
    alto = (paginas[0].get("height") or 11.0) * factor[paginas[0]["pageNumber"]] if paginas else 842.0
    roles = sorted((s["offset"], s["offset"] + s["length"], p.get("role"))
                   for p in res.get("paragraphs", []) if p.get("role") for s in p.get("spans", []))

    def rol(offset: int) -> str | None:
        return next((r for a, b, r in roles if a <= offset < b), None)

    tablas: list[Tabla] = []
    exclusiones: dict[int, list[tuple]] = {}
    avisos = list(res.get("_avisos", []))
    for t in res.get("tables", []):
        try:
            tabla = _tabla_ocr(t, contenido, factor, exclusiones, giros)
        except Exception as e:  # noqa: BLE001 - se pierde esa tabla, no el documento
            avisos.append(f"una tabla del OCR no se puede leer ({motivo_error(e)})")
            continue
        if tabla:
            tablas.append(tabla)
    try:
        confianzas = confianza_celdas_ocr(res)
    except Exception as e:  # noqa: BLE001 - sin confianza por celda se sigue igual
        avisos.append(f"confianza por celda del OCR no disponible ({motivo_error(e)})")
        confianzas = {}
    if partidas := partir_columnas_fundidas(tablas):
        _log.info("%s: %d columnas fundidas por el OCR partidas en dos", ruta.name, partidas)
    textos, lineas, de_margen = [], [], set()
    for p in paginas:
        try:
            texto, de_la_pagina = "\n".join(normalizar_ocr(l["content"]) for l in p.get("lines", [])), \
                _lineas_ocr(p, factor, rol, exclusiones, de_margen, giros)
        except Exception as e:  # noqa: BLE001 - se pierde esa página, no el documento
            avisos.append(f"página {p['pageNumber']}: OCR no legible ({motivo_error(e)}); se pierde esa página")
            textos.append("")
            continue
        textos.append(texto)
        lineas.extend(de_la_pagina)
    lineas.sort(key=lambda l: (l.pagina, round(l.y0), l.x0))
    cuerpo = quitar_cabeceras_y_pies(lineas, alto, len(paginas), difuso=True, conocidos=de_margen)
    return Pdf(ruta=ruta, paginas=len(paginas), textos=textos, tablas=sorted(tablas, key=lambda t: (t.pagina, t.bbox[1])),
               escaneado=True, lineas=cuerpo, alto=alto,
               margenes=de_margen | ({l.texto for l in lineas} - {l.texto for l in cuerpo}), ocr=True, avisos=avisos,
               confianza_celdas=confianzas)


def confianza_celdas_ocr(res: dict) -> dict[str, float]:
    """{clave del texto de la celda: confianza} de las celdas de tabla de Document Intelligence. La confianza de una
    celda es la mínima de las palabras (`pages[].words`, con `span` y `confidence`) cuyo span cae dentro de los spans
    de la celda; si un mismo texto sale en varias celdas, se queda la más alta."""
    import bisect

    palabras = sorted((w["span"]["offset"], float(w["confidence"])) for p in res.get("pages", [])
                      for w in p.get("words", []) if w.get("span") and w.get("confidence") is not None)
    inicios = [o for o, _ in palabras]
    out: dict[str, float] = {}
    for t in res.get("tables", []):
        for c in t.get("cells", []):
            confs = []
            for s in c.get("spans", []):
                i = bisect.bisect_left(inicios, s["offset"])
                while i < len(palabras) and palabras[i][0] < s["offset"] + s["length"]:
                    confs.append(palabras[i][1])
                    i += 1
            if confs and (clave := _celdas.clave_confianza(c.get("content", ""))):
                out[clave] = max(out.get(clave, 0.0), min(confs))
    return out


def _tabla_ocr(t: dict, contenido: str, factor: dict, exclusiones: dict, giros: dict | None = None) -> Tabla | None:
    regiones = t.get("boundingRegions") or []
    if not regiones:
        return None
    for reg in regiones:
        n = reg["pageNumber"]
        exclusiones.setdefault(n, []).append(_caja(reg["polygon"], factor.get(n, 72.0), (giros or {}).get(n)))
    html = "".join(contenido[s["offset"]:s["offset"] + s["length"]] for s in t.get("spans", []))
    filas = next(iter(tablas_html(html)), None)
    if filas is None:  # sin HTML: rejilla desde las celdas
        n_f, n_c = t.get("rowCount", 0), t.get("columnCount", 0)
        filas = [["" for _ in range(n_c)] for _ in range(n_f)]
        for c in t.get("cells", []):
            filas[c["rowIndex"]][c["columnIndex"]] = limpiar(c.get("content", ""))
    filas = _corregir_tabla_ocr([f for f in filas if any(f)])
    if not filas:
        return None
    n = regiones[0]["pageNumber"]
    return Tabla(pagina=n, bbox=_caja(regiones[0]["polygon"], factor.get(n, 72.0), (giros or {}).get(n)), filas=filas)


def _lineas_ocr(p: dict, factor: dict, rol, exclusiones: dict, de_margen: set, giros: dict | None = None
                ) -> list[Linea]:
    lineas = []
    n, f = p["pageNumber"], factor.get(p["pageNumber"], 72.0)
    for l in p.get("lines", []):
        off = l["spans"][0]["offset"] if l.get("spans") else -1
        r = rol(off)
        caja = _caja(l["polygon"], f, (giros or {}).get(n))
        if r in ROLES_MARGEN:
            de_margen.add(normalizar_ocr(l["content"].strip()))
            continue
        if _dentro(caja, exclusiones.get(n, [])):
            continue
        texto = normalizar_ocr(l["content"].strip())
        m_ap = RE_APARTADO.match(texto)
        titulo = r in ROLES_TITULO or bool(m_ap and len(texto) < 90 and not texto.endswith(".")
                                           and m_ap.group(2)[:1].isupper())
        lineas.append(Linea(pagina=n, y0=caja[1], y1=caja[3], x0=caja[0], x1=caja[2], texto=texto,
                            tam=12.0 if titulo else 10.0, negrita=titulo, inicio_negrita=texto if titulo else ""))
    return lineas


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
        elif p.suffix.lower() == ".pdf" and p.is_file():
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


# Separadores que el OCR confunde con el guion dentro de un código ('SUP:SEC-VIG', 'STD.SEC-001', 'ISMS–POL').
RE_GUION_OCR = re.compile(r"(?<=[A-Z0-9])\s*[:;.,_‐-―]\s*(?=[A-Z0-9])")


def codigo_portada(portada: str, cab: dict[str, str], ocr: bool = False) -> tuple[str, str | None]:
    """(código, texto leído si hubo que corregirlo). El valor de «Documento» puede traer pegado lo que el OCR lee
    debajo (un sello, otra celda): se prueba cada renglón del valor, luego el valor entero (código partido en dos
    renglones) y luego 'Documento X' en un mismo renglón. Con OCR, además, se corrigen los separadores que confunde
    con el guion. "" si no hay ninguno."""
    renglones: list[str] = []
    lineas = [l.strip() for l in portada.splitlines()]
    claves = {_sin_tildes(c) for c in CLAVES_CABECERA}
    for i, l in enumerate(lineas):
        if _sin_tildes(l) == CAB_CODIGO:
            for sig in lineas[i + 1:]:
                if _sin_tildes(sig) in claves or FIN_CABECERA.match(sig):
                    break
                if sig:
                    renglones.append(sig)
            break
    m = RE_CODIGO_PORTADA.search(portada)
    candidatos = [*renglones, cab.get(CAB_CODIGO, ""), *([m.group(1)] if m else [])]
    for c in candidatos:
        if RE_CODIGO.match(c.replace(" ", "")):
            return c.replace(" ", ""), None
    if ocr:
        for c in candidatos:
            corregido = RE_GUION_OCR.sub("-", c.strip()).replace(" ", "")
            if RE_CODIGO.match(corregido):
                return corregido, c.strip()
    return "", None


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
    m = RE_CODIGO_FICHERO.search(ruta.stem)
    return m.group(1) if m else None


def distancia_edicion(a: str, b: str) -> int:
    """Levenshtein (insertar, borrar o cambiar un carácter)."""
    if len(a) < len(b):
        a, b = b, a
    previa = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        fila = [i]
        for j, cb in enumerate(b, 1):
            fila.append(min(previa[j] + 1, fila[j - 1] + 1, previa[j - 1] + (ca != cb)))
        previa = fila
    return previa[-1]


def max_errores_codigo(codigo: str) -> int:
    """Cuántos caracteres puede haber cambiado el OCR en un código para corregirlo: 1 en uno corto ('EVR-IAM'), 2 a
    partir de 10 caracteres ('SUP-SEC-HAL'). Más que eso ya es otro documento."""
    return 2 if len(codigo) >= 10 else 1


def codigo_mas_parecido(leido: str, conocidos, excluir=()) -> str | None:
    """El código de `conocidos` más cercano a `leido` si está a pocos caracteres (`max_errores_codigo`) y no hay
    empate; None si `leido` ya es uno de ellos o si no hay ninguno claro."""
    if not leido or leido in conocidos:
        return None
    cerca = sorted((distancia_edicion(leido, c), c) for c in set(conocidos) - set(excluir) if c)
    cerca = [(d, c) for d, c in cerca if d <= max_errores_codigo(c)]
    if not cerca or (len(cerca) > 1 and cerca[0][0] == cerca[1][0]):
        return None
    return cerca[0][1]


RE_VERSION_PORTADA = re.compile(r"\s*[vV]?\s*(\d+)\s*[.:,]\s*(\d+)(?![\d.])")


def version_portada(valor: str | None) -> str | None:
    """Versión de la portada. En un escaneado el OCR pega al valor lo que hay al lado (un sello 'N.º 4179/2026', la
    marca de clasificación) o cambia el punto ('1:0'): se queda el número de versión del principio ('1.0'). Sin un
    número así, el valor tal cual (o None si está vacío)."""
    if not valor or not valor.strip():
        return None
    m = RE_VERSION_PORTADA.match(valor)
    return f"{m.group(1)}.{m.group(2)}" if m else valor.strip()


def documento(ruta: str | Path) -> Documento:
    """Cabecera de un PDF → `Documento` (sin `vigente`: eso lo pone `documentos()` con LISTA-DOC)."""
    return extraer_pdf(ruta).documento.model_copy()


def _documento_de(pdf: Pdf, ruta: Path) -> tuple[Documento, list[str]]:
    """(Documento, avisos). El código sale de la portada. Excepciones (acordadas con el puesto 5):
    - PDF de texto sin código en la portada → codigo="" (el grafo lo descarta) y aviso.
    - Escaneado cuya portada no se puede leer (ni con OCR ni con visión) → código del nombre del archivo con un
      patrón genérico (`RE_CODIGO_FICHERO`) y aviso visible."""
    portada = "\n".join(l for l in (pdf.textos[0] if pdf.textos else "").splitlines() if l.strip() not in pdf.margenes)
    titulo, cab = cabecera(portada)
    codigo, leido = codigo_portada(portada, cab, pdf.ocr)
    avisos: list[str] = []
    if leido:
        avisos.append(f"{codigo}: código de la portada corregido del OCR ('{leido}')")
    # Escaneado: si el código leído en la portada está a uno o dos caracteres del que da el nombre del archivo
    # ('SAS-SEC-MPS', 'REGFOR-2026'), manda el del nombre, que no pasa por el OCR. Uno muy distinto se respeta.
    if codigo and pdf.escaneado and (fichero := _codigo_fichero(ruta)) and codigo_mas_parecido(codigo, [fichero]):
        avisos.append(f"{fichero}: código de la portada mal leído por el OCR ('{codigo}'); se usa el del nombre del "
                      f"archivo")
        codigo = fichero
    if not codigo and pdf.escaneado:
        codigo = _codigo_fichero(ruta) or ""
        motivo = "portada ilegible con OCR y visión" if pdf.ocr else motivo_sin_ocr()
        if codigo:
            avisos.append(f"{codigo}: código tomado del nombre del archivo ({motivo})")
        else:
            avisos.append(f"{ruta.name}: sin código ni en la portada ni en el nombre del archivo ({motivo})")
    elif not codigo:
        avisos.append(f"{ruta.name}: sin código en la portada (codigo vacío; el grafo lo descarta)")
    avisos += [f"{codigo or ruta.name}: {a}" for a in pdf.avisos]
    version = version_portada(cab.get(CAB_VERSION))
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
    ), avisos


def documentos(rutas: list[str] | str | Path | None, demo: bool = False) -> list[Documento]:
    """Un `Documento` por PDF (carpetas incluidas), con `vigente` según LISTA-DOC si está entre las rutas."""
    if demo:
        return cargar_fixture("documentos_ejemplo", Documento)
    return _documentos(rutas)


def _documentos(rutas) -> list[Documento]:
    """Implementación de `documentos()`; la usan también `parametros()` y `clausulas_estandar()`, que no deben
    depender de que alguien sustituya la función pública."""
    import threading

    pdfs = rutas_pdf(rutas)
    escaneados = {r for r in pdfs if es_escaneado(r)}  # en el hilo principal: queda cacheado para el del OCR
    # El OCR (esperas de red, en hilos) va en segundo plano mientras se leen los PDF de texto; los escaneados se
    # leen al final, cuando su OCR ya está en la caché (así nunca se pide dos veces el mismo documento).
    ocr_en_curso = threading.Thread(target=precargar_ocr, args=(pdfs,), name="precarga-ocr", daemon=True)
    ocr_en_curso.start()
    texto = [r for r in pdfs if r not in escaneados]
    precalcular(texto)
    for r in texto:
        with PYMUPDF:
            extraer_o_aviso(r)  # un PDF ilegible se salta aquí y se avisa en `avisos()`
    ocr_en_curso.join()
    exts = [ext for r in pdfs if (ext := extraer_o_aviso(r)[0]) is not None]
    lista = lista_maestra([e.documento for e in exts])
    corregir_codigos_con_lista(exts, lista)
    docs = [e.documento.model_copy() for e in exts]
    marcar_vigentes(docs, lista)
    return docs


def renombrar_extraccion(ext: "Extraccion", nuevo: str, aviso: str) -> None:
    """Cambia el código de un documento ya extraído en todo lo que lo lleva (documento, requisitos, figuras). Toca la
    extracción en memoria, que es la que devuelven `extraer_pdf()` y `requisitos_documento()` en este proceso."""
    viejo = ext.documento.codigo
    ext.documento.codigo = nuevo
    for r in ext.requisitos:
        if r.documento == viejo:
            r.documento = nuevo
    for meta, _ in ext.figuras:
        if meta.get("documento") == viejo:
            meta["documento"] = nuevo
    ext.avisos.append(aviso)


def corregir_codigos_con_lista(exts: list["Extraccion"], lista: dict[str, list[dict]]) -> None:
    """Escaneado cuyo código no está en LISTA-DOC (ni lo confirma el nombre del archivo): si hay un código de la lista a
    uno o dos caracteres que no tenga ya otro documento del lote, es ese ('SUPSEC-HAL' → 'SUP-SEC-HAL'). Así un
    carácter mal leído no deja fuera al documento de los cruces ni de la clave."""
    if not lista:
        return
    usados = {e.documento.codigo for e in exts}
    for e in exts:
        d = e.documento
        if not (d.escaneado and d.codigo) or d.codigo in lista or RE_SUFIJO_VERSION.sub("", d.codigo) in lista:
            continue
        if d.ruta and _codigo_fichero(Path(d.ruta)) == d.codigo:
            continue  # el nombre del archivo lo confirma: es un documento que la lista no recoge
        if nuevo := codigo_mas_parecido(d.codigo, lista, excluir=usados):
            renombrar_extraccion(e, nuevo, f"{nuevo}: código de la portada mal leído por el OCR ('{d.codigo}'); se "
                                           f"usa el de LISTA-DOC más parecido")
            usados.add(nuevo)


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
        try:
            reqs = requisitos_documento(d.ruta, d)
        except Exception as e:  # noqa: BLE001 - sin esa lista, la vigencia queda sin decidir
            _log.warning("Lista maestra %s no legible: %s", d.codigo, motivo_error(e, d.ruta))
            continue
        for r in reqs:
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
    texto_titulo: str = ""  # línea del título tal cual está en el PDF: '6.4 Identidad y control de accesos (IS.I.OR.210)'

    @property
    def linea(self) -> str:
        return self.texto_titulo or f"{self.num} {self.titulo}".strip()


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


def clausula_declarada(texto: str, titulo: str | None = None) -> str | None:
    """Cláusula que declara el propio texto: 'Tipo: Riesgo · IS.I.OR.205 / .210 · …' → 'IS.I.OR.205 / IS.I.OR.210'.

    Si hay cola «Tipo: …», manda la cláusula de la cola; si la cola no trae ninguna, la primera del título del
    apartado (`titulo`); si no hay cola, la primera del texto y, si tampoco, la del título.
    """
    if "Tipo:" in texto:
        m = RE_CLAUSULA_DECL.search(texto[texto.rfind("Tipo:"):])
    else:
        m = RE_CLAUSULA_DECL.search(texto)
    if not m and titulo:
        m = RE_CLAUSULA_DECL.search(titulo)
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
            actual = _Apartado(num=m_ap.group(1), titulo=m_ap.group(2).strip(), pagina=l.pagina, y0=l.y0,
                               texto_titulo=limpiar(l.texto))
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
            actual.texto_titulo = limpiar(actual.texto_titulo + "\n" + l.texto)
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
    """Requisitos de prosa. `seccion` = línea del título del apartado ('6.4 Identidad… (IS.I.OR.210)'); la
    ubicación usa solo su número ('C2L-SEC-025 (§6.4)'). Texto literal en una sola línea (párrafos unidos por un
    espacio, sin cabeceras ni pies de página, que ya se quitaron al leer)."""
    apartados, bloques, _ = recorrido or recorrer(pdf)
    lineas_titulo: dict[str, str] = {}
    for a in apartados:
        lineas_titulo.setdefault(a.num, a.linea)
    out: list[Requisito] = []
    for b in bloques:
        texto = limpiar(" ".join(_cerrar_parrafo(p) for p in b.parrafos))  # listas incluidas: todo en una línea
        titulo = lineas_titulo.get(b.seccion) if b.seccion else None
        out.append(Requisito(
            id=b.id, texto=texto, tipo=_tipo_requisito(texto), seccion=titulo, pagina=b.pagina,
            documento=doc.codigo, ubicacion=f"{b.id} (§{b.seccion})" if b.seccion else b.id, canal="prosa",
            clausula_declarada=clausula_declarada(texto, titulo), referencias=referencias(texto, b.id, doc.codigo),
        ))
    for a in apartados:
        texto = "\n".join(a.parrafos) or a.titulo
        nivel_superior = "." not in a.num
        ubic = f"Capítulo {a.num} (§{a.num})" if nivel_superior and a.subapartados else f"§{a.num}"
        refs = [*a.ids, *[r for r in referencias(texto, None, doc.codigo) if r not in a.ids]]
        out.append(Requisito(
            id=f"§{a.num}", texto=texto, seccion=a.linea, pagina=a.pagina, documento=doc.codigo, ubicacion=ubic,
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


def misma_cabecera(a: list[str], b: list[str], difuso: bool = False) -> bool:
    """¿Es `a` la cabecera `b` repetida? Con OCR, basta con que se parezcan en un 90 % ('proveedor.' / 'proveedor')."""
    if _norm(a) == _norm(b):
        return True
    from difflib import SequenceMatcher

    return difuso and len(a) == len(b) and SequenceMatcher(None, " ".join(_norm(a)), " ".join(_norm(b))).ratio() >= 0.9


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
            filas = t.filas[1:] if misma_cabecera(t.filas[0], previa.cabecera, pdf.ocr) else t.filas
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


def sin_columnas_vacias(t: "TablaLogica") -> None:
    """Quita las columnas sin cabecera ni valores en ninguna fila (artefacto de la lectura de la tabla)."""
    n = len(t.cabecera)
    vacias = {j for j in range(n) if not t.cabecera[j].strip() and all(j >= len(f) or not f[j].strip() for f in t.filas)}
    if vacias and len(vacias) < n:
        t.cabecera = [c for j, c in enumerate(t.cabecera) if j not in vacias]
        t.filas = [[c for j, c in enumerate(f) if j not in vacias] for f in t.filas]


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
        sin_columnas_vacias(t)
        if pdf.ocr and t.filas:  # IDs deformados por el OCR, con la tabla ya unida entre páginas
            ids = normalizar_ids_columna([f[0] if f else "" for f in t.filas])
            t.filas = quitar_filas_fragmento(
                corregir_columnas_ocr([[ids[i], *f[1:]] if f else f for i, f in enumerate(t.filas)]))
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
        dudosas = celdas_dudosas_tabla(pdf, doc, cab, t.filas) if pdf.ocr else [{} for _ in t.filas]
        for (ident, clave), fila, dudosa in zip(claves_de_fila(t), t.filas, dudosas):
            columnas = {h: v for h, v in zip(cab, fila)}
            texto = " · ".join(f"{h}: {v}" for h, v in columnas.items())
            out.append(Requisito(
                id=ident, texto=texto, seccion=t.seccion, pagina=t.pagina, documento=doc.codigo,
                ubicacion=f"{ubic}, {clave}" if t.numero is not None or t.seccion else clave,
                canal="tabla", tabla=nombre, columnas=columnas, clausula_declarada=clausula_declarada(texto),
                referencias=referencias(texto, ident, doc.codigo), celdas_dudosas=dudosa,
            ))
    return out


def celdas_dudosas_tabla(pdf: Pdf, doc: Documento, cab: list[str], filas: list[list[str]]) -> list[dict[str, str]]:
    """Celdas de una tabla de OCR que probablemente están mal leídas (`celdas.marcar_tabla`), {cabecera: motivo}
    por fila. Nunca lanza: si falla, ninguna celda es dudosa."""
    try:
        anio = int(doc.fecha[:4]) if doc.fecha and doc.fecha[:4].isdigit() else None
        conf = pdf.confianza_celdas
        return _celdas.marcar_tabla(cab, filas, lambda texto: conf.get(_celdas.clave_confianza(texto)), anio)
    except Exception as e:  # noqa: BLE001
        _log.warning("%s: celdas dudosas no calculadas (%s)", doc.codigo, motivo_error(e))
        return [{} for _ in filas]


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


def _figuras_de(pdf: Pdf, doc: Documento, pies: list[Pie]) -> list[tuple[dict, bytes]]:
    """(metadatos, PNG) de cada figura del documento (los escaneados no se recortan aquí)."""
    import hashlib

    import pymupdf

    pies = [p for p in pies if p.tipo == "Figura"]
    if doc.escaneado or not pies:
        return []
    out = []
    with pymupdf.open(pdf.ruta) as d:
        for p in pies:
            page = d[p.pagina - 1]
            caja = caja_figura(page, p, pdf.lineas)
            png = page.get_pixmap(matrix=pymupdf.Matrix(ZOOM_FIGURA, ZOOM_FIGURA), clip=pymupdf.Rect(caja)).tobytes("png")
            out.append(({"documento": doc.codigo, "pagina": p.pagina, "pie": p.texto,
                         "apartado": f"§{p.seccion}" if p.seccion else None, "ubicacion": _ubic_figura(p),
                         "sha256": hashlib.sha256(png).hexdigest(),
                         "archivo": re.sub(r"[^A-Za-z0-9_.-]", "_", f"{doc.codigo}_figura_{p.numero}.png"),
                         "bbox": [round(x, 1) for x in caja]}, png))
    return out


def exportar_figuras(docs: list[Documento], carpeta: Path) -> list[dict]:
    """PNG recortado de cada figura + metadatos para el puesto 4 (documento, página, pie, apartado, ubicación,
    sha256 de la imagen). Escribe `carpeta/figuras.json` y devuelve la lista."""
    import json

    carpeta.mkdir(parents=True, exist_ok=True)
    out = []
    for d in docs:
        if not d.ruta:
            continue
        for meta, png in extraer_pdf(d.ruta).figuras:
            (carpeta / meta["archivo"]).write_bytes(png)
            out.append(meta)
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
    # Restaurar y corregir un fallo es recuperación (IS.I.OR.220 «detección, respuesta y recuperación»); tener la
    # copia (frecuencia, antigüedad, fuera de línea) es una medida técnica (IS.I.OR.210, más abajo con «copia»).
    ("restauraci", "IS.I.OR.220"), ("fallid", "IS.I.OR.220"),
    ("formaci", "IS.I.OR.240"), ("competencia", "IS.I.OR.240"), ("personal", "IS.I.OR.240"),
    ("conservaci", "IS.I.OR.245"), ("retenci", "IS.I.OR.245"), ("registro", "IS.I.OR.245"),
    ("sincronizaci", "IS.I.OR.245"),
    # Medidas técnicas: son tratamiento del riesgo (IS.I.OR.210).
    ("acceso", "IS.I.OR.210"), ("revoca", "IS.I.OR.210"), ("contrase", "IS.I.OR.210"), ("sesi[oó]n", "IS.I.OR.210"), ("cuenta", "IS.I.OR.210"),
    ("cifrado", "IS.I.OR.210"), ("clave", "IS.I.OR.210"), ("cript", "IS.I.OR.210"), ("vulnerab", "IS.I.OR.210"),
    ("parche", "IS.I.OR.210"), ("copia", "IS.I.OR.210"), ("excepci", "IS.I.OR.210"),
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
    return clausula_parametro([("", c) for c in citas], [("", t) for t in textos])[0]


# Cómo se elige la cláusula de un parámetro cuando el estándar no la cita (ver `clausula_parametro`). Medido el 26/11
# contra las 36 de STD-SEC-001: similitud sola 12/36, desempate por similitud 33/36 (cambia 3 sin motivo), temas con
# similitud solo de respaldo 36/36. La similitud léxica no salva el idioma (Part-IS en inglés, el estándar en español).
MODO_CLAUSULA = "respaldo"  # "temas" | "respaldo" | "mixto" | "similitud"


def _temas(texto: str) -> list[tuple[str, str]]:
    t = _sin_tildes(texto or "")
    return [(patron, clausula) for patron, clausula in CLAUSULA_POR_TEMA if re.search(_sin_tildes(patron), t)]


def clausula_parametro(citas: list[tuple[str, str]], temas: list[tuple[str, str]], sim=None,
                       modo: str | None = None) -> tuple[str | None, str]:
    """(cláusula, de dónde sale). `citas` y `temas` son pares (origen, texto) ordenados del más cercano al más
    lejano.

    1. Manda la cláusula que **cite** cualquiera de las citas (celda del valor, columna «Origen», título del
       subapartado y luego del apartado padre).
    2. Si ninguna cita una, según `modo` (por defecto `MODO_CLAUSULA`):
       - "temas": el primer **tema** reconocible (`CLAUSULA_POR_TEMA`) en el nombre/frase, los títulos o el texto.
       - "similitud": el punto IS.I.OR.2xx más parecido (`sim`, TF-IDF) a todos esos textos juntos.
       - "respaldo" (por defecto): temas; la similitud solo decide si no hay **ningún** tema.
       - "mixto": como "respaldo" y, además, la similitud **desempata** cuando el primer texto con tema apunta a
         varios puntos distintos.
    """
    modo = modo or MODO_CLAUSULA
    for origen, texto in citas:
        if m := RE_CLAUSULA_DECL.search(texto or ""):
            return m.group(0).split("/")[0].strip(), f"cita en {origen}" if origen else "cita"
    contexto = "\n".join(t for _, t in temas if t)
    if modo == "similitud" and sim is not None and (mejor := sim.mejor(contexto)):
        return mejor, "similitud con el texto de Part-IS"
    for origen, texto in temas:
        casan = _temas(texto)
        if not casan:
            continue
        donde = f" en {origen}" if origen else ""
        distintos = list(dict.fromkeys(c for _, c in casan))
        if modo == "mixto" and sim is not None and len(distintos) > 1 and (mejor := sim.mejor(contexto, distintos)):
            patron = next(p for p, c in casan if c == mejor)
            return mejor, f"tema «{patron}»{donde} (desempate por similitud entre {', '.join(distintos)})"
        return casan[0][1], f"tema «{casan[0][0]}»{donde}"
    if modo in ("respaldo", "mixto", "similitud") and sim is not None and (mejor := sim.mejor(contexto)):
        return mejor, "similitud con el texto de Part-IS (sin tema)"
    return None, "sin cláusula"


# ---------------------------------------------------------------- Cláusula por similitud de texto (sin LLM)
#
# Cuando el estándar no cita la cláusula, se puede elegir comparando el nombre y el contexto del parámetro con el
# texto de cada punto IS.I.OR.2xx (norma + AMC + GM de datos/normativa.json, en inglés) y, si el propio estándar trae
# una tabla de correspondencia con Part-IS («IS.I.OR.220 | Incidentes: detección, respuesta y recuperación»), con su
# título en español. TF-IDF sobre palabras sin tildes y n-gramas de 4 letras (atrapan parecidos entre idiomas:
# 'incidente'/'incident', 'auditoría'/'audit'). Coseno; gana el punto más parecido.

PALABRAS_VACIAS = set("""a al and are as at be by con de del el en es for from has in is it la las los of on or para
por que se su the to un una with y o e u its this that shall which be been""".split())
RE_PUNTO_ISOR = re.compile(r"^IS\.I\.OR\.2\d\d$")


def _rasgos(texto: str) -> Counter:
    palabras = [w for w in re.findall(r"[a-z]{3,}", _sin_tildes(texto or "")) if w not in PALABRAS_VACIAS]
    c = Counter(palabras)
    for w in palabras:
        if len(w) >= 5:
            c.update(f"#{w[i:i + 4]}" for i in range(len(w) - 3))
    return c


@lru_cache(maxsize=4)
def _documentos_normativa(ruta: str) -> dict[str, str]:
    """{punto: texto} de los puntos IS.I.OR.2xx con su AMC y GM (`padre`)."""
    import json

    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, list[str]] = {}
    for c in datos:
        punto = c.get("id") if RE_PUNTO_ISOR.match(c.get("id") or "") else c.get("padre")
        if punto and RE_PUNTO_ISOR.match(punto):
            out.setdefault(punto, []).append(f"{c.get('titulo', '')}\n{c.get('texto', '')}")
    return {k: "\n".join(v) for k, v in out.items()}


class SimilitudClausulas:
    """TF-IDF + coseno entre un texto y cada punto IS.I.OR.2xx."""

    def __init__(self, documentos: dict[str, str]):
        self.puntos = sorted(documentos)
        rasgos = {p: _rasgos(documentos[p]) for p in self.puntos}
        n = len(self.puntos) or 1
        df = Counter(t for r in rasgos.values() for t in r)
        self.idf = {t: math.log((1 + n) / (1 + d)) + 1 for t, d in df.items()}
        self.vectores = {p: self._pesar(r) for p, r in rasgos.items()}

    def _pesar(self, r: Counter) -> dict[str, float]:
        v = {t: (1 + math.log(f)) * self.idf.get(t, 0.0) for t, f in r.items() if t in self.idf}
        norma = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norma for t, x in v.items()}

    def puntuar(self, texto: str, candidatos: list[str] | None = None) -> list[tuple[float, str]]:
        q = self._pesar(_rasgos(texto))
        out = [(sum(q.get(t, 0.0) * x for t, x in self.vectores[p].items() if t in q), p)
               for p in (candidatos or self.puntos) if p in self.vectores]
        return sorted(out, reverse=True)

    def mejor(self, texto: str, candidatos: list[str] | None = None) -> str | None:
        r = self.puntuar(texto, candidatos)
        return r[0][1] if r and r[0][0] > 0 else None


def similitud_clausulas(reqs_estandar: list[Requisito] | None = None) -> SimilitudClausulas | None:
    """Índice de los puntos de Part-IS (datos/normativa.json) más los títulos en español de la tabla de
    correspondencia del estándar, si la tiene. None si no hay normativa."""
    from src.config import DATOS

    docs = dict(_documentos_normativa(str(DATOS / "normativa.json")))
    for r in reqs_estandar or []:
        celdas = list(r.columnas.values())
        puntos = [c.strip() for c in celdas if RE_PUNTO_ISOR.match(c.strip())]
        if len(puntos) == 1 and puntos[0] in docs:
            docs[puntos[0]] += "\n" + " ".join(c for c in celdas if c.strip() != puntos[0])
    return SimilitudClausulas(docs) if docs else None


def _cadena_apartados(num: str | None) -> list[str]:
    """'10.4.2' → ['10.4.2', '10.4', '10']: del subapartado más cercano al apartado padre."""
    if not num:
        return []
    partes = num.split(".")
    return [".".join(partes[:i]) for i in range(len(partes), 0, -1)]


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
    return [p for p, _ in parametros_con_origen(doc)]


def parametros_con_origen(doc: Documento, modo: str | None = None) -> list[tuple[Parametro, str]]:
    """Como `parametros_documento`, con de dónde sale la cláusula de cada uno (para revisarlas)."""
    fuente_base = f"{doc.codigo} v{doc.version}" if doc.version else doc.codigo
    out: list[tuple[Parametro, str]] = []
    vistos: dict[str, int] = {}
    reqs = requisitos_documento(doc.ruta, doc)
    cuerpos = {r.id[1:]: r.texto for r in reqs if r.id.startswith("§")}
    lineas = {r.id[1:]: r.seccion or r.id for r in reqs if r.id.startswith("§")}  # '10.4 Copias de seguridad…'
    sim = similitud_clausulas(reqs) if (modo or MODO_CLAUSULA) != "temas" else None

    def anadir(clave: str, valor: float, unidad: str, comp: str, texto: str, seccion: str | None,
               propias: list[tuple[str, str]], tema: tuple[str, str]):
        if not clave:
            return
        n = vistos.get(clave, 0)
        vistos[clave] = n + 1
        clave = clave if n == 0 else f"{clave}_{n + 1}"
        cadena = _cadena_apartados(seccion)
        titulos = [(f"el título de §{a}", lineas[a]) for a in cadena if a in lineas]
        clausula, origen = clausula_parametro(
            propias + titulos,
            [tema, *titulos, *[(f"el texto de §{a}", cuerpos[a]) for a in cadena[:1] if a in cuerpos]], sim, modo)
        out.append((Parametro(clave=clave, valor=valor, unidad=unidad, texto=texto, comparacion=comp,
                              fuente=f"{fuente_base} §{seccion}" if seccion else fuente_base, clausula=clausula),
                    origen))

    for r in reqs:
        if r.columnas:  # fila de una tabla del estándar
            cab = list(r.columnas)
            etiqueta = r.columnas[cab[0]]
            for h in cab[1:]:
                nombre = etiqueta if _sin_tildes(h) in CABECERA_VALOR else f"{h} {etiqueta}"
                origen = [v for k, v in r.columnas.items() if _sin_tildes(k) in ("origen", "fuente", "referencia")]
                propias = [(f"la columna «{h}»", r.columnas[h]), *[("la columna «Origen»", o) for o in origen]]
                for et, valor, unidad, comp in valores(r.columnas[h], nombre):
                    anadir("_".join(x for x in (_slug(nombre), et) if x), valor, unidad, comp,
                           f"{etiqueta}: {r.columnas[h]}", r.seccion, propias, ("el nombre del parámetro", nombre))
        elif r.id.startswith("§"):  # prosa: frases con un valor y una cota («máximo», «al menos»…)
            for frase in re.split(r"(?<=[.;])\s+", r.texto):
                if not re.search(r"m[aá]xim|m[ií]nim|al menos|como mucho|no (?:puede|podr[aá]) superar", frase, re.I):
                    continue
                for et, valor, unidad, comp in valores(frase, frase):
                    anadir(_slug(frase, 6), valor, unidad, comp, frase, r.id[1:], [("la frase", frase)],
                           ("la frase", frase))
    return out


def parametros(rutas: list[str] | str | Path | None, demo: bool = False) -> list[Parametro]:
    """`Parametro` del estándar vigente (STD-SEC-001 en el corpus) encontrado entre las rutas."""
    if demo:
        return cargar_fixture("parametros_ejemplo", Parametro)
    doc = estandar_vigente(_documentos(rutas))
    if not doc:
        return []
    try:
        return parametros_documento(doc)
    except Exception as e:  # noqa: BLE001 - las reglas siguen, sin los parámetros
        _log.warning("Parámetros de %s no legibles: %s", doc.codigo, motivo_error(e, doc.ruta))
        return []


def clausulas_estandar(rutas: list[str] | str | Path | None) -> list:
    """Una `Clausula` (tipo estandar) por apartado del estándar vigente, con el texto de sus tablas (para el índice
    del puesto 2)."""
    doc = estandar_vigente(_documentos(rutas))
    if not doc:
        return []
    try:
        return clausulas_documento(doc)
    except Exception as e:  # noqa: BLE001
        _log.warning("Apartados de %s no legibles: %s", doc.codigo, motivo_error(e, doc.ruta))
        return []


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
        num = r.id[1:]
        cuerpo = "\n".join(x for x in [r.texto if r.texto != titulos.get(num) else "", *tablas.get(num, [])] if x)
        out.append(Clausula(id=f"{doc.codigo} {r.id}", titulo=titulos.get(num, r.id), texto=cuerpo or r.texto,
                            tipo=TipoClausula.ESTANDAR, parte="STD", fuente=f"{doc.codigo} v{doc.version}"))
    return out


def requisitos_documento(ruta: str | Path, doc: Documento | None = None) -> list[Requisito]:
    """Requisitos de un PDF: prosa (por ID y por apartado), tablas (una fila = un Requisito, más la tabla entera) y
    figuras (uno por pie). Copias: quien los modifique no toca la caché."""
    return [r.model_copy(deep=True) for r in extraer_pdf(ruta).requisitos]


# ---------------------------------------------------------------- 7. Caché por hash del PDF

CACHE_ACTIVA = True  # False: siempre se reextrae (diagnóstico)
# Lectura local en paralelo con procesos: apagada. En la máquina del reto no compensa (el modelo de layout ya usa
# todos los núcleos y los procesos compiten); por defecto, serie + caché por hash. Lo que va en paralelo son las
# llamadas a Azure (hilos, MAX_HILOS_AZURE).
PARALELO_PROCESOS = False
MIN_PARALELO = 6  # a partir de cuántos PDF pendientes se reparten entre procesos (si PARALELO_PROCESOS)


@dataclass
class Extraccion:
    """Todo lo que sale de un PDF y no depende del resto del corpus (`vigente` sí depende: va aparte)."""

    documento: Documento
    requisitos: list[Requisito]
    figuras: list[tuple[dict, bytes]] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    # Caracteres (sin espacios) del texto de cada página: lo usa `salud.py` para las páginas sin texto sin releer el PDF.
    # None en las cachés de antes de que existiera.
    caracteres_pagina: list[int] | None = None


@lru_cache(maxsize=1)
def version_extractor() -> str:
    """Huella del código del extractor y de PyMuPDF: si cambian, la caché deja de valer."""
    import hashlib

    import pymupdf

    h = hashlib.sha256(Path(__file__).read_bytes())
    h.update(Path(_celdas.__file__).read_bytes())  # las celdas dudosas van en la caché
    h.update(pymupdf.VersionBind.encode())
    return h.hexdigest()[:12]


def _cache_extraccion(sha: str) -> Path:
    from src.config import RAIZ

    return RAIZ / "cache" / "extraccion" / f"{sha}-{version_extractor()}.json"


@lru_cache(maxsize=256)
def _sha_cache(ruta: str, mtime: float, tam: int) -> str:
    return sha256_archivo(ruta)


def _sha(ruta: Path) -> str:
    st = ruta.stat()
    return _sha_cache(str(ruta.resolve()), st.st_mtime, st.st_size)


def _calcular(ruta: Path) -> tuple[Extraccion, bool]:
    """Extrae un PDF de verdad. Devuelve (extracción, cacheable): un escaneado sin OCR no se cachea, para que se
    reextraiga cuando haya OCR."""
    pdf = leer(ruta)
    doc, avisos = _documento_de(pdf, ruta)
    nombre = doc.codigo or ruta.name

    def etapa(que: str, fn, *args, vacio=None):
        try:
            return fn(*args)
        except Exception as e:  # noqa: BLE001 - se pierde esa parte, no el documento
            avisos.append(f"{nombre}: fallo al extraer {que} ({motivo_error(e, ruta)}); el resto del documento sigue")
            return [] if vacio is None else vacio

    apartados, bloques, pies = etapa("la estructura de apartados", recorrer, pdf, vacio=([], [], []))
    reqs = (etapa("la prosa", _prosa, pdf, doc, (apartados, bloques, pies))
            + etapa("las tablas", _tablas, pdf, doc, apartados, pies)
            + etapa("las figuras", _figuras_requisitos, doc, pies))
    figuras = etapa("el recorte de las figuras", _figuras_de, pdf, doc, pies)
    caracteres = [len("".join(t.split())) for t in pdf.textos]
    return Extraccion(doc, reqs, figuras, avisos, caracteres), not (pdf.escaneado and not pdf.ocr)


def _guardar_cache(f: Path, ext: Extraccion) -> None:
    import json
    import os

    pngs = f.parent / "png"
    pngs.mkdir(parents=True, exist_ok=True)
    for meta, png in ext.figuras:
        (pngs / f"{meta['sha256']}.png").write_bytes(png)
    datos = {"documento": ext.documento.model_dump(mode="json"),
             "requisitos": [r.model_dump(mode="json") for r in ext.requisitos],
             "figuras": [meta for meta, _ in ext.figuras], "avisos": ext.avisos,
             "caracteres_pagina": ext.caracteres_pagina}
    tmp = f.with_suffix(f".{os.getpid()}.tmp")  # escritura atómica: varios procesos pueden coincidir
    tmp.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


def _cargar_cache(f: Path, ruta: Path) -> Extraccion | None:
    import json

    try:
        datos = json.loads(f.read_text(encoding="utf-8"))
        figuras = [(m, (f.parent / "png" / f"{m['sha256']}.png").read_bytes()) for m in datos["figuras"]]
    except (OSError, ValueError, KeyError):
        return None
    doc = Documento.model_validate(datos["documento"])
    # Lo que depende de dónde está el fichero, no de su contenido, se recalcula.
    doc.ruta, doc.familia, doc.vigente = str(ruta), _familia(ruta), None
    return Extraccion(doc, [Requisito.model_validate(r) for r in datos["requisitos"]], figuras, datos.get("avisos", []),
                      datos.get("caracteres_pagina"))


_memoria: dict[tuple[str, str, bool], Extraccion] = {}
_ilegibles: dict[tuple[str, str, bool], str] = {}  # PDF que no se pudieron leer en este proceso → motivo


def extraer_pdf(ruta: str | Path) -> Extraccion:
    """Extracción de un PDF con caché en disco por **hash del contenido** (`cache/extraccion/<sha256>-<versión>.json`):
    si el PDF no ha cambiado (ni el código del extractor), no se vuelve a leer."""
    ruta = Path(ruta)
    try:
        sha = _sha(ruta)
    except OSError as e:
        raise PdfIlegible(f"no se puede abrir el archivo: {motivo_error(e, ruta)}") from None
    clave = (sha, str(ruta.resolve()), OCR_ACTIVO)
    if clave in _memoria:
        return _memoria[clave]
    if clave in _ilegibles:
        raise PdfIlegible(_ilegibles[clave])
    f = _cache_extraccion(sha)
    ext = _cargar_cache(f, ruta) if CACHE_ACTIVA and f.exists() else None
    if ext is None:
        try:
            ext, cacheable = _calcular(ruta)
        except Exception as e:  # noqa: BLE001 - dañado, cifrado, sin páginas, no es un PDF…
            _ilegibles[clave] = motivo_error(e, ruta)
            raise PdfIlegible(_ilegibles[clave]) from None
        if CACHE_ACTIVA and cacheable:
            try:
                f.parent.mkdir(parents=True, exist_ok=True)
                _guardar_cache(f, ext)
            except OSError as e:  # sin caché se sigue igual
                _log.warning("No se pudo guardar la caché de %s: %s", ruta.name, motivo_error(e, ruta))
    _memoria[clave] = ext
    return ext


def extraccion_en_cache(ruta: str | Path) -> Extraccion | None:
    """La extracción de un PDF si ya está hecha (en memoria o en la caché de disco); nunca lee ni extrae el PDF y nunca
    lanza. La usa `salud.py`."""
    try:
        ruta = Path(ruta)
        sha = _sha(ruta)
        clave = (sha, str(ruta.resolve()), OCR_ACTIVO)
        if clave in _memoria:
            return _memoria[clave]
        f = _cache_extraccion(sha)
        if not (CACHE_ACTIVA and f.exists()) or (ext := _cargar_cache(f, ruta)) is None:
            return None
        _memoria[clave] = ext
        return ext
    except Exception:  # noqa: BLE001
        return None


def extraer_o_aviso(ruta: Path) -> tuple[Extraccion | None, str | None]:
    """(extracción, None) o (None, aviso «<archivo>: no se puede leer, no se audita (<motivo>)»). Nunca lanza. El
    principio del aviso es el mismo que da el grafo (`src/grafo.py`) cuando él mismo aparta un PDF."""
    try:
        return extraer_pdf(ruta), None
    except Exception as e:  # noqa: BLE001
        return None, f"{Path(ruta).name}: no se puede leer, no se audita ({motivo_error(e, ruta)})"


def _trabajador(ruta: str) -> str:
    extraer_pdf(ruta)
    return ruta


def precalcular(pdfs: list[Path], procesos: int | None = None) -> None:
    """Primera ejecución (sin caché): reparte los PDF pendientes entre procesos; cada uno deja su resultado en la
    caché y luego el proceso principal solo la lee. Si el reparto falla, se sigue en serie."""
    import os
    from concurrent.futures import ProcessPoolExecutor

    if not (CACHE_ACTIVA and PARALELO_PROCESOS):
        return
    pendientes = [p for p in pdfs if not _cache_extraccion(_sha(p)).exists()]
    if len(pendientes) < MIN_PARALELO:
        return
    n = procesos or max(1, min(len(pendientes), (os.cpu_count() or 2) - 1, 8))
    try:
        with ProcessPoolExecutor(max_workers=n) as pool:
            list(pool.map(_trabajador, [str(p) for p in pendientes]))
    except Exception as e:  # p. ej. sin permiso para crear procesos: se extrae en serie al pedirlo
        _log.warning("Extracción en paralelo no disponible (%s); se sigue en serie", e)


def _filtrar_referencias(requisitos: list[Requisito], codigos: set[str]) -> None:
    """Quita referencias de dos bloques que no son IDs reales ('AES-256', 'SHA-1'): se conservan solo si su prefijo
    es el de algún ID extraído o si son un código de documento del corpus."""
    prefijos = {r.id.rsplit("-", 1)[0] for r in requisitos if "-" in r.id and not r.id.startswith("§")}
    for r in requisitos:
        r.referencias = [x for x in r.referencias
                         if len(x.split(" ")[0].split("-")) >= 3 or x.split(" ")[0] in codigos
                         or x.split(" ")[0].rsplit("-", 1)[0] in prefijos]


def extraer_con_avisos(rutas: list[str] | str | None) -> tuple[list[Requisito], list[str]]:
    """Requisitos de uno o varios documentos (carpetas incluidas) y avisos de la extracción (código tomado del
    nombre del archivo, PDF sin código, páginas transcritas con el plan B de visión…)."""
    docs = _documentos(rutas)
    out: list[Requisito] = []
    avisos: list[str] = []
    for d in docs:
        out.extend(requisitos_documento(d.ruta))
        avisos.extend(extraer_pdf(d.ruta).avisos)
    _filtrar_referencias(out, {d.codigo for d in docs if d.codigo})
    return out, avisos


def avisos(rutas: list[str] | str | None) -> list[str]:
    """Avisos de la extracción de cada PDF (de la caché). Nunca falla: un PDF ilegible no da avisos aquí (su error
    sale al extraerlo)."""
    out: list[str] = []
    legibles: list[Documento] = []
    ilegibles: list[Path] = []
    for p in rutas_pdf(rutas):
        ext, aviso = extraer_o_aviso(p)
        if ext is None:
            out.append(aviso)
            ilegibles.append(p)
        else:
            out.extend(ext.avisos)
            legibles.append(ext.documento)
    return out + avisos_de_referencia(legibles, ilegibles)


def avisos_de_referencia(legibles: list[Documento], ilegibles: list[Path]) -> list[str]:
    """Si algún PDF no se puede leer y entre los legibles falta el estándar corporativo o la lista maestra, se dice
    claro: sin ellos las reglas pierden los parámetros y la vigencia. Para señalar cuál puede ser, se usa el código del
    nombre del archivo y, si la lista maestra es legible, su título allí."""
    if not ilegibles:
        return []
    titulos: dict[str, str] = {}
    try:
        titulos = {c: f[0].get("titulo", "") for c, f in lista_maestra(legibles).items() if f}
    except Exception:  # noqa: BLE001
        pass

    def candidatos(nivel: str) -> str:
        nombres = []
        for p in ilegibles:
            codigo = _codigo_fichero(p)
            titulo = titulos.get(codigo or "", "")
            if titulo and _nivel("", titulo) not in ("otro", nivel):
                continue  # la lista maestra dice que es otra cosa
            nombres.append(f"{codigo} ({titulo})" if titulo else (codigo or p.name))
        return ", ".join(nombres)

    out = []
    if not any(d.nivel == "estandar" for d in legibles) and (c := candidatos("estandar")):
        out.append(f"ESTÁNDAR CORPORATIVO NO LEGIBLE: ningún estándar (p. ej. STD-SEC-001) se ha podido leer; puede ser "
                   f"{c}. Las reglas se quedan sin sus parámetros (plazos y valores); la ejecución sigue.")
    if not any(d.nivel == "lista_maestra" for d in legibles) and (c := candidatos("lista_maestra")):
        out.append(f"LISTA MAESTRA NO LEGIBLE: ninguna lista de documentos (p. ej. LISTA-DOC) se ha podido leer; puede "
                   f"ser {c}. La vigencia de los documentos queda sin decidir; la ejecución sigue.")
    return out


def extraer(rutas: list[str] | str | None, demo: bool = False) -> list[Requisito]:
    """Extrae los requisitos de uno o varios documentos (carpetas incluidas)."""
    if demo:
        return cargar_fixture("requisitos_ejemplo", Requisito)
    return extraer_con_avisos(rutas)[0]


def nodo(estado: dict) -> dict:
    """Devuelve `requisitos` (vía `extraer`, que es la interfaz que simulan los tests del grafo) y `avisos`
    (list[str]: lo que el panel debe enseñar sobre la extracción; solo los nuevos, ver `avisos_nuevos`).
    Si algún PDF no se puede leer (y alguno sí), además `documentos` (los legibles) e `ilegibles` (sus rutas), como
    espera el `Estado` del grafo: el informe los enseña «sin auditar». `documentos_info` y `parametros` los pide el grafo a
    `documentos()` y `parametros()`, que leen la misma caché."""
    if estado.get("demo", False):
        return {"requisitos": extraer(None, demo=True), "avisos": []}
    rutas = estado.get("documentos") or estado.get("documento")
    requisitos = extraer(rutas)
    salida = {"requisitos": requisitos, "avisos": avisos_nuevos(avisos(rutas), estado.get("avisos") or [])}
    pdfs = rutas_pdf(rutas)
    ilegibles = [str(r) for r in pdfs if extraer_o_aviso(r)[0] is None]
    if ilegibles and len(ilegibles) < len(pdfs):  # si no se lee ninguno, `documentos` no se toca: decide el grafo
        salida["documentos"] = [str(r) for r in pdfs if str(r) not in ilegibles]
        salida["ilegibles"] = ilegibles
    return salida


def avisos_nuevos(propios: list[str], previos: list[str]) -> list[str]:
    """Solo los avisos que aún no están en el estado, sin repetir y en orden: `Estado.avisos` los acumula
    (operator.add), así que devolver los de antes los duplicaría. El grafo ya los escribe en el log."""
    vistos = set(previos)
    out = []
    for a in propios:
        if a not in vistos:
            vistos.add(a)
            out.append(a)
    return out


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
    avs = avisos(rutas)
    (carpeta / "avisos.json").write_text(json.dumps(avs, ensure_ascii=False, indent=1), encoding="utf-8")
    n["avisos"] = len(avs)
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
          f"{n['clausulas_estandar']} apartados del estándar, {n['figuras']} figuras, {n['avisos']} avisos "
          f"en {time.time() - t0:.1f} s",
          file=sys.stderr)
