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
- `cruce_personal_cuentas` (fase B): une filas de personal y de cuentas por la columna "Empleado"
  que ambas comparten (nunca por nombre de documento): cuenta activa de alguien que causó baja o
  cambio de función, cuenta revocada más tarde del plazo de STD-SEC-001, o cuenta de alguien que
  no figura en el registro de personal.
- `cruce_vulnerabilidad_excepcion_cambio` (fase B): une por el ID que cita la propia fila en sus
  columnas "Excepción"/"Cambio" (buscado en cualquier tabla del lote con columna "ID", nunca por
  nombre de documento): excepción inexistente, para otro sistema o vencida a fecha de corte;
  cambio inexistente o con otra fecha de implantación que la que declara la corrección.
- `fecha_imposible`: fin anterior a inicio en la misma fila (corrección antes de detección, cierre
  antes de apertura…), sin necesitar ningún `Parametro`.
- `recuento_resumen_vs_detalle`: una tabla resumen (categoría + número) frente al recuento real de
  una tabla de detalle del mismo documento que comparte columna por vocabulario.
- `cruce_acceso_formacion` (fase B): une REG-FOR ↔ REG-ACC por "Empleado", anclado siempre en la
  fila de formación: cuenta dada de alta antes de la formación inicial; puntuación de la
  evaluación de competencia por debajo del mínimo con la cuenta activa; formación caducada (más
  allá del plazo de STD-SEC-001) con la cuenta todavía activa; o cobertura faltante (cuenta activa
  de alguien que no figura en absoluto en REG-FOR — aquí no hay fila de formación que anclar, así
  que el hallazgo cita la propia fila de REG-ACC y usa el documento/tabla de cualquier fila de
  formación del lote para decir dónde "falta").
- `cruce_version_lista_doc` (fase B): una fila con columna "Código" que cita "versión X.Y" de otro
  documento del lote, frente a `Documento.vigente`/`.version` (ya resueltos contra LISTA-DOC por
  el extractor): versión no vigente, o código que no corresponde a ningún documento del lote.
- `plazo_evento_recurrente_por_sistema` (fase B, REG-BKP): un evento con fecha que se repite por
  sistema (p. ej. pruebas de restauración, o una copia fuera de línea por sistema) agrupado por
  (documento, tabla, sistema): plazo entre dos eventos consecutivos, antigüedad del último evento
  frente a la fecha de corte, o ningún evento interpretable registrado.
- `limite_vencido_con_estado_activo` (fase B, REG-KEY): una fila con un límite ya calculado por el
  propio documento (p. ej. "Límite de rotación") anterior a la fecha de corte, con "Estado" que
  sigue diciendo activa/activo.
- `cuenta_privilegiada_insegura` (REG-ACC): cuenta de Tipo "Privilegiada" sin MFA, o compartida
  sin titular individual.
- `revision_accesos_incoherente` (REG-ACC): más accesos "revocados" que "revisados" en la misma
  revisión, o firmada por alguien distinto del propietario del sistema.
- `vulnerabilidad_cerrada_sin_verificar` (REG-VUL): "Corrección" con fecha pero "Verificada" no
  es "Sí".
- `prueba_restauracion_incoherente` (REG-BKP): prueba fallida sin acción correctiva, resultado
  satisfactorio con tiempo real por encima del RTO, o copia fallida no repetida.
- `incidencia_copia_fuera_de_plazo` (REG-BKP): plazo entre "Fecha" y "Corregida" de una incidencia
  de copia frente al `Parametro` de reacción a un fallo puntual.
- `notificacion_incidente_fuera_de_plazo` (LOG-INC ↔ REG-NOT): un incidente "Notificable: Sí" sin
  ninguna notificación citada, o con una que no existe. El tercer defecto (fuera de plazo) está
  en el código pero desactivado en `aplicar()`: no hay `Parametro` real de "notificación a la
  autoridad" con el que calcularlo (ver el docstring de la función).
- `proveedor_declaracion_incoherente` (SUP-SEC-*, **desactivada**: ver "Pendiente" y su
  docstring): certificación caducada antes de la fecha de la declaración pero declarada vigente,
  o persona con acceso cuya última formación caducó más de lo que permite STD-SEC-001 en esa
  misma fecha.
- `riesgo_alto_sin_tratamiento` (EVR-*, Tabla 8 de las SRS): riesgo de "Nivel" "Alto" con
  "Tratamiento" "Ninguno"/"asumido": no se puede asumir sin más, tiene que tratarse.
- `seguimiento_accion_incoherente` (tabla de seguimiento de hallazgos o acciones, p. ej. auditorías
  internas): cerrada sin evidencia, "Verificado por" igual al "Responsable", o sigue abierta con su
  "Fecha límite" vencida a la fecha de corte del documento (o el propio documento ya dice "vencido"
  en el estado, sin "Fecha límite" que recalcular).
- `plazo_evaluacion_periodica` (evaluaciones de riesgos): prosa con la fecha de la evaluación
  anterior frente a la fecha de corte del documento (la evaluación actual), comparado con el
  `Parametro` de periodicidad de STD-SEC-001 que mejor encaje.
- `tratamiento_riesgo_vencido_sin_iniciar` (evaluaciones de riesgos): fila con "Plazo" y "Estado"
  cuyo plazo ya pasó la fecha de corte del informe y el tratamiento sigue "Planificado"/"Previsto"
  (nunca iniciado), sin ningún `Parametro`.
- `activo_riesgo_no_en_inventario` (evaluaciones de riesgos): el "Activo" de una fila del registro
  de riesgos no figura en la tabla de inventario de activos del mismo documento.
- `aceptacion_riesgo_residual_rol_incorrecto` (evaluaciones de riesgos): "Aceptado por" no es el
  rol que exige STD-SEC-001 — el rol se lee de la propia tabla de parámetros del estándar, nunca
  fijo en el código.
- `version_protocolo_insegura`: versión de TLS citada en prosa o en tabla (p. ej. "Protocolo de
  transporte: TLS 1.0 o superior") por debajo del mínimo de STD-SEC-001, leído por concepto
  ("tls" en la clave del `Parametro`), nunca fijo en el código.
- `responsabilidad_sin_definir` (tabla de responsabilidades compartidas, notificación o
  contactos, p. ej. entre las dos partes de una interfaz): "Parte"/"Responsable"/"Plazo"/
  "Contacto" es "No definido"/"Por definir"/"TBD"/"—"/vacío.
- `alcance_declarado_vs_tabla`: prosa que declara cubrir un rango de puntos IS.I.OR frente a una
  tabla de alcance del mismo documento (columna "Cláusula") a la que le faltan puntos del rango;
  el paso entre puntos se infiere de la propia tabla, nunca fijo.

Pendiente (ver docs/puestos/puesto-3.md, fase B) — sin probar contra la clave de desarrollo:
- `notificacion_incidente_fuera_de_plazo` no tiene ningún defecto en `clave_desarrollo.csv` (ni
  LOG-INC-2026, núcleo, ni REG-NOT-2026 están en los 19 documentos de la clave): validado solo
  con tests y a mano contra el corpus real (ver `notas-claude/estado.md`).
- `proveedor_declaracion_incoherente`: las declaraciones de proveedor (SUP-SEC-*) están
  escaneadas y no hay OCR en este entorno, así que no hay ninguna extracción real con la que
  validar; los nombres de columna son los que describe la clave en prosa, no confirmados.
  Quedan sin cubrir el resto de defectos de proveedores (subcontratista sin autorización pese a
  una respuesta "No" en un cuestionario, y el propio cuestionario de cumplimiento): cruces entre
  dos tablas de estructura desconocida sin extracción real con la que diseñarlos.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import date, datetime

from src.agentes.comun import apartar_celdas_dudosas, valor_fiable
from src.esquemas import Cita, Clausula, Documento, Hallazgo, Parametro, Requisito, TipoClausula, TipoHallazgo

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
    # "tras" (preposición, "después de") no es un concepto: aparece en el texto de casi cualquier
    # parámetro de plazo de STD-SEC-001 ("revocación TRAS baja...") y en casi cualquier frase de
    # plazo del documento ("bloquearse TRAS 2 horas de inactividad") solo por gramática, no porque
    # hablen del mismo control — falso positivo real (issue-36): "2 horas" de bloqueo de sesión
    # (C2L-SEC-026, MPS-SEC-028) emparejaba con "revocación tras baja o cambio de función" (24h) en
    # vez de con "bloqueo de sesión por inactividad" (15 min) solo por compartir "tras".
    "tras",
    # Unidades de tiempo y cuantificadores: aparecen en casi cualquier parámetro numérico de
    # STD-SEC-001 (24 horas, 72 horas, 6 meses…), así que por sí solas no indican que la frase
    # hable del MISMO concepto — si cuentan como solapamiento, "72 horas de notificación" empareja
    # con "24 horas de revocación" sin que tengan nada que ver (falso positivo visto en --demo).
    "hora", "dia", "mes", "ano", "anio", "minuto", "maximo", "maxima", "minimo", "minima",
}
# Palabras de cabecera, no nombres de documento (ver docs/puestos/puesto-3.md): se revisaron los 11 PDF
# reales de datos/corpus/05_registros_operativos/ para fijar este vocabulario.
# "alta" se descartó aposta: en REG-ACC-2026 empareja "Alta de la cuenta" con "Revocación" (antigüedad de
# la cuenta, no el plazo real que se cuenta desde la baja en REG-PER-2026: eso es un cruce de fase B).
_INICIO_PALABRAS = {"deteccion", "apertura", "inicio", "solicitud", "baja", "creacion", "registro", "anterior", "aprobacion"}
_FIN_PALABRAS = {
    "cierre", "resolucion", "correccion", "revocacion", "respuesta", "fin", "completado",
    "remediacion", "parcheo", "restauracion", "aprobacion", "revision", "notificacion", "vigente",
}
# Raíces, no palabras completas: así "abierta"/"abiertos" (género/número) y frases más largas como
# "Pendiente de cierre" o "Sigue en curso" también se reconocen, no solo la palabra suelta exacta.
_ABIERTA_RAICES = ("abiert", "pendient", "encurso", "sincerrar", "nocerrado")

RE_FECHA_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
RE_FECHA_DMY = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")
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
# Mínimo de palabras compartidas para aceptar un `Parametro`: una sola palabra en común (p. ej. "acceso")
# se repite en demasiados parámetros distintos del estándar y empareja mal.
MIN_PALABRAS_COMPARTIDAS = 2


def _sin_acentos(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _raiz(palabra: str) -> str:
    """Normaliza plurales simples del español para que 'críticas'/'crítica' o 'revisiones'/'revisión'

    solapen: sin esto, un plural en la cabecera o en el texto del estándar no empareja con el singular.
    """
    if len(palabra) >= 5 and palabra.endswith("es"):
        return palabra[:-2]
    if len(palabra) > 3 and palabra.endswith("s"):
        return palabra[:-1]
    return palabra


def _tokens(texto: str) -> set[str]:
    limpio = _sin_acentos(texto.lower())
    return {_raiz(w) for w in RE_PALABRA.findall(limpio) if len(w) > 2 and w not in _VACIAS}


def _mejor_parametro(contexto: str, parametros: list[Parametro]) -> Parametro | None:
    """El `Parametro` cuyo vocabulario (clave + texto) más se solapa con el contexto de la fila/frase.

    Nunca compara por nombre de documento: solo por palabras compartidas, así generaliza a otro corpus.
    Dos condiciones, no una: exige `MIN_PALABRAS_COMPARTIDAS` en total (una sola palabra genérica
    compartida, p. ej. "acceso", empareja con el parámetro equivocado) Y que el propio concepto del
    parámetro — una palabra de su `clave`, p. ej. "revocación" en "revocacion_accesos" — aparezca en
    la frase. Sin esto último, "72 horas de notificación" empareja con "24 horas de revocación" solo
    por compartir una unidad de tiempo y un cuantificador, que no dicen nada del concepto. En caso de
    duda (ninguna cláusula cumple ambas condiciones), no se devuelve nada: mejor no generar el hallazgo.
    """
    objetivo = _tokens(contexto)
    mejor, mejor_puntos = None, MIN_PALABRAS_COMPARTIDAS - 1
    for p in parametros:
        tokens_clave = _tokens(p.clave)
        if not (objetivo & tokens_clave):
            continue  # el concepto del parámetro no aparece en la frase: no se adivina
        puntos = len(objetivo & _tokens(f"{p.clave} {p.texto}"))
        if puntos > mejor_puntos:
            mejor, mejor_puntos = p, puntos
    return mejor


def _fecha(valor: str | None) -> date | None:
    """Admite 'AAAA-MM-DD' (con hora u otro sufijo detrás, p. ej. '2026-01-05 09:48') y 'DD/MM/AAAA'."""
    if not valor:
        return None
    v = valor.strip()
    for patron, orden in ((RE_FECHA_ISO, (1, 2, 3)), (RE_FECHA_DMY, (3, 2, 1))):
        m = patron.match(v)
        if m:
            try:
                return date(int(m.group(orden[0])), int(m.group(orden[1])), int(m.group(orden[2])))
            except ValueError:
                return None
    return None


def _normalizar_unidad(palabra: str) -> str | None:
    return _UNIDAD_CANON.get(_sin_acentos(palabra.lower()))


RE_HORA = re.compile(r"(\d{1,2}):(\d{2})")


def _fecha_hora(valor: str | None) -> datetime | None:
    """Como `_fecha`, pero conserva la hora si la celda la trae (p. ej. '2026-06-01 13:40'):

    hace falta para plazos en horas como la revocación de accesos, donde el día no basta.
    Sin hora en la celda, se asume 00:00 (siempre más exigente, nunca oculta un retraso real).
    """
    f = _fecha(valor)
    if f is None:
        return None
    m = RE_HORA.search(valor)
    hora, minuto = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    try:
        return datetime(f.year, f.month, f.day, hora, minuto)
    except ValueError:
        return None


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


# Vocabulario de «optativo» de `recomendacion` (issue-17): un control que el documento deja a voluntad. Cada
# patrón se midió por separado en los 75 PDF de desarrollo (ver src/agentes/NOTAS.md).
PATRONES_OPCIONAL = (
    re.compile(r"\b(?:opcional(?:es|mente)?|optativ[oa]s?)\b", re.IGNORECASE),
    # Solo si lo que «lo permite» son los recursos: «solo si el propietario lo permite» es una autorización.
    re.compile(r"\b(?:cuando|si)\b[^.;:]{0,40}?\b(?:recursos|disponibilidad|carga de trabajo|tiempo|presupuesto|"
               r"personal)\b[^.;:]{0,30}?\blo permit(?:e|en|a|an)\b", re.IGNORECASE),
    re.compile(r"\ben la medida de lo posible\b", re.IGNORECASE),
    re.compile(r"\b(?:si|cuando) (?:es|sea|resulte) posible\b", re.IGNORECASE),
)
# «no es opcional», «en ningún caso será opcional»: la negación justo antes, dentro de la misma frase.
RE_NEGACION_ANTES = re.compile(r"\b(?:no|nunca|jam[aá]s|ning[uú]n[oa]?|tampoco)\b[^.;:]{0,25}$", re.IGNORECASE)
# «solo si / únicamente si / siempre que / salvo que …»: condiciones de una autorización, no un control a voluntad.
RE_AUTORIZACION_ANTES = re.compile(r"\b(?:s[oó]lo|[uú]nicamente|siempre que|salvo que|excepto)\s*$", re.IGNORECASE)
RE_NOTA_EJEMPLO = re.compile(r"\s*(?:nota|ejemplo|p\.\s?ej)\b", re.IGNORECASE)
# Apartados donde «opcional» describe, no exige.
_APARTADOS_SIN_EXIGENCIA = {"definicion", "glosario", "terminologia", "abreviatura", "acronimo", "objeto",
                            "alcance", "ambito", "nota", "ejemplo"}
_ESTANDAR_PERMITE = re.compile(r"opcional|optativ|recomend|potestativ|voluntari", re.IGNORECASE)


def _titulos_apartado(requisitos: list[Requisito]) -> dict[tuple[str | None, str], str]:
    """(documento, sección) → título, de los apartados de prosa que solo traen su título («§4 | Definiciones»)."""
    out = {}
    for r in requisitos:
        texto = r.texto.strip()
        if r.canal == "prosa" and r.seccion and len(texto.split()) <= 8 and "." not in texto.rstrip("."):
            out.setdefault((r.documento, r.seccion), texto)
    return out


def _apartado_sin_exigencia(r: Requisito, titulos: dict[tuple[str | None, str], str]) -> bool:
    partes = (r.seccion or "").split(".")
    return any(_tokens(titulos.get((r.documento, ".".join(partes[:k])), "")) & _APARTADOS_SIN_EXIGENCIA
               for k in range(len(partes), 0, -1))


def _opcional_en(texto: str) -> re.Match | None:
    """Primer patrón de «optativo» de `texto` que no esté negado dentro de su frase."""
    for patron in PATRONES_OPCIONAL:
        for m in patron.finditer(texto):
            inicio = max(texto.rfind(".", 0, m.start()), texto.rfind(";", 0, m.start())) + 1
            antes = texto[inicio:m.start()]
            if not RE_NEGACION_ANTES.search(antes) and not RE_AUTORIZACION_ANTES.search(antes):
                return m
    return None


def _clausula_por_tema(*textos: str) -> str | None:
    """Punto de Part-IS por tema con `CLAUSULA_POR_TEMA` del extractor (la misma tabla que asigna la cláusula a los
    parámetros de STD-SEC-001): manda el primer texto con algún tema reconocible."""
    from src.agentes.extractor import clausula_parametro  # aquí: las reglas no cargan el extractor si no hace falta

    return clausula_parametro([], [("", t) for t in textos if t], modo="temas")[0]


def _estandar_lo_permite(frase: str, parametros: list[Parametro] | None) -> bool:
    """El `Parametro` de STD-SEC-001 del mismo tema deja ese punto como opcional o recomendado: no incumple."""
    p = _mejor_parametro(frase, parametros or [])
    return bool(p and _ESTANDAR_PERMITE.search(p.texto))


def recomendacion(requisitos: list[Requisito], parametros: list[Parametro] | None = None,
                  documentos: list[Documento] | None = None) -> list[Hallazgo]:
    """Control obligatorio formulado como recomendación («se recomienda», «debería») o como optativo («opcional»,
    «cuando la disponibilidad de recursos lo permita», «en la medida de lo posible»). Una sola fila por requisito.

    Lo optativo se mira también en los apartados de prosa sin ID (§7.n de un procedimiento), salvo en definiciones,
    glosario, objeto, alcance, notas o ejemplos, con la frase negada («no es opcional») o cuando STD-SEC-001 deja
    ese mismo punto como opcional o recomendado. Lo de «se recomienda» no cambia.

    Cláusula de lo optativo: la que declara el requisito; si no declara ninguna, la del tema (`CLAUSULA_POR_TEMA`
    del extractor) de la frase, del título del apartado o del título del documento, en ese orden; si no, .210.
    """
    titulos = _titulos_apartado(requisitos)
    titulo_doc = {d.codigo: d.titulo for d in documentos or []}
    out = []
    for r in requisitos:
        if r.canal != "prosa":
            continue
        if RE_ID.fullmatch(r.id) and (m := RE_RECOMENDACION.search(r.texto)):
            out.append(_hallazgo(len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r),
                                 f"Control obligatorio formulado como recomendación («{m.group(0)}»): no es exigible ni verificable.",
                                 m.group(0), "recomendacion"))
            continue
        if RE_NOTA_EJEMPLO.match(r.texto) or _apartado_sin_exigencia(r, titulos) or not (m := _opcional_en(r.texto)):
            continue
        frase = _clausula_local(r.texto, m.start()).strip()
        if _estandar_lo_permite(frase, parametros):
            continue
        clausula = _punto(r, "") or _clausula_por_tema(
            frase, titulos.get((r.documento, r.seccion or ""), ""), titulo_doc.get(r.documento, "")) or "IS.I.OR.210"
        out.append(_hallazgo(len(out) + 1, r, TipoHallazgo.NO_CUMPLE, clausula,
                             f"Control obligatorio formulado como optativo («{frase}»): no es exigible ni verificable.",
                             frase, "recomendacion"))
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
        inh, res = _col(r, "inherente", "riesgo inherente", "nivel"), _col(r, "residual", "riesgo residual")
        if not (inh and res):
            continue
        inh_n, res_n = ORDEN_NIVEL.get(inh.strip().lower()), ORDEN_NIVEL.get(res.strip().lower())
        if inh_n is None or res_n is None or res_n <= inh_n:
            continue  # vocabulario no reconocido: mejor no comparar que adivinar
        out.append(_hallazgo(len(out) + 1, r, TipoHallazgo.INCONSISTENCIA, "IS.I.OR.210",
                             f"El riesgo residual ({res}) supera al inherente ({inh}).", res.strip(), "residual"))
    return out


