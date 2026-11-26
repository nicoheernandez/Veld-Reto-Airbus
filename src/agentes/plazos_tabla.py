"""Plazos de la tabla de actividades frente al texto de su apartado y frente a STD-SEC-001 (puesto 1, issue-18).

Sin red ni LLM. Todo se reconoce por las cabeceras y por la numeración, nunca por el nombre del documento:

- **tabla de actividades**: una tabla con una columna «Actividad» (o «Paso», «Tarea», «Etapa») y otra de plazo
  («Plazo», «Periodicidad», «Frecuencia»). Cada fila se une con el apartado que la describe: por su «N.º»
  (fila 6 de una tabla del §7 → §7.6) y, si no hay número, por el nombre normalizado (minúsculas, sin tildes ni
  artículos ni «(opcional)») con coincidencia difusa ≥ 0,85 contra el título del apartado. Si el número y el nombre
  señalan apartados distintos, o el nombre casa con más de uno, la unión es ambigua y no se emite nada.
- **plazo**: se normaliza a un rango en horas (`Plazo.min_h`–`Plazo.max_h`): horas, días naturales, días laborables
  (n laborables = n a n + 2·⌈n/5⌉ naturales), semanas, meses (28–31 días) y años, en cifra o en letra («cinco días
  laborables»), más «inmediato»/«sin demora» (0 h), «el mismo día» (0–24 h) y, solo si la celda es esa palabra,
  «diario», «semanal», «trimestral», «anual»… Cada plazo lleva su forma: `plazo` (máximo), `periodo` («cada …»),
  `min` («al menos …», «como mínimo …») o `antelacion` («… antes»), y el evento del que se cuenta («desde el cierre»).
- **tabla ↔ apartado** (Inconsistencia): la celda y el apartado tienen un único plazo cada uno, de la misma forma y
  del mismo evento (o sin evento), y sus rangos no se solapan → «§7.n ↔ Tabla K, «actividad»», con la cita de la celda
  y la frase del apartado. Lo que no es numérico («el plazo acordado», «según proceda», «periódicamente») no se
  compara; tampoco un máximo frente a un mínimo, ni dos eventos distintos (notificación frente a cierre).
- **celda ↔ estándar** (No cumple): la celda se compara con el `Parametro` de STD-SEC-001 del tema, elegido con la
  misma lógica que la prosa (`reglas._mejor_parametro_prosa`: vocabulario de la actividad y de su apartado, concepto
  cerca del número). Solo dispara si la celda es claramente más laxa (todo su rango por encima del máximo, o por
  debajo del mínimo); sin tema claro o sin parámetro de tiempo, no dispara. La cláusula es la del parámetro.

Antiduplicados: una fila da como mucho un hallazgo (primero el cruce con el apartado) y no se emite si ya hay uno
previo (reglas u otro agente) en el mismo documento y la misma ubicación, o en el mismo apartado §7.n o la misma fila,
con el mismo tipo. Las dos citas se comprueban en el momento contra el texto extraído (`trazabilidad`): si alguna no
está literalmente, no se emite.
"""

from __future__ import annotations

import difflib
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from src.agentes import reglas
from src.agentes.trazabilidad import verificar_en_documento
from src.esquemas import Cita, Documento, Hallazgo, Parametro, Requisito, TipoClausula, TipoHallazgo, Veredicto

CLAUSULA_POR_DEFECTO = "IS.I.OR.210"
SIMILITUD_MINIMA = 0.85
COLUMNAS_ACTIVIDAD = ("actividad", "paso", "tarea", "etapa")
COLUMNAS_PLAZO = ("plazo", "periodicidad", "frecuencia")
HORAS_DIA = 24.0

# ---------------------------------------------------------------- texto plano con las mismas posiciones


def plano(s: str) -> str:
    """Minúsculas y sin tildes, carácter a carácter: las posiciones son las del texto original (para citar)."""
    out = []
    for c in s:
        lc = c.lower() if len(c.lower()) == 1 else c
        out.append(unicodedata.normalize("NFKD", lc)[0])
    return "".join(out)


# ---------------------------------------------------------------- números en letra

