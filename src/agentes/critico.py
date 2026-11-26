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

Plan de la versión real: agrupar requisitos por tema y por cláusula (embeddings o
`clausula_declarada`) y comparar solo pares del mismo tema con el LLM; comprobar siempre
contra STD-SEC-001 y Part-IS, no solo entre documentos parecidos (lo dice el enunciado).
"""

from __future__ import annotations

from pathlib import Path

from src.esquemas import Cita, Hallazgo, TipoClausula, TipoHallazgo, Veredicto

UMBRAL_CONFIANZA = 0.6
MAX_RONDAS = 2
# Confianza media del OCR (SaludDocumento.confianza_ocr) por debajo de la cual los hallazgos de ese documento no se dan
# por buenos. Un escaneado normal del corpus queda por encima de 0,80 (verde); un sintético muy degradado (100 ppp,
# giro, ruido y sello) da 0,56 y 37 filas falsas. Ver docs/decisiones.md.
UMBRAL_OCR_DUDOSO = 0.65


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
