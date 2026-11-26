"""Cruces tabla ↔ requisito y verificación ↔ especificación: reglas en código, sin red ni LLM (puesto 1).

Todo se reconoce por las cabeceras y por los IDs, nunca por el nombre del documento:

- **valor**: una fila con una columna «Requisito» (un ID de requisito de prosa) y otra de valor («Valor», «Plazo»,
  «Periodicidad», «Frecuencia») cuyos números no están en el texto del requisito citado → Inconsistencia, en
  «Tabla N (§x) ↔ ID» (los dos lados en la ubicación).
- **matriz**: una fila con «Requisito» y «Método» (matriz de verificación o informe de verificación). El documento
  verificado es el que contiene la mayoría de los IDs de esa tabla como requisitos de prosa (el propio documento o
  otro). Requisito que no existe en él → Trazabilidad incorrecta; método «N/A», «—» o vacío cuando el requisito declara
  su «Verif.» → No cumple; método distinto del «Verif.» del requisito → Inconsistencia, solo si los dos son métodos
  de catálogo (se repiten al menos 3 veces en el documento verificado o en la columna). Si el requisito no declara
  método, o es un texto suelto («revisión de logs»), no hay con qué comparar y no se emite.
- **cobertura**: un informe que verifica otro documento y deja fuera algunos de sus requisitos (cubre al menos el 75 %,
  así que pretende cubrirlos todos) → Cobertura faltante, una fila por tabla, en «Tabla N (§x), documento completo».

La cláusula es la que declara el requisito citado y, si no hay requisito (o para la cobertura), la del patrón
(`CLAUSULA_POR_PATRON`). Cada hallazgo cita literalmente los dos lados: la fila y el requisito (o, si el requisito no
existe, la frase del informe que nombra el documento verificado).
"""

from __future__ import annotations

import re
from collections import Counter

from src.agentes.reglas import CONFIANZA_REGLA, _punto, _sin_acentos, _sin_metadato_requisito
from src.esquemas import Cita, Documento, Hallazgo, Parametro, Requisito, TipoClausula, TipoHallazgo, Veredicto

CLAUSULA_POR_PATRON = {"valor": "IS.I.OR.210", "matriz": "IS.I.OR.210", "cobertura": "IS.I.OR.210"}
RE_ID_REQ = re.compile(r"[A-Z][A-Z0-9]{1,5}(?:-[A-Z0-9]{2,5})*-\d{2,4}")
RE_NUMERO = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?(?![\w])")
RE_VERIF = re.compile(r"Verif\.:\s*([^.·]+)")
COLUMNAS_VALOR = ("valor", "plazo", "periodicidad", "frecuencia")
SIN_METODO = {"", "—", "-", "–", "n/a", "na", "no aplica", "pendiente", "por definir"}
COBERTURA_MINIMA = 0.75
MIN_USOS_METODO = 3


def _n(s: str | None) -> str:
    return " ".join(re.sub(r"[^\w/ ]", " ", _sin_acentos(s or "").lower()).split())


def _columna(r: Requisito, *palabras: str) -> tuple[str, str] | None:
    for k, v in r.columnas.items():
        if any(p in _n(k) for p in palabras):
            return k, (v or "").strip()
    return None


CIFRA_OCR = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1"})


def id_ocr(valor: str) -> str:
    """ID con una O, l o I leída en lugar de una cifra en su último bloque ('IAM-SEC-O51' → 'IAM-SEC-051'); si no,
    tal cual. Solo se toca un bloque final de cifras y esas letras con al menos una cifra: 'LOG-INC-S2' no cambia."""
    m = re.fullmatch(r"(.+-)([\dOolI]{2,4})", valor)
    return m.group(1) + m.group(2).translate(CIFRA_OCR) if m and re.search(r"\d", m.group(2)) else valor


def _id_citado(r: Requisito) -> str | None:
    col = _columna(r, "requisito")
    if not col:
        return None
    ident = id_ocr(col[1])
    return ident if RE_ID_REQ.fullmatch(ident) else None


def _prefijo(ident: str) -> str:
    return ident.rsplit("-", 1)[0]


def numeros(texto: str) -> set[str]:
    """Números de un texto, sin los que forman parte de un ID ni de una cláusula ('C2L-SEC-075', 'IS.I.OR.210')."""
    t = re.sub(r"IS\.[A-Z]\.OR\.\d{3}", " ", RE_ID_REQ.sub(" ", texto))
    return {m.group(0).replace(",", ".") for m in RE_NUMERO.finditer(t)}


def verif(r: Requisito) -> str | None:
    m = RE_VERIF.search(r.texto or "")
    return m.group(1).strip() if m else None


def _cita(r: Requisito, literal: str) -> Cita:
    return Cita(clausula_id=f"{r.documento} {r.id}", texto_literal=literal, tipo=TipoClausula.DOCUMENTO)