_NUMEROS = {
    "cero": 0, "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
    "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15,
    "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiun": 21,
    "veintiuno": 21, "veintiuna": 21, "veintidos": 22, "veintitres": 23, "veinticuatro": 24, "veinticinco": 25,
    "veintiseis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29, "treinta": 30, "cuarenta": 40,
    "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100, "ciento": 100,
    "doscientos": 200, "doscientas": 200, "trescientos": 300, "trescientas": 300, "cuatrocientos": 400,
    "quinientos": 500, "seiscientos": 600, "setecientos": 700, "ochocientos": 800, "novecientos": 900, "mil": 1000,
}
_PALABRA_NUM = "|".join(sorted(_NUMEROS, key=len, reverse=True))
_NUM = rf"(?:\d+(?:[.,]\d+)?|(?:{_PALABRA_NUM})(?:\s+(?:y\s+)?(?:{_PALABRA_NUM}))*)"


def numero(texto: str) -> float | None:
    """'24' → 24, '1,5' → 1.5, 'cinco' → 5, 'trescientos sesenta y cinco' → 365; si no, None."""
    t = plano(texto).strip()
    if re.fullmatch(r"\d+(?:[.,]\d+)?", t):
        return float(t.replace(",", "."))
    total, parcial = 0, 0
    for w in t.split():
        if w == "y":
            continue
        if w not in _NUMEROS:
            return None
        if _NUMEROS[w] == 1000:
            total += max(parcial, 1) * 1000
            parcial = 0
        else:
            parcial += _NUMEROS[w]
    return float(total + parcial)


# ---------------------------------------------------------------- plazos

_UNIDAD = r"(?P<u>minutos?|min|horas?|h|dias?|jornadas?|semanas?|meses|mes|anos?|anios?)"
_CALIFICADOR = r"(?:\s+(?P<q>laborables?|habiles?|naturales?|de calendario))?"
RE_PLAZO = re.compile(rf"(?<![\w.,-])(?P<n>{_NUM})\s*{_UNIDAD}\b{_CALIFICADOR}")
RE_LISTA = re.compile(rf"(?<![\w.,-])(?P<lista>\d+(?:[.,]\d+)?(?:\s*(?:/|,|\by\b|\bo\b|\ba\b|-|–)\s*\d+(?:[.,]\d+)?)+)"
                      rf"\s*{_UNIDAD}\b{_CALIFICADOR}")
RE_CADA_UNO = re.compile(r"\bcada\s+(?P<u>mes|ano|semana|dia)\b")
RE_INMEDIATO = re.compile(r"\b(?:inmediat\w*|sin demora|sin dilacion)\b")
RE_MISMO_DIA = re.compile(r"\b(?:el|en el|dentro del) mismo dia\b")
_ADJETIVOS = {"diario": 1, "diaria": 1, "semanal": 7, "quincenal": 15, "mensual": 30, "bimestral": 60,
              "trimestral": 90, "cuatrimestral": 120, "semestral": 180, "anual": 365}
_ADJ_MESES = {"mensual": 1, "bimestral": 2, "trimestral": 3, "cuatrimestral": 4, "semestral": 6, "anual": 12}
RE_PERIODO_ANTES = re.compile(r"\bcada\s*$")
RE_MINIMO_ANTES = re.compile(r"\b(?:al menos|como minimo|un minimo de|minimo de|no menos de|durante al menos)\s*$")
RE_ANTELACION_DESPUES = re.compile(r"^\s*(?:de antelacion|antes\b)")
# El apartado dice que el plazo lo fija otro («en el plazo acordado con la autoridad», «el plazo que se fije»): el
# valor por defecto del estándar no es el tema y la celda no se compara con él.
RE_PLAZO_REMITIDO = re.compile(r"\bplazos?\s+(?:que\s+)?(?:se\s+)?(?:acord|fij|pact|conven|establec|determin)\w*")
RE_EVENTO = re.compile(r"^\s*(?:\([^)]*\)\s*)?,?\s*(?:desde|tras|despues de|a partir de|a contar desde|"
                       r"contad[oa]s? desde)\s+(?:el|la|los|las|su|sus|un|una)?\s*(?P<e>[a-z]+)")