_PARTE_PALABRAS = {"parte"}
_RESPONSABILIDAD_PALABRAS = {"responsabilidad"}
_CONTACTO_PALABRAS = {"contacto"}
# Sets propios (no los compartidos _RESPONSABLE_PALABRAS/_PLAZO_PALABRAS, definidos más abajo en
# el archivo): esta lista se evalúa al cargar el módulo, antes de que existan esos nombres.
_ROL_O_PLAZO_PALABRAS = (_PARTE_PALABRAS, {"responsable"}, {"plazo"}, _CONTACTO_PALABRAS)
_INDEFINIDO_RAICES = {"nodefinido", "pordefinir", "tbd"}


def _es_indefinido(valor: str | None) -> bool:
    if valor is None:
        return True
    compacto = re.sub(r"[^a-z0-9]", "", _sin_acentos(valor.strip().lower()))
    return compacto == "" or compacto in _INDEFINIDO_RAICES


def responsabilidad_sin_definir(requisitos: list[Requisito]) -> list[Hallazgo]:
    """Tabla de responsabilidades compartidas, notificación o contactos (reconocida por tener una

    columna "Responsabilidad" o "Parte" — nunca por nombre de documento, p. ej. la tabla de
    responsabilidades entre las dos partes de una interfaz): una fila cuyo "Parte"/"Responsable"/
    "Plazo"/"Contacto" es "No definido", "Por definir", "TBD", "—" o está vacío es una
    responsabilidad sin asignar, no verificable — riesgo de interfaz (o de notificación) sin
    gestionar. Sin "Responsabilidad" ni "Parte" en la fila, no es esta tabla: no se adivina (un
    "Responsable" vacío en una tabla de procedimiento o de riesgos es asunto de otra regla, si lo
    es de alguna).
    """
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        if not (_col_por_palabras(r, _RESPONSABILIDAD_PALABRAS) or _col_por_palabras(r, _PARTE_PALABRAS)):
            continue
        indefinidos = [c for palabras in _ROL_O_PLAZO_PALABRAS if (c := _col_por_palabras(r, palabras))
                      and _es_indefinido(c[1])]
        if not indefinidos:
            continue
        descripcion = _col_por_palabras(r, _RESPONSABILIDAD_PALABRAS)
        tema = f" para «{descripcion[1]}»" if descripcion else ""
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.COBERTURA, _punto(r, "IS.I.OR.205"),
            f"No se define {' ni '.join(c[0].lower() for c in indefinidos)}{tema}: responsabilidad "
            "sin asignar, riesgo sin gestionar.",
            f"{indefinidos[0][0]}: {indefinidos[0][1]}", "responsabilidad_indefinida",
        ))
    return out


RE_RANGO_CLAUSULAS = re.compile(r"IS\.I\.OR\.(\d{3})\s*(?:a|y|-)\s*IS\.I\.OR\.(\d{3})", re.IGNORECASE)
RE_CLAUSULA_IS = re.compile(r"IS\.I\.OR\.(\d{3})", re.IGNORECASE)
_CLAUSULA_COL_PALABRAS = {"clausula"}


def alcance_declarado_vs_tabla(requisitos: list[Requisito]) -> list[Hallazgo]:
    """Prosa que declara cubrir un rango de puntos IS.I.OR (p. ej. "cubierto todas las cláusulas

    de Part-IS.I.OR, IS.I.OR.200 a IS.I.OR.260") frente a una tabla de alcance del MISMO
    documento (columna "Cláusula" con valores IS.I.OR.xxx, reconocida por vocabulario de cabecera,
    nunca por nombre de documento): si a la tabla le faltan puntos dentro del rango declarado, es
    una inconsistencia entre lo que el documento AFIRMA cubrir y lo que de verdad tiene registrado.
    El paso entre puntos (normalmente 5) se infiere del salto mínimo entre los propios valores
    presentes en la tabla, nunca asumido fijo: así generaliza a un estándar con otro paso. Con
    menos de dos puntos presentes dentro del rango no hay con qué inferir el paso: no se adivina.
    """
    alcance_por_doc: dict[str, tuple[str, set[int]]] = {}
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        col = _col_por_palabras(r, _CLAUSULA_COL_PALABRAS)
        if not col or not col[1]:
            continue
        m = RE_CLAUSULA_IS.search(col[1])
        if not m:
            continue
        # Del `ubicacion` de la fila (p. ej. "Tabla 1 (§2), «IS.I.OR.200»"), no de `r.tabla`: éste
        # último no lleva el apartado ("Tabla 1"), y la clave espera "Tabla 1 (§2)".
        ubic_tabla = (r.ubicacion or "").split(",")[0].strip() or r.tabla or ""
        _, puntos = alcance_por_doc.setdefault(r.documento, (ubic_tabla, set()))
        puntos.add(int(m.group(1)))

    out = []
    for r in requisitos:
        if r.canal != "prosa":
            continue
        m = RE_RANGO_CLAUSULAS.search(r.texto)
        if not m:
            continue
        inicio, fin = int(m.group(1)), int(m.group(2))
        if inicio >= fin:
            continue
        entry = alcance_por_doc.get(r.documento)
        if entry is None:
            continue
        ubic_tabla, puntos = entry
        presentes = sorted(p for p in puntos if inicio <= p <= fin)
        if len(presentes) < 2:
            continue
        paso = min(b - a for a, b in zip(presentes, presentes[1:]) if b > a)
        if paso <= 0:
            continue
        faltan = sorted(set(range(inicio, fin + 1, paso)) - puntos)
        if not faltan:
            continue
        faltan_texto = ", ".join(f"IS.I.OR.{p}" for p in faltan)
        ubicacion = f"{r.ubicacion or r.id} ↔ {ubic_tabla}"
        r_sintetico = r.model_copy(update={"ubicacion": ubicacion})
        out.append(_hallazgo(
            len(out) + 1, r_sintetico, TipoHallazgo.INCONSISTENCIA, "IS.I.OR.260",
            f"Declara cubrir IS.I.OR.{inicio} a IS.I.OR.{fin}, pero {ubic_tabla} no incluye {faltan_texto}.",
            m.group(0), "alcance_declarado",
        ))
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


RE_TLS_VERSION = re.compile(r"TLS\s*(\d+)\.(\d+)", re.IGNORECASE)


def version_protocolo_insegura(
    requisitos: list[Requisito],
    parametros: list[Parametro] | None = None,
    documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    """Versión de TLS citada en prosa o en una celda de tabla (p. ej. "Protocolo de transporte:

    TLS 1.0 o superior", "Versión mínima de TLS: TLS 1.1") frente al mínimo que exige STD-SEC-001,
    leído por concepto ("tls" en la clave del `Parametro`), nunca fijo en el código. Si el texto
    cita más de una versión (p. ej. "TLS 1.3 (mínimo TLS 1.2)"), se compara la MÁS BAJA: es la que
    de verdad admite la interfaz, no la más exigente de las dos. El propio STD-SEC-001 (vigente o
    sustituido) queda excluido: no "incumple" su propio texto, es la fuente del mínimo. Las filas
    "de leyenda" de una tabla (sin `columnas`, p. ej. "Tabla 5 (§4)") traen en `texto` el volcado
    bruto de TODA la tabla: se saltan para no duplicar el mismo defecto que ya señala su fila
    específica con una ubicación menos exacta. Lo mismo si la fila solo cita, en una columna
    "Requisito", el ID de un requisito en PROSA del mismo documento que ya declara esa versión de
    TLS (p. ej. Tabla 5 "Versión mínima de TLS · TLS 1.1 · OPC-SEC-011" junto al propio
    OPC-SEC-011): el requisito en prosa es el que lleva la cita, la fila de la tabla solo lo
    resume — sin esto, el mismo defecto saldría dos veces con dos ubicaciones distintas.
    """
    parametro = next((p for p in (parametros or []) if "tls" in _tokens(p.clave)), None)
    if parametro is None:
        return []
    documentos_estandar = {d.codigo for d in (documentos or []) if d.nivel == "estandar"}
    ids_prosa_por_doc: dict[str, set[str]] = {}
    for r in requisitos:
        if r.canal == "prosa" and RE_ID.fullmatch(r.id):
            ids_prosa_por_doc.setdefault(r.documento, set()).add(r.id)
    out = []
    for r in requisitos:
        if r.documento in documentos_estandar or (r.canal == "tabla" and not r.columnas):
            continue
        if r.canal == "tabla":
            requisito_col = _col_por_palabras_exactas(r, {"requisito"})
            if requisito_col and requisito_col[1] in ids_prosa_por_doc.get(r.documento, set()):
                continue
        versiones = [(int(m.group(1)), int(m.group(2))) for m in RE_TLS_VERSION.finditer(r.texto)]
        if not versiones:
            continue
        minimo = min(versiones)
        try:
            cumple = comparar_parametro(minimo[0] + minimo[1] / 10, "version", parametro)
        except ValueError:
            continue
        if cumple:
            continue
        cita = f"TLS {minimo[0]}.{minimo[1]}"
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.INCONSISTENCIA, parametro.clausula or _punto(r),
            f"Se admite {cita}; {parametro.fuente} exige {parametro.texto.split(':')[-1].strip()} como mínimo.",
            cita, "version_protocolo",
        ))
    return out


def _col_e_indice(items: list[tuple[str, str]], palabras: set[str], desde: int = 0) -> tuple[int, str, str] | None:
    for idx in range(desde, len(items)):
        cab, val = items[idx]
        if _tokens(cab) & palabras:
            return idx, cab, val
    return None


def _col_e_indice_fecha(items: list[tuple[str, str]], palabras: set[str], desde: int = 0) -> tuple[int, str, str] | None:
    """Como `_col_e_indice`, pero sigue buscando hasta encontrar una columna cuyo valor sea de

    verdad una fecha interpretable: una columna puede compartir vocabulario (p. ej. "Notificación
    externa" con "notificacion" de `_FIN_PALABRAS`) sin ser la fecha correcta de la fila (su valor
    es "No"/"No aplica" en vez de fecha, con la fecha real en OTRA columna más allá) — quedarse con
    la primera que solo comparte vocabulario hace que `fecha_imposible` descarte la fila entera en
    vez de mirar la columna siguiente (bug real: LOG-INC-2026, "Fecha detección" / "Fecha cierre"
    con "Notificación externa" por en medio).
    """
    idx = desde
    while (encontrado := _col_e_indice(items, palabras, desde=idx)) is not None:
        i, cab, val = encontrado
        if _fecha(val) is not None:
            return encontrado
        idx = i + 1
    return None


def _valor_fecha_o_abierta(valor: str | None) -> tuple[date | None, bool]:
    """(fecha, abierta). Si la celda es '-', '—', vacía, o contiene 'abierto/a(s)', 'pendiente'

    (sola o en una frase más larga, p. ej. 'Pendiente de cierre'), 'en curso', 'sin cerrar' o
    'no cerrado', la fila sigue abierta (se compacta a solo letras para no depender del guion
    exacto ni del género/número que use el PDF). Si no es ni una fecha ni un marcador de "abierta"
    reconocido (p. ej. 'No aplica', 'Sí'), devuelve (None, False): no es interpretable y la fila se
    descarta en vez de adivinar.
    """
    if valor is None:
        return None, False
    fecha = _fecha(valor)
    if fecha is not None:
        return fecha, False
    compacto = re.sub(r"[^a-z]", "", _sin_acentos(valor.strip().lower()))
    if compacto == "":
        return None, True
    return None, any(raiz in compacto for raiz in _ABIERTA_RAICES)


def _cita_entre(texto: str, cab_inicio: str, val_inicio: str, cab_fin: str, val_fin: str) -> str:
    """Recorta de `r.texto` el fragmento real entre las dos columnas, sin asumir que son contiguas

    (puede haber otras columnas entre medias, p. ej. 'Fecha límite' entre 'Detección' y 'Corrección').
    Si el texto no sigue el formato 'cabecera: valor · …', cae a citar solo el cierre.
    """
    frag_fin = f"{cab_fin}: {val_fin}" if val_fin else cab_fin
    idx_inicio = texto.find(f"{cab_inicio}: {val_inicio}")
    idx_fin = texto.find(frag_fin)
    if idx_inicio == -1 or idx_fin == -1 or idx_fin < idx_inicio:
        return frag_fin
    return texto[idx_inicio: idx_fin + len(frag_fin)]


_EXCEPCION_PALABRAS = {"excepcion"}
_EXCEPCION_VACIA = {"", "no", "noaplica", "na"}


