"""Detectores deterministas · puesto 3.

El enunciado lo pide expresamente: "para fechas y plazos, haced que el agente calcule con
código en lugar de «leer» la tabla". Además, la nota final se calcula sobre otro corpus con
la misma estructura y otros defectos: los patrones que se repiten en la clave de desarrollo
se detectan mejor con reglas generales que con prompts.

Aquí van las reglas que no necesitan LLM. Cada una devuelve `Hallazgo` con `origen="regla"`
y una cita literal del propio documento (que trazabilidad vuelve a comprobar).

Hechas (con tests):
- `recomendacion`: un control obligatorio redactado como «se recomienda» / «debería».
- `referencia_rota`: remite a un ID que no existe en ningún documento del lote procesado.
- `id_duplicado`: el mismo ID en dos requisitos distintos.
- `riesgo_mal_calculado`: P × I no corresponde al nivel de la fila.
- `residual_mayor_que_inherente`.
- `comparar_parametro`: compara un valor con un `Parametro` de STD-SEC-001 (con conversión de unidades).
- `plazo_registro`: fila de tabla con fecha de inicio y de cierre (o abierta hasta la fecha de
  corte del documento); compara el plazo transcurrido con el `Parametro` de STD-SEC-001 que
  mejor encaja por vocabulario de cabecera, no por nombre de documento.
- `valor_prosa_vs_estandar`: número + unidad de tiempo en prosa frente al `Parametro` que corresponda.

Pendiente (ver docs/puestos/puesto-3.md, fase B): cruces entre registros (REG-PER ↔ REG-ACC ↔
REG-FOR, REG-VUL ↔ REG-EXC / REG-CAM); resúmenes que no cuadran con la tabla de detalle; fechas
imposibles (corrección antes de detección); versiones de referencias frente a LISTA-DOC.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import date

from src.esquemas import Cita, Documento, Hallazgo, Parametro, Requisito, TipoClausula, TipoHallazgo

CONFIANZA_REGLA = 0.9
RE_RECOMENDACION = re.compile(r"\b(se recomienda|deber[ií]a|deber[ií]an|es aconsejable)\b", re.IGNORECASE)
RE_ID = re.compile(r"\b[A-Z][A-Z0-9]{1,4}(?:-[A-Z0-9]{2,4})?-\d{2,3}\b")
# Umbrales por defecto de P × I (1–5 × 1–5). Ojo: cada documento define su criterio en el propio apartado;
# el extractor debería leerlo y pasarlo aquí (`umbrales`).
UMBRALES_RIESGO = {"Alto": 15, "Medio": 8}
NIVELES_RIESGO_VALIDOS = {"bajo", "medio", "alto"}
ORDEN_NIVEL = {"bajo": 0, "medio": 1, "alto": 2, "crítico": 3, "critico": 3}
A_HORAS = {"minutos": 1 / 60, "horas": 1, "dias": 24, "meses": 24 * 30, "anios": 24 * 365}

# ---------------------------------------------------------- Vocabulario (genérico, no por documento)

RE_PALABRA = re.compile(r"[a-z]+")
_VACIAS = {
    "de", "la", "el", "en", "los", "las", "un", "una", "se", "a", "por", "con", "que", "para",
    "no", "su", "al", "y", "del", "o", "es", "sin", "lo", "sus",
}
_INICIO_PALABRAS = {"deteccion", "apertura", "inicio", "solicitud", "baja", "alta", "creacion", "registro"}
_FIN_PALABRAS = {
    "cierre", "resolucion", "correccion", "revocacion", "respuesta", "fin", "completado",
    "remediacion", "parcheo", "restauracion", "aprobacion", "revision", "notificacion",
}
_ABIERTA_TOKENS = {"", "-", "—", "abierto", "pendiente", "encurso", "sincerrar", "nocerrado"}

RE_FECHA = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
RE_NUM_UNIDAD = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(horas|hora|d[ií]as|d[ií]a|meses|mes|a[ñn]os|a[ñn]o|minutos|minuto)\b",
    re.IGNORECASE,
)
_UNIDAD_CANON = {
    "hora": "horas", "horas": "horas",
    "dia": "dias", "día": "dias", "dias": "dias", "días": "dias",
    "mes": "meses", "meses": "meses",
    "ano": "anios", "año": "anios", "anos": "anios", "años": "anios",
    "minuto": "minutos", "minutos": "minutos",
}


def _sin_acentos(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _tokens(texto: str) -> set[str]:
    limpio = _sin_acentos(texto.lower())
    return {w for w in RE_PALABRA.findall(limpio) if len(w) > 2 and w not in _VACIAS}


def _mejor_parametro(contexto: str, parametros: list[Parametro]) -> Parametro | None:
    """El `Parametro` cuyo vocabulario (clave + texto) más se solapa con el contexto de la fila/frase.

    Nunca compara por nombre de documento: solo por palabras compartidas, así generaliza a otro corpus.
    """
    objetivo = _tokens(contexto)
    mejor, mejor_puntos = None, 0
    for p in parametros:
        puntos = len(objetivo & _tokens(f"{p.clave} {p.texto}"))
        if puntos > mejor_puntos:
            mejor, mejor_puntos = p, puntos
    return mejor


def _fecha(valor: str | None) -> date | None:
    if not valor:
        return None
    m = RE_FECHA.match(valor.strip())
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _normalizar_unidad(palabra: str) -> str:
    return _UNIDAD_CANON[_sin_acentos(palabra.lower())]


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
    """Falso positivo evitado: muchos documentos comparten convención de prefijo de ID
    (p. ej. varias especificaciones usan 'SRS-SEC-NNN'); una referencia que exista en OTRO
    documento del lote no es una referencia rota, es una referencia cruzada legítima. Solo se
    marca cuando el ID no aparece en ningún documento procesado.
    """
    out = []
    por_doc: dict[str | None, set[str]] = {}
    todos: set[str] = set()
    for r in requisitos:
        por_doc.setdefault(r.documento, set()).add(r.id)
        todos.add(r.id)
    for r in requisitos:
        existentes = por_doc[r.documento]
        prefijo = r.id.rsplit("-", 1)[0] + "-"
        for ref in set(RE_ID.findall(r.texto)) | set(r.referencias):
            if ref == r.id or ref in existentes or ref in todos:
                continue
            if ref.startswith(prefijo):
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
        if nivel.strip().lower() not in NIVELES_RIESGO_VALIDOS:
            continue  # vocabulario no reconocido (p. ej. "N/A"): no es un P×I mal calculado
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
        if not (inh and res):
            continue
        inh_n, res_n = ORDEN_NIVEL.get(inh.strip().lower()), ORDEN_NIVEL.get(res.strip().lower())
        if inh_n is None or res_n is None or res_n <= inh_n:
            continue  # vocabulario no reconocido: mejor no comparar que adivinar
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


def _col_e_indice(items: list[tuple[str, str]], palabras: set[str], desde: int = 0) -> tuple[int, str, str] | None:
    for idx in range(desde, len(items)):
        cab, val = items[idx]
        if _tokens(cab) & palabras:
            return idx, cab, val
    return None


def _valor_fecha_o_abierta(valor: str | None) -> tuple[date | None, bool]:
    """(fecha, abierta). Si la celda es '-', vacía, 'abierto'/'pendiente'… la fila sigue abierta.

    Si no es ni una fecha ni un token de "abierta" reconocido (p. ej. 'No aplica', 'Sí'), devuelve
    (None, False): no es interpretable y la fila se descarta en vez de adivinar.
    """
    if valor is None:
        return None, False
    plano = re.sub(r"\s+", "", _sin_acentos(valor.strip().lower()))
    if plano in _ABIERTA_TOKENS:
        return None, True
    primer_token = valor.strip().split()[0] if valor.strip() else ""
    return _fecha(primer_token), False


def plazo_registro(
    requisitos: list[Requisito],
    parametros: list[Parametro] | None = None,
    documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    """Filas de tabla con fecha de inicio y de cierre: el plazo se calcula con código (no lo
    "lee" el LLM) y se compara con el `Parametro` de STD-SEC-001 que mejor encaja por palabras
    de cabecera (nunca por nombre de documento). Si la fila sigue abierta, se mide hasta la
    fecha de corte del propio registro (`Documento.fecha`). Un plazo más exigente que el
    estándar no es defecto.
    """
    parametros_tiempo = [p for p in (parametros or []) if p.unidad in A_HORAS]
    if not parametros_tiempo:
        return []
    docs = {d.codigo: d for d in (documentos or [])}
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        items = list(r.columnas.items())
        inicio_col = _col_e_indice(items, _INICIO_PALABRAS)
        if inicio_col is None:
            continue
        idx_inicio, cab_inicio, val_inicio = inicio_col
        fin_col = _col_e_indice(items, _FIN_PALABRAS, desde=idx_inicio + 1)
        if fin_col is None:
            continue
        _, cab_fin, val_fin = fin_col
        inicio = _fecha(val_inicio.strip().split()[0]) if val_inicio and val_inicio.strip() else None
        if inicio is None:
            continue
        fin, abierta = _valor_fecha_o_abierta(val_fin)
        if abierta:
            doc = docs.get(r.documento)
            fin = _fecha(doc.fecha) if doc else None
        if fin is None:
            continue  # celda no interpretable (p. ej. "No aplica") o sin fecha de corte: no se adivina
        dias = (fin - inicio).days
        if dias < 0:
            continue  # fecha imposible: lo trata la regla de fase B, no esta
        parametro = _mejor_parametro(f"{cab_inicio} {cab_fin} {r.seccion or ''}", parametros_tiempo)
        if parametro is None:
            continue
        try:
            cumple = comparar_parametro(dias, "dias", parametro)
        except ValueError:
            continue
        if cumple:
            continue
        estado_fila = "sigue abierta a fecha de corte" if abierta else "cerrada"
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.NO_CUMPLE, parametro.clausula or _punto(r),
            f"{cab_inicio}: {val_inicio} → {cab_fin}: {fin.isoformat()} ({estado_fila}) = {dias} días; "
            f"supera el máximo de {parametro.valor} {parametro.unidad} de {parametro.fuente} («{parametro.texto}»).",
            f"{cab_inicio}: {val_inicio} · {cab_fin}: {val_fin or '(abierta)'}", "plazo",
        ))
    return out


def valor_prosa_vs_estandar(requisitos: list[Requisito], parametros: list[Parametro] | None = None) -> list[Hallazgo]:
    """Número + unidad de tiempo en prosa (p. ej. "se rotarán cada 12 meses") frente al `Parametro`
    de STD-SEC-001 que mejor encaja por vocabulario, igual que `plazo_registro` pero sin tabla.
    """
    parametros_tiempo = [p for p in (parametros or []) if p.unidad in A_HORAS]
    if not parametros_tiempo:
        return []
    out = []
    for r in requisitos:
        if r.canal != "prosa":
            continue
        for m in RE_NUM_UNIDAD.finditer(r.texto):
            valor = float(m.group(1).replace(",", "."))
            unidad = _normalizar_unidad(m.group(2))
            parametro = _mejor_parametro(f"{r.texto} {r.seccion or ''}", parametros_tiempo)
            if parametro is None:
                continue
            try:
                cumple = comparar_parametro(valor, unidad, parametro)
            except ValueError:
                continue
            if cumple:
                continue
            out.append(_hallazgo(
                len(out) + 1, r, TipoHallazgo.NO_CUMPLE, parametro.clausula or _punto(r),
                f"«{m.group(0)}» no respeta el máximo/mínimo de {parametro.valor} {parametro.unidad} "
                f"de {parametro.fuente} («{parametro.texto}»).",
                m.group(0), "valor_prosa",
            ))
    return out


REGLAS = [recomendacion, referencia_rota, id_duplicado, riesgo_mal_calculado, residual_mayor_que_inherente]


def aplicar(
    requisitos: list[Requisito],
    parametros: list[Parametro] | None = None,
    documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    out = [h for regla in REGLAS for h in regla(requisitos)]
    if parametros:
        out += valor_prosa_vs_estandar(requisitos, parametros)
        out += plazo_registro(requisitos, parametros, documentos)
    return out


def nodo(estado: dict) -> dict:
    """Las reglas corren igual en demo y en real: no llaman a ningún servicio.

    `parametros` y `documentos` son opcionales en el estado (puesto 5 los añadirá cuando el
    extractor los produzca); sin ellos, solo corren las 5 reglas que no dependen de STD-SEC-001.
    """
    ya = {(h.documento, h.ubicacion) for h in estado["hallazgos"] if h.veredicto == "No cumple"}
    nuevos = [
        h for h in aplicar(estado["requisitos"], estado.get("parametros"), estado.get("documentos_obj"))
        if (h.documento, h.ubicacion) not in ya
    ]
    return {"hallazgos": estado["hallazgos"] + nuevos, "reglas_hechas": True}
