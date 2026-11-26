"""Declaraciones de seguridad de proveedores (cuestionario respondido): reglas en código, sin red ni LLM (puesto 1).

Una declaración se reconoce por su contenido, no por su nombre: una tabla con columnas «Pregunta» y «Respuesta…»
(el cuestionario). Sobre esos documentos se buscan cuatro patrones:

- **respuesta**: la respuesta a una pregunta que no empieza por «Sí», o un «Sí» con salvedad («salvo», «aunque»,
  «pero», «excepto», «parcialmente»…) → No cumple. «No aplica» / «N/A» no es defecto, y sin texto no hay evidencia.
- **subcontrata**: una fila de subcontratista cuya columna de autorización dice «Sin autorización», «No», «—»… frente
  a la pregunta que exige autorizar la subcontratación (se busca por su texto: «subcontrat» + «autoriz»). Si esa
  pregunta se responde «Sí», es una Inconsistencia y la ubicación lleva las dos («fila ↔ P-xx»). Si no se responde
  «Sí», ya la cubre el patrón «respuesta» y la fila no se repite.
- **certificado**: una certificación con «Válida hasta» / «Caducidad» / «Vencimiento» anterior a la fecha del
  documento. Inconsistencia si la prosa de su apartado la declara vigente; si no, No cumple.
- **formacion**: una «Última formación» más antigua que el plazo de formación de STD-SEC-001 (de `parametros`, nunca
  fijo aquí) en la fecha del documento. Inconsistencia si el cuestionario afirma que se renueva; si no, No cumple.

La cláusula es una por patrón (`CLAUSULA_POR_PATRON`), salvo cuando hay algo más concreto: la del requisito del anexo
que responde cada pregunta (si la declaración dice «… corresponde al requisito REQ-XXX del mismo número…») y la del
`Parametro` de formación. Todo hallazgo lleva al menos una cita literal del documento; los de fechas, también la del
estándar o la frase del documento con la que se contradicen.
"""

from __future__ import annotations

import calendar
import re
from datetime import date

from src.agentes.comun import apartar_celdas_dudosas
from src.agentes.reglas import CONFIANZA_REGLA, _fecha, _punto, _sin_acentos
from src.esquemas import Cita, Documento, Hallazgo, Parametro, Requisito, TipoClausula, TipoHallazgo, Veredicto

CLAUSULA_POR_PATRON = {
    "respuesta": "IS.I.OR.235",  # seguridad de la información en la relación con terceros
    "subcontrata": "IS.I.OR.235",
    "certificado": "IS.I.OR.235",
    "formacion": "IS.I.OR.240",  # formación y concienciación del personal
}
# «Sí» también como lo deja un escaneado ('S1', '5i', 'Sl', 'Si¿'), ya sin tildes ni mayúsculas.
RE_AFIRMA = re.compile(r"^\W*(?:si|s[1l|]|5[i1l])(?![a-z0-9])")
RE_SALVEDAD = re.compile(r"\b(salvo|aunque|pero|excepto|excepcion(?:es)?|parcial(?:es|mente)?|en parte|sin embargo|"
                         r"no obstante|salvedad(?:es)?|pendiente)\b")
RE_NO_APLICA = re.compile(r"^\W*(no aplica|n/?a|no procede)\b")
RE_NEGA_AUTORIZACION = re.compile(r"^\W*(sin\b|no\b|ninguna?\b|pendiente|por (?:solicitar|tramitar)|$)")
RE_ID_PREGUNTA = re.compile(r"\b([A-Z]{1,6})-(\d{1,4})\b")
CIFRA_OCR = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1"})


def id_ocr(valor: str) -> str:
    """ID con una O, l o I leída en lugar de una cifra en su parte numérica ('P-1O' → 'P-10'); si no, tal cual."""
    m = re.fullmatch(r"([A-Z]{1,6})-([\dOolI]{1,4})", valor)
    return f"{m.group(1)}-{m.group(2).translate(CIFRA_OCR)}" if m and re.search(r"\d", m.group(2)) else valor
RE_CORRESPONDENCIA = re.compile(r"requisito\s+([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*)\s+del\s+mismo\s+n[uú]mero", re.IGNORECASE)
CADUCIDAD = ("valida hasta", "valido hasta", "validez", "caducidad", "caduca", "vencimiento", "vence", "vigente hasta",
             "expira")
UNIDADES_TIEMPO = {"dias", "meses", "anios"}
RE_FORMACION = re.compile(r"\b(?:forma|formar|formacion)\b")  # palabra entera: «información» no cuenta


def _n(s: str | None) -> str:
    return " ".join(_sin_acentos(s or "").lower().split())