def _tiene_excepcion_citada(r: Requisito) -> bool:
    """True si alguna columna de "excepción" de la fila cita algo (no está vacía/—/"No").

    Que la excepción sea válida (vigente y para el sistema correcto) requiere cruzar con
    REG-EXC-2026: eso es de fase B. Aquí solo evitamos afirmar un incumplimiento de plazo que
    la propia fila dice que está amparado, para no adivinar en el sentido contrario tampoco.
    """
    for k, v in r.columnas.items():
        if not (_tokens(k) & _EXCEPCION_PALABRAS):
            continue
        compacto = re.sub(r"[^a-z0-9]", "", _sin_acentos((v or "").strip().lower()))
        if compacto not in _EXCEPCION_VACIA:
            return True
    return False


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
        if valor_fiable(r, cab_inicio) is None or valor_fiable(r, cab_fin) is None:
            continue  # celda dudosa del OCR: no se compara (ni plazo ni «sigue abierta»)
        inicio = _fecha(val_inicio)
        if inicio is None:
            continue
        fin, abierta = _valor_fecha_o_abierta(val_fin)
        if abierta:
            if _tiene_excepcion_citada(r):
                continue  # pendiente al amparo de una excepción citada: se verifica cruzando con
                          # REG-EXC-2026 (fase B), no se afirma el incumplimiento con esto solo
            doc = docs.get(r.documento)
            fin = _fecha(doc.fecha) if doc else None
        if fin is None:
            continue  # celda no interpretable (p. ej. "No aplica") o sin fecha de corte: no se adivina
        dias = (fin - inicio).days
        if dias < 0:
            continue  # fecha imposible: lo trata la regla de fase B, no esta
        if _col_por_palabras(r, {"exceptuado"}):
            # Fila de excepción (p. ej. REG-EXC): la columna "Requisito exceptuado" nombra OTRO
            # control (p. ej. "Bloqueo de sesión", "Rotación de claves") que contamina el contexto
            # genérico y hace que _mejor_parametro empareje con el plazo de ESE control en vez de con
            # la vigencia máxima de la propia excepción. Se busca el parámetro de "excepciones"
            # directamente, por concepto, no por el requisito exceptuado de la fila.
            parametro = next((p for p in parametros_tiempo if "excepcion" in _tokens(p.clave)), None)
            if parametro is None:
                continue
        else:
            # Contexto = TODA la fila (cabeceras y valores), no solo las dos columnas de fecha: así una
            # columna como "Severidad: Alta" desempata entre varios parámetros del mismo concepto
            # (p. ej. corrección de vulnerabilidades críticas/altas/medias, cada una con su propio plazo).
            contexto = " ".join(f"{k} {v}" for k, v in r.columnas.items()) + f" {r.seccion or ''}"
            parametro = _mejor_parametro(contexto, parametros_tiempo)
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
            _cita_entre(r.texto, cab_inicio, val_inicio, cab_fin, val_fin), "plazo",
        ))
    return out


RE_METADATO_REQUISITO = re.compile(r"\s*Tipo:\s[\s\S]+?·\s*Verif\.:\s[\s\S]*$")
RE_SEVERIDAD_CERCANA = re.compile(r"[.;]| y ")
_SEVERIDADES = {"critica", "alta", "media", "baja"}


def _sin_metadato_requisito(texto: str) -> str:
    """Quita el ". Tipo: X · IS.I.OR.NNN · Verif.: Y" que el extractor añade al final de cada

    requisito en prosa: no es parte del propio requisito, y "Verif.: Revisión documental" (el
    método de verificación más común) comparte "revisión"/"documental" con varios `Parametro` de
    revisión (accesos, riesgos…) de STD-SEC-001 sin que tengan nada que ver con el contenido real
    de la frase — falso positivo visto en el corpus real.
    """
    return RE_METADATO_REQUISITO.sub("", texto)


def _severidad_cercana(texto: str, desde: int) -> str | None:
    """La severidad (crítica/alta/media/baja) que acompaña al número en su misma cláusula, p. ej.

    "...4 horas para severidad alta, 24 horas para..." → "alta" para el primer número. Se corta en
    el siguiente punto, punto y coma o " y " para no colarse en la cláusula del número siguiente.
    """
    ventana = texto[desde: desde + 60]
    corte = RE_SEVERIDAD_CERCANA.search(ventana)
    if corte:
        ventana = ventana[: corte.start()]
    return next(iter(_tokens(ventana) & _SEVERIDADES), None)


RE_CLAUSULA_LOCAL = re.compile(r"[.;]")


def _clausula_local(texto: str, pos: int) -> str:
    """El tramo de frase que rodea una posición (entre el punto o punto y coma anterior y el

    siguiente): el contexto mínimo para saber si el concepto de un `Parametro` está de verdad al
    lado del número, no simplemente en algún punto de toda la fila (que puede describir más de un
    control en párrafos largos).
    """
    anterior = max(texto.rfind(".", 0, pos), texto.rfind(";", 0, pos))
    siguientes = [i for i in (texto.find(".", pos), texto.find(";", pos)) if i != -1]
    siguiente = min(siguientes) if siguientes else len(texto)
    return texto[anterior + 1: siguiente]


def _parametros_que_califican(contexto: str, parametros: list[Parametro]) -> list[Parametro]:
    """Los `Parametro` que pasarían el filtro de `_mejor_parametro` (concepto presente Y

    `MIN_PALABRAS_COMPARTIDAS`), pero sin quedarse todavía con uno solo: hace falta la lista
    completa para saber si, además del elegido por `_mejor_parametro`, otro concepto distinto
    está más cerca del número (ver `_mejor_parametro_prosa`).
    """
    objetivo = _tokens(contexto)
    out = []
    for p in parametros:
        if not (objetivo & _tokens(p.clave)):
            continue
        if len(objetivo & _tokens(f"{p.clave} {p.texto}")) >= MIN_PALABRAS_COMPARTIDAS:
            out.append(p)
    return out


# Solo para medir distancia en caracteres (`_parametro_mas_cercano`), no para `_tokens`/`_VACIAS`
# en general (eso afectaría también a `_mejor_parametro`, usado por todas las demás reglas):
# "cada" es pura gramática ("cada 12 meses", "cada sistema…"), aparece en casi cualquier frase de
# periodicidad y, por estar pegada al número, ganaba por cercanía literal a un `Parametro` que no
# tenía nada que ver solo por tener "cada" en su clave (falso positivo real: "cada_sistema_
# dispone_de_una_copia" ganándole a "revisión de políticas y procedimientos" en POL-SEC-002 §14).
_PALABRAS_GENERICAS_PROXIMIDAD = {"cada"}


def _parametro_mas_cercano(texto: str, pos: int, parametros: list[Parametro]) -> Parametro | None:
    """De varios `Parametro`, el que tiene su concepto (palabra de la `clave`) más cerca de `pos`

    en caracteres. Si dos quedan igual de cerca, no se decide: mejor abstenerse que adivinar.
    """
    if len(parametros) <= 1:
        return parametros[0] if parametros else None
    plano = _sin_acentos(texto.lower())
    candidatos = []
    for p in parametros:
        raices = _tokens(p.clave) - _PALABRAS_GENERICAS_PROXIMIDAD
        distancias = [
            abs(m.start() - pos)
            for raiz in raices
            for m in re.finditer(rf"\b{re.escape(raiz)}\w*", plano)
        ]
        if distancias:
            candidatos.append((min(distancias), p))
    if not candidatos:
        return None
    candidatos.sort(key=lambda t: t[0])
    if len(candidatos) > 1 and candidatos[0][0] == candidatos[1][0]:
        return None  # dos conceptos igual de cerca: no se adivina cuál es el que toca
    return candidatos[0][1]


def _mejor_parametro_prosa(
    contexto: str, texto: str, pos: int, severidad: str | None, parametros: list[Parametro],
) -> Parametro | None:
    """Como `_mejor_parametro`, con dos desambiguaciones cuando la frase menciona más de un

    concepto a la vez:
    - si trae una severidad (ver `_severidad_cercana`) y existe un `Parametro` hermano para esa
      severidad concreta (misma familia de clave, p. ej. `inicio_de_la_respuesta_alta`/`_media`/
      `_baja`), se prefiere ese: sin esto, una frase con varios plazos por severidad en la misma
      oración ("4 horas para alta, 24 para media, 72 para baja") compara los tres contra el mismo
      `Parametro`, el que mejor encaja para la frase entera, no necesariamente el de cada severidad;
    - si el `Parametro` que mejor encaja por vocabulario de TODA la frase no tiene su concepto en
      la cláusula local del número (`_clausula_local`) pero otro sí, se prefiere ese otro (caso
      real del puesto 2 en MDR-SEC-060: "...formación...renovarla cada 12 meses" comparaba el
      número con el plazo de revisión de accesos, cuyo concepto solo aparecía en otra cláusula de
      la misma frase). Si el elegido SÍ tiene su concepto cerca, o si ningún otro concepto compite
      de cerca, se mantiene como antes: no basta con que el concepto esté "ausente" cerca para
      descartarlo, muchas frases correctas lo retoman por referencia ("su plan...") en la cláusula
      siguiente sin repetir la palabra.
    """
    if severidad:
        hermanos = [p for p in parametros if severidad in _tokens(p.clave)]
        if hermanos and (mejor := _mejor_parametro(contexto, hermanos)):
            return mejor
    mejor = _mejor_parametro(contexto, parametros)
    if mejor is None:
        return None
    local = _tokens(_clausula_local(texto, pos))
    if local & _tokens(mejor.clave):
        return mejor
    competidores = [
        p for p in _parametros_que_califican(contexto, parametros)
        if p is not mejor and (local & _tokens(p.clave))
    ]
    if not competidores:
        return mejor  # ningún otro concepto compite de cerca: se confía en el de toda la frase
    if len(competidores) == 1:
        return competidores[0]
    return _parametro_mas_cercano(texto, pos, competidores)