def _hallazgo(r: Requisito, tipo: TipoHallazgo, clausula: str, justificacion: str, citas: list[Cita], patron: str,
              ubicacion: str | None = None, otros: list[Requisito] | None = None,
              verificado: str | None = None) -> Hallazgo:
    otros = [o for o in otros or [] if o is not None]
    return Hallazgo(
        id="CRZ-000", tipo=tipo, requisito_ids=[r.id, *[o.id for o in otros]], veredicto=Veredicto.NO_CUMPLE,
        justificacion=justificacion, citas=citas, confianza=CONFIANZA_REGLA, documento=r.documento,
        ubicacion=ubicacion or r.ubicacion or r.id, clausula=clausula, canal="cruzado", origen="regla",
        documentos=sorted({d for d in [*(o.documento for o in otros), verificado] if d and d != r.documento}),
        texto_resaltado=citas[0].texto_literal, traza=[f"cruces: {patron}"],
    )


class _Indice:
    def __init__(self, requisitos: list[Requisito]):
        self.prosa: dict[tuple[str, str], Requisito] = {}
        self.ids_por_doc: dict[str, list[str]] = {}
        for r in requisitos:
            if r.canal == "prosa" and r.documento and RE_ID_REQ.fullmatch(r.id or ""):
                if (r.documento, r.id) not in self.prosa:
                    self.prosa[(r.documento, r.id)] = r
                    self.ids_por_doc.setdefault(r.documento, []).append(r.id)
        self.tablas = {(r.documento, r.tabla): r for r in requisitos if r.canal == "tabla" and not r.columnas and r.tabla}
        self.prosa_doc: dict[str, list[Requisito]] = {}
        for r in requisitos:
            if r.canal == "prosa" and r.documento:
                self.prosa_doc.setdefault(r.documento, []).append(r)

    def verificado(self, filas: list[Requisito]) -> str | None:
        """El documento cuyos requisitos de prosa son la mayoría de los IDs que cita la tabla (o None)."""
        ids = [i for f in filas if (i := _id_citado(f))]
        cuenta = Counter(d for i in set(ids) for (d, j) in self.prosa if j == i)
        if not cuenta:
            return None
        propio = filas[0].documento
        doc, n = max(cuenta.items(), key=lambda kv: (kv[1], kv[0] == propio))
        return doc if n * 2 >= len(set(ids)) else None

    def ubic_tabla(self, r: Requisito) -> str:
        t = self.tablas.get((r.documento, r.tabla))
        return t.ubicacion if t and t.ubicacion else (r.ubicacion or r.id).split(", ")[0]

    def frase_que_nombra(self, documento: str, otro: str) -> Requisito | None:
        return next((p for p in self.prosa_doc.get(documento, []) if otro in (p.texto or "")), None)


def _valor(filas: list[Requisito], ind: _Indice) -> list[Hallazgo]:
    out = []
    for r in filas:
        ident, col = _id_citado(r), _columna(r, *COLUMNAS_VALOR)
        req = ind.prosa.get((r.documento, ident)) if ident else None
        if not (req and col and col[1]):
            continue
        en_tabla = numeros(col[1])
        texto_req = _sin_metadato_requisito(req.texto or "")
        if not en_tabla or en_tabla <= numeros(texto_req):
            continue
        literal = f"{col[0]}: {col[1]}"
        out.append(_hallazgo(
            r, TipoHallazgo.INCONSISTENCIA, _punto(req, CLAUSULA_POR_PATRON["valor"]),
            f"{ind.ubic_tabla(r)} da «{literal}» para {ident}, pero el requisito dice: «{texto_req}».",
            [_cita(r, literal), _cita(req, texto_req)], "valor", ubicacion=f"{ind.ubic_tabla(r)} ↔ {ident}",
            otros=[req]))
    return out


