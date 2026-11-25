"""Detectores deterministas · puesto 3.

El enunciado lo pide expresamente: "para fechas y plazos, haced que el agente calcule con
código en lugar de «leer» la tabla". Además, la nota final se calcula sobre otro corpus con
la misma estructura y otros defectos: los patrones que se repiten en la clave de desarrollo
se detectan mejor con reglas generales que con prompts.

Aquí van las reglas que no necesitan LLM. Cada una devuelve `Hallazgo` con `origen="regla"`
y una cita literal del propio documento (que trazabilidad vuelve a comprobar).

Hechas (con tests):
- `recomendacion`: un control obligatorio redactado como «se recomienda» / «debería».
- `referencia_rota`: remite a un ID del mismo documento que no existe.
- `id_duplicado`: el mismo ID en dos requisitos distintos.
- `riesgo_mal_calculado`: P × I no corresponde al nivel de la fila.
- `residual_mayor_que_inherente`.
- `comparar_parametro`: compara un valor con un `Parametro` de STD-SEC-001 (con conversión de unidades).

Pendiente (ver docs/puestos/puesto-3.md): plazos en registros (vulnerabilidades, copias,
accesos, formación, auditorías) contra la fecha de corte; cruces entre registros (REG-PER ↔
REG-ACC ↔ REG-FOR, REG-VUL ↔ REG-EXC / REG-CAM); resúmenes que no cuadran con la tabla de
detalle; versiones de referencias frente a LISTA-DOC; valores de requisitos frente a STD-SEC-001.
"""

from __future__ import annotations

import re
from collections import Counter

from src.esquemas import Cita, Hallazgo, Parametro, Requisito, TipoClausula, TipoHallazgo

CONFIANZA_REGLA = 0.9
RE_RECOMENDACION = re.compile(r"\b(se recomienda|deber[ií]a|deber[ií]an|es aconsejable)\b", re.IGNORECASE)
RE_ID = re.compile(r"\b[A-Z][A-Z0-9]{1,4}(?:-[A-Z0-9]{2,4})?-\d{2,3}\b")
# Umbrales por defecto de P × I (1–5 × 1–5). Ojo: cada documento define su criterio en el propio apartado;
# el extractor debería leerlo y pasarlo aquí (`umbrales`).
UMBRALES_RIESGO = {"Alto": 15, "Medio": 8}
ORDEN_NIVEL = {"bajo": 0, "medio": 1, "alto": 2, "crítico": 3, "critico": 3}
A_HORAS = {"minutos": 1 / 60, "horas": 1, "dias": 24, "meses": 24 * 30, "anios": 24 * 365}


def _hallazgo(n: int, r: Requisito, tipo: TipoHallazgo, clausula: str, justificacion: str, literal: str,
              regla: str) -> Hallazgo:
    return Hallazgo(
        id=f"R-{regla}-{n:03d}", tipo=tipo, requisito_ids=[r.id], veredicto="No cumple",
        justificacion=justificacion, confianza=CONFIANZA_REGLA, documento=r.documento,
        ubicacion=r.ubicacion or r.id, clausula=clausula, canal=r.canal, origen="regla",
        citas=[Cita(clausula_id=f"{r.documento} {r.id}", texto_literal=literal, tipo=TipoClausula.DOCUMENTO)],
        texto_resaltado=literal, traza=[f"regla {regla}"],
    )


def _punto(r: Requisito, defecto: str = "IS.I.OR.210") -> str:
    m = re.search(r"IS\.I\.OR\.\d{3}", r.clausula_declarada or "")
    return m.group(0) if m else defecto


def recomendacion(requisitos: list[Requisito]) -> list[Hallazgo]:
    out = []
    for r in requisitos:
        if r.canal != "prosa" or not RE_ID.fullmatch(r.id):
            continue
        if m := RE_RECOMENDACION.search(r.texto):
            out.append(_hallazgo(len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r),
                                 f"Control obligatorio formulado como recomendación («{m.group(0)}»): no es exigible ni verificable.",
                                 m.group(0), "recomendacion"))
    return out