def valor_prosa_vs_estandar(
    requisitos: list[Requisito],
    parametros: list[Parametro] | None = None,
    documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    """Número + unidad de tiempo en prosa (p. ej. "se rotarán cada 12 meses") frente al `Parametro`

    de STD-SEC-001 que mejor encaja por vocabulario, igual que `plazo_registro` pero sin tabla.
    Dos ajustes frente al emparejamiento genérico de `_mejor_parametro`, encontrados leyendo el
    texto de los 9 falsos positivos de la medición oficial del puesto 4 sobre `main`
    (`python -m evaluacion.evaluar --sin-nucleo`: 11 aciertos, 9 FP, 3 cláusulas incorrectas — ver
    `notas-claude/estado.md` para la medida antes/después):
    - se quita el ". Tipo: … · Verif.: …" que el extractor añade al final de cada requisito en
      prosa (ver `_sin_metadato_requisito`): sin esto, "Verif.: Revisión documental" (el método más
      común) empareja por error con varios `Parametro` de revisión que no tienen nada que ver con
      el contenido real de la frase — arregla 4 de los 9 (y de paso las 3 cláusulas incorrectas,
      que eran consecuencia del mismo parámetro equivocado);
    - si la frase trae varios plazos por severidad en la misma oración (p. ej. "4 horas para
      severidad alta, 24 horas para severidad media…"), cada número se compara con el `Parametro`
      hermano de SU severidad, no el mejor para la frase entera (ver `_mejor_parametro_prosa`):
      arregla los otros 4.
    Queda 1 de los 9 sin arreglar: "Los registros del ISMS... (evaluaciones de riesgos, incidentes,
    cambios y aprobaciones) han de conservarse... 5 años" comparte "riesgos"+"cambios"+"evaluación"
    con un `Parametro` de revisión de riesgos que no tiene nada que ver (son solo los NOMBRES de
    los tipos de registro que se listan, no el tema de la frase) — ningún `Parametro` real de
    "retención general de registros" existe en la extracción con el que comparar de verdad, y
    subir el umbral de palabras compartidas para excluir este caso también excluía dos aciertos
    genuinos en otros documentos (más caro que lo que arregla): se deja así, documentado, en vez
    de forzar una regla que ya no generaliza.

    Un tercer ajuste, encontrado revisando los hallazgos en documentos sin clave (prueba de
    generalización): se excluyen las filas del propio STD-SEC-001 (`Documento.nivel ==
    "estandar"`, nunca por nombre de documento — así cubre también versiones sustituidas como
    STD-SEC-001-V2). El estándar describe varios parámetros distintos en el mismo párrafo (p. ej.
    "corrige en un máximo de 24 horas... antigüedad máxima de 7 días" son DOS conceptos en una
    frase); comparar su propio texto contra sí mismo cruzaba el valor de un parámetro con el
    umbral de otro y generaba contradicciones falsas sin sentido (el estándar no "incumple" su
    propio texto, es la fuente de los valores, no un requisito sujeto a ellos).

    Un cuarto ajuste, de un FP real visto por el puesto 2 en main (MDR-SEC-060: "el personal...
    recibirá formación... y renovarla al menos cada 12 meses" comparado con el plazo de REVISIÓN
    DE ACCESOS, un concepto distinto que solo aparecía en otra cláusula de la misma frase, con
    cláusula incorrecta de propina): cuando la frase califica para más de un `Parametro` a la vez,
    el número ya no se compara con el que más palabras comparte con la frase entera, sino con el
    que tiene su concepto más cerca en caracteres (`_parametro_mas_cercano`); si quedan igual de
    cerca, no se decide (ver `_mejor_parametro_prosa`).
    """
    parametros_tiempo = [p for p in (parametros or []) if p.unidad in A_HORAS]
    if not parametros_tiempo:
        return []
    documentos_estandar = {d.codigo for d in (documentos or []) if d.nivel == "estandar"}
    out = []
    for r in requisitos:
        if r.canal != "prosa" or r.documento in documentos_estandar:
            continue
        texto_sin_metadato = _sin_metadato_requisito(r.texto)
        contexto = f"{texto_sin_metadato} {r.seccion or ''}"
        for m in RE_NUM_UNIDAD.finditer(r.texto):
            valor = float(m.group(1).replace(",", "."))
            unidad = _normalizar_unidad(m.group(2))
            if unidad is None:
                continue  # unidad no reconocida: no se adivina
            severidad = _severidad_cercana(r.texto, m.end())
            parametro = _mejor_parametro_prosa(contexto, texto_sin_metadato, m.start(), severidad, parametros_tiempo)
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


# ---------------------------------------------------------- Fase B: cruces entre registros

_CUENTA_PALABRAS = {"cuenta"}
_EMPLEADO_PALABRAS = {"empleado"}
_NOMBRE_PALABRAS = {"nombre"}
_BAJA_CAMBIO_PALABRAS = {"baja"}
_REVOCACION_PALABRAS = {"revocacion"}


def _col_por_palabras(r: Requisito, palabras: set[str]) -> tuple[str, str] | None:
    for k, v in r.columnas.items():
        if _tokens(k) & palabras:
            return k, v
    return None


def _col_por_palabras_exactas(r: Requisito, palabras: set[str]) -> tuple[str, str] | None:
    """Como `_col_por_palabras`, pero exige que la cabecera sea SOLO esas palabras (ningún extra).

    Hace falta para columnas cortas como "Cambio": por solapamiento simple, "Baja o cambio de
    función" (de REG-PER-2026) también contiene la palabra "cambio" y empareja por error con la
    columna de REG-VUL-2026 que cita un RFC — son conceptos distintos que comparten una palabra.
    """
    for k, v in r.columnas.items():
        if _tokens(k) == palabras:
            return k, v
    return None


def _valor_columna_id(r: Requisito) -> str | None:
    """El valor de una columna literalmente llamada "ID": `_tokens` descarta "id" por tener solo

    2 letras (demasiado corto para contar como palabra de vocabulario en otros sitios), así que
    aquí se compara la cabecera a mano en vez de reusar `_col_por_palabras`.
    """
    for k, v in r.columnas.items():
        if _sin_acentos(k.strip().lower()) == "id" and v:
            return v.strip()
    return None


def _codigo_citado(valor: str | None) -> str | None:
    """El valor de una celda que cita un identificador (p. ej. 'EXC-042', 'RFC-2026-089'), o None

    si la celda está vacía, es un guion o dice "No aplica"/"No" — no es una cita, es "no aplica".
    """
    if not valor:
        return None
    compacto = re.sub(r"[^a-z0-9]", "", _sin_acentos(valor.strip().lower()))
    return None if compacto in {"", "no", "noaplica", "na"} else valor.strip()


def _hallazgo_cruzado(n: int, r: Requisito, otros: list[Requisito], tipo: TipoHallazgo, clausula: str,
                       justificacion: str, literal: str, regla: str) -> Hallazgo:
    return Hallazgo(
        id=f"R-{regla}-{n:03d}", tipo=tipo, requisito_ids=[r.id], veredicto="No cumple",
        justificacion=justificacion, confianza=CONFIANZA_REGLA, documento=r.documento,
        ubicacion=r.ubicacion or r.id, clausula=clausula, canal="cruzado", origen="regla",
        documentos=sorted({o.documento for o in otros if o.documento}),
        citas=[Cita(clausula_id=f"{r.documento} {r.id}", texto_literal=literal, tipo=TipoClausula.DOCUMENTO)],
        texto_resaltado=literal, traza=[f"regla {regla}"],
    )


def cruce_personal_cuentas(requisitos: list[Requisito], parametros: list[Parametro] | None = None) -> list[Hallazgo]:
    """REG-PER ↔ REG-ACC, pero sin nombrarlos: las filas de personal y de cuentas se reconocen por

    sus columnas (personal: "Empleado" + "Nombre", sin "Cuenta"; cuentas: "Cuenta" + "Empleado") y
    se unen por el valor de "Empleado", que ambos registros comparten. Dos defectos:
    - cuenta activa (sin fecha de revocación) de un empleado que causó baja o cambio de función
      (no hace falta `Parametro`: es un incumplimiento categórico, no un plazo);
    - cuenta sí revocada, pero más tarde del plazo de STD-SEC-001 contado desde esa baja o cambio
      (hace falta el `Parametro` de revocación; sin `parametros` no se calcula este caso).
    Una cuenta de un empleado que no figura en absoluto en el registro de personal es
    Trazabilidad incorrecta (no hay con qué fecha comparar un plazo).
    """
    filas = [r for r in requisitos if r.canal == "tabla" and r.columnas]
    personal_ids: set[str] = set()
    personal_bajas: dict[str, tuple[Requisito, str, str]] = {}
    for r in filas:
        empleado = _col_por_palabras(r, _EMPLEADO_PALABRAS)
        cuenta = _col_por_palabras(r, _CUENTA_PALABRAS)
        nombre = _col_por_palabras(r, _NOMBRE_PALABRAS)
        if not (empleado and nombre and not cuenta):
            continue  # no es una fila de personal (p. ej. REG-FOR también tiene "Empleado" pero no "Nombre")
        emp_id = empleado[1].strip()
        personal_ids.add(emp_id)
        baja = _col_por_palabras(r, _BAJA_CAMBIO_PALABRAS)
        if baja and valor_fiable(r, baja[0]) is not None and _fecha_hora(baja[1]) is not None:
            personal_bajas[emp_id] = (r, baja[0], baja[1])
    if not personal_ids:
        return []  # no hay registro de personal en el lote: nada con lo que cruzar

    parametro_revocacion = None
    out: list[Hallazgo] = []
    for r in filas:
        cuenta = _col_por_palabras(r, _CUENTA_PALABRAS)
        empleado = _col_por_palabras(r, _EMPLEADO_PALABRAS)
        if not (cuenta and empleado):
            continue  # no es una fila de cuentas
        emp_id = empleado[1].strip()
        if emp_id.startswith(("—", "-")):
            continue  # cuenta compartida sin titular individual (p. ej. "— (turno de operación)"):
                      # no es que "no figure" la persona, es que no hay una persona que buscar
        if emp_id not in personal_ids:
            out.append(_hallazgo_cruzado(
                len(out) + 1, r, [], TipoHallazgo.TRAZABILIDAD, "IS.I.OR.210",
                f"Cuenta asignada a {emp_id}, que no figura en el registro de personal.",
                f"{empleado[0]}: {emp_id}", "cruce_per_acc",
            ))
            continue
        if emp_id not in personal_bajas:
            continue  # sigue en plantilla, sin baja ni cambio de función: nada que comprobar
        r_per, cab_baja, val_baja = personal_bajas[emp_id]
        fecha_baja = _fecha_hora(val_baja)
        revocacion = _col_por_palabras(r, _REVOCACION_PALABRAS)
        if revocacion and valor_fiable(r, revocacion[0]) is None:
            continue  # celda dudosa del OCR: ni «cuenta activa» ni plazo
        fecha_revocacion = _fecha_hora(revocacion[1]) if revocacion and revocacion[1] else None
        if fecha_revocacion is None:
            out.append(_hallazgo_cruzado(
                len(out) + 1, r, [r_per], TipoHallazgo.NO_CUMPLE, "IS.I.OR.210",
                f"Cuenta activa de {emp_id}, que según {r_per.documento} causó baja o cambio de función "
                f"el {val_baja} ({cab_baja}).",
                f"{cuenta[0]}: {cuenta[1]}", "cruce_per_acc",
            ))
            continue
        horas = (fecha_revocacion - fecha_baja).total_seconds() / 3600
        if horas < 0:
            continue  # revocación antes de la baja: no es este el plazo que falla aquí
        if parametro_revocacion is None and parametros:
            contexto = f"{cuenta[0]} {revocacion[0]} {cab_baja}"
            parametro_revocacion = _mejor_parametro(contexto, [p for p in parametros if p.unidad in A_HORAS])
        if parametro_revocacion is None:
            continue  # sin Parametro de revocación no se puede comparar el plazo
        try:
            cumple = comparar_parametro(horas, "horas", parametro_revocacion)
        except ValueError:
            continue
        if cumple:
            continue
        out.append(_hallazgo_cruzado(
            len(out) + 1, r, [r_per], TipoHallazgo.NO_CUMPLE, parametro_revocacion.clausula or "IS.I.OR.210",
            f"Cuenta de {emp_id} revocada el {revocacion[1]}; {r_per.documento} registra su baja o cambio "
            f"de función el {val_baja}: {horas:.0f} horas, supera el máximo de {parametro_revocacion.valor} "
            f"{parametro_revocacion.unidad} de {parametro_revocacion.fuente}.",
            f"{revocacion[0]}: {revocacion[1]}", "cruce_per_acc",
        ))
    return out


_SISTEMA_PALABRAS = {"sistema"}
_VIGENCIA_PALABRAS = {"vigente"}
_IMPLANTACION_PALABRAS = {"implantacion"}
_CAMBIO_COL_PALABRAS = {"cambio"}
_CORRECCION_COL_PALABRAS = {"correccion"}


def cruce_vulnerabilidad_excepcion_cambio(
    requisitos: list[Requisito], documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    """REG-VUL ↔ REG-EXC / REG-CAM, uniendo por el identificador que la propia fila de

    vulnerabilidad cita en sus columnas "Excepción" y "Cambio" — nunca por nombre de documento: el
    identificador citado se busca en CUALQUIER fila de tabla del lote que tenga una columna "ID", y
    se reconoce como registro de excepción si además tiene "Vigente hasta", o de cambio si tiene
    "Implantación". Cuatro defectos:
    - se cita una excepción que no existe en el registro de excepciones (Trazabilidad incorrecta);
    - la excepción existe pero está concedida para otro sistema (No cumple);
    - la excepción existe y es del sistema correcto, pero venció antes de la fecha de corte del
      propio registro de vulnerabilidades (No cumple; sin `documentos` no se puede comprobar esto);
    - se atribuye la corrección a un cambio que no existe (Trazabilidad incorrecta), o que existe
      pero registra una fecha de implantación distinta de la que declara la vulnerabilidad
      (Inconsistencia).
    """
    tabla = [r for r in requisitos if r.canal == "tabla" and r.columnas]
    por_id = {_valor_columna_id(r): r for r in tabla if _valor_columna_id(r)}
    docs = {d.codigo: d for d in (documentos or [])}

    out: list[Hallazgo] = []
    for r in tabla:
        sistema = _col_por_palabras(r, _SISTEMA_PALABRAS)

        excepcion = _col_por_palabras(r, _EXCEPCION_PALABRAS)
        codigo_exc = _codigo_citado(excepcion[1]) if excepcion else None
        if codigo_exc:
            r_exc = por_id.get(codigo_exc)
            if r_exc is None or not _col_por_palabras(r_exc, _VIGENCIA_PALABRAS):
                out.append(_hallazgo_cruzado(
                    len(out) + 1, r, [], TipoHallazgo.TRAZABILIDAD, "IS.I.OR.210",
                    f"Se cita la excepción {codigo_exc}, que no existe en el registro de excepciones.",
                    f"{excepcion[0]}: {codigo_exc}", "cruce_vul_exc",
                ))
            else:
                sistema_exc = _col_por_palabras(r_exc, _SISTEMA_PALABRAS)
                if sistema and sistema_exc and sistema[1].strip().upper() != sistema_exc[1].strip().upper():
                    out.append(_hallazgo_cruzado(
                        len(out) + 1, r, [r_exc], TipoHallazgo.NO_CUMPLE, "IS.I.OR.210",
                        f"La excepción {codigo_exc} está concedida para el sistema {sistema_exc[1].strip()}, "
                        f"no para {sistema[1].strip()}.",
                        f"{excepcion[0]}: {codigo_exc}", "cruce_vul_exc",
                    ))
                else:
                    vigente = _col_por_palabras(r_exc, _VIGENCIA_PALABRAS)
                    fecha_vigencia = _fecha(vigente[1]) if vigente else None
                    doc = docs.get(r.documento)
                    corte = _fecha(doc.fecha) if doc else None
                    if fecha_vigencia and corte and fecha_vigencia < corte:
                        out.append(_hallazgo_cruzado(
                            len(out) + 1, r, [r_exc], TipoHallazgo.NO_CUMPLE, "IS.I.OR.210",
                            f"La excepción {codigo_exc} venció el {vigente[1].strip()}, antes de la fecha "
                            f"de corte del registro ({doc.fecha}).",
                            f"{excepcion[0]}: {codigo_exc}", "cruce_vul_exc",
                        ))

        cambio = _col_por_palabras_exactas(r, _CAMBIO_COL_PALABRAS)
        codigo_cam = _codigo_citado(cambio[1]) if cambio else None
        if codigo_cam:
            r_cam = por_id.get(codigo_cam)
            if r_cam is None or not _col_por_palabras(r_cam, _IMPLANTACION_PALABRAS):
                out.append(_hallazgo_cruzado(
                    len(out) + 1, r, [], TipoHallazgo.TRAZABILIDAD, "IS.I.OR.210",
                    f"La corrección se atribuye al cambio {codigo_cam}, que no existe en el registro de cambios.",
                    f"{cambio[0]}: {codigo_cam}", "cruce_vul_cam",
                ))
            else:
                correccion = _col_por_palabras(r, _CORRECCION_COL_PALABRAS)
                implantacion = _col_por_palabras(r_cam, _IMPLANTACION_PALABRAS)
                fecha_correccion = _fecha(correccion[1]) if correccion else None
                fecha_implantacion = _fecha(implantacion[1]) if implantacion else None
                if fecha_correccion and fecha_implantacion and fecha_correccion != fecha_implantacion:
                    dias = (fecha_implantacion - fecha_correccion).days
                    cuando = f"{abs(dias)} días {'después' if dias > 0 else 'antes'}"
                    out.append(_hallazgo_cruzado(
                        len(out) + 1, r, [r_cam], TipoHallazgo.INCONSISTENCIA, "IS.I.OR.210",
                        f"El registro declara la corrección el {correccion[1].strip()} mediante {codigo_cam}, "
                        f"pero el registro de cambios fecha su implantación el {implantacion[1].strip()} ({cuando}).",
                        f"{correccion[0]}: {correccion[1].strip()}", "cruce_vul_cam",
                    ))
    return out


_FORMACION_PALABRAS = {"formacion"}
_RENOVACION_FORMACION_PALABRAS = {"renovacion"}
_ALTA_CUENTA_PALABRAS = {"alta"}


_PUNTUACION_PALABRAS = {"puntuacion"}


def cruce_acceso_formacion(
    requisitos: list[Requisito],
    parametros: list[Parametro] | None = None,
    documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    """REG-FOR ↔ REG-ACC, uniendo por la columna "Empleado" que comparten (nunca por nombre de

    documento): una fila es "de formación" si tiene "Empleado" y una columna de "Formación" y no
    tiene "Cuenta" (así no se confunde con REG-ACC, que también tiene "Empleado"). El hallazgo se
    ancla siempre en la fila de formación — es la que se audita contra IS.I.OR.240, y la cita tiene
    que vivir en su propio documento para que trazabilidad pueda verificarla —, citando la fila de
    cuentas solo como documento cruzado. Tres defectos, cada uno como mucho una vez por empleado:
    - la cuenta se dio de alta antes de que la persona completara la formación inicial (No cumple;
      es un orden de fechas, no hace falta ningún `Parametro`);
    - la puntuación de la evaluación de competencia está por debajo del mínimo de STD-SEC-001 Y la
      cuenta sigue activa (si ya está revocada, da igual: no hay acceso que proteger);
    - la formación no se ha renovado dentro del plazo de STD-SEC-001 (desde la última renovación,
      o desde la inicial si no hay ninguna) Y la cuenta sigue activa a fecha de corte del registro
      de cuentas. Las dos últimas necesitan su `Parametro`; la de plazo además la fecha de corte.
    """
    filas = [r for r in requisitos if r.canal == "tabla" and r.columnas]
    formacion: dict[str, tuple[Requisito, str, str, str | None, str | None, str | None, str | None]] = {}
    for r in filas:
        empleado = _col_por_palabras(r, _EMPLEADO_PALABRAS)
        cuenta = _col_por_palabras(r, _CUENTA_PALABRAS)
        inicial = _col_por_palabras(r, _FORMACION_PALABRAS)
        if not (empleado and inicial and not cuenta):
            continue  # no es una fila de formación (REG-ACC también tiene "Empleado" pero no "Formación")
        renovacion = _col_por_palabras(r, _RENOVACION_FORMACION_PALABRAS)
        puntuacion = _col_por_palabras(r, _PUNTUACION_PALABRAS)
        formacion[empleado[1].strip()] = (
            r, inicial[0], inicial[1],
            renovacion[0] if renovacion else None, renovacion[1] if renovacion else None,
            puntuacion[0] if puntuacion else None, puntuacion[1] if puntuacion else None,
        )
    if not formacion:
        return []  # no hay registro de formación en el lote: nada con lo que cruzar

    docs = {d.codigo: d for d in (documentos or [])}
    parametros_tiempo = [p for p in (parametros or []) if p.unidad in A_HORAS]
    # STD-SEC-001 declara el mínimo como "Evaluación de la competencia: Puntuación mínima del 80 %":
    # la columna se llama "Puntuación" pero el concepto ("evaluación de la competencia") no comparte
    # ninguna palabra con ella, así que _mejor_parametro (que exige una palabra de la CLAVE) no lo
    # encontraría; se busca por la palabra "puntuación" en clave+texto, que sí es compartida.
    parametro_puntuacion = next(
        (p for p in (parametros or [])
         if p.unidad == "porcentaje" and "puntuacion" in _tokens(f"{p.clave} {p.texto}")),
        None,
    )
    # Cualquier fila de formación sirve para saber el documento y la tabla donde "falta" una fila:
    # son del mismo lote (nunca por nombre de documento, se toma de los datos ya agrupados arriba).
    doc_formacion, tabla_formacion = next(iter(formacion.values()))[0].documento, next(iter(formacion.values()))[0].tabla

    # Confirmación positiva de que la persona existe (REG-PER: "Empleado" + "Nombre", sin "Cuenta"):
    # si no figura aquí TAMPOCO, el defecto real es "persona que no existe" (cruce_personal_cuentas),
    # no "sin formación" — sin esta confirmación no se adivina cuál de los dos es.
    personal_ids: set[str] = set()
    for r in filas:
        empleado_p = _col_por_palabras(r, _EMPLEADO_PALABRAS)
        cuenta_p = _col_por_palabras(r, _CUENTA_PALABRAS)
        nombre_p = _col_por_palabras(r, _NOMBRE_PALABRAS)
        if empleado_p and nombre_p and not cuenta_p:
            personal_ids.add(empleado_p[1].strip())

    parametro_formacion = None
    anclados: set[str] = set()
    out: list[Hallazgo] = []
    for r in filas:
        cuenta = _col_por_palabras(r, _CUENTA_PALABRAS)
        empleado = _col_por_palabras(r, _EMPLEADO_PALABRAS)
        if not (cuenta and empleado):
            continue  # no es una fila de cuentas
        emp_id = empleado[1].strip()
        if emp_id.startswith(("—", "-")):
            continue  # cuenta compartida sin titular: no hay una persona que buscar en REG-FOR
        if emp_id not in formacion:
            clave_cobertura = f"cobertura:{emp_id}"
            if emp_id not in personal_ids:
                continue  # no confirmado como persona real: podría ser el defecto "no existe", no este
            revocacion_cob = _col_por_palabras(r, _REVOCACION_PALABRAS)
            cuenta_activa_cob = (_fecha(revocacion_cob[1]) if revocacion_cob and revocacion_cob[1] else None) is None
            if cuenta_activa_cob and clave_cobertura not in anclados:
                anclados.add(clave_cobertura)
                out.append(Hallazgo(
                    id=f"R-cruce_acc_for-{len(out) + 1:03d}", tipo=TipoHallazgo.COBERTURA,
                    requisito_ids=[r.id], veredicto="No cumple",
                    justificacion=f"{emp_id} tiene una cuenta activa en {r.documento} ({cuenta[0]}: {cuenta[1]}) "
                                  f"pero no figura en el registro de formación.",
                    confianza=CONFIANZA_REGLA, documento=doc_formacion,
                    ubicacion=f"{tabla_formacion} (falta {emp_id})" if tabla_formacion else f"falta {emp_id}",
                    clausula="IS.I.OR.240", canal="cruzado", origen="regla", documentos=[r.documento],
                    citas=[Cita(clausula_id=f"{r.documento} {r.id}", texto_literal=f"{empleado[0]}: {empleado[1]}",
                                tipo=TipoClausula.DOCUMENTO)],
                    texto_resaltado=f"{empleado[0]}: {empleado[1]}", traza=["regla cruce_acc_for"],
                ))
            continue  # sin registro de formación: ninguno de los otros tres defectos se puede calcular
        r_for, cab_inicial, val_inicial, cab_renov, val_renov, cab_punt, val_punt = formacion[emp_id]

        alta = _col_por_palabras(r, _ALTA_CUENTA_PALABRAS)
        fecha_alta = _fecha(alta[1]) if alta else None
        fecha_inicial = _fecha(val_inicial)
        clave_orden = f"orden:{emp_id}"
        if fecha_alta and fecha_inicial and fecha_alta < fecha_inicial and clave_orden not in anclados:
            anclados.add(clave_orden)
            dias = (fecha_inicial - fecha_alta).days
            out.append(_hallazgo_cruzado(
                len(out) + 1, r_for, [r], TipoHallazgo.NO_CUMPLE, "IS.I.OR.240",
                f"Formación inicial el {val_inicial} ({cab_inicial}); {r.documento} registra el alta de su "
                f"cuenta el {alta[1].strip()} ({alta[0]}): {dias} días antes, acceso anterior a la formación.",
                f"{cab_inicial}: {val_inicial}", "cruce_acc_for",
            ))

        revocacion = _col_por_palabras(r, _REVOCACION_PALABRAS)
        cuenta_activa = (_fecha(revocacion[1]) if revocacion and revocacion[1] else None) is None

        clave_punt = f"puntuacion:{emp_id}"
        if cuenta_activa and parametro_puntuacion and val_punt and clave_punt not in anclados:
            try:
                puntuacion_valor = float(val_punt.strip().replace(",", "."))
            except ValueError:
                puntuacion_valor = None
            if puntuacion_valor is not None:
                try:
                    cumple = comparar_parametro(puntuacion_valor, "porcentaje", parametro_puntuacion)
                except ValueError:
                    cumple = True
                if not cumple:
                    anclados.add(clave_punt)
                    out.append(_hallazgo_cruzado(
                        len(out) + 1, r_for, [r], TipoHallazgo.NO_CUMPLE,
                        parametro_puntuacion.clausula or "IS.I.OR.240",
                        f"Puntuación de {emp_id} ({val_punt.strip()}) por debajo del mínimo de "
                        f"{parametro_puntuacion.valor} % de {parametro_puntuacion.fuente}, con la cuenta "
                        f"activa según {r.documento} ({cuenta[0]}: {cuenta[1]}).",
                        f"{cab_punt}: {val_punt}", "cruce_acc_for",
                    ))

        clave_caducada = f"caducada:{emp_id}"
        if not cuenta_activa or clave_caducada in anclados or not parametros_tiempo:
            continue  # cuenta revocada, ya anclado, o sin Parametro de periodicidad: no se calcula
        cab_base, val_base = (cab_renov, val_renov) if val_renov else (cab_inicial, val_inicial)
        fecha_base = _fecha(val_base)
        doc = docs.get(r.documento)
        corte = _fecha(doc.fecha) if doc else None
        if not (fecha_base and corte):
            continue  # sin fecha de corte del registro de cuentas no se puede comparar el plazo
        if parametro_formacion is None:
            contexto = " ".join(f"{k} {v}" for k, v in r_for.columnas.items())
            parametro_formacion = _mejor_parametro(contexto, parametros_tiempo)
        if parametro_formacion is None:
            continue
        dias = (corte - fecha_base).days
        if dias < 0:
            continue  # renovación posterior a la fecha de corte: no es este el caso que falla aquí
        try:
            cumple = comparar_parametro(dias, "dias", parametro_formacion)
        except ValueError:
            continue
        if cumple:
            continue
        anclados.add(clave_caducada)
        out.append(_hallazgo_cruzado(
            len(out) + 1, r_for, [r], TipoHallazgo.NO_CUMPLE, parametro_formacion.clausula or "IS.I.OR.240",
            f"{cab_base} el {val_base}, más de {parametro_formacion.valor} {parametro_formacion.unidad} "
            f"antes de la fecha de corte del registro de cuentas ({doc.fecha}), con la cuenta activa según "
            f"{r.documento} ({cuenta[0]}: {cuenta[1]}).",
            f"{cab_base}: {val_base}", "cruce_acc_for",
        ))
    return out


_CODIGO_COL_PALABRAS = {"codigo"}
RE_CODIGO_DOC = re.compile(r"^[A-Z]{2,8}(?:-[A-Z0-9]{1,10}){1,4}$")
RE_VERSION_CITADA = re.compile(r"versi[oó]n\s+(\d+(?:[.,]\d+)?)", re.IGNORECASE)


def cruce_version_lista_doc(requisitos: list[Requisito], documentos: list[Documento] | None = None) -> list[Hallazgo]:
    """Fila con una columna "Código" (p. ej. una tabla de "Documentos de referencia") que cita,

    en cualquier otra columna, "versión X.Y" del documento que nombra — frente a LISTA-DOC, que ya
    viene resuelta en `Documento.vigente`/`Documento.version` (nunca por nombre de documento: el
    código citado se busca entre los `documentos` del propio lote). Dos defectos, ambos
    Trazabilidad incorrecta: se cita una versión que no es la vigente; o el código citado no
    corresponde a ningún documento del lote (y tiene forma de código interno, no de norma externa
    como "Reglamento (UE) 2023/203": eso no se puede resolver contra LISTA-DOC y no se adivina).
    """
    docs = documentos or []
    if not docs:
        return []  # sin el lote de Documento no hay con qué resolver LISTA-DOC: no se adivina
    vigentes = {d.codigo: d.version for d in docs if d.vigente and d.version}
    conocidos = {d.codigo for d in docs}
    out: list[Hallazgo] = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        codigo_col = _col_por_palabras(r, _CODIGO_COL_PALABRAS)
        if codigo_col is None:
            continue
        codigo = codigo_col[1].strip()
        if not RE_CODIGO_DOC.match(codigo):
            continue  # no tiene forma de código de documento interno: no se adivina
        version_col = next(
            ((k, m.group(1)) for k, v in r.columnas.items() if v and (m := RE_VERSION_CITADA.search(v))), None,
        )
        if version_col is None:
            continue
        cab_version, version_citada = version_col
        if codigo not in conocidos:
            out.append(_hallazgo(
                len(out) + 1, r, TipoHallazgo.TRAZABILIDAD, _punto(r, "IS.I.OR.200"),
                f"Se referencia el documento {codigo}, que no figura entre los documentos del lote "
                f"(LISTA-DOC no permite resolver su vigencia).",
                f"{codigo_col[0]}: {codigo}", "cruce_version_lista_doc",
            ))
            continue
        vigente = vigentes.get(codigo)
        if vigente is None:
            continue  # está en el lote pero no se sabe cuál es su versión vigente: no se adivina
        try:
            coincide = float(version_citada.replace(",", ".")) == float(vigente.replace(",", "."))
        except ValueError:
            coincide = version_citada.strip() == vigente.strip()
        if coincide:
            continue
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.TRAZABILIDAD, _punto(r, "IS.I.OR.200"),
            f"Se referencia la versión {version_citada} de {codigo}, que no es la vigente "
            f"según LISTA-DOC (la vigente es la {vigente}).",
            f"{cab_version}: {r.columnas[cab_version]}", "cruce_version_lista_doc",
        ))
    return out


_FECHA_RECURRENTE_PALABRAS = {"fecha", "generacion", "copia"}


def _parametro_evento_recurrente(cab_fecha: str, parametros: list[Parametro]) -> Parametro | None:
    """El `Parametro` cuyo concepto (palabra de la clave) coincide con la cabecera de la fecha del

    evento ("Fecha de la prueba" → "prueba", "Última copia fuera de línea" → "copia"): no se usa
    `_mejor_parametro` porque su umbral de palabras compartidas (pensado para plazos inicio/fin con
    más columnas de contexto) no llega a cumplirse aquí con solo la cabecera de una fecha. Se
    excluyen los parámetros de corrección de un fallo puntual ("fallida" en la clave, p. ej. "toda
    prueba o copia fallida tiene..."): comparten la misma palabra de evento pero son un plazo de
    reacción a un incidente, no la periodicidad del propio evento recurrente.
    """
    objetivo = _tokens(cab_fecha)
    mejor, mejor_puntos = None, 0
    for p in parametros:
        if "fallida" in _tokens(p.clave):
            continue
        puntos = len(objetivo & _tokens(p.clave))
        if puntos > mejor_puntos:
            mejor, mejor_puntos = p, puntos
    return mejor


def plazo_evento_recurrente_por_sistema(
    requisitos: list[Requisito],
    parametros: list[Parametro] | None = None,
    documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    """Filas de tabla con columnas "Sistema" y una fecha de evento que se repite varias veces por

    sistema a lo largo del tiempo (p. ej. REG-BKP "Fecha de la prueba" de restauración, o una sola
    vez por sistema como REG-BKP "Última copia fuera de línea"): se agrupan por (documento, tabla,
    sistema) y se ordenan por fecha, nunca por nombre de documento. Tres casos, todos con el
    `Parametro` de periodicidad que comparte concepto con la cabecera de la fecha (sin él no se
    calcula nada):
    - entre dos eventos consecutivos del mismo sistema transcurre más que el máximo permitido;
    - desde el último evento del sistema hasta la fecha de corte del documento transcurre más que
      el máximo permitido (hace falta además `documentos`, para la fecha de corte);
    - la fecha del evento no es interpretable (p. ej. "—", "No se realiza"): no hay ningún evento
      registrado para ese sistema.
    """
    if not parametros:
        return []
    docs = {d.codigo: d for d in (documentos or [])}

    grupos: dict[tuple[str | None, str | None, str], list[tuple[date | None, Requisito, str, str]]] = {}
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        sistema = _col_por_palabras(r, _SISTEMA_PALABRAS)
        fecha_col = _col_por_palabras(r, _FECHA_RECURRENTE_PALABRAS)
        if not (sistema and fecha_col and fecha_col[1]):
            continue
        grupos.setdefault((r.documento, r.tabla, sistema[1].strip()), []).append(
            (_fecha(fecha_col[1]), r, fecha_col[0], fecha_col[1]),
        )

    out: list[Hallazgo] = []
    parametro_cache: dict[str, Parametro | None] = {}

    def parametro_de(cab: str) -> Parametro | None:
        if cab not in parametro_cache:
            parametro_cache[cab] = _parametro_evento_recurrente(cab, parametros)
        return parametro_cache[cab]

    for (documento, _tabla, sistema_val), filas in grupos.items():
        filas.sort(key=lambda t: t[0] or date.min)

        for (f1, _r1, _c1, _v1), (f2, r2, c2, v2) in zip(filas, filas[1:]):
            if f1 is None or f2 is None:
                continue
            parametro = parametro_de(c2)
            if parametro is None:
                continue
            dias = (f2 - f1).days
            try:
                cumple = comparar_parametro(dias, "dias", parametro)
            except ValueError:
                continue
            if cumple:
                continue
            out.append(_hallazgo(
                len(out) + 1, r2, TipoHallazgo.NO_CUMPLE, parametro.clausula or _punto(r2),
                f"Transcurrieron {dias} días entre dos valores consecutivos de «{c2}» del sistema "
                f"{sistema_val}; supera el máximo de {parametro.valor} {parametro.unidad} de {parametro.fuente}.",
                f"{c2}: {v2}", "plazo_evento_recurrente",
            ))

        f_ult, r_ult, c_ult, v_ult = filas[-1]
        doc = docs.get(documento)
        corte = _fecha(doc.fecha) if doc else None
        parametro = parametro_de(c_ult)
        if corte is None or parametro is None:
            continue
        ubicacion_sistema = f"{r_ult.tabla}, {sistema_val}" if r_ult.tabla else r_ult.ubicacion
        r_sintetico = r_ult.model_copy(update={"ubicacion": ubicacion_sistema})
        if f_ult is None:
            out.append(_hallazgo(
                len(out) + 1, r_sintetico, TipoHallazgo.NO_CUMPLE, parametro.clausula or _punto(r_ult),
                f"El sistema {sistema_val} no tiene ningún valor interpretable de «{c_ult}» ({v_ult}).",
                f"{c_ult}: {v_ult}", "plazo_evento_recurrente",
            ))
            continue
        dias = (corte - f_ult).days
        if dias < 0:
            continue
        try:
            cumple = comparar_parametro(dias, "dias", parametro)
        except ValueError:
            continue
        if cumple:
            continue
        out.append(_hallazgo(
            len(out) + 1, r_sintetico, TipoHallazgo.NO_CUMPLE, parametro.clausula or _punto(r_ult),
            f"Último valor de «{c_ult}» del sistema {sistema_val} el {v_ult}: han transcurrido {dias} días "
            f"hasta la fecha de corte del registro ({doc.fecha}); supera el máximo de {parametro.valor} "
            f"{parametro.unidad} de {parametro.fuente}.",
            f"{c_ult}: {v_ult}", "plazo_evento_recurrente",
        ))
    return out


_LIMITE_PALABRAS = {"limite"}
_ESTADO_PALABRAS = {"estado"}
_ESTADO_ACTIVOS = {"activa", "activo"}


def limite_vencido_con_estado_activo(
    requisitos: list[Requisito], documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    """Fila con una columna "Límite" — un plazo que el propio documento ya calcula, p. ej. REG-KEY

    "Límite de rotación" (generación + periodicidad) — anterior a la fecha de corte, con una
    columna "Estado" que sigue diciendo "Activa"/"Activo": no hace falta ningún `Parametro` de
    STD-SEC-001 (el límite ya viene calculado), solo la fecha de corte del propio documento.
    """
    docs = {d.codigo: d for d in (documentos or [])}
    out: list[Hallazgo] = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        limite = _col_por_palabras(r, _LIMITE_PALABRAS)
        estado = _col_por_palabras(r, _ESTADO_PALABRAS)
        if not (limite and limite[1] and estado and estado[1]):
            continue
        if _sin_acentos(estado[1].strip().lower()) not in _ESTADO_ACTIVOS:
            continue
        fecha_limite = _fecha(limite[1])
        doc = docs.get(r.documento)
        corte = _fecha(doc.fecha) if doc else None
        if fecha_limite is None or corte is None or corte <= fecha_limite:
            continue
        dias = (corte - fecha_limite).days
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r),
            f"{limite[0]}: {limite[1]}, {dias} días antes de la fecha de corte del registro "
            f"({doc.fecha}), con «{estado[0]}: {estado[1]}».",
            f"{limite[0]}: {limite[1]}", "limite_vencido_activo",
        ))
    return out