def _columna(r: Requisito, *palabras: str) -> tuple[str, str] | None:
    """(cabecera, valor) de la primera columna cuya cabecera contiene alguna de las palabras (sin tildes)."""
    for k, v in r.columnas.items():
        if any(p in _n(k) for p in palabras):
            return k, v or ""
    return None


def _es_pregunta(r: Requisito) -> bool:
    return r.canal == "tabla" and bool(r.columnas) and _columna(r, "pregunta") is not None \
        and _columna(r, "respuesta") is not None


def _id_pregunta(r: Requisito) -> str | None:
    for v in r.columnas.values():  # la columna de referencia: el primer valor con forma de ID
        if m := RE_ID_PREGUNTA.fullmatch(id_ocr((v or "").strip())):
            return f"{m.group(1)}-{m.group(2)}"
    m = RE_ID_PREGUNTA.match(r.id or "")
    return f"{m.group(1)}-{m.group(2)}" if m else None


def respuesta_afirmativa(texto: str) -> bool | None:
    """True si es un «Sí» sin salvedades, False si no, None si no hay respuesta que juzgar (vacía o «No aplica»)."""
    t = _n(texto)
    if not t or t in {"—", "-"} or RE_NO_APLICA.match(t):
        return None
    return bool(RE_AFIRMA.match(t)) and not RE_SALVEDAD.search(t)


def _sumar(d: date, valor: float, unidad: str) -> date:
    if unidad == "dias":
        return date.fromordinal(d.toordinal() + int(valor))
    meses = int(round(valor * (12 if unidad == "anios" else 1)))
    a, m = divmod(d.month - 1 + meses, 12)
    anio, mes = d.year + a, m + 1
    return date(anio, mes, min(d.day, calendar.monthrange(anio, mes)[1]))


def _cita(r: Requisito, literal: str) -> Cita:
    return Cita(clausula_id=f"{r.documento} {r.id}", texto_literal=literal, tipo=TipoClausula.DOCUMENTO)


def _hallazgo(r: Requisito, tipo: TipoHallazgo, clausula: str, justificacion: str, citas: list[Cita], patron: str,
              ubicacion: str | None = None, otros: list[Requisito] | None = None) -> Hallazgo:
    return Hallazgo(
        id="PRV-000", tipo=tipo, requisito_ids=[r.id, *[o.id for o in otros or []]], veredicto=Veredicto.NO_CUMPLE,
        justificacion=justificacion, citas=citas, confianza=CONFIANZA_REGLA, documento=r.documento,
        ubicacion=ubicacion or r.ubicacion or r.id, clausula=clausula, canal="tabla", origen="regla",
        documentos=sorted({o.documento for o in otros or [] if o.documento and o.documento != r.documento}),
        texto_resaltado=citas[0].texto_literal, traza=[f"proveedores: {patron}"],
    )


def ubicacion_pregunta(r: Requisito, pid: str | None) -> str:
    """La ubicación de una pregunta termina en su ID: si el extractor la desempató con el texto de la respuesta
    ('Tabla 5 (§6), P-10 (Los parches…)'), se corta ahí ('Tabla 5 (§6), P-10'), que es el formato de la clave."""
    u = r.ubicacion or r.id
    if pid and (m := re.search(rf"(?<![\w-]){re.escape(pid)}(?![\w-])", u)):
        return u[:m.end()]
    return u


def _una_por_pregunta(preguntas: list[Requisito]) -> list[Requisito]:
    """Una fila por (tabla, ID de pregunta): si el OCR dejó dos con el mismo ID, la más completa (más celdas llenas;
    a igualdad, la primera). No se distinguen por el texto de la respuesta."""
    elegidas: dict[tuple[str | None, str], Requisito] = {}
    orden: list[tuple[str | None, str]] = []
    for r in preguntas:
        clave = (r.tabla, _id_pregunta(r) or r.id)
        llenas = sum(bool((v or "").strip()) for v in r.columnas.values())
        if clave not in elegidas:
            orden.append(clave)
            elegidas[clave] = r
        elif llenas > sum(bool((v or "").strip()) for v in elegidas[clave].columnas.values()):
            elegidas[clave] = r
    return [elegidas[c] for c in orden]