def _matriz(filas: list[Requisito], destino: str, ind: _Indice) -> list[Hallazgo]:
    out = []
    propio = filas[0].documento
    prefijos = {_prefijo(i) for i in ind.ids_por_doc.get(destino, [])}
    # Métodos «de catálogo»: los que se repiten (≥ 3) como Verif. del documento verificado o en la columna Método. Un
    # texto suelto («revisión de logs») no es un método con el que comparar.
    usos = Counter(_n(v) for i in ind.ids_por_doc.get(destino, []) if (v := verif(ind.prosa[(destino, i)])))
    usos.update(_n(m[1]) for f in filas if (m := _columna(f, "metodo")))
    catalogo = {m for m, n in usos.items() if n >= MIN_USOS_METODO and m not in SIN_METODO}
    for r in filas:
        ident, met = _id_citado(r), _columna(r, "metodo")
        if not ident or met is None:
            continue
        req = ind.prosa.get((destino, ident))
        if req is None:
            if _prefijo(ident) not in prefijos:
                continue  # el ID no tiene la forma de los del documento verificado: no se adivina
            frase = ind.frase_que_nombra(propio, destino) if destino != propio else None
            citas = [_cita(r, f"Requisito: {ident}")] + ([_cita(frase, frase.texto)] if frase else [])
            out.append(_hallazgo(
                r, TipoHallazgo.TRAZABILIDAD, CLAUSULA_POR_PATRON["matriz"],
                f"Se verifica {ident}, que no existe en {destino}"
                + (f" (el documento verificado: «{frase.texto[:160]}»)." if frase else "."),
                citas, "matriz", otros=[frase], verificado=destino))
            continue
        esperado = verif(req)
        if not esperado:
            continue
        lit_fila, lit_req = f"{met[0]}: {met[1] or 'vacío'}", f"Verif.: {esperado}"
        if _n(met[1]) in SIN_METODO:
            tipo, que = TipoHallazgo.NO_CUMPLE, "no tiene método de verificación"
        elif _n(esperado) in catalogo and _n(met[1]) in catalogo and not (
                _n(esperado) in _n(met[1]) or _n(met[1]) in _n(esperado)):  # 'Prueba' ~ 'prueba técnica'
            tipo, que = TipoHallazgo.INCONSISTENCIA, "se verifica con otro método"
        else:
            continue
        out.append(_hallazgo(
            r, tipo, _punto(req, CLAUSULA_POR_PATRON["matriz"]),
            f"{ident} {que} («{lit_fila}»), pero {req.documento} le asigna «{lit_req}».",
            [_cita(r, lit_fila), _cita(req, req.texto or lit_req)], "matriz", otros=[req]))
    return out


def _cobertura(filas: list[Requisito], destino: str, ind: _Indice) -> list[Hallazgo]:
    propio = filas[0].documento
    if destino == propio:
        return []
    todos = ind.ids_por_doc.get(destino, [])
    vistos = {i for f in filas if (i := _id_citado(f))}
    faltan = [i for i in todos if i not in vistos]
    if not faltan or not todos or (len(todos) - len(faltan)) < COBERTURA_MINIMA * len(todos):
        return []
    tabla = ind.tablas.get((propio, filas[0].tabla))
    frase = next((p for p in ind.prosa_doc.get(propio, []) if destino in (p.texto or "")), None)
    reqs = [ind.prosa[(destino, i)] for i in faltan]
    citas = ([_cita(frase, frase.texto)] if frase else []) + [_cita(q, q.texto) for q in reqs[:3]]
    if not citas:
        return []
    ancla = tabla or filas[0]
    return [_hallazgo(
        ancla, TipoHallazgo.COBERTURA, CLAUSULA_POR_PATRON["cobertura"],
        f"{ind.ubic_tabla(filas[0])} verifica {len(todos) - len(faltan)} de los {len(todos)} requisitos de {destino}; "
        f"faltan {len(faltan)}: {', '.join(faltan)}.",
        citas, "cobertura", ubicacion=f"{ind.ubic_tabla(filas[0])}, documento completo", otros=[frase, *reqs])]


def aplicar(requisitos: list[Requisito], parametros: list[Parametro] | None = None,
            documentos: list[Documento] | None = None) -> list[Hallazgo]:
    """Hallazgos de los cruces, ordenados por (documento, ubicación) y sin duplicados."""
    ind = _Indice(requisitos)
    por_tabla: dict[tuple[str, str], list[Requisito]] = {}
    for r in requisitos:
        if r.canal == "tabla" and r.columnas and r.documento and r.tabla and _id_citado(r):
            por_tabla.setdefault((r.documento, r.tabla), []).append(r)
    out: list[Hallazgo] = []
    for filas in por_tabla.values():
        out += _valor(filas, ind)
        if any(_columna(f, "metodo") for f in filas) and (destino := ind.verificado(filas)):
            out += _matriz(filas, destino, ind) + _cobertura(filas, destino, ind)
    vistos: set[tuple[str | None, str | None]] = set()
    unicos = []
    for h in sorted(out, key=lambda h: (h.documento or "", h.ubicacion or "")):
        if (h.documento, h.ubicacion) not in vistos:
            vistos.add((h.documento, h.ubicacion))
            unicos.append(h)
    for n, h in enumerate(unicos, 1):
        h.id = f"CRZ-{n:03d}"
    return unicos


def nodo(estado: dict) -> dict:
    """Para el grafo (lo engancha el puesto 5): añade los hallazgos que no estén ya por (documento, ubicación)."""
    ya = {(h.documento, h.ubicacion) for h in estado["hallazgos"] if h.veredicto == Veredicto.NO_CUMPLE}
    nuevos = [h for h in aplicar(estado["requisitos"], estado.get("parametros"), estado.get("documentos_info"))
              if (h.documento, h.ubicacion) not in ya]
    return {"hallazgos": estado["hallazgos"] + nuevos}