_CIERRE_PALABRAS = {"cierre"}
_EVIDENCIA_PALABRAS = {"evidencia"}
_RESPONSABLE_PALABRAS = {"responsable"}
_VERIFICADO_PALABRAS = {"verificado"}
_CERRADA_RAICES = ("cerrad",)
_VENCIDO_RAICES = ("vencid",)
# "Fecha del informe" (distinta de "fecha de corte de seguimiento": son dos fechas del mismo
# documento con significados distintos — el plazo de corrección de un hallazgo cuenta desde la
# primera, el "¿sigue vencido hoy?" desde la segunda). Es un HECHO del propio documento (como
# `Documento.fecha` en el resto del archivo), no una política: el plazo MÁXIMO permitido, en
# cambio, viene de un `Parametro` de STD-SEC-001 (`_plazo_correccion_std`), nunca de aquí.
RE_FECHA_INFORME = re.compile(r"informe\D{0,15}?(\d{4}-\d{1,2}-\d{1,2})", re.IGNORECASE)


def _fila_cerrada(cierre: tuple[str, str] | None, estado: tuple[str, str] | None) -> bool | None:
    """True si la fila está cerrada, False si sigue abierta, None si no es interpretable.

    Dos formas de saberlo, según qué tenga la tabla: una columna "Cierre" con fecha o "Abierto"
    (como en `plazo_registro`, vía `_valor_fecha_o_abierta`), o una columna "Estado" categórica
    ("Cerrado"/"Abierto..."), como las tablas de seguimiento de auditorías.
    """
    if cierre and cierre[1]:
        fecha, abierta = _valor_fecha_o_abierta(cierre[1])
        if fecha is not None:
            return True
        if abierta:
            return False
    if estado and estado[1]:
        compacto = re.sub(r"[^a-z]", "", _sin_acentos(estado[1].strip().lower()))
        if any(raiz in compacto for raiz in _CERRADA_RAICES):
            return True
        if any(raiz in compacto for raiz in _ABIERTA_RAICES):
            return False
    return None


def _plazo_correccion_std(categoria: str, parametros: list[Parametro] | None) -> Parametro | None:
    """El `Parametro` de STD-SEC-001 para el plazo de corrección de una categoría ("mayor"/

    "menor"), por concepto (clave que contiene "correctiv" y la propia categoría) — nunca un
    número fijo en el código ni leído de la prosa del documento auditado: si STD-SEC-001 cambia el
    plazo entre corpus, esta función lo sigue. Real: `plazo_de_acciones_correctivas_mayor` (30
    días) / `_menor` (90 días), STD-SEC-001 v3.0 §9.
    """
    return next(
        (p for p in (parametros or []) if "correctiv" in p.clave.lower() and categoria in p.clave.lower()), None,
    )