@dataclass(frozen=True)
class Plazo:
    min_h: float
    max_h: float
    forma: str  # 'plazo' (máximo), 'periodo' («cada …»), 'min' («al menos …»), 'antelacion' («… antes»)
    evento: str | None  # raíz de la palabra de «desde el cierre», «tras la detección»…
    literal: str
    inicio: int
    fin: int

    def solapa(self, otro: "Plazo") -> bool:
        return self.min_h <= otro.max_h + 1e-9 and otro.min_h <= self.max_h + 1e-9

    def clave(self) -> tuple:
        return (round(self.min_h, 3), round(self.max_h, 3), self.forma)


def _rango(valor: float, unidad: str, calificador: str | None) -> tuple[float, float]:
    u = unidad.rstrip("s") if unidad not in ("meses", "mes") else "mes"
    if u in ("minuto", "min"):
        return valor / 60, valor / 60
    if u in ("hora", "h"):
        return valor, valor
    if u in ("dia", "jornada"):
        if calificador and calificador.startswith(("laborable", "habil")):
            return valor * HORAS_DIA, (valor + 2 * math.ceil(valor / 5)) * HORAS_DIA
        return valor * HORAS_DIA, valor * HORAS_DIA
    if u == "semana":
        return 7 * valor * HORAS_DIA, 7 * valor * HORAS_DIA
    if u == "mes":
        return 28 * valor * HORAS_DIA, 31 * valor * HORAS_DIA
    return 365 * valor * HORAS_DIA, 366 * valor * HORAS_DIA  # años


def _forma_y_evento(p: str, inicio: int, fin: int) -> tuple[str, str | None]:
    antes, despues = p[max(0, inicio - 30):inicio], p[fin:fin + 60]
    if RE_PERIODO_ANTES.search(antes):
        forma = "periodo"
    elif RE_MINIMO_ANTES.search(antes):
        forma = "min"
    elif RE_ANTELACION_DESPUES.match(despues):
        forma = "antelacion"
    else:
        forma = "plazo"
    m = RE_EVENTO.match(despues)
    return forma, (reglas._raiz(m.group("e")) if m else None)


def plazos(texto: str | None, celda: bool = False) -> list[Plazo]:
    """Plazos de un texto, en orden. Con `celda`, una palabra sola de periodicidad («Trimestral») también cuenta."""
    if not texto:
        return []
    p = plano(texto)
    out: list[Plazo] = []
    for m in RE_LISTA.finditer(p):  # «90 / 180 / 365 días»: un plazo por número, con la unidad del último
        for n in re.finditer(r"\d+(?:[.,]\d+)?", m.group("lista")):
            lo, hi = _rango(float(n.group(0).replace(",", ".")), m.group("u"), m.group("q"))
            out.append(Plazo(lo, hi, "plazo", None, texto[m.start():m.end()], m.start() + n.start(),
                             m.start() + n.end()))
    en_lista = [(m.start(), m.end()) for m in RE_LISTA.finditer(p)]
    for m in RE_PLAZO.finditer(p):
        if any(a <= m.start() < b for a, b in en_lista):
            continue
        valor = numero(m.group("n"))
        if valor is None:
            continue
        lo, hi = _rango(valor, m.group("u"), m.group("q"))
        forma, evento = _forma_y_evento(p, m.start(), m.end())
        out.append(Plazo(lo, hi, forma, evento, texto[m.start():m.end()], m.start(), m.end()))
    for m in RE_CADA_UNO.finditer(p):
        if any(o.inicio <= m.start("u") < o.fin for o in out):
            continue
        lo, hi = _rango(1, m.group("u"), None)
        out.append(Plazo(lo, hi, "periodo", _forma_y_evento(p, m.start(), m.end())[1],
                         texto[m.start():m.end()], m.start(), m.end()))
    for patron, rango in ((RE_INMEDIATO, (0.0, 0.0)), (RE_MISMO_DIA, (0.0, HORAS_DIA))):
        for m in patron.finditer(p):
            out.append(Plazo(*rango, "plazo", _forma_y_evento(p, m.start(), m.end())[1],
                             texto[m.start():m.end()], m.start(), m.end()))
    if celda and not out:
        palabra = p.strip().strip(".")
        if palabra in _ADJETIVOS:
            if palabra in _ADJ_MESES:
                lo, hi = _rango(_ADJ_MESES[palabra], "meses", None)
            else:
                lo, hi = _rango(_ADJETIVOS[palabra], "dias", None)
            ini = len(texto) - len(texto.lstrip())
            out.append(Plazo(lo, hi, "periodo", None, texto.strip(), ini, ini + len(texto.strip())))
    return sorted(out, key=lambda x: x.inicio)