class _Declaracion:
    """Lo que hace falta de un documento con cuestionario: sus filas, su fecha y la correspondencia con el anexo."""

    def __init__(self, codigo: str, reqs: list[Requisito], todos: list[Requisito], doc: Documento | None):
        self.codigo, self.reqs, self.doc = codigo, reqs, doc
        self.preguntas = _una_por_pregunta([r for r in reqs if _es_pregunta(r)])
        self.fecha = _fecha(doc.fecha) if doc else None
        prosa = " ".join(r.texto or "" for r in reqs if r.canal == "prosa")
        m = RE_CORRESPONDENCIA.search(prosa)
        self.prefijo_anexo = m.group(1).upper() if m else None
        self._todos = todos

    def requisito_anexo(self, id_pregunta: str | None) -> Requisito | None:
        if not (self.prefijo_anexo and id_pregunta):
            return None
        objetivo = f"{self.prefijo_anexo}-{id_pregunta.split('-')[1]}"
        return next((r for r in self._todos if r.id == objetivo and r.documento != self.codigo and r.canal == "prosa"),
                    None)

    def clausula(self, id_pregunta: str | None, patron: str) -> str:
        anexo = self.requisito_anexo(id_pregunta)
        return _punto(anexo, CLAUSULA_POR_PATRON[patron]) if anexo else CLAUSULA_POR_PATRON[patron]

    def pregunta_por_texto(self, *raices: str) -> Requisito | None:
        return next((p for p in self.preguntas if all(x in _n(_columna(p, "pregunta")[1]) for x in raices)), None)


def _respuestas(d: _Declaracion) -> list[Hallazgo]:
    out = []
    for r in d.preguntas:
        (_, pregunta), (_, resp) = _columna(r, "pregunta"), _columna(r, "respuesta")
        if respuesta_afirmativa(resp) is not False:
            continue
        pid = _id_pregunta(r)
        anexo = d.requisito_anexo(pid)
        parcial = bool(RE_AFIRMA.match(_n(resp)))
        citas = [_cita(r, resp.strip())] + ([_cita(anexo, anexo.texto)] if anexo else [])
        exige = f"; {anexo.id} ({anexo.documento}) exige: «{anexo.texto}»" if anexo else ""
        out.append(_hallazgo(
            r, TipoHallazgo.NO_CUMPLE, d.clausula(pid, "respuesta"),
            f"A «{pregunta.strip()}» ({pid or r.id}) el proveedor responde «{resp.strip()}»: "
            f"{'un «Sí» con salvedad' if parcial else 'no es un «Sí»'}, así que no cumple el requisito{exige}.",
            citas, "respuesta", ubicacion=ubicacion_pregunta(r, pid), otros=[anexo] if anexo else None))
    return out


def _subcontratas(d: _Declaracion) -> list[Hallazgo]:
    pregunta = d.pregunta_por_texto("subcontrat", "autoriz")
    out = []
    for r in d.reqs:
        if r.canal != "tabla" or not r.columnas or _es_pregunta(r):
            continue
        aut = _columna(r, "autoriz")
        if aut is None or not RE_NEGA_AUTORIZACION.match(_n(aut[1])):
            continue  # fila (la tabla entera no tiene columnas) con la autorización negativa o vacía
        valor = aut[1].strip() or "vacía"
        extra = "; ".join(f"{k}: {v}" for k, v in r.columnas.items() if k != aut[0] and _n(v) in {"no", "—", ""}
                          and "anexo" in _n(k))
        literal = f"{aut[0]}: {valor}" + (f"; {extra}" if extra else "")
        if pregunta is not None:
            resp = _columna(pregunta, "respuesta")[1]
            if respuesta_afirmativa(resp) is not True:
                continue  # la respuesta ya no es un «Sí»: la cubre el patrón «respuesta»
            pid = _id_pregunta(pregunta)
            out.append(_hallazgo(
                r, TipoHallazgo.INCONSISTENCIA, d.clausula(pid, "subcontrata"),
                f"Subcontratista con «{literal}», pero a «{_columna(pregunta, 'pregunta')[1].strip()}» ({pid}) el "
                f"proveedor responde «{resp.strip()}».",
                [_cita(r, literal), _cita(pregunta, resp.strip())], "subcontrata",
                ubicacion=f"{r.ubicacion} ↔ {pid}" if pid else None, otros=[pregunta]))  # la fila de la subcontrata
        else:
            out.append(_hallazgo(
                r, TipoHallazgo.NO_CUMPLE, CLAUSULA_POR_PATRON["subcontrata"],
                f"Subcontratista sin autorización del cliente: «{literal}».", [_cita(r, literal)], "subcontrata"))
    return out


def _certificados(d: _Declaracion) -> list[Hallazgo]:
    if d.fecha is None:
        return []
    out = []
    for r in d.reqs:
        if r.canal != "tabla" or not r.columnas or _es_pregunta(r):
            continue
        col = _columna(r, *CADUCIDAD)
        hasta = _fecha(col[1]) if col else None
        if hasta is None or hasta >= d.fecha:
            continue
        apartado = next((p for p in d.reqs if p.canal == "prosa" and p.id == f"§{r.seccion}" and "vigente" in _n(p.texto)),
                        None)
        literal = f"{col[0]}: {col[1].strip()}"
        citas = [_cita(r, literal)] + ([_cita(apartado, apartado.texto)] if apartado else [])
        contradice = f", aunque §{r.seccion} dice: «{apartado.texto}»" if apartado else ""
        out.append(_hallazgo(
            r, TipoHallazgo.INCONSISTENCIA if apartado else TipoHallazgo.NO_CUMPLE, CLAUSULA_POR_PATRON["certificado"],
            f"«{literal}»: caducada {(d.fecha - hasta).days} días antes de la fecha del documento ({d.doc.fecha})"
            f"{contradice}.", citas, "certificado", otros=[apartado] if apartado else None))
    return out


