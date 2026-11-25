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


@dataclass
class Pdf:
    ruta: Path
    paginas: int
    textos: list[str]  # texto de cada página (orden de lectura)
    tablas: list[Tabla] = field(default_factory=list)
    escaneado: bool = False


def limpiar(texto: str | None) -> str:
    """Une líneas y espacios: 'ISMS-POL-\\nNIMBUS' → 'ISMS-POL-NIMBUS'; 'a \\n b' → 'a b'."""
    if not texto:
        return ""
    texto = re.sub(r"-\s*\n\s*", "-", texto)
    return " ".join(texto.split())


def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower().strip()


def _celda(page, bbox) -> str:
    if bbox is None:
        return ""
    import pymupdf

    r = pymupdf.Rect(bbox)
    r.x0 += 0.5
    r.x1 -= 0.5
    return limpiar(page.get_text("text", clip=r))


def _tablas_pagina(page, num: int) -> list[Tabla]:
    out = []
    for t in page.find_tables().tables:
        filas = [[_celda(page, c) for c in fila.cells] for fila in t.rows]
        filas = [f for f in filas if any(f)]
        if filas:
            out.append(Tabla(pagina=num, bbox=tuple(t.bbox), filas=filas))
    return out


def _tablas_documento(doc, con_texto: list[bool]) -> list[Tabla]:
    """Tablas de todas las páginas con texto.

    Primero con la estrategia de líneas (rápida, ~0,1 s/página). Si en todo el documento no sale ninguna tabla
    pero el texto tiene pies «Tabla N.», las tablas no tienen bordes (p. ej. PDF de LibreOffice) y se repite con
    el modelo de layout de pymupdf (~1,5 s/página), que es lo que las detecta.
    """
    import pymupdf

    def pasada(layout: bool) -> list[Tabla]:
        anterior = getattr(pymupdf, "_layout_enabled", None)
        pymupdf._layout_enabled = layout  # interruptor de pymupdf.layout (el público está en pymupdf4llm)
        try:
            return [t for i, page in enumerate(doc, start=1) if con_texto[i - 1] for t in _tablas_pagina(page, i)]
        finally:
            if anterior is not None:
                pymupdf._layout_enabled = anterior

    tablas = pasada(layout=False)
    if not tablas and any(RE_PIE_TABLA.search(page.get_text("text")) for page in doc):
        tablas = pasada(layout=True)
    return tablas


@lru_cache(maxsize=128)
def _leer_cache(ruta: str, mtime: float) -> Pdf:
    import pymupdf

    doc = pymupdf.open(ruta)
    textos = [page.get_text("text") for page in doc]
    con_texto = [len(t.strip()) >= MIN_CARACTERES_TEXTO or not page.get_images() for t, page in zip(textos, doc)]
    escaneado = doc.page_count > 0 and con_texto.count(False) * 2 >= doc.page_count
    tablas = [] if escaneado else _tablas_documento(doc, con_texto)
    pdf = Pdf(ruta=Path(ruta), paginas=doc.page_count, textos=textos, tablas=tablas, escaneado=escaneado)
    doc.close()
    return pdf


def leer(ruta: str | Path) -> Pdf:
    """Lee un PDF (texto por página y tablas). Se cachea en memoria por ruta y fecha de modificación."""
    p = Path(ruta).resolve()
    return _leer_cache(str(p), p.stat().st_mtime)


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
    titulo, cab = cabecera(pdf.textos[0] if pdf.textos else "")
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
    return [documento(r) for r in rutas_pdf(rutas)]


# ---------------------------------------------------------------- 2–4. Requisitos y parámetros (pendiente)


def parametros(rutas: list[str] | str | Path | None, demo: bool = False) -> list[Parametro]:
    """`Parametro` de STD-SEC-001 (el vigente) encontrado entre las rutas."""
    if demo:
        return cargar_fixture("parametros_ejemplo", Parametro)
    raise NotImplementedError("Paso 4 (STD-SEC-001 → Parametro): pendiente")


def extraer(rutas: list[str] | str | None, demo: bool = False) -> list[Requisito]:
    """Extrae los requisitos de uno o varios documentos (los 5 del reto se auditan juntos)."""
    if demo:
        return cargar_fixture("requisitos_ejemplo", Requisito)
    raise NotImplementedError("Pasos 2–3 (prosa y tablas → Requisito): pendiente")


def nodo(estado: dict) -> dict:
    rutas = estado.get("documentos") or estado.get("documento")
    requisitos = extraer(rutas, demo=estado.get("demo", False))
    return {"requisitos": requisitos}
