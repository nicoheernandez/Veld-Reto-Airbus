"""Agente Crítico · puesto 5 (con el 3 para las reglas de consistencia).

Tres tareas:
1. Reflexión: cuestiona los hallazgos del auditor con confianza baja y pide que se
   reevalúen (máximo MAX_RONDAS vueltas; después quedan en Requiere revisión).
2. Consistencia que necesita LLM: contradicciones entre requisitos del mismo tema
   (texto vs. texto, texto vs. tabla, texto vs. figura descrita por el VLM) y requisitos
   no verificables. Lo numérico va en `reglas.py`, no aquí.
3. Filtro de precisión: "señalar de más penaliza" y "no todo lo que parece un defecto lo
   es" (un documento más exigente que el estándar no incumple). Antes del CSV, descarta o
   manda a Requiere revisión lo que no tenga evidencia verificada o confianza suficiente.
   Salvaguarda de OCR dudoso: si la salud de un documento da una confianza media del OCR por
   debajo de UMBRAL_OCR_DUDOSO, todos sus hallazgos pasan a Requiere revisión con el motivo
   (fechas y nombres mal leídos dan filas falsas) y no van al CSV; el revisor puede recuperarlos.
   Salvaguarda de ráfaga: si una misma regla en código marca al menos RAFAGA_FRACCION de las filas
   de una tabla de RAFAGA_MIN_FILAS o más, esas filas pasan a Requiere revisión: los defectos
   sembrados son pocos por tabla, y una regla que dispara en casi todas está leyendo mal la tabla
   (columnas fusionadas por el OCR, cabecera cambiada), no encontrando defectos.
   ID no encontrado en un escaneado poco fiable: una referencia rota o un cruce que no encuentra
   el ID, con el documento propio o el citado escaneado por debajo de UMBRAL_OCR_ID, pasa a
   Requiere revisión (el ID puede estar mal leído).

Plan de la versión real: agrupar requisitos por tema y por cláusula (embeddings o
`clausula_declarada`) y comparar solo pares del mismo tema con el LLM; comprobar siempre
contra STD-SEC-001 y Part-IS, no solo entre documentos parecidos (lo dice el enunciado).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

from src.esquemas import Cita, Hallazgo, TipoClausula, TipoHallazgo, Veredicto

UMBRAL_CONFIANZA = 0.6
MAX_RONDAS = 2
# Confianza media del OCR (SaludDocumento.confianza_ocr) por debajo de la cual los hallazgos de ese documento no se dan
# por buenos. Un escaneado normal del corpus queda por encima de 0,80 (verde); un sintético muy degradado (100 ppp,
# giro, ruido y sello) da 0,56 y 37 filas falsas. Ver docs/decisiones.md.
UMBRAL_OCR_DUDOSO = 0.65
# Ráfaga: una regla que marca la mitad o más de las filas de una tabla de 10 o más. En los 75 PDF limpios el máximo es
# 3 de 8 filas; con el OCR de un escaneado girado (n1/n2) que fusiona dos columnas, una regla marca 84 de 84.
RAFAGA_FRACCION = 0.5
RAFAGA_MIN_FILAS = 10
# «ID no encontrado»: una referencia o un cruce que no encuentra el ID en el documento propio o en el citado. Si alguno de
# los dos es un escaneado con confianza media del OCR por debajo de UMBRAL_OCR_ID, lo más probable es que el ID esté mal
# leído (n4: 'CZL-SEC-084', 'AMIN-03'), no roto. Los escaneados del corpus real dan 0,871–0,933.
UMBRAL_OCR_ID = 0.85
REGLAS_ID_NO_ENCONTRADO = {"regla referencia", "regla cruce_version_lista_doc", "cruces: matriz"}
_RE_TABLA = re.compile(r"^(Tabla \d+(?: \(§[\d.]+\))?), ")  # 'Tabla 2 (§3), OPC (2026-01-26 00:46)' → 'Tabla 2 (§3)'
_RE_REGLA = re.compile(r"^(regla \w+|\w+: \w+)")  # primera línea de la traza: 'regla plazo', 'cruces: matriz'


def confianzas_ocr(salud, documentos=()) -> dict[str, float]:
    """{código: confianza media del OCR} de los escaneados con confianza medida (el código, del semáforo o de la ficha)."""
    por_archivo = {Path(d.ruta).name.lower(): d.codigo for d in documentos or () if getattr(d, "ruta", None)}
    out = {}
    for s in salud or ():
        codigo = s.codigo or por_archivo.get(Path(s.archivo).name.lower(), "")
        if codigo and s.confianza_ocr is not None:
            out[codigo] = s.confianza_ocr
    return out


def a_revision_id_mal_leido(hallazgos: list[Hallazgo], confianzas: dict[str, float]) -> list[Hallazgo]:
    """«ID no encontrado» (referencia rota, documento o requisito citado que no aparece) con el documento propio o el
    citado escaneado por debajo de UMBRAL_OCR_ID → Requiere revisión con el motivo. Se decide por la regla y el tipo
    (Trazabilidad incorrecta), nunca por el texto de la justificación."""
    out = []
    for h in hallazgos:
        if (h.veredicto == Veredicto.NO_CUMPLE and h.tipo == TipoHallazgo.TRAZABILIDAD
                and _regla(h) in REGLAS_ID_NO_ENCONTRADO):
            bajos = sorted({d for d in [h.documento, *h.documentos]
                            if d in confianzas and confianzas[d] < UMBRAL_OCR_ID})
            if bajos:
                motivo = (f"ID no encontrado en un escaneado con OCR poco fiable ({', '.join(bajos)}: confianza "
                          f"{', '.join(f'{round(confianzas[d] * 100)} %' for d in bajos)} < {round(UMBRAL_OCR_ID * 100)} %); "
                          "puede estar mal leído")
                h = h.model_copy(update={"veredicto": Veredicto.REVISAR,
                                         "traza": [*h.traza, f"crítico: {motivo} → Requiere revisión"]})
        out.append(h)
    return out


def _regla(h: Hallazgo) -> str | None:
    """Qué regla en código produjo el hallazgo (no el ID, que el grafo puede renombrar); None si no es de una regla."""
    if h.origen != "regla" or not h.traza:
        return None
    m = _RE_REGLA.match(h.traza[0])
    return m.group(1) if m else None


def rafagas(hallazgos: list[Hallazgo], requisitos) -> dict[tuple[str, str, str], str]:
    """{(documento, ubicación, regla): motivo} de las filas que una misma regla marca en RAFAGA_FRACCION o más de una tabla con
    RAFAGA_MIN_FILAS filas o más. Las filas de cada tabla se cuentan con los requisitos del extractor ('Tabla N (§x), …')."""
    filas: Counter = Counter()
    for r in requisitos or ():
        m = _RE_TABLA.match(r.ubicacion or r.id or "")
        if m:
            filas[(r.documento, m.group(1))] += 1
    marcadas: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for h in hallazgos:
        regla = _regla(h)
        m = _RE_TABLA.match(h.ubicacion or "")
        if regla and m and h.veredicto == Veredicto.NO_CUMPLE:
            marcadas[(h.documento, m.group(1), regla)].add(h.ubicacion)
    out = {}
    for (documento, tabla, regla), ubicaciones in marcadas.items():
        total = filas[(documento, tabla)]
        if total >= RAFAGA_MIN_FILAS and len(ubicaciones) >= RAFAGA_FRACCION * total:
            motivo = (f"ráfaga: «{regla}» marca {len(ubicaciones)} de {total} filas de {tabla}; "
                      "parece una tabla mal leída, no defectos")
            out.update({(documento, u, regla): motivo for u in ubicaciones})
    return out


def a_revision_por_rafaga(hallazgos: list[Hallazgo], rafaga: dict[tuple[str, str, str], str]) -> list[Hallazgo]:
    """Las filas de una ráfaga pasan a Requiere revisión con el motivo en la traza (no van al CSV; el panel las enseña).
    Solo las de esa regla: otro hallazgo en la misma fila (otra regla, el auditor) no se toca."""
    out = []
    for h in hallazgos:
        regla = _regla(h)
        motivo = rafaga.get((h.documento, h.ubicacion, regla)) if regla else None
        if motivo and h.veredicto == Veredicto.NO_CUMPLE:
            h = h.model_copy(update={"veredicto": Veredicto.REVISAR, "traza": [*h.traza, f"crítico: {motivo} → Requiere revisión"]})
        out.append(h)
    return out


def ocr_dudoso(salud, documentos=()) -> dict[str, str]:
    """{código de documento: motivo} de los documentos cuya confianza media del OCR no llega a UMBRAL_OCR_DUDOSO.

    Si el semáforo no trae el código, se busca por el nombre del PDF en las fichas del extractor."""
    por_archivo = {Path(d.ruta).name.lower(): d.codigo for d in documentos or () if getattr(d, "ruta", None)}
    dudosos = {}
    for s in salud or ():
        if s.confianza_ocr is None or s.confianza_ocr >= UMBRAL_OCR_DUDOSO:
            continue
        codigo = s.codigo or por_archivo.get(Path(s.archivo).name.lower(), "")
        if codigo:
            dudosos[codigo] = (f"OCR dudoso: confianza media {round(s.confianza_ocr * 100)} % "
                               f"(< {round(UMBRAL_OCR_DUDOSO * 100)} %); el texto leído puede estar mal")
    return dudosos


def a_revision_por_ocr(hallazgos: list[Hallazgo], dudosos: dict[str, str]) -> list[Hallazgo]:
    """Los hallazgos de documentos con OCR dudoso pasan a Requiere revisión con el motivo en la traza (no van al CSV)."""
    out = []
    for h in hallazgos:
        motivo = dudosos.get(h.documento)
        if motivo and h.veredicto != Veredicto.REVISAR:
            h = h.model_copy(update={"veredicto": Veredicto.REVISAR, "traza": [*h.traza, f"crítico: {motivo} → Requiere revisión"]})
        out.append(h)
    return out


def consistencia(requisitos, demo: bool = False) -> list[Hallazgo]:
    if demo:
        return [
            Hallazgo(
                id="H-101",
                tipo=TipoHallazgo.NO_VERIFICABLE,
                requisito_ids=["DEM-SEC-006"],
                documento="SRS-SEC-DEMO",
                ubicacion="DEM-SEC-006 (§6.13)",
                clausula="IS.I.OR.210",
                canal="prosa",
                origen="critico",
                veredicto="No cumple",
                justificacion="«Adecuadamente seguro» no es verificable: no define amenazas ni criterio de aceptación.",
                citas=[Cita(clausula_id="SRS-SEC-DEMO DEM-SEC-006", texto_literal="adecuadamente seguro",
                            tipo=TipoClausula.DOCUMENTO)],
                confianza=0.85,
                recomendacion="Concretar amenazas, controles y criterio de verificación.",
                texto_resaltado="adecuadamente seguro",
                traza=["crítico: requisito no verificable"],
            ),
        ]
    return []  # la consistencia real con LLM (paso 9 del plan) todavía no está


def nodo(estado: dict) -> dict:
    demo = estado.get("demo", False)
    ocr = ocr_dudoso(estado.get("salud"), estado.get("documentos_info"))
    hallazgos = a_revision_por_ocr(list(estado["hallazgos"]), ocr)
    hallazgos = a_revision_por_rafaga(hallazgos, rafagas(hallazgos, estado.get("requisitos")))
    hallazgos = a_revision_id_mal_leido(hallazgos, confianzas_ocr(estado.get("salud"), estado.get("documentos_info")))
    dudosos = [  # lo de un OCR dudoso ya va a Requiere revisión: no se reevalúa
        h for h in hallazgos
        if h.origen == "auditor" and h.confianza < UMBRAL_CONFIANZA and h.rondas_reflexion < MAX_RONDAS
        and h.veredicto != Veredicto.REVISAR
    ]
    if dudosos and estado.get("rondas_critico", 0) < MAX_RONDAS:
        argumentos = {h.id: "confianza baja: justifica con la cláusula exacta o pasa a Requiere revisión" for h in dudosos}
        return {"reevaluar": [h.id for h in dudosos], "argumentos_critico": argumentos, "critica_hecha": True}
    ya = {h.id for h in hallazgos if h.origen == "critico"}  # si choca con el ID de otra etapa, el grafo lo renombra
    nuevos = a_revision_por_ocr([h for h in consistencia(estado["requisitos"], demo) if h.id not in ya], ocr)
    # Lo nuevo también pasa por trazabilidad (sus citas se verifican en código)
    return {"hallazgos": hallazgos + nuevos, "critica_hecha": True, "trazabilidad_hecha": not nuevos}