def unico(ps: list[Plazo]) -> Plazo | None:
    """El plazo si todos los del texto son el mismo (mismo rango y forma); con varios distintos, None."""
    distintos = {x.clave(): x for x in ps}
    return next(iter(distintos.values())) if len(distintos) == 1 else None


def comparables(a: Plazo, b: Plazo) -> bool:
    """Misma forma (un máximo no se compara con un mínimo) y mismo evento, si los dos lo dicen."""
    return a.forma == b.forma and not (a.evento and b.evento and a.evento != b.evento)


def describe(x: Plazo) -> str:
    if x.min_h == x.max_h:
        return f"«{x.literal}»"
    return f"«{x.literal}» ({x.min_h / HORAS_DIA:g}–{x.max_h / HORAS_DIA:g} días naturales)"


# ---------------------------------------------------------------- unión fila ↔ apartado

_ARTICULOS = {"el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al", "a", "y", "e", "o", "en", "por",
              "para", "con"}


def nombre_normalizado(s: str | None) -> str:
    """'Auditoría del inventario (opcional)' → 'auditoria inventario'."""
    t = re.sub(r"\([^)]*\)", " ", plano(s or ""))
    return " ".join(w for w in re.findall(r"[a-z0-9]+", t) if w not in _ARTICULOS)