def seguimiento_accion_incoherente(
    requisitos: list[Requisito],
    documentos: list[Documento] | None = None,
    parametros: list[Parametro] | None = None,
) -> list[Hallazgo]:
    """Tabla de seguimiento de hallazgos o acciones (auditorías, no conformidades, planes de

    acción…), reconocida por vocabulario de cabecera — nunca por nombre de documento: "Cierre" o
    "Estado" (si está cerrada o sigue abierta), "Evidencia", "Responsable", "Verificado por" y
    "Fecha límite". Cuatro defectos; los tres primeros son categóricos o con fechas del propio
    documento (sin ningún `Parametro`); la cláusula es fija (IS.I.OR.260, gestión de auditorías
    internas): el defecto está en el PROCESO de seguimiento, no en el control que audita cada fila
    (confirmado con la clave de desarrollo — AUD-2026-01 cita una cláusula distinta por fila en su
    propia columna "Cláusula", pero sus 6 defectos de seguimiento usan todos IS.I.OR.260):
    - cerrada sin evidencia (columna "Evidencia" vacía o "—" con la fila ya cerrada): el propio
      criterio de cierre de una auditoría exige evidencia verificada, no basta con la fecha;
    - "Verificado por" es la misma persona que el "Responsable" de la acción: sin segregación de
      funciones, la verificación no es independiente;
    - sigue abierta con su "Fecha límite" anterior a la fecha de corte del documento, o el propio
      documento ya dice "vencido" en el estado (sin "Fecha límite" que recalcular, como una tabla
      de seguimiento de auditorías anteriores que solo trae el estado);
    - una fila con "Tipo" ("mayor"/"menor") y "Fecha límite" cuyo plazo asignado, contado desde la
      fecha del propio informe (no la de corte de seguimiento: son fechas distintas), supera el
      máximo del `Parametro` de STD-SEC-001 para esa categoría (`_plazo_correccion_std`) — nunca
      leído de la prosa del documento auditado ni fijo en el código, solo del estándar corporativo.
      La "fecha del informe" en sí (desde cuándo cuenta el plazo) sí es del propio documento: es un
      HECHO de cada informe, no una política — como `Documento.fecha` en el resto del archivo.
    """
    docs = {d.codigo: d for d in (documentos or [])}
    fecha_informe_por_doc: dict[str, date] = {}
    for r in requisitos:
        if r.canal != "prosa":
            continue
        if (m := RE_FECHA_INFORME.search(r.texto)) and (f := _fecha(m.group(1))):
            fecha_informe_por_doc[r.documento] = f

    out: list[Hallazgo] = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        # Exacta, no por solapamiento: "Evidencia de cierre" también contiene "cierre" y no es la
        # columna de cierre de la fila (falso positivo real al escribir los tests de esta regla).
        cierre = _col_por_palabras_exactas(r, _CIERRE_PALABRAS)
        estado = _col_por_palabras(r, _ESTADO_PALABRAS)
        cerrada = _fila_cerrada(cierre, estado) if (cierre or estado) else None

        if cierre or estado:
            evidencia = _col_por_palabras(r, _EVIDENCIA_PALABRAS)
            if cerrada is True and evidencia and not _codigo_citado(evidencia[1]):
                out.append(_hallazgo(
                    len(out) + 1, r, TipoHallazgo.NO_CUMPLE, "IS.I.OR.260",
                    f"Cerrada sin evidencia ({evidencia[0]}: «{evidencia[1]}»): un hallazgo se cierra "
                    "con evidencia verificada, no basta con la fecha de cierre.",
                    f"{(cierre or estado)[0]}: {(cierre or estado)[1]}", "seguimiento_evidencia",
                ))

            responsable = _col_por_palabras(r, _RESPONSABLE_PALABRAS)
            verificado = _col_por_palabras(r, _VERIFICADO_PALABRAS)
            if (responsable and responsable[1] and verificado and verificado[1]
                    and _sin_acentos(responsable[1].strip().lower()) == _sin_acentos(verificado[1].strip().lower())):
                out.append(_hallazgo(
                    len(out) + 1, r, TipoHallazgo.NO_CUMPLE, "IS.I.OR.260",
                    f"{verificado[0]} ({verificado[1]}) es la misma persona que {responsable[0]} "
                    f"({responsable[1]}): la verificación no es independiente.",
                    f"{verificado[0]}: {verificado[1]}", "seguimiento_verificacion",
                ))

            if cerrada is False:
                limite = _col_por_palabras(r, _LIMITE_PALABRAS)
                fecha_limite = _fecha(limite[1]) if limite and limite[1] else None
                doc = docs.get(r.documento)
                corte = _fecha(doc.fecha) if doc else None
                vencido_explicito = bool(
                    estado and estado[1] and any(raiz in _sin_acentos(estado[1].lower()) for raiz in _VENCIDO_RAICES)
                )
                if fecha_limite is not None and corte is not None and corte > fecha_limite:
                    dias = (corte - fecha_limite).days
                    out.append(_hallazgo(
                        len(out) + 1, r, TipoHallazgo.NO_CUMPLE, "IS.I.OR.260",
                        f"Sigue abierta con {limite[0]}: {limite[1]}, {dias} días antes de la fecha de "
                        f"corte del documento ({doc.fecha}).",
                        f"{limite[0]}: {limite[1]}", "seguimiento_vencido",
                    ))
                elif limite is None and vencido_explicito:
                    out.append(_hallazgo(
                        len(out) + 1, r, TipoHallazgo.NO_CUMPLE, "IS.I.OR.260",
                        f"Sigue abierta y vencida según el propio documento ({estado[0]}: {estado[1]}).",
                        f"{estado[0]}: {estado[1]}", "seguimiento_vencido",
                    ))

        tipo = _col_por_palabras(r, _TIPO_PALABRAS)
        limite = _col_por_palabras(r, _LIMITE_PALABRAS)
        fecha_informe = fecha_informe_por_doc.get(r.documento)
        if tipo and tipo[1] and limite and limite[1] and fecha_informe and parametros:
            valor_tipo = _sin_acentos(tipo[1].strip().lower())
            categoria = next((c for c in ("mayor", "menor") if c in valor_tipo), None)
            parametro = _plazo_correccion_std(categoria, parametros) if categoria else None
            fecha_limite_fila = _fecha(limite[1])
            if parametro is not None and fecha_limite_fila is not None:
                dias_asignados = (fecha_limite_fila - fecha_informe).days
                try:
                    cumple = comparar_parametro(dias_asignados, "dias", parametro)
                except ValueError:
                    cumple = True  # unidad no comparable: no se adivina
                if not cumple:
                    out.append(_hallazgo(
                        len(out) + 1, r, TipoHallazgo.NO_CUMPLE, parametro.clausula or "IS.I.OR.260",
                        f"{tipo[0]}: {tipo[1]} con {limite[0]}: {limite[1]}, {dias_asignados} días desde "
                        f"la fecha del informe ({fecha_informe.isoformat()}); supera el máximo de "
                        f"{parametro.valor} {parametro.unidad} de {parametro.fuente} para una no "
                        f"conformidad {categoria}.",
                        f"{tipo[0]}: {tipo[1]} · {limite[0]}: {limite[1]}", "seguimiento_plazo_correccion",
                    ))
    return out


_TIPO_PALABRAS = {"tipo"}
_MFA_PALABRAS = {"mfa"}
_PRIVILEGIADA = {"privilegiada", "privilegiado"}


def cuenta_privilegiada_insegura(requisitos: list[Requisito]) -> list[Hallazgo]:
    """Fila de cuenta ("Cuenta" + "Empleado") cuyo "Tipo" es privilegiada: dos defectos, sin

    necesitar ningún `Parametro` (son controles categóricos, no un plazo):
    - "MFA" no es "Sí" (una cuenta privilegiada sin autenticación multifactor);
    - el "Empleado" no es una persona individual (p. ej. "— (turno de operación)"): una cuenta
      privilegiada compartida, sin titular, no es aceptable aunque tenga MFA.
    """
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        cuenta = _col_por_palabras(r, _CUENTA_PALABRAS)
        empleado = _col_por_palabras(r, _EMPLEADO_PALABRAS)
        tipo = _col_por_palabras(r, _TIPO_PALABRAS)
        if not (cuenta and empleado and tipo):
            continue
        if _sin_acentos(tipo[1].strip().lower()) not in _PRIVILEGIADA:
            continue  # no es una cuenta privilegiada: no aplica ninguno de los dos controles
        mfa = _col_por_palabras(r, _MFA_PALABRAS)
        if mfa and mfa[1] and _sin_acentos(mfa[1].strip().lower()) not in {"si", "sí"}:
            out.append(_hallazgo(
                len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r),
                f"Cuenta privilegiada ({cuenta[1]}) sin autenticación multifactor ({mfa[0]}: {mfa[1]}).",
                f"{mfa[0]}: {mfa[1]}", "cuenta_privilegiada",
            ))
        if empleado[1].strip().startswith(("—", "-")):
            out.append(_hallazgo(
                len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r),
                f"Cuenta privilegiada ({cuenta[1]}) compartida ({empleado[0]}: {empleado[1]}), sin titular individual.",
                f"{empleado[0]}: {empleado[1]}", "cuenta_privilegiada",
            ))
    return out


_PROPIETARIO_PALABRAS = {"propietario"}
_FIRMADA_PALABRAS = {"firmada"}
_REVISADOS_PALABRAS = {"revisado"}
_REVOCADOS_PALABRAS = {"revocado"}


def revision_accesos_incoherente(requisitos: list[Requisito]) -> list[Hallazgo]:
    """Fila de revisión de accesos (con columnas de "revisados" y "revocados", y "Propietario" /

    "Firmada por"): dos defectos categóricos, sin ningún `Parametro`:
    - más accesos "revocados" que "revisados" en la misma revisión (registro incoherente);
    - la firma no es del propio "Propietario" del sistema sino de otra persona.
    """
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        revisados = _col_por_palabras(r, _REVISADOS_PALABRAS)
        revocados = _col_por_palabras(r, _REVOCADOS_PALABRAS)
        if revisados and revocados and revisados[1].strip().isdigit() and revocados[1].strip().isdigit():
            n_revisados, n_revocados = int(revisados[1]), int(revocados[1])
            if n_revocados > n_revisados:
                out.append(_hallazgo(
                    len(out) + 1, r, TipoHallazgo.INCONSISTENCIA, _punto(r, "IS.I.OR.245"),
                    f"{revocados[0]} ({n_revocados}) supera a {revisados[0]} ({n_revisados}): registro incoherente.",
                    f"{revocados[0]}: {revocados[1]}", "revision_accesos",
                ))
        propietario = _col_por_palabras(r, _PROPIETARIO_PALABRAS)
        firmada = _col_por_palabras(r, _FIRMADA_PALABRAS)
        if propietario and firmada and propietario[1] and firmada[1] and propietario[1].strip().lower() != firmada[1].strip().lower():
            out.append(_hallazgo(
                len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r),
                f"La revisión la firma {firmada[1].strip()} ({firmada[0]}), no el propietario del sistema "
                f"({propietario[0]}: {propietario[1].strip()}).",
                f"{firmada[0]}: {firmada[1]}", "revision_accesos",
            ))
    return out


_VERIFICADA_PALABRAS = {"verificada"}


def vulnerabilidad_cerrada_sin_verificar(requisitos: list[Requisito]) -> list[Hallazgo]:
    """Fila con columnas "Corrección" y "Verificada": si la corrección ya tiene fecha (no sigue

    "Pendiente" ni abierta) pero "Verificada" no es "Sí", la vulnerabilidad se cerró sin comprobar
    que la corrección funciona. Categórico, sin ningún `Parametro`.
    """
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        correccion = _col_por_palabras(r, _CORRECCION_COL_PALABRAS)
        verificada = _col_por_palabras(r, _VERIFICADA_PALABRAS)
        if not (correccion and verificada and verificada[1]):
            continue
        if _fecha(correccion[1]) is None:
            continue  # sigue pendiente o no es una fecha: no hay nada que verificar todavía
        if _sin_acentos(verificada[1].strip().lower()) in {"si", "sí"}:
            continue
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r),
            f"Corregida el {correccion[1].strip()} ({correccion[0]}), pero {verificada[0]}: {verificada[1]}.",
            f"{verificada[0]}: {verificada[1]}", "vulnerabilidad_sin_verificar",
        ))
    return out


_RESULTADO_PALABRAS = {"resultado"}
_RTO_PALABRAS = {"rto"}
_TIEMPO_REAL_PALABRAS = {"real"}
_ACCION_CORRECTIVA_PALABRAS = {"correctiva"}
_FALLIDA = {"fallida", "fallido"}
_SATISFACTORIA = {"satisfactoria", "satisfactorio"}
_REPETIDA_PALABRAS = {"repetida"}


def prueba_restauracion_incoherente(requisitos: list[Requisito]) -> list[Hallazgo]:
    """Fila de prueba de restauración (Resultado + "Acción correctiva", o Resultado + RTO/tiempo

    real) o de incidencia de copia (Incidencia + "Copia repetida"): tres defectos categóricos o
    numéricos dentro de la propia fila, sin ningún `Parametro`:
    - Resultado "Fallida" sin ninguna acción correctiva registrada;
    - Resultado "Satisfactoria" pero el tiempo real supera al RTO objetivo (contradicción);
    - una incidencia de copia que no se repitió ("Copia repetida" no es "Sí").
    """
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        resultado = _col_por_palabras(r, _RESULTADO_PALABRAS)
        if resultado and resultado[1]:
            valor_resultado = _sin_acentos(resultado[1].strip().lower())
            correctiva = _col_por_palabras(r, _ACCION_CORRECTIVA_PALABRAS)
            if valor_resultado in _FALLIDA and correctiva and _codigo_citado(correctiva[1]) is None:
                out.append(_hallazgo(
                    len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r, "IS.I.OR.220"),
                    f"Resultado {resultado[1].strip()} sin ninguna acción correctiva registrada "
                    f"({correctiva[0]}: {correctiva[1]}).",
                    f"{resultado[0]}: {resultado[1]}", "prueba_restauracion",
                ))
            rto = _col_por_palabras(r, _RTO_PALABRAS)
            real = _col_por_palabras(r, _TIEMPO_REAL_PALABRAS)
            if valor_resultado in _SATISFACTORIA and rto and real:
                try:
                    v_rto, v_real = float(rto[1].replace(",", ".")), float(real[1].replace(",", "."))
                except ValueError:
                    pass
                else:
                    if v_real > v_rto:
                        out.append(_hallazgo(
                            len(out) + 1, r, TipoHallazgo.INCONSISTENCIA, _punto(r, "IS.I.OR.220"),
                            f"Resultado {resultado[1].strip()} con {real[0]} ({v_real}) superior al "
                            f"{rto[0]} ({v_rto}).",
                            f"{resultado[0]}: {resultado[1]}", "prueba_restauracion",
                        ))
        repetida = _col_por_palabras(r, _REPETIDA_PALABRAS)
        if repetida and repetida[1] and _sin_acentos(repetida[1].strip().lower()) not in {"si", "sí"}:
            out.append(_hallazgo(
                len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r, "IS.I.OR.220"),
                f"La copia fallida no se repitió ({repetida[0]}: {repetida[1]}).",
                f"{repetida[0]}: {repetida[1]}", "prueba_restauracion",
            ))
    return out


_FECHA_INCIDENCIA_PALABRAS = {"fecha"}
_CORREGIDA_INCIDENCIA_PALABRAS = {"corregida"}


def incidencia_copia_fuera_de_plazo(requisitos: list[Requisito], parametros: list[Parametro] | None = None) -> list[Hallazgo]:
    """Fila con columnas "Fecha" y "Corregida" (incidencia de copia, REG-BKP): el plazo entre las

    dos frente al `Parametro` de reacción a un fallo puntual (el único con "fallida" en la clave,
    p. ej. "toda prueba o copia fallida tiene..., 24 horas") — el mismo que `_mejor_parametro_prosa`
    excluye a propósito en `valor_prosa_vs_estandar` por ser de otro concepto allí; aquí es
    exactamente el concepto correcto, así que se busca de forma directa, no con `_mejor_parametro`.
    """
    parametro = next(
        (p for p in (parametros or []) if p.unidad in A_HORAS and "fallida" in _tokens(p.clave)), None,
    )
    if parametro is None:
        return []
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        fecha_col = _col_por_palabras(r, _FECHA_INCIDENCIA_PALABRAS)
        corregida = _col_por_palabras(r, _CORREGIDA_INCIDENCIA_PALABRAS)
        if not (fecha_col and corregida and corregida[1]):
            continue
        inicio, fin = _fecha_hora(fecha_col[1]), _fecha_hora(corregida[1])
        if inicio is None or fin is None:
            continue
        horas = (fin - inicio).total_seconds() / 3600
        if horas < 0:
            continue
        try:
            cumple = comparar_parametro(horas, "horas", parametro)
        except ValueError:
            continue
        if cumple:
            continue
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.NO_CUMPLE, parametro.clausula or _punto(r, "IS.I.OR.220"),
            f"{corregida[0]} el {corregida[1]}, {horas:.0f} horas después de {fecha_col[0]} ({fecha_col[1]}); "
            f"supera el máximo de {parametro.valor} {parametro.unidad} de {parametro.fuente}.",
            f"{corregida[0]}: {corregida[1]}", "prueba_restauracion",
        ))
    return out


_DETECCION_INC_PALABRAS = {"deteccion"}
_NOTIFICABLE_PALABRAS = {"notificable"}
_REF_NOTIFICACION_PALABRAS = {"ref"}
_INCIDENTE_COL_PALABRAS = {"incidente"}
_ENVIO_NOTIFICACION_PALABRAS = {"envio"}