def referencia_rota(requisitos: list[Requisito]) -> list[Hallazgo]:
    out = []
    por_doc: dict[str | None, set[str]] = {}
    for r in requisitos:
        por_doc.setdefault(r.documento, set()).add(r.id)
    for r in requisitos:
        existentes = por_doc[r.documento]
        prefijo = r.id.rsplit("-", 1)[0] + "-"
        for ref in set(RE_ID.findall(r.texto)) | set(r.referencias):
            if ref.startswith(prefijo) and ref != r.id and ref not in existentes:
                out.append(_hallazgo(len(out) + 1, r, TipoHallazgo.TRAZABILIDAD, "—",
                                     f"Referencia cruzada rota: remite a {ref}, que no existe en el documento.", ref, "referencia"))
    return out


def id_duplicado(requisitos: list[Requisito]) -> list[Hallazgo]:
    cuenta = Counter((r.documento, r.id) for r in requisitos if r.canal == "prosa" and RE_ID.fullmatch(r.id))
    out, vistos = [], set()
    for r in requisitos:
        k = (r.documento, r.id)
        if cuenta.get(k, 0) > 1 and k not in vistos:
            vistos.add(k)
            out.append(_hallazgo(len(out) + 1, r, TipoHallazgo.TRAZABILIDAD, "—",
                                 "Identificador duplicado: el mismo ID se asigna a requisitos distintos.", r.id, "duplicado"))
    return out


def _col(r: Requisito, *nombres: str) -> str | None:
    bajo = {k.strip().lower(): v for k, v in r.columnas.items()}
    for n in nombres:
        if n in bajo:
            return bajo[n]
    return None


def nivel_por_pxi(p: int, i: int, umbrales: dict[str, int] = UMBRALES_RIESGO) -> str:
    v = p * i
    return "Alto" if v >= umbrales["Alto"] else "Medio" if v >= umbrales["Medio"] else "Bajo"


def riesgo_mal_calculado(requisitos: list[Requisito], umbrales: dict[str, int] = UMBRALES_RIESGO) -> list[Hallazgo]:
    out = []
    for r in requisitos:
        p, i, nivel = _col(r, "p", "probabilidad"), _col(r, "i", "impacto"), _col(r, "nivel")
        if not (p and i and nivel and p.strip().isdigit() and i.strip().isdigit()):
            continue
        esperado = nivel_por_pxi(int(p), int(i), umbrales)
        if esperado.lower() != nivel.strip().lower():
            out.append(_hallazgo(len(out) + 1, r, TipoHallazgo.INCONSISTENCIA, "IS.I.OR.205",
                                 f"Nivel de riesgo mal calculado: P={p} × I={i} = {int(p) * int(i)} corresponde a {esperado}, pero figura como {nivel}.",
                                 nivel.strip(), "pxi"))
    return out


def residual_mayor_que_inherente(requisitos: list[Requisito]) -> list[Hallazgo]:
    out = []
    for r in requisitos:
        inh, res = _col(r, "inherente", "riesgo inherente"), _col(r, "residual", "riesgo residual")
        if inh and res and ORDEN_NIVEL.get(res.strip().lower(), -1) > ORDEN_NIVEL.get(inh.strip().lower(), 9):
            out.append(_hallazgo(len(out) + 1, r, TipoHallazgo.INCONSISTENCIA, "IS.I.OR.210",
                                 f"El riesgo residual ({res}) supera al inherente ({inh}).", res.strip(), "residual"))
    return out


def comparar_parametro(valor: float, unidad: str, p: Parametro) -> bool:
    """True si el valor del documento respeta el parámetro del estándar (más exigente también vale)."""
    if unidad in A_HORAS and p.unidad in A_HORAS:
        valor, ref = valor * A_HORAS[unidad], p.valor * A_HORAS[p.unidad]
    elif unidad == p.unidad:
        ref = p.valor
    else:
        raise ValueError(f"Unidades no comparables: {unidad} / {p.unidad}")
    return {"max": valor <= ref, "min": valor >= ref, "igual": valor == ref}[p.comparacion]


REGLAS = [recomendacion, referencia_rota, id_duplicado, riesgo_mal_calculado, residual_mayor_que_inherente]


def aplicar(requisitos: list[Requisito]) -> list[Hallazgo]:
    return [h for regla in REGLAS for h in regla(requisitos)]


def nodo(estado: dict) -> dict:
    """Las reglas corren igual en demo y en real: no llaman a ningún servicio."""
    ya = {(h.documento, h.ubicacion) for h in estado["hallazgos"] if h.veredicto == "No cumple"}
    nuevos = [h for h in aplicar(estado["requisitos"]) if (h.documento, h.ubicacion) not in ya]
    return {"hallazgos": estado["hallazgos"] + nuevos, "reglas_hechas": True}