def parametro_formacion(parametros: list[Parametro] | None) -> Parametro | None:
    """El plazo de renovación de la formación del estándar: por vocabulario («formacion») y unidad de tiempo."""
    cands = [p for p in parametros or [] if "formacion" in _n(f"{p.clave} {p.texto}") and p.unidad in UNIDADES_TIEMPO
             and p.comparacion == "max"]
    return min(cands, key=lambda p: len(p.texto)) if cands else None


def _formacion(d: _Declaracion, parametros: list[Parametro] | None) -> list[Hallazgo]:
    p = parametro_formacion(parametros)
    if d.fecha is None or p is None:
        return []
    afirma = next((q for q in d.preguntas if RE_FORMACION.search(_n(_columna(q, "pregunta")[1]))
                   and respuesta_afirmativa(_columna(q, "respuesta")[1])), None)
    out = []
    for r in d.reqs:
        if r.canal != "tabla" or not r.columnas or _es_pregunta(r):
            continue
        col = _columna(r, "formacion")
        ultima = _fecha(col[1]) if col else None
        if ultima is None or _sumar(ultima, p.valor, p.unidad) >= d.fecha:
            continue
        literal = f"{col[0]}: {col[1].strip()}"
        citas = [_cita(r, literal), Cita(clausula_id=p.fuente, texto_literal=p.texto, tipo=TipoClausula.ESTANDAR)]
        if afirma:
            citas.append(_cita(afirma, _columna(afirma, "respuesta")[1].strip()))
        contradice = (f"; a «{_columna(afirma, 'pregunta')[1].strip()}» el proveedor responde "
                      f"«{_columna(afirma, 'respuesta')[1].strip()}»") if afirma else ""
        out.append(_hallazgo(
            r, TipoHallazgo.INCONSISTENCIA if afirma else TipoHallazgo.NO_CUMPLE,
            p.clausula or CLAUSULA_POR_PATRON["formacion"],
            f"«{literal}»: en la fecha del documento ({d.doc.fecha}) han pasado más de {p.valor:g} {p.unidad} y "
            f"{p.fuente} dice «{p.texto}»{contradice}.", citas, "formacion", otros=[afirma] if afirma else None))
    return out


def aplicar(requisitos: list[Requisito], parametros: list[Parametro] | None = None,
            documentos: list[Documento] | None = None) -> list[Hallazgo]:
    """Hallazgos de las declaraciones de proveedores, ordenados por (documento, ubicación) y sin duplicados."""
    docs = {d.codigo: d for d in documentos or []}
    por_doc: dict[str, list[Requisito]] = {}
    for r in requisitos:
        if r.documento:
            por_doc.setdefault(r.documento, []).append(r)
    out: list[Hallazgo] = []
    for codigo, reqs in por_doc.items():
        d = _Declaracion(codigo, reqs, requisitos, docs.get(codigo))
        if not d.preguntas:
            continue  # sin cuestionario no es una declaración de proveedor
        out += _respuestas(d) + _subcontratas(d) + _certificados(d) + _formacion(d, parametros)
    vistos: set[tuple[str | None, str | None]] = set()
    unicos = []
    for h in sorted(out, key=lambda h: (h.documento or "", h.ubicacion or "")):
        if (h.documento, h.ubicacion) not in vistos:
            vistos.add((h.documento, h.ubicacion))
            unicos.append(h)
    for n, h in enumerate(unicos, 1):
        h.id = f"PRV-{n:03d}"
    return apartar_celdas_dudosas(unicos, requisitos)  # apoyados en una celda dudosa del OCR → Requiere revisión


def nodo(estado: dict) -> dict:
    """Para el grafo (lo engancha el puesto 5): añade los hallazgos que no estén ya por (documento, ubicación)."""
    ya = {(h.documento, h.ubicacion) for h in estado["hallazgos"] if h.veredicto == Veredicto.NO_CUMPLE}
    nuevos = [h for h in aplicar(estado["requisitos"], estado.get("parametros"), estado.get("documentos_info"))
              if (h.documento, h.ubicacion) not in ya]
    return {"hallazgos": estado["hallazgos"] + nuevos}
