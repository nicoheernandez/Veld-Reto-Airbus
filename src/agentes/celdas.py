"""Celdas dudosas del OCR (puesto 1, issue-16).

En una tabla escaneada, Document Intelligence puede leer mal una celda («RRE-2026-007» por «RFC-2026-007»,
«2026883-24», «2026-04-30 RECIBIDO» con el sello encima). Si una regla la compara, sale un falso positivo; si la
celda se vaciara, saltarían las reglas de «celda vacía». Aquí solo se **marca**: el texto se queda igual y
`Requisito.celdas_dudosas` = {cabecera: motivo}. Las reglas leen con `comun.valor_fiable(req, columna)`, que da
None para una celda marcada, y entonces no comparan (ni falso positivo ni «vacía»).

Solo se marcan tablas que vienen del OCR (`marcar_tabla` la llama el extractor con `pdf.ocr`): en un PDF con texto
ninguna celda es dudosa. Prima la precisión: cada motivo exige una anomalía de forma frente al resto de la columna,
no basta con una confianza baja (medido en n3 frente al limpio: la confianza por palabra de DI no separa lo mal leído
de lo bien leído; el «8» por «81» sale con 0,96–0,99 y «Sí» bien leídos con 0,40–0,50).

Motivos (`motivos_celda`):
- **sello**: texto de un sello estampado (`SELLOS`, configurable) dentro de la celda (en una columna de texto libre,
  solo si empieza por él: un sello al final deja leer la respuesta, que va delante).
- **celda vacía en una fila mal leída**: en una fila con alguna celda dudosa, una celda vacía de una columna que
  casi siempre va llena (el sello o el ruido taparon lo que había). Una celda vacía sin más nunca se marca.
- **varias fechas / varios códigos** en una celda de una columna que lleva uno.
- **fecha mal formada** (dígitos fuera de la forma AAAA-MM-DD[ HH:MM] o mes/día imposibles) o **fuera de rango**
  (año aislado a más de `MAX_DESVIO_ANIOS` del resto de la columna, o posterior al año del documento + 1).
- **código con otra forma o prefijo** que la mayoría de la columna (RRE- en una columna de RFC-AAAA-NNN), o con
  un tramo distinto donde la columna tiene uno fijo (RFC-2006-190 en una columna de RFC-2026-…).
- **variante de vocabulario**: en una columna de pocas respuestas («Sí»/«No»), un valor que no es ninguna pero
  está a una letra de una («Sf»).
- **número atípico con confianza baja**: otra cantidad de cifras que el resto de la columna y confianza de DI por
  debajo de `UMBRAL_CONFIANZA`.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date
from statistics import median
from typing import Callable

# Sellos que se estampan en documentos escaneados. Mayúsculas y palabra completa: «Recibido» como valor de una
# columna «Estado» no es un sello.
SELLOS = ("RECIBIDO", "COPIA CONTROLADA", "COPIA NO CONTROLADA", "CONTROLADO", "REGISTRO DE ENTRADA",
          "ENTRADA N.º", "ENTRADA Nº")
UMBRAL_CONFIANZA = 0.5  # solo para el número atípico (sola, la confianza no separa: ver el docstring)
MIN_CELDAS = 4  # celdas con valor que necesita una columna para tener «forma dominante»
FRACCION_TIPO = 0.6  # parte de las celdas con valor que deben tener la forma para dar tipo a la columna
FRACCION_DOMINANTE = 0.8  # parte de los códigos que deben compartir forma/prefijo para que el resto sea raro
FRACCION_TRAMO_FIJO = 0.9  # un tramo del código (p. ej. el año) igual en esta parte de la columna
FRACCION_LLENA = 0.9  # columna «casi siempre llena» (para la celda vacía en una fila con sello)
MAX_DESVIO_ANIOS = 5

_RE_SELLO = re.compile(r"(?<![\wÁÉÍÓÚÑ])(?:" + "|".join(re.escape(s) for s in SELLOS) + r")(?![\wÁÉÍÓÚÑ])")
_RE_FECHA = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?: (\d{2}):(\d{2}))?(?!\d)")
_RE_CODIGO = re.compile(r"(?<![\w-])[A-Z][A-Z0-9]{0,5}(?:-[A-Z0-9]+)+(?![\w-])")
_RE_NUMERO = re.compile(r"\d+(?:[.,]\d+)?\s*%?")


def tiene_sello(texto: str) -> bool:
    return bool(_RE_SELLO.search(texto or ""))


def _forma(codigo: str) -> str:
    return re.sub(r"[A-Z]", "A", re.sub(r"\d", "9", codigo))


def _prefijo(codigo: str) -> str:
    return codigo.split("-", 1)[0]


def _fechas_validas(texto: str) -> list[date]:
    out = []
    for m in _RE_FECHA.finditer(texto):
        try:
            out.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        except ValueError:
            pass
    return out


class PerfilColumna:
    """Lo que tiene en común una columna de una tabla: su tipo y su forma dominante."""

    def __init__(self, valores: list[str], anio_documento: int | None = None):
        self.valores = [v.strip() for v in valores]
        llenos = [v for v in self.valores if v]
        self.anio_documento = anio_documento
        self.tipo = "texto"
        self.anios: list[int] = []
        self.formas: Counter = Counter()
        self.prefijos: Counter = Counter()
        self.tramos_fijos: dict[int, str] = {}
        self.vocabulario: set[str] = set()
        self.cifras: Counter = Counter()
        if len(llenos) < MIN_CELDAS:
            return
        con_fecha = [v for v in llenos if _RE_FECHA.search(v)]
        codigos = [v for v in llenos if _RE_CODIGO.fullmatch(v)]
        numeros = [v for v in llenos if _RE_NUMERO.fullmatch(v)]
        if len(con_fecha) >= FRACCION_TIPO * len(llenos):
            self.tipo = "fecha"
            self.una_fecha = sum(len(_RE_FECHA.findall(v)) == 1 for v in con_fecha) >= FRACCION_DOMINANTE * len(con_fecha)
            self.anios = [f.year for v in con_fecha for f in _fechas_validas(v)]
        elif len(codigos) >= FRACCION_TIPO * len(llenos):
            self.tipo = "codigo"
            self.formas = Counter(_forma(c) for c in codigos)
            self.prefijos = Counter(_prefijo(c) for c in codigos)
            self.n_codigos = len(codigos)
            tramos = [c.split("-") for c in codigos]
            for i in range(max(len(t) for t in tramos)):
                cuenta = Counter(t[i] for t in tramos if len(t) > i)
                valor, n = cuenta.most_common(1)[0]
                if n >= FRACCION_TRAMO_FIJO * len(codigos) and n >= MIN_CELDAS:
                    self.tramos_fijos[i] = valor
        elif len(numeros) >= FRACCION_TIPO * len(llenos):
            self.tipo = "numero"
            self.cifras = Counter(len(re.match(r"\d+", v).group(0)) for v in numeros)
            self.n_numeros = len(numeros)
        else:
            cuenta = Counter(llenos)
            frecuentes = {v for v, n in cuenta.items() if n >= 3 and len(v) <= 4}
            if 2 <= len(frecuentes) <= 4 and sum(cuenta[v] for v in frecuentes) >= FRACCION_LLENA * len(llenos):
                self.tipo = "vocabulario"
                self.vocabulario = frecuentes

    def dominante(self, cuenta: Counter, total: int) -> str | None:
        if not cuenta:
            return None
        valor, n = cuenta.most_common(1)[0]
        return valor if n >= FRACCION_DOMINANTE * total else None


def _a_una_letra(a: str, b: str) -> bool:
    """Misma longitud y una sola letra distinta (sustitución: lo típico del OCR)."""
    return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1


def motivos_celda(texto: str, confianza: float | None, perfil: PerfilColumna) -> str | None:
    """Motivo por el que una celda de OCR es dudosa, o None si no hay nada raro. Conservador: sin anomalía de forma
    frente a su columna no marca nada."""
    v = (texto or "").strip()
    if not v:
        return None
    if (m := _RE_SELLO.search(v)) and (perfil.tipo != "texto" or not v[:m.start()].strip()):
        return "sello en la celda"  # en texto libre, solo si tapa el principio (donde va «Sí»/«No»)
    if perfil.tipo == "fecha":
        n = len(_RE_FECHA.findall(v))
        if n >= 2 and perfil.una_fecha:
            return "varias fechas en una celda"
        resto = _RE_FECHA.sub("", v)
        if re.search(r"\d", resto):
            return "fecha mal formada"
        if n and not _fechas_validas(v):
            return "fecha imposible de leer (mes o día)"
        for f in _fechas_validas(v):
            if perfil.anio_documento and f.year > perfil.anio_documento + 1:
                return "año posterior al documento"
            otros = list(perfil.anios)
            if f.year in otros:
                otros.remove(f.year)
            if len(otros) >= MIN_CELDAS and abs(f.year - median(otros)) > MAX_DESVIO_ANIOS \
                    and sum(abs(a - f.year) <= 2 for a in otros) < 2:
                return "año fuera de rango"
        return None
    if perfil.tipo == "codigo":
        codigos = _RE_CODIGO.findall(v)
        if len(codigos) >= 2:
            return "varios códigos en una celda"
        forma = perfil.dominante(perfil.formas, perfil.n_codigos)
        prefijo = perfil.dominante(perfil.prefijos, perfil.n_codigos)
        if not _RE_CODIGO.fullmatch(v):
            return "código mal formado" if re.search(r"\d", v) and (forma or prefijo) else None
        if prefijo and _prefijo(v) != prefijo:
            return f"prefijo distinto del de la columna ({prefijo}-)"
        if forma and _forma(v) != forma:
            return "código con otra forma que la columna"
        tramos = v.split("-")
        for i, fijo in perfil.tramos_fijos.items():
            if i < len(tramos) and tramos[i] != fijo and _forma(tramos[i]) == _forma(fijo):
                return f"tramo distinto del fijo de la columna ({fijo})"
        return None
    if perfil.tipo == "vocabulario":
        if v not in perfil.vocabulario and any(_a_una_letra(v, p) for p in perfil.vocabulario):
            return "variante de vocabulario"
        return None
    if perfil.tipo == "numero" and _RE_NUMERO.fullmatch(v):
        cifras = perfil.dominante(perfil.cifras, perfil.n_numeros)
        n = len(re.match(r"\d+", v).group(0))
        if cifras is not None and n != cifras and confianza is not None and confianza < UMBRAL_CONFIANZA:
            return "número atípico con confianza baja"
    return None


def marcar_tabla(cabecera: list[str], filas: list[list[str]],
                 confianza: Callable[[str], float | None] | None = None,
                 anio_documento: int | None = None, desde_columna: int = 1) -> list[dict[str, str]]:
    """{cabecera: motivo} por fila. La primera columna (el ID de la fila, que ya corrige el extractor) no se marca."""
    confianza = confianza or (lambda _t: None)
    perfiles = [PerfilColumna([f[j] if j < len(f) else "" for f in filas], anio_documento)
                for j in range(len(cabecera))]
    out = []
    for f in filas:
        marcas: dict[str, str] = {}
        for j in range(desde_columna, min(len(cabecera), len(f))):
            if (m := motivos_celda(f[j], confianza(f[j]), perfiles[j])):
                marcas[cabecera[j]] = m
        if marcas:  # el OCR ya leyó mal esta fila: una celda vacía donde la columna casi siempre lleva valor se perdió
            con_sello = any(m == "sello en la celda" for m in marcas.values())
            for j in range(desde_columna, min(len(cabecera), len(f))):
                if not f[j].strip() and _casi_llena(perfiles[j]):
                    marcas.setdefault(cabecera[j], "celda vacía en una fila con sello" if con_sello
                                      else "celda vacía en una fila mal leída")
        out.append(marcas)
    return out


def _casi_llena(perfil: PerfilColumna) -> bool:
    """La columna lleva valor en casi todas las filas (contando esta, que está vacía)."""
    llenos = sum(bool(v) for v in perfil.valores)
    return len(perfil.valores) >= MIN_CELDAS and llenos >= FRACCION_LLENA * (len(perfil.valores) - 1)


def clave_confianza(texto: str) -> str:
    """Clave para casar una celda ya corregida con la del OCR: solo letras y cifras, en minúsculas (las correcciones
    del extractor cambian guiones y espacios: 'P. 01' → 'P-01' tienen la misma clave)."""
    return re.sub(r"\W+", "", (texto or "").lower())