def notificacion_incidente_fuera_de_plazo(
    requisitos: list[Requisito], parametros: list[Parametro] | None = None,
) -> list[Hallazgo]:
    """LOG-INC ↔ REG-NOT, uniendo por el identificador que la propia fila de incidente cita en su

    columna "Ref. notificación" — buscado por la columna "ID" de cualquier fila del lote que
    tenga también "Incidente" y "Envío de la notificación" (nunca por nombre de documento). Para
    un incidente "Notificable: Sí", tres defectos:
    - no se cita ninguna notificación (Cobertura faltante);
    - se cita una que no existe en el registro de notificaciones (Trazabilidad incorrecta);
    - existe, pero se envió más tarde del plazo de STD-SEC-001 desde la detección (No cumple;
      hace falta el `Parametro` de notificación; sin él no se calcula este último caso).

    **El tercer defecto (plazo) está desactivado en `aplicar()`** (se llama sin `parametros`, a
    propósito): no hay en la extracción de STD-SEC-001 ningún `Parametro` de "notificación a la
    autoridad competente" (IS.I.OR.230); el único candidato con "notificación" en la clave es
    `notificacion_de_incidentes_por_el_proveedor` (24h, IS.I.OR.235) — un concepto distinto
    (proveedor→NIMBUS, no NIMBUS→autoridad) — y el extracto de Part-IS disponible en este entorno
    (`fixtures/normativa_extracto.xml`) no cubre el texto real de IS.I.OR.230 con el que
    confirmar el plazo correcto. Usando el parámetro aproximado, el corpus real daba 32 de 37
    incidentes notificables fuera de plazo — una proporción demasiado alta para no poder
    verificarla contra algo real. Los otros dos defectos (categóricos, sin `Parametro`) siguen
    activos: no dependen de ningún umbral, solo de que exista o no la notificación citada.
    """
    tabla = [r for r in requisitos if r.canal == "tabla" and r.columnas]
    por_notificacion: dict[str, Requisito] = {}
    for r in tabla:
        incidente = _col_por_palabras(r, _INCIDENTE_COL_PALABRAS)
        envio = _col_por_palabras(r, _ENVIO_NOTIFICACION_PALABRAS)
        id_notificacion = _valor_columna_id(r)
        if incidente and envio and id_notificacion:
            por_notificacion[id_notificacion] = r

    parametro = next(
        (p for p in (parametros or []) if p.unidad in A_HORAS and "notificacion" in _tokens(p.clave)), None,
    )

    out: list[Hallazgo] = []
    for r in tabla:
        notificable = _col_por_palabras(r, _NOTIFICABLE_PALABRAS)
        if not notificable or _sin_acentos(notificable[1].strip().lower()) not in {"si", "sí"}:
            continue  # no es notificable, o la celda no es interpretable: no se adivina
        ref = _col_por_palabras(r, _REF_NOTIFICACION_PALABRAS)
        codigo_ref = _codigo_citado(ref[1]) if ref else None
        if codigo_ref is None:
            out.append(_hallazgo(
                len(out) + 1, r, TipoHallazgo.COBERTURA, _punto(r, "IS.I.OR.230"),
                "Incidente notificable sin ninguna notificación a la autoridad competente registrada.",
                f"{notificable[0]}: {notificable[1]}", "notificacion_incidente",
            ))
            continue
        r_not = por_notificacion.get(codigo_ref)
        if r_not is None:
            out.append(_hallazgo_cruzado(
                len(out) + 1, r, [], TipoHallazgo.TRAZABILIDAD, _punto(r, "IS.I.OR.230"),
                f"Se cita la notificación {codigo_ref}, que no existe en el registro de notificaciones.",
                f"{ref[0]}: {codigo_ref}", "notificacion_incidente",
            ))
            continue
        deteccion = _col_por_palabras(r, _DETECCION_INC_PALABRAS)
        if not (deteccion and parametro):
            continue
        envio = _col_por_palabras(r_not, _ENVIO_NOTIFICACION_PALABRAS)
        f_deteccion = _fecha_hora(deteccion[1])
        f_envio = _fecha_hora(envio[1]) if envio and envio[1] else None
        if f_deteccion is None or f_envio is None:
            continue
        horas = (f_envio - f_deteccion).total_seconds() / 3600
        if horas < 0:
            continue
        try:
            cumple = comparar_parametro(horas, "horas", parametro)
        except ValueError:
            continue
        if cumple:
            continue
        out.append(_hallazgo_cruzado(
            len(out) + 1, r, [r_not], TipoHallazgo.NO_CUMPLE, parametro.clausula or _punto(r, "IS.I.OR.230"),
            f"Detección el {deteccion[1]}; {r_not.documento} registra el envío de la notificación "
            f"{horas:.0f} horas después, supera el máximo de {parametro.valor} {parametro.unidad} de "
            f"{parametro.fuente}.",
            f"{deteccion[0]}: {deteccion[1]}", "notificacion_incidente",
        ))
    return out


_CADUCIDAD_PALABRAS = {"caducidad"}
_VIGENTE_COL_PALABRAS = {"vigente"}
_ULTIMA_PALABRAS = {"ultima"}
_FORMACION_PROV_PALABRAS = {"formacion"}


def proveedor_declaracion_incoherente(
    requisitos: list[Requisito],
    documentos: list[Documento] | None = None,
    parametros: list[Parametro] | None = None,
) -> list[Hallazgo]:
    """Declaración de seguridad de un proveedor (SUP-SEC-*): dos defectos dentro de la propia

    fila, comparados contra la fecha de la propia declaración (`Documento.fecha`, nunca contra
    una fecha de corte de otro documento — no hay "hoy" fuera de eso):
    - una fila con "Caducidad" y "Vigente"/"Estado" donde la caducidad ya pasó pero la fila la
      sigue declarando vigente (Inconsistencia; no hace falta ningún `Parametro`);
    - una fila de persona con acceso ("Última formación") caducada más de lo que permite
      STD-SEC-001 en la fecha de la propia declaración (No cumple; hace falta el `Parametro`).

    **Desactivada en `aplicar()`, sin validar contra el corpus real**: las declaraciones de
    proveedor (SUP-SEC-*) están escaneadas; `main` ya tiene el código de OCR, pero este entorno
    sigue sin las credenciales de Azure (`AZURE_DOCINTEL_ENDPOINT`/`AZURE_OPENAI_API_KEY` en
    `.env`), así que no hay ninguna extracción real con la que comprobar los nombres de columna
    (son los que describe `datos/kit/clave_desarrollo.csv` en prosa, no confirmados). Se deja el
    código y los tests completos; en cuanto se pueda extraer un SUP-SEC-* real, comprobar los
    nombres de columna reales y, si hacen falta ajustes, reactivarla en `aplicar()`.
    """
    docs = {d.codigo: d for d in (documentos or [])}
    parametro_formacion = next(
        (p for p in (parametros or []) if p.unidad in A_HORAS and "formacion" in _tokens(p.clave)), None,
    )
    out: list[Hallazgo] = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        doc = docs.get(r.documento)
        fecha_declaracion = _fecha(doc.fecha) if doc else None
        if fecha_declaracion is None:
            continue  # sin la fecha de la propia declaración no hay con qué comparar

        caducidad = _col_por_palabras(r, _CADUCIDAD_PALABRAS)
        vigente_col = _col_por_palabras(r, _VIGENTE_COL_PALABRAS)
        if caducidad and vigente_col and caducidad[1] and vigente_col[1]:
            fecha_caducidad = _fecha(caducidad[1])
            valor_vigente = _sin_acentos(vigente_col[1].strip().lower())
            declara_vigente = valor_vigente.startswith("vigente") or valor_vigente == "si"
            if fecha_caducidad and declara_vigente and fecha_caducidad < fecha_declaracion:
                out.append(_hallazgo(
                    len(out) + 1, r, TipoHallazgo.INCONSISTENCIA, _punto(r, "IS.I.OR.235"),
                    f"{caducidad[0]} el {caducidad[1].strip()}, antes de la fecha de la declaración "
                    f"({doc.fecha}), aunque el apartado la declara vigente ({vigente_col[0]}: {vigente_col[1]}).",
                    f"{caducidad[0]}: {caducidad[1]}", "proveedor_declaracion",
                ))

        ultima = _col_por_palabras(r, _ULTIMA_PALABRAS)
        formacion = _col_por_palabras(r, _FORMACION_PROV_PALABRAS)
        if ultima and formacion and ultima[0] == formacion[0] and ultima[1] and parametro_formacion:
            fecha_formacion = _fecha(ultima[1])
            if fecha_formacion:
                dias = (fecha_declaracion - fecha_formacion).days
                if dias >= 0:
                    try:
                        cumple = comparar_parametro(dias, "dias", parametro_formacion)
                    except ValueError:
                        cumple = True
                    if not cumple:
                        out.append(_hallazgo(
                            len(out) + 1, r, TipoHallazgo.INCONSISTENCIA,
                            parametro_formacion.clausula or _punto(r, "IS.I.OR.240"),
                            f"{ultima[0]} el {ultima[1].strip()} tiene más de {parametro_formacion.valor} "
                            f"{parametro_formacion.unidad} en la fecha de la declaración ({doc.fecha}).",
                            f"{ultima[0]}: {ultima[1]}", "proveedor_declaracion",
                        ))
    return out


_TRATAMIENTO_PALABRAS = {"tratamiento"}
_NIVEL_RIESGO_PALABRAS = {"nivel"}
_SIN_TRATAMIENTO = ("ninguno", "asumido")


def riesgo_alto_sin_tratamiento(requisitos: list[Requisito]) -> list[Hallazgo]:
    """Fila de evaluación de riesgos (con columnas "Nivel" y "Tratamiento") de nivel "Alto" cuyo

    tratamiento es "Ninguno"/"asumido" (sin plan): un riesgo de nivel alto no se puede asumir sin
    más, tiene que tratarse. Categórico, sin ningún `Parametro`.
    """
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        nivel = _col_por_palabras(r, _NIVEL_RIESGO_PALABRAS)
        tratamiento = _col_por_palabras(r, _TRATAMIENTO_PALABRAS)
        if not (nivel and tratamiento and nivel[1] and tratamiento[1]):
            continue
        if nivel[1].strip().lower() != "alto":
            continue
        valor_tratamiento = _sin_acentos(tratamiento[1].lower())
        if any(p in valor_tratamiento for p in _SIN_TRATAMIENTO):
            out.append(_hallazgo(
                len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r),
                f"Riesgo de nivel {nivel[1].strip()} sin tratamiento ({tratamiento[0]}: {tratamiento[1].strip()}).",
                f"{tratamiento[0]}: {tratamiento[1]}", "riesgo_alto_sin_tratamiento",
            ))
    return out


_PLAZO_PALABRAS = {"plazo"}
_NO_INICIADO_RAICES = ("planificad", "previst")


def tratamiento_riesgo_vencido_sin_iniciar(
    requisitos: list[Requisito], documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    """Fila de tratamiento de riesgo (columnas "Plazo" y "Estado") cuyo plazo ya es anterior a la

    fecha de corte del documento (el informe) y el tratamiento sigue sin iniciarse
    ("Planificado"/"Previsto", nunca "En curso" ni cerrado): categórico una vez calculada la
    fecha, sin ningún `Parametro` de STD-SEC-001.
    """
    docs = {d.codigo: d for d in (documentos or [])}
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        plazo = _col_por_palabras(r, _PLAZO_PALABRAS)
        estado = _col_por_palabras(r, _ESTADO_PALABRAS)
        if not (plazo and plazo[1] and estado and estado[1]):
            continue
        compacto = re.sub(r"[^a-z]", "", _sin_acentos(estado[1].strip().lower()))
        if not any(raiz in compacto for raiz in _NO_INICIADO_RAICES):
            continue
        fecha_plazo = _fecha(plazo[1])
        doc = docs.get(r.documento)
        corte = _fecha(doc.fecha) if doc else None
        if fecha_plazo is None or corte is None or corte <= fecha_plazo:
            continue
        dias = (corte - fecha_plazo).days
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.NO_CUMPLE, _punto(r),
            f"{plazo[0]}: {plazo[1]}, {dias} días antes de la fecha de corte del informe "
            f"({doc.fecha}), con «{estado[0]}: {estado[1]}» (sin iniciar).",
            f"{plazo[0]}: {plazo[1]}", "tratamiento_vencido",
        ))
    return out


_ACTIVO_PALABRAS = {"activo"}


def activo_riesgo_no_en_inventario(requisitos: list[Requisito]) -> list[Hallazgo]:
    """Fila de registro de riesgos (columnas "Activo" y "Nivel") cuyo activo no figura en la tabla

    de inventario del MISMO documento (columnas "Activo" y "Propietario", sin "Nivel": así se
    distingue del registro de riesgos sin nombrar ninguna tabla por su número). Cruce dentro del
    propio documento, nunca por nombre de documento. Sin tabla de inventario en el documento, no
    se puede comprobar: no se adivina.
    """
    inventario: dict[str, set[str]] = {}
    filas_riesgo: list[tuple[Requisito, str, str]] = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        activo = _col_por_palabras(r, _ACTIVO_PALABRAS)
        if not activo or not activo[1]:
            continue
        nivel = _col_por_palabras(r, _NIVEL_RIESGO_PALABRAS)
        propietario = _col_por_palabras(r, _PROPIETARIO_PALABRAS)
        if propietario and not nivel:
            inventario.setdefault(r.documento, set()).add(_sin_acentos(activo[1].strip().lower()))
        elif nivel:
            filas_riesgo.append((r, activo[0], activo[1]))
    out = []
    for r, cab, val in filas_riesgo:
        activos_doc = inventario.get(r.documento)
        if not activos_doc or _sin_acentos(val.strip().lower()) in activos_doc:
            continue
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.TRAZABILIDAD, _punto(r, "IS.I.OR.205"),
            f"El riesgo se refiere al activo «{val.strip()}» ({cab}), que no figura en el "
            "inventario de activos del documento.",
            f"{cab}: {val}", "activo_no_inventario",
        ))
    return out


_ACEPTADO_PALABRAS = {"aceptado"}
_ACEPTACION_CONCEPTO = {"aceptacion", "residual"}


def _rol_aceptacion_residual(clausulas: list[Clausula] | None) -> str | None:
    """El rol que STD-SEC-001 exige para aceptar el riesgo residual (p. ej. "Dirección"), leído de

    la propia tabla de parámetros del estándar — nunca fijo en el código: si el estándar cambia de
    rol entre corpus, esta función lo sigue. El extractor deja estos apartados como texto con
    líneas "Parámetro · Valor · Origen" (mismo separador "·" que usa para los `Parametro`
    numéricos); el de aceptación del riesgo residual no es numérico y no llega como `Parametro`,
    así que se lee aquí por vocabulario de la primera columna, no por posición de línea.
    """
    for c in clausulas or []:
        if c.tipo != "estandar":
            continue
        for linea in c.texto.splitlines():
            partes = [p.strip() for p in linea.split("·")]
            if len(partes) < 2 or not partes[1]:
                continue
            if _ACEPTACION_CONCEPTO <= _tokens(partes[0]):
                return partes[1]
    return None


def aceptacion_riesgo_residual_rol_incorrecto(
    requisitos: list[Requisito], clausulas: list[Clausula] | None = None,
) -> list[Hallazgo]:
    """Fila de aceptación del riesgo residual ("Aceptado por") cuyo rol no es el que exige

    STD-SEC-001 (leído de la propia tabla de parámetros del estándar, nunca fijo en el código:
    ver `_rol_aceptacion_residual`). Sin ese rol en la extracción, no se compara nada. Si la fila
    dice que el riesgo no se acepta (p. ej. "No se aceptan: requieren tratamiento adicional"), no
    hay ningún rol que comparar: no es este defecto.
    """
    rol_exigido = _rol_aceptacion_residual(clausulas)
    if not rol_exigido:
        return []
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        aceptado = _col_por_palabras(r, _ACEPTADO_PALABRAS)
        valor = _codigo_citado(aceptado[1]) if aceptado else None
        if valor is None:
            continue
        compacto = re.sub(r"[^a-z0-9]", "", _sin_acentos(valor.lower()))
        if "acept" in compacto:
            continue  # no es un rol, es la propia decisión de (no) aceptar: no hay con qué comparar
        if _sin_acentos(rol_exigido.lower()) in _sin_acentos(valor.lower()):
            continue  # el rol exigido aparece citado: cumple
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.INCONSISTENCIA, "IS.I.OR.210",
            f"El riesgo residual lo acepta «{valor}» ({aceptado[0]}), no «{rol_exigido}» como exige STD-SEC-001.",
            f"{aceptado[0]}: {valor}", "aceptacion_residual",
        ))
    return out


RE_FECHA_ANTERIOR = re.compile(
    r"anterior\D{0,20}?(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{4})", re.IGNORECASE,
)