def similitud(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0


RE_NUM_APARTADO = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?\s+(.*)$")


def _apartados(prosa: list[Requisito]) -> dict[str, tuple[str, list[Requisito]]]:
    """{número: (título normalizado, requisitos de prosa de ese apartado)} a partir de `Requisito.seccion`."""
    out: dict[str, tuple[str, list[Requisito]]] = {}
    for r in prosa:
        m = RE_NUM_APARTADO.match(r.seccion or "")
        if m:
            out.setdefault(m.group(1), (nombre_normalizado(m.group(2)), []))[1].append(r)
    return out


def unir(fila: Requisito, actividad: str, num: str | None, seccion_tabla: str | None,
         apartados: dict[str, tuple[str, list[Requisito]]]) -> tuple[str, list[Requisito]] | None:
    """(número del apartado, sus requisitos) de la fila, o None si no hay unión o es ambigua."""
    nombre = nombre_normalizado(actividad)
    por_nombre = [k for k, (t, _) in apartados.items() if similitud(nombre, t) >= SIMILITUD_MINIMA]
    por_numero = None
    if num and re.fullmatch(r"\d+", num.strip()) and seccion_tabla:
        k = f"{seccion_tabla}.{int(num)}"
        por_numero = k if k in apartados else None
    if por_numero:
        if por_nombre and por_numero not in por_nombre:
            return None  # el número y el nombre señalan apartados distintos
        return por_numero, apartados[por_numero][1]
    if len(por_nombre) == 1:
        return por_nombre[0], apartados[por_nombre[0]][1]
    return None


# ---------------------------------------------------------------- hallazgos


def _columna(r: Requisito, palabras: tuple[str, ...]) -> tuple[str, str] | None:
    for k, v in r.columnas.items():
        if any(p in plano(k) for p in palabras):
            return k, (v or "").strip()
    return None


def _numero_fila(r: Requisito) -> str | None:
    for k, v in r.columnas.items():
        if re.fullmatch(r"n\.?\s*[ºo°]?\.?|num(?:ero)?\.?|#", plano(k).strip()):
            return (v or "").strip()
    return None


def _frase(texto: str, inicio: int, fin: int) -> str:
    """La frase del texto que contiene [inicio, fin): entre el punto o salto de línea anterior y el siguiente."""
    a = max(texto.rfind(". ", 0, inicio) + 2 if texto.rfind(". ", 0, inicio) >= 0 else 0,
            texto.rfind("\n", 0, inicio) + 1)
    siguientes = [i for i in (texto.find(". ", fin), texto.find("\n", fin)) if i >= 0]
    b = min(siguientes) if siguientes else len(texto)
    return texto[a:b].strip().rstrip(".")


def _primer_parrafo(r: Requisito) -> str:
    return reglas._sin_metadato_requisito(r.texto or "").split("\n", 1)[0]


def _clausula_documento(reqs_doc: list[Requisito]) -> str | None:
    """El punto de Part-IS que desarrolla el documento: el que cita su fila de referencias al Reglamento
    2023/203 o, si no, el más citado en el documento."""
    for r in reqs_doc:
        if "2023/203" in (r.texto or "") and (m := re.search(r"IS\.I\.OR\.\d{3}", r.texto or "")):
            return m.group(0)
    cuenta = Counter(m for r in reqs_doc for m in re.findall(r"IS\.I\.OR\.\d{3}", r.texto or ""))
    return cuenta.most_common(1)[0][0] if cuenta else None


def _rango_parametro(p: Parametro) -> tuple[float, float] | None:
    if p.unidad not in reglas.A_HORAS:
        return None
    unidad = {"minutos": "min", "horas": "h", "dias": "dias", "meses": "meses", "anios": "anos"}[p.unidad]
    calificador = "laborables" if re.search(r"\b(?:laborable|habil)", plano(p.texto)) else None
    return _rango(p.valor, unidad, calificador)


def mas_laxo(x: Plazo, p: Parametro) -> bool | None:
    """True si la celda es claramente más laxa que el parámetro; None si no se pueden comparar."""
    ref = _rango_parametro(p)
    if ref is None:
        return None
    if p.comparacion == "max" and x.forma in ("plazo", "periodo"):
        return x.min_h > ref[1] + 1e-9
    if p.comparacion == "min" and x.forma in ("min", "plazo"):  # «Conservación · 24 meses» es un mínimo
        return x.max_h < ref[0] - 1e-9
    return None


def _cita_estandar(p: Parametro, textos: dict[str, list[str]]) -> Cita | None:
    """Cita literal del parámetro, comprobada contra el texto del estándar («Parámetro · Valor» si es una fila)."""
    nombre, _, valor = p.texto.partition(": ")
    for literal in (p.texto, f"{nombre} · {valor}" if valor else None):
        if literal:
            c = Cita(clausula_id=p.fuente, texto_literal=literal, tipo=TipoClausula.ESTANDAR)
            if verificar_en_documento(c, textos):
                return c.model_copy(update={"verificada": True})
    return None


def _cita_doc(r: Requisito, literal: str, textos: dict[str, list[str]]) -> Cita | None:
    c = Cita(clausula_id=f"{r.documento} {r.id}", texto_literal=literal, tipo=TipoClausula.DOCUMENTO)
    return c.model_copy(update={"verificada": True}) if verificar_en_documento(c, textos) else None


def _hallazgo(fila: Requisito, tipo: TipoHallazgo, clausula: str, ubicacion: str, justificacion: str,
              citas: list[Cita], patron: str, otros: list[Requisito]) -> Hallazgo:
    return Hallazgo(
        id="PLZ-000", tipo=tipo, requisito_ids=[fila.id, *[o.id for o in otros]], veredicto=Veredicto.NO_CUMPLE,
        justificacion=justificacion, citas=citas, confianza=reglas.CONFIANZA_REGLA, documento=fila.documento,
        ubicacion=ubicacion, clausula=clausula, canal="cruzado" if otros else "tabla", origen="regla",
        texto_resaltado=citas[0].texto_literal, traza=[f"plazos_tabla: {patron}"],
    )


RE_APARTADO = re.compile(r"§\s?\d+(?:\.\d+)*")


def _apartados_de(ubicacion: str | None) -> set[str]:
    return {m.replace(" ", "") for m in RE_APARTADO.findall(ubicacion or "")}


def ya_emitido(previos: list[Hallazgo], documento: str, ubicacion: str, tipo: TipoHallazgo,
               apartado: str | None, tabla: str | None, actividad: str | None) -> bool:
    """Hay un hallazgo previo del mismo tipo en el mismo documento y la misma ubicación, el mismo apartado o la
    misma fila (misma tabla y misma actividad entre «»); o cualquiera en la misma ubicación exacta."""
    for h in previos:
        if h.documento != documento or h.veredicto != Veredicto.NO_CUMPLE:
            continue
        if (h.ubicacion or "") == ubicacion:
            return True
        if h.tipo != tipo:
            continue
        u = h.ubicacion or ""
        if apartado and f"§{apartado}" in _apartados_de(u):
            return True
        if tabla and actividad and re.search(rf"\b{re.escape(tabla)}\b", u) and f"«{actividad}»" in u:
            return True
    return False


def aplicar(requisitos: list[Requisito], parametros: list[Parametro] | None = None,
            documentos: list[Documento] | None = None, previos: list[Hallazgo] | None = None) -> list[Hallazgo]:
    """Hallazgos de plazos de las tablas de actividades. `previos`: lo que ya han sacado reglas y otros agentes
    (en el grafo); si no se pasa, se calcula la regla de prosa ↔ estándar para no repetirla."""
    estandar = {d.codigo for d in documentos or [] if d.nivel == "estandar"}
    tiempo = [p for p in parametros or [] if p.unidad in reglas.A_HORAS]
    if previos is None:
        previos = reglas.valor_prosa_vs_estandar(requisitos, parametros, documentos) if tiempo else []
    textos: dict[str, list[str]] = {}
    por_doc: dict[str, list[Requisito]] = {}
    for r in requisitos:
        textos.setdefault(r.documento or "", []).append(r.texto)
        por_doc.setdefault(r.documento or "", []).append(r)
    tablas: dict[tuple[str, str], list[Requisito]] = {}
    for r in requisitos:
        if (r.canal == "tabla" and r.columnas and r.documento and r.tabla and r.documento not in estandar
                and _columna(r, COLUMNAS_ACTIVIDAD) and _columna(r, COLUMNAS_PLAZO)):
            tablas.setdefault((r.documento, r.tabla), []).append(r)
    out: list[Hallazgo] = []
    for (doc, tabla), filas in tablas.items():
        reqs_doc = por_doc.get(doc, [])
        apartados = _apartados([r for r in reqs_doc if r.canal == "prosa"])
        clausula_doc = _clausula_documento(reqs_doc)
        for fila in filas:
            col_act, actividad = _columna(fila, COLUMNAS_ACTIVIDAD)
            col_plazo, valor = _columna(fila, COLUMNAS_PLAZO)
            celda = unico(plazos(valor, celda=True))
            if not actividad or celda is None or len(plazos(valor, celda=True)) != 1:
                continue
            union = unir(fila, actividad, _numero_fila(fila), (fila.seccion or "").strip() or None, apartados)
            literal_celda = f"{col_plazo}: {valor}"
            cita_celda = _cita_doc(fila, literal_celda, textos)
            if cita_celda is None:
                continue
            hecho = False
            if union:
                num_ap, prosa = union
                # del apartado, solo los plazos de la misma forma y el mismo evento que la celda («al menos 5 años»
                # frente a «al menos 12 meses», no «hasta 3 años después de la baja»); si quedan varios, ambiguo
                lado = [(r, x) for r in prosa for x in plazos(_texto_prosa(r)) if comparables(celda, x)]
                otro = unico([x for _, x in lado])
                if otro and not celda.solapa(otro):
                    req_prosa = next(r for r, x in lado if x.clave() == otro.clave())
                    texto = _texto_prosa(req_prosa)
                    frase = _frase(texto, otro.inicio, otro.fin)
                    cita_prosa = _cita_doc(req_prosa, frase, textos)
                    ubic = f"§{num_ap} ↔ {tabla}, «{actividad}»"
                    if cita_prosa and not ya_emitido(previos + out, doc, ubic, TipoHallazgo.INCONSISTENCIA,
                                                     num_ap, tabla, actividad):
                        tema = _parametro(actividad, valor, celda, req_prosa, tiempo)
                        clausula = clausula_doc or (tema.clausula if tema else None) or CLAUSULA_POR_DEFECTO
                        out.append(_hallazgo(
                            fila, TipoHallazgo.INCONSISTENCIA, clausula, ubic,
                            f"{tabla} fija para «{actividad}» un plazo de {describe(celda)}, pero el §{num_ap} dice "
                            f"{describe(otro)}: «{frase}». Los dos plazos no se solapan.",
                            [cita_celda, cita_prosa], "tabla_apartado", [req_prosa]))
                    hecho = True  # la fila ya tiene su defecto (emitido ahora o antes): no se compara con el estándar
            if hecho or not tiempo:
                continue
            prosa_fila = union[1][0] if union else None
            if union and any(RE_PLAZO_REMITIDO.search(plano(_primer_parrafo(r))) for r in union[1]):
                continue  # el apartado remite el plazo a otro («el plazo acordado con la autoridad»): sin tema
            if union and any(comparables(celda, x) and celda.solapa(x) for r in union[1] for x in plazos(_texto_prosa(r))):
                continue  # el apartado da el mismo plazo: el defecto es suyo (regla de prosa o auditor), no se repite
            tema = _parametro(actividad, valor, celda, prosa_fila, tiempo)
            if tema is None or not mas_laxo(celda, tema):
                continue
            cita_std = _cita_estandar(tema, textos)
            ubic = fila.ubicacion or f"{tabla}, «{actividad}»"
            num_ap = union[0] if union else None
            if cita_std is None or ya_emitido(previos + out, doc, ubic, TipoHallazgo.NO_CUMPLE, num_ap, tabla,
                                              actividad):
                continue
            out.append(_hallazgo(
                fila, TipoHallazgo.NO_CUMPLE, tema.clausula or clausula_doc or CLAUSULA_POR_DEFECTO, ubic,
                f"{tabla} fija para «{actividad}» un plazo de {describe(celda)}, más laxo que el de {tema.fuente} "
                f"(«{tema.texto}»).", [cita_celda, cita_std], "celda_estandar", []))
    for n, h in enumerate(out, 1):
        h.id = f"PLZ-{n:03d}"
    return out


def _texto_prosa(r: Requisito) -> str:
    return reglas._sin_metadato_requisito(r.texto or "")


MAX_FAMILIAS_PALABRA = 2


def _familia(p: Parametro) -> str:
    return p.clave.rsplit("_", 1)[0] if p.clave.rsplit("_", 1)[-1] in reglas._SEVERIDADES | {"mayor", "menor"} \
        else p.clave


def tema_claro(actividad: str, p: Parametro, tiempo: list[Parametro], apartado: str = "") -> bool:
    """El tema del parámetro es el de la fila. Palabras distintivas de su clave = las que no aparecen en las claves de
    más de `MAX_FAMILIAS_PALABRA` familias de parámetros («revisión» no lo es; «restauración» sí). Hace falta
    (a) que la actividad nombre al menos una y (b) que la actividad y su apartado cubran al menos la mitad: así
    «Notificación al titular» no es «notificación de incidentes por el proveedor»."""
    familias: dict[str, set[str]] = {}
    for q in tiempo:
        for t in reglas._tokens(q.clave.replace("_", " ")):
            familias.setdefault(t, set()).add(_familia(q))
    distintivas = {t for t in reglas._tokens(_familia(p).replace("_", " "))
                   if len(familias.get(t, ())) <= MAX_FAMILIAS_PALABRA}
    if not distintivas or not reglas._tokens(actividad) & distintivas:
        return False
    cubiertas = reglas._tokens(f"{actividad} {apartado}") & distintivas
    return 2 * len(cubiertas) >= len(distintivas)


def _parametro(actividad: str, valor: str, celda: Plazo, prosa: Requisito | None,
               tiempo: list[Parametro]) -> Parametro | None:
    """El `Parametro` del tema de la fila, con la lógica de la prosa: vocabulario de la actividad, de la celda y del
    primer párrafo de su apartado; el concepto tiene que estar cerca del número (en la actividad)."""
    if not tiempo:
        return None
    texto = f"{actividad}: {valor}"
    pos = len(actividad) + 2 + celda.inicio
    parrafo = _primer_parrafo(prosa) if prosa else ""
    contexto = f"{texto} {parrafo}"
    severidad = reglas._severidad_cercana(texto, pos + len(celda.literal))
    p = reglas._mejor_parametro_prosa(contexto, texto, pos, severidad, tiempo)
    if p is None or not tema_claro(actividad, p, tiempo, parrafo):
        return None
    if severidad:
        return p
    # Sin severidad en la celda, un parámetro con hermanos por severidad («…_mayor» / «…_menor») se compara con el
    # más laxo de la familia: no se adivina cuál toca.
    hermanos = [q for q in tiempo if _familia(q) == _familia(p) and q.comparacion == p.comparacion
                and _rango_parametro(q)]
    if len(hermanos) > 1:
        clave = (lambda q: _rango_parametro(q)[1]) if p.comparacion == "max" else (lambda q: -_rango_parametro(q)[0])
        return max(hermanos, key=clave)
    return p
