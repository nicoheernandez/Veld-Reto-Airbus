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

- **clasificacion**: una fila con una columna «Clasificación» (Confidencial, Restringido…) y columnas de control
  (cifrado, firma) cuyo valor es una negación seca («No», «Ninguno», no «No requerido») cuando el propio documento (una
  frase con ese nivel, ese control y una obligación) o la tabla de clasificación del estándar vigente (fila de ese nivel
  con el control a «Sí») lo exige → No cumple, en la ubicación de la fila. Una cabecera genérica («Cifrado») solo se
  da por exigida si se exigen a la vez en reposo y en tránsito (o la frase no distingue).
- **evidencia**: fila de una matriz de resultados con «Resultado» Conforme y «Evidencia» vacía o «—» → No verificable.
- **fecha_plan**: fila con «Fecha» anterior a la aprobación del plan que declara el propio informe («El plan … se aprobó
  el AAAA-MM-DD») → Inconsistencia. Las fechas se comparan en código.

La cláusula es la que declara el requisito citado y, si no hay requisito (o para la cobertura), la del patrón
(`CLAUSULA_POR_PATRON`). Cada hallazgo cita literalmente los dos lados: la fila y el requisito (o, si el requisito no
existe, la frase del informe que nombra el documento verificado).
"""

from __future__ import annotations

import logging
import re
from collections import Counter

from src.agentes.comun import apartar_celdas_dudosas
from src.agentes.reglas import CONFIANZA_REGLA, _fecha, _punto, _sin_acentos, _sin_metadato_requisito
from src.esquemas import Cita, Documento, Hallazgo, Parametro, Requisito, TipoClausula, TipoHallazgo, Veredicto

log = logging.getLogger("auditoria")

CLAUSULA_POR_PATRON = {"valor": "IS.I.OR.210", "matriz": "IS.I.OR.210", "cobertura": "IS.I.OR.210",
                       "clasificacion": "IS.I.OR.210", "evidencia": "IS.I.OR.210", "fecha_plan": "IS.I.OR.210"}
# Niveles de clasificación que piden protección (los bajos, «Público» e «Interno», no entran: el estándar no exige
# cifrado en reposo para ellos y una fila «Interno · No» no es un defecto).
NIVELES_PROTEGIDOS = ("confidencial", "restringid", "secret", "reservad")
NEGACION = {"no", "ninguno", "ninguna", "sin cifrar", "sin cifrado", "sin firma", "no cifrado", "no firmado"}
AFIRMACION = re.compile(r"^(si|obligatori|requerid|exigid|aes|tls)")
OBLIGACION = re.compile(r"\b(debe\w*|deber\w*|han de|ha de|van|iran|se exige|obligatori\w*|requier\w*|se cifra\w*)\b")
SIN_EVIDENCIA = {"", "—", "-", "–", "n/a", "ninguna", "ninguno", "sin evidencia"}
RE_APROBACION_PLAN = re.compile(r"\bplan\b[^.]{0,80}?\baprob\w*\s+(?:el\s+|en\s+|con fecha\s+)?"
                                r"(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{4})")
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


def _control(cabecera: str) -> tuple[str, str | None] | None:
    """('cifrado', 'reposo' | 'transito' | None) o ('firma', None) según la cabecera; None si no es un control."""
    h = _n(cabecera)
    if "firm" in h:
        return "firma", None
    if "cifr" in h:
        return "cifrado", "reposo" if "reposo" in h else "transito" if "transito" in h else None
    return None


def _nivel(valor: str | None) -> str | None:
    v = _n(valor)
    return next((n for n in NIVELES_PROTEGIDOS if v.startswith(n)), None)


def _frases(texto: str) -> list[str]:
    return [f.strip() for f in re.split(r"(?<=[.;])\s+|\n+", texto or "") if f.strip()]


class _Exigencias:
    """Qué controles se exigen a cada nivel: la tabla de clasificación del estándar vigente (filas con una columna
    «Nivel»/«Clasificación» y controles a «Sí») y las frases de obligación del propio documento o del estándar."""

    def __init__(self, requisitos: list[Requisito], documentos: list[Documento] | None):
        self.estandar = {d.codigo for d in documentos or [] if d.nivel == "estandar" and d.vigente is not False}
        self.tabla: dict[tuple[str, str, str | None], Requisito] = {}
        self.frases: dict[str, list[tuple[Requisito, str]]] = {}
        for r in requisitos:
            if r.documento in self.estandar and r.canal == "tabla" and r.columnas:
                col = _columna(r, "nivel", "clasific")
                nivel = _nivel(col[1]) if col else None
                for k, v in r.columnas.items():
                    if nivel and (c := _control(k)) and AFIRMACION.match(_n(v)):
                        self.tabla.setdefault((nivel, *c), r)
            elif r.canal == "prosa" and r.documento:
                for f in _frases(r.texto):
                    nf = _n(f)
                    if ("cifr" in nf or "firm" in nf) and _nivel_en(nf) and OBLIGACION.search(nf):
                        self.frases.setdefault(r.documento, []).append((r, f))

    def exige(self, documento: str, nivel: str, control: tuple[str, str | None]) -> list[tuple[Requisito, str]]:
        """Las citas que exigen ese control a ese nivel (vacío si nada lo exige)."""
        tipo, sub = control
        raiz = "firm" if tipo == "firma" else "cifr"
        out = []
        for d in [documento, *sorted(self.estandar - {documento})]:
            for r, f in self.frases.get(d, []):
                nf = _n(f)
                subs = {s for s in ("reposo", "transito") if s in nf}
                if raiz in nf and nivel in nf and (not subs or (sub in subs if sub else len(subs) == 2)):
                    out.append((r, f))
        filas = [self.tabla.get((nivel, tipo, sub))] if sub or tipo == "firma" else (
            [self.tabla.get((nivel, tipo, None))] if (nivel, tipo, None) in self.tabla else
            [self.tabla.get((nivel, tipo, "reposo")), self.tabla.get((nivel, tipo, "transito"))])
        if all(filas):
            out += [(f, f.texto) for i, f in enumerate(filas) if f not in filas[:i]]
        return out


def _nivel_en(texto_n: str) -> bool:
    return any(n in texto_n for n in NIVELES_PROTEGIDOS)


def _clasificacion(requisitos: list[Requisito], exig: _Exigencias) -> list[Hallazgo]:
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas or not r.documento or r.documento in exig.estandar:
            continue
        col = _columna(r, "clasific")
        nivel = _nivel(col[1]) if col else None
        if not nivel:
            continue
        fallos = [(k, v, c) for k, v in r.columnas.items() if (c := _control(k)) and _n(v) in NEGACION]
        citas_exig: list[tuple[Requisito, str]] = []
        negados = []
        for k, v, c in fallos:
            if ex := exig.exige(r.documento, nivel, c):
                negados.append(f"{k}: {v}")
                citas_exig += [e for e in ex if e not in citas_exig]
        if not negados:
            continue
        literal = f"{col[0]}: {col[1]} · " + " · ".join(negados)
        fuentes = [e for e in citas_exig if e[0].documento == r.documento][:2] + [
            e for e in citas_exig if e[0].documento != r.documento][:1]
        out.append(_hallazgo(
            r, TipoHallazgo.NO_CUMPLE, CLAUSULA_POR_PATRON["clasificacion"],
            f"Información «{col[1]}» con «{' · '.join(negados)}», pero se exige ese control para ese nivel: "
            + "; ".join(f"{e[0].documento}: «{e[1][:200]}»" for e in fuentes) + ".",
            [_cita(r, literal), *[_cita(e[0], e[1]) for e in fuentes]], "clasificacion",
            otros=[e[0] for e in fuentes]))
    return out


def _evidencia_y_fecha(requisitos: list[Requisito], ind: _Indice) -> list[Hallazgo]:
    """Matriz de resultados: «Conforme» sin evidencia; prueba fechada antes de aprobarse el plan del propio informe."""
    aprobado: dict[str, tuple[Requisito, str, object]] = {}
    for doc, prosa in ind.prosa_doc.items():
        for p in prosa:
            for f in _frases(p.texto):
                if (m := RE_APROBACION_PLAN.search(f)) and (d := _fecha(m.group(1))) and doc not in aprobado:
                    aprobado[doc] = (p, f, d)
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas or not r.documento:
            continue
        res = _columna(r, "resultado")
        if not res or not _n(res[1]).startswith("conforme"):
            continue
        ev = _columna(r, "evidencia")
        if ev and _n(ev[1]) in SIN_EVIDENCIA:
            lit = f"{res[0]}: {res[1]} · {ev[0]}: {ev[1] or 'vacía'}"
            out.append(_hallazgo(
                r, TipoHallazgo.NO_VERIFICABLE, CLAUSULA_POR_PATRON["evidencia"],
                f"Resultado «{res[1]}» sin evidencia asociada («{ev[0]}: {ev[1] or 'vacía'}»): no se puede comprobar.",
                [_cita(r, lit)], "evidencia"))
            continue
        fecha = next(((k, v) for k, v in r.columnas.items() if _n(k) == "fecha" or _n(k).startswith("fecha de ej")
                      or _n(k).startswith("fecha de prueba")), None)
        if fecha and r.documento in aprobado and (d := _fecha(fecha[1])) and d < aprobado[r.documento][2]:
            p, frase, d_plan = aprobado[r.documento]
            out.append(_hallazgo(
                r, TipoHallazgo.INCONSISTENCIA, CLAUSULA_POR_PATRON["fecha_plan"],
                f"Prueba fechada el {d.isoformat()}, {(d_plan - d).days} días antes de la aprobación del plan de "
                f"verificación ({d_plan.isoformat()}): «{frase}».",
                [_cita(r, f"{fecha[0]}: {fecha[1]}"), _cita(p, frase)], "fecha_plan", otros=[p]))
    return out


def aplicar(requisitos: list[Requisito], parametros: list[Parametro] | None = None,
            documentos: list[Documento] | None = None, previos: list[Hallazgo] | None = None) -> list[Hallazgo]:
    """Hallazgos de los cruces, ordenados por (documento, ubicación) y sin duplicados. `previos` (lo que ya han
    sacado las reglas y otros agentes, en el grafo) lo usa el cruce de plazos de las tablas de actividades
    (`plazos_tabla`) para no repetir un defecto en el mismo apartado o la misma fila."""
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
    out += _clasificacion(requisitos, _Exigencias(requisitos, documentos)) + _evidencia_y_fecha(requisitos, ind)
    try:  # tabla de actividades ↔ §n y ↔ STD: si falla, los demás cruces salen igual
        from src.agentes import plazos_tabla

        out += plazos_tabla.aplicar(requisitos, parametros, documentos, previos)
    except Exception as e:
        log.error("cruces.plazos_tabla: %s", type(e).__name__)
    vistos: set[tuple[str | None, str | None]] = set()
    unicos = []
    for h in sorted(out, key=lambda h: (h.documento or "", h.ubicacion or "")):
        if (h.documento, h.ubicacion) not in vistos:
            vistos.add((h.documento, h.ubicacion))
            unicos.append(h)
    for n, h in enumerate(unicos, 1):
        h.id = f"CRZ-{n:03d}"
    return apartar_celdas_dudosas(unicos, requisitos)  # apoyados en una celda dudosa del OCR → Requiere revisión


def nodo(estado: dict) -> dict:
    """Para el grafo (lo engancha el puesto 5): añade los hallazgos que no estén ya por (documento, ubicación)."""
    ya = {(h.documento, h.ubicacion) for h in estado["hallazgos"] if h.veredicto == Veredicto.NO_CUMPLE}
    nuevos = [h for h in aplicar(estado["requisitos"], estado.get("parametros"), estado.get("documentos_info"),
                                 estado["hallazgos"])
              if (h.documento, h.ubicacion) not in ya]
    return {"hallazgos": estado["hallazgos"] + nuevos}