def plazo_evaluacion_periodica(
    requisitos: list[Requisito],
    parametros: list[Parametro] | None = None,
    documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    """Prosa que declara la fecha de la evaluación anterior (p. ej. "Fecha de la evaluación

    anterior: 2023-06-02", en el §1 de una evaluación de riesgos): el plazo transcurrido hasta la
    fecha de corte del propio documento (la evaluación actual) se calcula con código y se compara
    con el `Parametro` de periodicidad de STD-SEC-001 que mejor encaje por vocabulario de la frase
    (nunca por nombre de documento). Sin `Parametro` de tiempo que encaje, no se adivina.

    El concepto de ESTA regla es siempre "revisión/evaluación de RIESGOS" (es el tema del propio
    §1 de cualquier EVR-*, por definición): se prioriza un `Parametro` cuya clave tenga "riesgo" y
    "evaluacion"/"revision" juntos sobre el de mejor solapamiento genérico de `_mejor_parametro`.
    Caso real (EVR-PRV): "evaluación de riesgos de seguridad de la información de: Servicios
    prestados por proveedores" comparte "evaluación" con `evaluacion_de_seguridad_del_proveedor`
    (IS.I.OR.235, periodicidad de evaluación de PROVEEDORES, concepto distinto) y gana por
    solapamiento de toda la frase; ni `_mejor_parametro_prosa` lo corrige, porque "evaluación" —la
    única palabra que comparten AMBOS candidatos— ya basta para que el chequeo de proximidad local
    se dé por satisfecho. "riesgo" sí distingue: solo lo tiene `revision_de_la_evaluacion_de_
    riesgos`, el concepto correcto para la periodicidad de ESTA evaluación.
    """
    parametros_tiempo = [p for p in (parametros or []) if p.unidad in A_HORAS]
    if not parametros_tiempo:
        return []
    docs = {d.codigo: d for d in (documentos or [])}
    out = []
    for r in requisitos:
        if r.canal != "prosa":
            continue
        m = RE_FECHA_ANTERIOR.search(r.texto)
        if not m:
            continue
        anterior = _fecha(m.group(1))
        doc = docs.get(r.documento)
        actual = _fecha(doc.fecha) if doc else None
        if anterior is None or actual is None or actual <= anterior:
            continue
        dias = (actual - anterior).days
        parametro = None
        if "riesgo" in _tokens(r.texto):
            parametro = next(
                (p for p in parametros_tiempo
                 if "riesgo" in _tokens(p.clave) and _tokens(p.clave) & {"evaluacion", "revision"}),
                None,
            )
        parametro = parametro or _mejor_parametro(r.texto, parametros_tiempo)
        if parametro is None:
            continue
        try:
            cumple = comparar_parametro(dias, "dias", parametro)
        except ValueError:
            continue
        if cumple:
            continue
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.NO_CUMPLE, parametro.clausula or _punto(r),
            f"Han transcurrido {dias} días desde la evaluación anterior ({m.group(1)}) hasta la "
            f"fecha de esta evaluación ({doc.fecha}); supera el máximo de {parametro.valor} "
            f"{parametro.unidad} de {parametro.fuente} («{parametro.texto}»).",
            m.group(0), "plazo_evaluacion",
        ))
    return out


def fecha_imposible(requisitos: list[Requisito]) -> list[Hallazgo]:
    """Fila de tabla cuya fecha de cierre es anterior a la de inicio (corrección antes de

    detección, cierre antes de apertura…): un registro incoherente que se detecta sin ningún
    `Parametro` de STD-SEC-001. Mismas palabras de cabecera que `plazo_registro` (nunca por nombre
    de documento); si la fila está abierta ('Pendiente', '—'…) no hay dos fechas que comparar y no
    es esta regla la que debe mirarla. Busca columnas que de verdad sean fecha (`_col_e_indice_
    fecha`), no solo que compartan vocabulario: una columna categórica de por medio ("Notificación
    externa": "No"/"No aplica") no debe hacer que se descarte la fila entera si la fecha real está
    en la columna siguiente.
    """
    out = []
    for r in requisitos:
        if r.canal != "tabla" or not r.columnas:
            continue
        items = list(r.columnas.items())
        inicio_col = _col_e_indice_fecha(items, _INICIO_PALABRAS)
        if inicio_col is None:
            continue
        idx_inicio, cab_inicio, val_inicio = inicio_col
        fin_col = _col_e_indice_fecha(items, _FIN_PALABRAS, desde=idx_inicio + 1)
        if fin_col is None:
            continue
        _, cab_fin, val_fin = fin_col
        inicio, fin = _fecha(val_inicio), _fecha(val_fin)
        if inicio is None or fin is None or fin >= inicio:
            continue
        dias = (inicio - fin).days
        out.append(_hallazgo(
            len(out) + 1, r, TipoHallazgo.INCONSISTENCIA, _punto(r),
            f"{cab_fin} ({val_fin}) es anterior a {cab_inicio} ({val_inicio}): {dias} días antes, "
            "registro incoherente.",
            _cita_entre(r.texto, cab_inicio, val_inicio, cab_fin, val_fin), "fecha_imposible",
        ))
    return out


_NUMERO_PALABRAS = {"numero"}


def _singular(palabra: str) -> str:
    """Quita solo la "-s" final (no "-es"): a diferencia de `_raiz` (pensada para plurales en

    "-ión"/"-ón" como "revisiones"), aquí las etiquetas son adjetivos cortos ("conformes",
    "altos") donde quitar únicamente la "-s" ya da el singular correcto.
    """
    p = _sin_acentos(palabra.strip().lower())
    return p[:-1] if len(p) > 3 and p.endswith("s") else p


def _fila_resumen(r: Requisito) -> tuple[str, str, int] | None:
    """(cabecera de la categoría, etiqueta, conteo) si la fila es de un resumen tipo "categoría +

    número de…": dos columnas, una con la etiqueta (p. ej. "Resultado": "Conforme") y otra que
    menciona "número" en la cabecera con un entero (p. ej. "Número de requisitos": "95"). Nunca por
    nombre de documento ni de tabla.
    """
    if r.canal != "tabla" or len(r.columnas) < 2:
        return None
    col_numero = _col_por_palabras(r, _NUMERO_PALABRAS)
    if col_numero is None or not col_numero[1].strip().isdigit():
        return None
    otras = [(k, v) for k, v in r.columnas.items() if k != col_numero[0]]
    if len(otras) != 1 or not otras[0][1]:
        return None  # más de una columna candidata a "etiqueta": no está claro cuál usar, no se adivina
    cab_cat, etiqueta = otras[0]
    return cab_cat, etiqueta, int(col_numero[1])


_CLAUSULA_POR_CONCEPTO_RECUENTO = {"resultado": "IS.I.OR.245", "nivel": "IS.I.OR.205"}


def recuento_resumen_vs_detalle(
    requisitos: list[Requisito], documentos: list[Documento] | None = None,
) -> list[Hallazgo]:
    """Una tabla resumen ("Nivel" / "Número de riesgos": Alto 6, Medio 11, Bajo 17…) frente al

    recuento real de una tabla de detalle del MISMO documento que comparte columna por vocabulario
    (p. ej. también tiene "Nivel"): si lo que declara el resumen no coincide con lo que de verdad
    hay en el detalle, es una Inconsistencia. La fila "Total" del resumen no cuenta como categoría
    a buscar (es un agregado, no una etiqueta de fila de detalle).

    **Un solo `Hallazgo` por tabla resumen**, no uno por categoría que no cuadra: la clave de
    desarrollo trata todo el resumen de una tabla como un único defecto (p. ej. "Tabla 2 (§3) ↔
    tabla de resultados" cubre a la vez "Conforme", "No conforme" y "Total verificados"); emitir
    un hallazgo por categoría generaba 2-3 filas que compiten por el mismo defecto de la clave —
    el puntuador solo empareja una, y las demás contaban como falsos positivos del mismo defecto
    real (visto en el corpus real: 3 aciertos, 4 FP, con las categorías de más contando como FP).

    **No se aplica a documentos escaneados** (`Documento.escaneado`, nunca por nombre): el ruido
    propio del OCR en la cabecera o en una celda (p. ej. "Tipo®" en vez de "Tipo") hace poco fiable
    la aritmética exacta que compara — falso positivo real visto por el puesto 4 en AUD-2026-01
    Tabla 4 (§5). No hay ningún `Parametro` que ajustar aquí: es una cuestión de fiabilidad del
    propio recuento, no de vocabulario.
    """
    escaneados = {d.codigo for d in (documentos or []) if d.escaneado}
    requisitos = [r for r in requisitos if r.documento not in escaneados]
    por_doc_tabla: dict[tuple[str | None, str | None], list[tuple[Requisito, str, str, int]]] = {}
    for r in requisitos:
        fila = _fila_resumen(r)
        if fila is None:
            continue
        cab_cat, etiqueta, conteo = fila
        por_doc_tabla.setdefault((r.documento, r.tabla), []).append((r, cab_cat, etiqueta, conteo))

    detalle_por_doc: dict[str | None, list[Requisito]] = {}
    for r in requisitos:
        if r.canal == "tabla" and r.columnas:
            detalle_por_doc.setdefault(r.documento, []).append(r)

    out: list[Hallazgo] = []
    for (documento, tabla_resumen), filas in por_doc_tabla.items():
        categorias = [(r, cab_cat, et, n) for r, cab_cat, et, n in filas if _singular(et) != "total"]
        if len(categorias) < 2:
            continue  # un resumen de una sola categoría no deja nada que comprobar por diferencia
        cab_cat = categorias[0][1]
        candidatas = [d for d in detalle_por_doc.get(documento, []) if d.tabla != tabla_resumen]
        if not candidatas:
            continue
        # dict.fromkeys (no un set): el orden de aparición debe ser estable entre ejecuciones
        # -- un `set` de cabeceras itera en un orden que depende de PYTHONHASHSEED, y con varias
        # columnas candidatas que comparten vocabulario con `cab_cat` eso hacía que `cab_detalle`
        # (y por tanto el recuento real y si hay discrepancia) cambiara de una ejecución a otra.
        cabeceras_detalle = list(dict.fromkeys(k for d in candidatas for k in d.columnas))
        cab_detalle = next((c for c in cabeceras_detalle if _tokens(c) & _tokens(cab_cat)), None)
        if cab_detalle is None:
            continue  # ninguna columna de las tablas de detalle coincide por vocabulario: no se adivina
        reales = Counter(_singular(d.columnas[cab_detalle]) for d in candidatas if d.columnas.get(cab_detalle))
        discrepancias = []
        for r, _, etiqueta, declarado in categorias:
            real = reales.get(_singular(etiqueta), 0)
            if real != declarado:
                discrepancias.append((r, etiqueta, declarado, real))
        if not discrepancias:
            continue
        r_ancla = discrepancias[0][0]
        ubicacion = f"{tabla_resumen} (§{r_ancla.seccion})" if tabla_resumen and r_ancla.seccion else r_ancla.ubicacion
        r_sintetico = r_ancla.model_copy(update={"ubicacion": ubicacion})
        detalle_texto = "; ".join(f"{declarado} «{etiqueta}» (detalle: {real})" for _, etiqueta, declarado, real in discrepancias)
        # Igual que arriba: no se saca un token "cualquiera" de `_tokens(cab_cat)` (un set, orden
        # dependiente de PYTHONHASHSEED) -- se recorre el diccionario de conceptos, que sí tiene
        # orden estable, y se usa el primero cuyo concepto aparezca en la cabecera.
        clausula = next(
            (c for concepto, c in _CLAUSULA_POR_CONCEPTO_RECUENTO.items() if concepto in _tokens(cab_cat)),
            _punto(r_ancla),
        )
        out.append(_hallazgo(
            len(out) + 1, r_sintetico, TipoHallazgo.INCONSISTENCIA, clausula,
            f"El resumen de «{cab_cat}» no coincide con la columna «{cab_detalle}» de la tabla de "
            f"detalle: {detalle_texto}.",
            f"{cab_cat}: {discrepancias[0][1]}", "recuento",
        ))
    return out


# Una línea por regla, todas con la misma forma `(requisitos, parametros, documentos) ->
# list[Hallazgo]` aunque la función de abajo no necesite todos los argumentos: así apagar una
# regla (p. ej. en la integración, si `valor_prosa_vs_estandar` o `recomendacion` bajan el F1 del
# corpus oculto) es comentar o borrar UNA línea de esta lista, siempre en el mismo sitio, sin
# tener que distinguir entre reglas con distinta firma o gateadas por un `if parametros:` suelto.
REGLAS_ACTIVAS = [
    ("recomendacion", lambda req, par, doc, cla: recomendacion(req, par, doc)),
    ("referencia_rota", lambda req, par, doc, cla: referencia_rota(req)),
    ("id_duplicado", lambda req, par, doc, cla: id_duplicado(req)),
    ("riesgo_mal_calculado", lambda req, par, doc, cla: riesgo_mal_calculado(req)),
    ("residual_mayor_que_inherente", lambda req, par, doc, cla: residual_mayor_que_inherente(req)),
    ("fecha_imposible", lambda req, par, doc, cla: fecha_imposible(req)),
    ("recuento_resumen_vs_detalle", lambda req, par, doc, cla: recuento_resumen_vs_detalle(req, doc)),
    ("cruce_personal_cuentas", lambda req, par, doc, cla: cruce_personal_cuentas(req, par)),
    ("cruce_vulnerabilidad_excepcion_cambio", lambda req, par, doc, cla: cruce_vulnerabilidad_excepcion_cambio(req, doc)),
    ("cruce_acceso_formacion", lambda req, par, doc, cla: cruce_acceso_formacion(req, par, doc)),
    ("cruce_version_lista_doc", lambda req, par, doc, cla: cruce_version_lista_doc(req, doc)),
    ("plazo_evento_recurrente_por_sistema", lambda req, par, doc, cla: plazo_evento_recurrente_por_sistema(req, par, doc)),
    ("limite_vencido_con_estado_activo", lambda req, par, doc, cla: limite_vencido_con_estado_activo(req, doc)),
    ("seguimiento_accion_incoherente", lambda req, par, doc, cla: seguimiento_accion_incoherente(req, doc, par)),
    ("cuenta_privilegiada_insegura", lambda req, par, doc, cla: cuenta_privilegiada_insegura(req)),
    ("revision_accesos_incoherente", lambda req, par, doc, cla: revision_accesos_incoherente(req)),
    ("vulnerabilidad_cerrada_sin_verificar", lambda req, par, doc, cla: vulnerabilidad_cerrada_sin_verificar(req)),
    ("prueba_restauracion_incoherente", lambda req, par, doc, cla: prueba_restauracion_incoherente(req)),
    ("incidencia_copia_fuera_de_plazo", lambda req, par, doc, cla: incidencia_copia_fuera_de_plazo(req, par)),
    # Sin pasarle `parametros`: solo corren los dos defectos categóricos (sin notificación /
    # notificación inexistente). El sub-chequeo de plazo queda desactivado, ver el docstring de
    # la función: no hay un parámetro exacto de IS.I.OR.230 con el que medirlo.
    ("notificacion_incidente_fuera_de_plazo", lambda req, par, doc, cla: notificacion_incidente_fuera_de_plazo(req)),
    ("riesgo_alto_sin_tratamiento", lambda req, par, doc, cla: riesgo_alto_sin_tratamiento(req)),
    ("plazo_evaluacion_periodica", lambda req, par, doc, cla: plazo_evaluacion_periodica(req, par, doc) if par else []),
    ("tratamiento_riesgo_vencido_sin_iniciar", lambda req, par, doc, cla: tratamiento_riesgo_vencido_sin_iniciar(req, doc)),
    ("activo_riesgo_no_en_inventario", lambda req, par, doc, cla: activo_riesgo_no_en_inventario(req)),
    ("aceptacion_riesgo_residual_rol_incorrecto",
     lambda req, par, doc, cla: aceptacion_riesgo_residual_rol_incorrecto(req, cla)),
    ("valor_prosa_vs_estandar", lambda req, par, doc, cla: valor_prosa_vs_estandar(req, par, doc) if par else []),
    ("plazo_registro", lambda req, par, doc, cla: plazo_registro(req, par, doc) if par else []),
    ("version_protocolo_insegura", lambda req, par, doc, cla: version_protocolo_insegura(req, par, doc) if par else []),
    ("responsabilidad_sin_definir", lambda req, par, doc, cla: responsabilidad_sin_definir(req)),
    ("alcance_declarado_vs_tabla", lambda req, par, doc, cla: alcance_declarado_vs_tabla(req)),
    # Desactivada: ver su docstring (no se puede comprobar contra una extracción OCR real en
    # este entorno; no se activa hasta confirmarla con texto real de SUP-SEC-*).
    # ("proveedor_declaracion_incoherente", lambda req, par, doc, cla: proveedor_declaracion_incoherente(req, doc, par)),
]


def aplicar(
    requisitos: list[Requisito],
    parametros: list[Parametro] | None = None,
    documentos: list[Documento] | None = None,
    clausulas: list[Clausula] | None = None,
) -> list[Hallazgo]:
    hallazgos = [h for _, regla in REGLAS_ACTIVAS for h in regla(requisitos, parametros, documentos, clausulas)]
    return apartar_celdas_dudosas(hallazgos, requisitos)  # apoyados en una celda dudosa del OCR → Requiere revisión


def nodo(estado: dict) -> dict:
    """Las reglas corren igual en demo y en real: no llaman a ningún servicio. Toda la lógica vive

    en `aplicar()`; este nodo solo lee del estado y evita duplicados. `parametros`
    (`list[Parametro]`), `documentos_info` (`list[Documento]`) y `clausulas` (`list[Clausula]`,
    normativa + apartados de STD-SEC-001, los mismos que usan el auditor y la trazabilidad) son
    opcionales — sin ellos solo corren las reglas que no dependen de STD-SEC-001. Ojo:
    `estado["documentos"]` son rutas de PDF (`list[str]`), no `Documento`; el campo con los
    `Documento` es `documentos_info`.
    """
    ya = {(h.documento, h.ubicacion) for h in estado["hallazgos"] if h.veredicto == "No cumple"}
    nuevos = [
        h for h in aplicar(estado["requisitos"], estado.get("parametros"), estado.get("documentos_info"),
                           estado.get("clausulas"))
        if (h.documento, h.ubicacion) not in ya
    ]
    return {"hallazgos": estado["hallazgos"] + nuevos, "reglas_hechas": True}
