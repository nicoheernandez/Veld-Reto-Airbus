"""Grafo de agentes en LangGraph · puesto 5.

Supervisor → Extractor → Salud (semáforo por documento, sin LLM) → Auditor (LLM) → Figuras (visión) → Reglas (código,
y detrás proveedores y cruces) → Trazabilidad → Crítico ⇄ Auditor
(reflexión) → Revisión humana (interrupt) → Informe (CSV de entrega).

El supervisor es determinista y solo mira banderas de etapa, nunca si hay datos: cero requisitos
o cero hallazgos es un resultado válido y llega al informe (CSV vacío).
Uso: `python -m src.grafo datos/corpus [--salida DIR] [--revisar] [--tiempo-max MIN]` o `python -m src.grafo --demo`
(datos de fixtures/). La CLI va en modo lote: no espera a nadie ni da nada por aprobado; `--revisar`
activa la pausa para el humano. `--sin-auditor` y `--sin-figuras` se saltan esa etapa, para medir (las dos juntas: solo
reglas). Sale con 0 solo si la auditoría ha terminado y el CSV es válido.

Antes del extractor, la CLI pasa los PDF por la criba (`src/criba.py`, solo la portada y sin Azure): se quedan fuera
los duplicados, los ilegibles y los PDF de texto sin código, sin leerlos enteros ni pasarlos por el OCR; los dudosos
(escaneados sin código) entran. Deja `criba.json` en la salida. `--sin-criba` la salta (todo va al extractor, como
antes). Con criba y sin ella, los PDF son los mismos (`src.rutas.listar_pdf`) y todo PDF que no se audita sale en
`informe.descartados` con su motivo. `--lista FICHERO` lee las rutas de un fichero, una por línea.

`respuestas.csv` se reescribe entero y válido tras cada etapa (CSV progresivo): si la ejecución muere, queda el de la
última etapa terminada. `progreso.json` dice en qué etapa va (se sustituye entero en cada una) y cómo ha acabado. Con `--tiempo-max`, al llegar al límite se corta la etapa en curso y se cierra sin LLM con lo
que había (ver `_cerrar`).
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import logging
import operator
import os
import sys
import threading
import time
import uuid
from collections import Counter
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import TypeAdapter, ValidationError

from src import esquemas
from src.agentes import auditor, critico, extractor, figuras, reglas, trazabilidad
from src.agentes.comun import cargar_fixture
from src.config import DATOS, PARTE_POR_DEFECTO, PARTES_FILTRO
from src.esquemas import (Clausula, Documento, EntradaCriba, Hallazgo, Parametro, Requisito, SaludDocumento,
                          Veredicto)
from src.informe import carpeta_salida, entrega_limpia, entregar, generar, rescatar, validar_csv
from src.rutas import en_carpeta_oculta, listar_pdf, ruta_publica, sustituir

NORMATIVA = DATOS / "normativa.json"
SIN_AUDITOR = "auditor desactivado por opción"
SIN_FIGURAS = "figuras desactivadas por opción"
NO_LEGIBLE = "NO LEGIBLE"  # en un aviso del extractor: falta el estándar corporativo o la lista maestra
RESERVA_CIERRE = 120.0  # segundos para cerrar sin LLM tras --tiempo-max; en los 75 PDF tarda unos 4
HILO = "auditoria-"  # nombre de los hilos de una ejecución con límite de tiempo
# Módulos de reglas extra (puesto 1) en src/agentes/, en este orden, dentro de la etapa de reglas y detrás de ellas:
# declaraciones de proveedores (!19) y cruces tabla ↔ requisito y verificación ↔ especificación (!20).
REGLAS_EXTRA = ("proveedores", "cruces")
SALUD = "salud"  # src/agentes/salud.py (puesto 1): semáforo por documento, detrás del extractor
SIN_SALUD = "salud: falta el módulo src/agentes/salud.py o su nodo; los documentos salen sin semáforo"
log = logging.getLogger("auditoria")


def _sumar(a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    """Une `tiempos`: una etapa puede correr varias veces (bucle crítico ⇄ auditor)."""
    return {k: a.get(k, 0.0) + b.get(k, 0.0) for k in {**a, **b}}


class Estado(TypedDict, total=False):
    # Configuración
    demo: bool
    modo_lote: bool  # ejecución desatendida: sin pausa para el humano y sin aprobar nada
    auto_aprobar: bool  # alias antiguo de modo_lote (compatibilidad)
    sin_auditor: bool  # no se llama al auditor (LLM), para comparar
    sin_figuras: bool  # no se llama a la visión de figuras, para comparar
    documento: str | None  # un documento (compatibilidad)
    documentos: list[str]  # rutas de los PDF: se auditan juntos (cruce entre documentos)
    ilegibles: list[str]  # rutas de los PDF dañados: fuera de `documentos`, y el informe los enseña «sin auditar»
    parte: str  # Part aplicable; por defecto IS.I.OR (config.PARTE_POR_DEFECTO)
    salida: str  # carpeta de salida; por defecto salidas/
    ejecucion: str  # clave de una ejecución con límite de tiempo (ver `Ejecucion`)
    cierre: str  # por qué se cierra sin LLM (tiempo agotado); vacío en una ejecución normal
    criba: bool  # los PDF han pasado por la criba (`src/criba.py`) antes del extractor
    arranque: float  # time.time() del arranque: lo enseña `progreso.json`
    descartados: list[EntradaCriba]  # PDF que la criba deja fuera (sin rutas de la máquina): avisos e informe
    # Datos
    requisitos: list[Requisito]
    documentos_info: list[Documento]  # cabecera de cada documento (código, versión, fecha de corte, familia)
    parametros: list[Parametro]  # valores de STD-SEC-001
    clausulas: list[Clausula]
    hallazgos: list[Hallazgo]
    clausulas_sin_cubrir: list[str]
    salud: list[SaludDocumento]  # semáforo por documento: no cambia qué se audita ni da filas en el CSV
    # Control del flujo: una bandera por etapa
    siguiente: str
    extraccion_hecha: bool
    salud_hecha: bool
    auditor_hecho: bool
    figuras_hechas: bool
    reglas_hechas: bool
    trazabilidad_hecha: bool
    critica_hecha: bool
    revision_hecha: bool
    informe: dict[str, Any]
    reevaluar: list[str]
    argumentos_critico: dict[str, str]
    rondas_critico: int  # vueltas crítico → auditor ya dadas (tope: critico.MAX_RONDAS)
    # Registro de la ejecución (cada nodo devuelve solo lo nuevo y LangGraph lo acumula)
    error_grave: str  # no hay auditoría que valga: la CLI sale con 1 aunque el CSV sea válido
    errores: Annotated[list[str], operator.add]
    avisos: Annotated[list[str], operator.add]  # no son fallos: p. ej. un PDF ajeno que no se audita
    tiempos: Annotated[dict[str, float], _sumar]


def supervisor(estado: Estado) -> dict:
    if not estado.get("extraccion_hecha"):
        paso = "extractor"
    elif not estado.get("salud_hecha"):
        paso = "salud"
    elif not estado.get("auditor_hecho") or estado.get("reevaluar"):
        paso = "auditor"
    elif not estado.get("figuras_hechas"):
        paso = "figuras"
    elif not estado.get("reglas_hechas"):
        paso = "reglas"
    elif not estado.get("trazabilidad_hecha"):
        paso = "trazabilidad"
    elif not estado.get("critica_hecha"):
        paso = "critico"
    elif not estado.get("revision_hecha"):
        paso = "revision_humana"
    elif estado.get("informe") is None:
        paso = "informe"
    else:
        paso = END
    return {"siguiente": paso}


# ---------------------------------------------------------------- Envoltorios de los agentes
# El grafo llama al `nodo` de cada agente y añade aquí lo suyo, sin tocar los archivos de sus dueños.
# `parametros` y `documentos_info` viajan en el estado: cada `nodo` los lee de ahí si los necesita.


def ids_unicos(hallazgos: list[Hallazgo]) -> list[Hallazgo]:
    """Dos etapas (o dos documentos) pueden numerar igual: el repetido se renombra y se anota en su traza."""
    reservados, vistos, out = {h.id for h in hallazgos}, set(), []
    for h in hallazgos:
        if h.id in vistos:
            n = 2
            while (nuevo := f"{h.id}-{n}") in reservados:
                n += 1
            reservados.add(nuevo)
            h = h.model_copy(update={"id": nuevo, "traza": [*h.traza, f"grafo: ID {h.id} repetido, pasa a {nuevo}"]})
        vistos.add(h.id)
        out.append(h)
    return out


def rutas_de(estado: Estado) -> list[str]:
    return estado.get("documentos") or ([estado["documento"]] if estado.get("documento") else [])


def extraer_lote(estado: Estado) -> dict:
    """`nodo` del extractor. Un PDF dañado lo hace fallar entero: se busca cuál es uno a uno y se repite sin él.

    Se repite con el resto junto porque hay cosas que cruzan documentos (versión en vigor, referencias). No cuesta más:
    lo ya leído está en su caché.
    """
    try:
        return dict(extractor.nodo(estado))
    except Exception as e:  # noqa: BLE001 - un PDF puede fallar de mil maneras
        rutas = rutas_de(estado)
        if isinstance(e, NotImplementedError) or estado.get("demo") or len(rutas) < 2:
            raise
        log.debug("extractor: falla con todos los PDF, se prueba uno a uno", exc_info=True)
        legibles, partes = [], []
        for ruta in rutas:
            try:
                partes.append(dict(extractor.nodo({**estado, "documentos": [ruta]})))
                legibles.append(ruta)
            except Exception:  # noqa: BLE001
                log.debug("%s: detalle del fallo", ruta, exc_info=True)
        if not legibles:
            raise
    ilegibles = [r for r in rutas if r not in legibles]
    try:
        res = dict(extractor.nodo({**estado, "documentos": legibles}))
    except Exception:  # noqa: BLE001 - cada uno se lee, juntos no: vale lo de cada uno
        log.debug("extractor: el resto tampoco se puede leer junto", exc_info=True)
        res = {}
        for parte in partes:
            for clave, valor in parte.items():
                res[clave] = [*res.get(clave, []), *valor] if isinstance(valor, list) else valor
    avisos = [f"{Path(r).name}: no se puede leer, no se audita" for r in ilegibles]
    return {**res, "documentos": legibles, "ilegibles": ilegibles, "avisos": [*res.get("avisos", []), *avisos]}


def paso_extractor(estado: Estado) -> dict:
    """Extractor. Red de seguridad: si su `nodo` no deja `documentos_info`, `parametros` o los apartados del estándar
    (`clausulas`), se piden aparte."""
    res = {"requisitos": [], **extraer_lote(estado), "extraccion_hecha": True}
    rutas = res.get("documentos") or rutas_de(estado)
    errores = []
    apartados = getattr(extractor, "clausulas_estandar", None)
    estandar = res.pop("clausulas", None) or []
    if not estandar and not estado.get("demo") and callable(apartados):
        try:  # el auditor los pone en su prompt y la trazabilidad verifica contra ellos las citas del estándar
            estandar = list(apartados(rutas))
        except Exception as e:  # noqa: BLE001 - sin ellos el auditor usa los parámetros
            errores.append(f"extractor.clausulas_estandar: {type(e).__name__}: {e}")
    if estandar:  # apartados de STD-SEC-001: se suman a la normativa, nunca la sustituyen
        normativa = estado.get("clausulas", [])
        ids = {c.id for c in normativa}
        res["clausulas"] = normativa + [c for c in estandar if c.id not in ids]
    for clave, modelo, nombre in (("documentos_info", Documento, "documentos"), ("parametros", Parametro, "parametros")):
        if res.get(clave):
            continue
        if estado.get("demo"):
            res[clave] = cargar_fixture(f"{nombre}_ejemplo", modelo)
            continue
        funcion = getattr(extractor, nombre, None)
        try:
            res[clave] = list(funcion(rutas)) if callable(funcion) else []
        except Exception as e:  # noqa: BLE001 - sin ellos se pierden reglas, no la auditoría
            res[clave] = []
            errores.append(f"extractor.{nombre}: {type(e).__name__}: {e}")
    if rutas and not estado.get("demo") and not res["requisitos"] and not res["documentos_info"]:
        # el extractor no falla por un PDF dañado: si no se ha podido leer ninguno, devuelve vacío
        res.update(_sin_extractor(estado, ValueError("no se ha podido leer ningún PDF")), ilegibles=list(rutas))
    avisos = [*res.get("avisos", []), *descartar_ajenos(res, rutas)]
    graves = [a for a in avisos if NO_LEGIBLE in a]  # sin el estándar o la lista se pierden reglas: no basta un aviso
    return {**res, "errores": [*res.get("errores", []), *errores, *graves], "avisos": [a for a in avisos if a not in graves]}


def descartar_ajenos(res: dict, rutas: list[str]) -> list[str]:
    """Quita de `res` lo que llega sin código de documento (un enunciado u otro PDF ajeno) y devuelve los avisos.

    Un `Requisito` no dice de qué PDF sale: el PDF se sabe por la `ruta` de su `Documento`.
    """
    todos = res["requisitos"]
    res["requisitos"] = [r for r in todos if (r.documento or "").strip()]
    res["documentos_info"] = [d for d in res["documentos_info"] if d.codigo.strip()]
    avisos = []
    con_ruta = [d for d in res["documentos_info"] if d.ruta]
    sin_ficha = {r.documento for r in res["requisitos"]} - {d.codigo for d in con_ruta}
    if con_ruta and not sin_ficha:  # si algún código no dice su ruta, no se puede saber qué PDF es el ajeno
        auditados = {os.path.normcase(Path(d.ruta).name) for d in con_ruta}
        avisos += [f"{ruta}: sin código de documento, no se audita" for ruta in rutas
                   if os.path.normcase(Path(ruta).name) not in auditados]
    if fuera := len(todos) - len(res["requisitos"]):
        avisos.append(f"{fuera} requisitos sin código de documento, descartados")
    avisos += [f"{codigo}: mismo código en {n} PDF" for codigo, n in Counter(d.codigo for d in con_ruta).items() if n > 1]
    return avisos


def sumar_requisitos(antes: list[Requisito], nuevos: list[Requisito]) -> list[Requisito]:
    """`antes` más los de `nuevos`, sin repetir (documento, id): una figura completada sustituye a la del extractor.

    Lo demás no se toca, ni los IDs repetidos que ya había (son un defecto que buscan las reglas).
    """
    salida, sitio = list(antes), {}
    for i, r in enumerate(antes):
        if (r.documento, r.id) not in sitio or r.canal == "figura":
            sitio[r.documento, r.id] = i
    for r in nuevos:
        clave = (r.documento, r.id)
        if clave not in sitio:
            sitio[clave] = len(salida)
            salida.append(r)
        elif r.canal == "figura":
            salida[sitio[clave]] = r
    return salida


def paso_figuras(estado: Estado) -> dict:
    """Figuras (visión), si su `nodo` existe. Devuelve lo nuevo (o {}) y aquí se suma a lo que había."""
    if estado.get("sin_figuras"):  # al cerrar por tiempo no es «por opción»: el motivo ya está en `errores`
        return {"figuras_hechas": True, "avisos": [] if estado.get("cierre") else [SIN_FIGURAS]}
    requisitos, hallazgos = estado.get("requisitos", []), estado.get("hallazgos", [])
    nodo = getattr(figuras, "nodo", None)
    res = dict(nodo({**estado, "requisitos": requisitos, "hallazgos": hallazgos}) or {}) if callable(nodo) else {}
    avisos = list(res.get("avisos", []))
    pendientes = sum(r.canal == "figura" for r in requisitos)
    if pendientes and not res:  # su nodo no falla aunque la visión falle en todas: que no pase en silencio
        avisos.append(f"figuras: no se ha revisado ninguna de las {pendientes} figuras")
    nuevos = [h for h in res.get("hallazgos", []) if h not in hallazgos]  # los que ya estaban vuelven iguales
    return {"requisitos": sumar_requisitos(requisitos, res.get("requisitos", [])),
            "hallazgos": ids_unicos([*hallazgos, *nuevos]), "figuras_hechas": True,
            "errores": list(res.get("errores", [])), "avisos": avisos}


def modulo_extra(nombre: str):
    """El módulo `src.agentes.<nombre>` de reglas extra, o None si esta rama aún no lo tiene.

    Se importa al usarlo, no al cargar el grafo: si el módulo está roto, falla esta parte de la etapa y no el grafo.
    """
    ruta = f"src.agentes.{nombre}"
    if importlib.util.find_spec(ruta) is None:
        return None
    return importlib.import_module(ruta)


def con_extra(nombre: str, estado: dict, hallazgos: list[Hallazgo]) -> tuple[list[Hallazgo], list[str]]:
    """`hallazgos` más los del módulo de reglas extra `nombre` (su `nodo`, o si no `aplicar`) y los errores.

    No se añade un No cumple donde ya hay otro en el mismo documento y ubicación (sería un duplicado en el CSV). Red de
    seguridad: si falla, se apunta el error («<nombre>: …») y quedan los hallazgos que había tal cual.
    """
    try:
        modulo = modulo_extra(nombre)
        nodo, aplicar = getattr(modulo, "nodo", None), getattr(modulo, "aplicar", None)
        if callable(nodo):
            devueltos = (nodo({**estado, "hallazgos": list(hallazgos)}) or {}).get("hallazgos", hallazgos)
            candidatos = [h for h in devueltos if h not in hallazgos]  # su `nodo` devuelve también los que había
        elif callable(aplicar):
            candidatos = list(aplicar(estado.get("requisitos", []), estado.get("parametros"),
                                      estado.get("documentos_info")))
        else:
            return hallazgos, []
        ya = {(h.documento, h.ubicacion) for h in hallazgos if h.veredicto == Veredicto.NO_CUMPLE}
        nuevos = []
        for h in (Hallazgo.model_validate(h) for h in candidatos):
            if h.veredicto == Veredicto.NO_CUMPLE:
                if (h.documento, h.ubicacion) in ya:
                    continue
                ya.add((h.documento, h.ubicacion))
            nuevos.append(h)
    except Exception as e:  # noqa: BLE001 - las reglas ya están hechas: se quedan
        log.warning("%s: %s: %s · siguen los hallazgos que había", nombre, type(e).__name__, e)
        log.debug("%s: detalle del fallo", nombre, exc_info=True)
        return hallazgos, [f"{nombre}: {type(e).__name__}: {e}"]
    return [*hallazgos, *nuevos], []


def paso_salud(estado: Estado) -> dict:
    """Semáforo por documento: `evaluar` de `src/agentes/salud.py` (puesto 1), justo detrás del extractor. Sin LLM.

    Firma: `evaluar(rutas, documentos=None, requisitos=None, avisos=None) -> list[dict]`, un dict por PDF con `archivo`,
    `codigo`, `estado` y `motivos`. No relee los PDF: recibe copias de lo que dejó el extractor. Como las reglas extra,
    se busca con `getattr` y el módulo se importa al usarlo. Solo devuelve `salud`: no cambia qué se audita y no da filas
    en el CSV. Si el módulo no está o falla, queda un error y se sigue sin semáforo; un semáforo que no valida se
    descarta con un error y los demás se quedan. En demo, sin módulo, sale el de fixtures/.
    """
    try:
        evaluar = getattr(modulo_extra(SALUD), "evaluar", None)
        if not callable(evaluar):
            if estado.get("demo"):
                return {"salud": cargar_fixture("salud_ejemplo", SaludDocumento), "salud_hecha": True}
            return {"salud": [], "salud_hecha": True, "errores": [SIN_SALUD]}
        dados = evaluar(list(estado.get("documentos") or []), documentos=list(estado.get("documentos_info") or []),
                        requisitos=list(estado.get("requisitos") or []), avisos=list(estado.get("avisos") or []))
        salud, malos = [], []
        for s in dados or []:
            try:
                salud.append(SaludDocumento.model_validate(s))
            except ValidationError:
                malos.append(str(s.get("archivo", "?")) if isinstance(s, dict) else repr(s)[:60])
    except Exception as e:  # noqa: BLE001 - sin semáforo la auditoría es la misma
        log.debug("salud: detalle del fallo", exc_info=True)
        return {"salud": [], "salud_hecha": True, "errores": [f"{SALUD}: {type(e).__name__}: {e}"]}
    # «salud: 2 semáforos…» no tiene la forma «etapa: Excepción: …»: evaluacion.medir no lo cuenta como etapa caída
    errores = [f"{SALUD}: {len(malos)} semáforos no validan y se quitan ({', '.join(malos[:5])})"] if malos else []
    return {"salud": salud, "salud_hecha": True, "errores": errores}


def paso_reglas(estado: Estado) -> dict:
    """Reglas en código y, detrás, las de `REGLAS_EXTRA` en orden (ver `con_extra`): cada una ve lo de las anteriores."""
    entrada = {**estado, "requisitos": estado.get("requisitos", []), "hallazgos": estado.get("hallazgos", [])}
    res = dict(reglas.nodo(entrada))
    hallazgos, errores = res.get("hallazgos", entrada["hallazgos"]), list(res.get("errores", []))
    for nombre in REGLAS_EXTRA:
        hallazgos, fallos = con_extra(nombre, {**entrada, **res}, hallazgos)
        errores += fallos
    return {**res, "hallazgos": ids_unicos(hallazgos), "reglas_hechas": True, "errores": errores}


def paso_critico(estado: Estado) -> dict:
    res = dict(critico.nodo(estado))
    if "hallazgos" in res:
        res["hallazgos"] = ids_unicos(res["hallazgos"])
    return res


def paso_auditor(estado: Estado) -> dict:
    """Auditor. En las reevaluaciones cuenta las rondas: el bucle con el crítico termina siempre.

    Con `sin_auditor` no se le llama ni para auditar ni para reevaluar, y no es un error: queda como aviso. Al cerrar
    por tiempo (`cierre`), tampoco, y el motivo ya está en `errores`.
    """
    pendientes = set(estado.get("reevaluar") or [])
    cierre = estado.get("cierre")
    if not pendientes:
        if estado.get("sin_auditor"):
            return {"hallazgos": estado.get("hallazgos", []), "auditor_hecho": True,
                    "avisos": [] if cierre else [SIN_AUDITOR]}
        res = auditor.nodo(estado)
        return {**res, "hallazgos": ids_unicos(res.get("hallazgos", [])), "auditor_hecho": True}
    antes, nota = estado.get("hallazgos", []), None
    rondas = {h.id: h.rondas_reflexion for h in antes}
    try:
        if estado.get("sin_auditor"):
            despues, nota = antes, f"{cierre or SIN_AUDITOR}: no se reevalúa, se mantiene el veredicto"
        else:
            despues = auditor.nodo(estado)["hallazgos"]
    except NotImplementedError:
        despues, nota = antes, "auditor: reevaluación no disponible, se mantiene el veredicto"
    hallazgos = []
    for h in despues:
        if h.id in pendientes:
            h = h.model_copy(deep=True)
            h.rondas_reflexion = max(h.rondas_reflexion, rondas.get(h.id, 0) + 1)
            if nota:
                h.rondas_reflexion = critico.MAX_RONDAS  # el crítico no lo vuelve a pedir
                h.traza.append(nota)
        hallazgos.append(h)
    return {"hallazgos": hallazgos, "reevaluar": [], "trazabilidad_hecha": False, "critica_hecha": False,
            "rondas_critico": estado.get("rondas_critico", 0) + 1}


def revision_humana(estado: Estado) -> dict:
    """Pausa el grafo para que el ingeniero apruebe, rechace o corrija cada hallazgo.

    Se reanuda con Command(resume={hallazgo_id: {"estado": "...", "comentario": "..."}}).
    En modo lote no hay pausa y nadie aprueba nada: los hallazgos quedan «pendiente» y se dice en su traza.
    """
    hallazgos = [h.model_copy(deep=True) for h in estado.get("hallazgos", [])]
    if estado.get("modo_lote") or estado.get("auto_aprobar"):
        for h in hallazgos:
            h.revision_humana = "pendiente"
            h.traza.append("exportado en lote, sin revisar")
        return {"hallazgos": hallazgos, "revision_hecha": True}
    if not hallazgos:
        return {"revision_hecha": True}  # nada que revisar: no se espera a nadie
    decisiones = interrupt({"hallazgos": [h.model_dump(mode="json") for h in hallazgos]})
    for h in hallazgos:
        d = decisiones.get(h.id, {})
        h.revision_humana = d.get("estado", "pendiente")
        h.comentario_revisor = d.get("comentario")
        h.traza.append(f"revisión humana: {h.revision_humana}")
    return {"hallazgos": hallazgos, "revision_hecha": True}


def informe(estado: Estado) -> dict:
    res = generar(estado)
    return {"informe": res, "errores": res["errores"]}


# ---------------------------------------------------------------- Red de seguridad de las etapas
# Qué deja cada etapa en el estado cuando falla: su bandera puesta y lo que había, para que el grafo siga.


def _sin_extractor(estado: Estado, e: Exception) -> dict:
    """Sin extracción no hay nada que auditar: error grave y directo al informe (CSV vacío)."""
    motivo = "no está implementado" if isinstance(e, NotImplementedError) else "ha fallado"
    return {"requisitos": [], "hallazgos": [], "extraccion_hecha": True, "auditor_hecho": True, "figuras_hechas": True,
            "reglas_hechas": True, "trazabilidad_hecha": True, "critica_hecha": True, "revision_hecha": True,
            "error_grave": f"El extractor {motivo}: no hay requisitos que auditar y el CSV sale vacío ({e})"}


def _sin_auditor(estado: Estado, e: Exception) -> dict:
    res = {"hallazgos": estado.get("hallazgos", []), "auditor_hecho": True}
    if estado.get("reevaluar"):  # falla al reevaluar: el crítico no lo vuelve a pedir
        res.update(reevaluar=[], critica_hecha=False, rondas_critico=critico.MAX_RONDAS)
    return res


def _sin_informe(estado: Estado, e: Exception) -> dict:
    res = rescatar(estado)
    return {"informe": res, "errores": res["errores"]}


ETAPAS = {  # nodo → (función, qué deja si falla)
    "extractor": (paso_extractor, _sin_extractor),
    "salud": (paso_salud, lambda estado, e: {"salud": [], "salud_hecha": True}),
    "auditor": (paso_auditor, _sin_auditor),
    "figuras": (paso_figuras, lambda estado, e: {"hallazgos": estado.get("hallazgos", []), "figuras_hechas": True}),
    "reglas": (paso_reglas, lambda estado, e: {"hallazgos": estado.get("hallazgos", []), "reglas_hechas": True}),
    "trazabilidad": (trazabilidad.nodo, lambda estado, e: {"trazabilidad_hecha": True}),
    "critico": (paso_critico, lambda estado, e: {"critica_hecha": True, "reevaluar": []}),
    "revision_humana": (revision_humana, lambda estado, e: {"revision_hecha": True}),
    "informe": (informe, _sin_informe),
}


def con_red(nombre: str, funcion, si_falla):
    """Nodo que mide y registra la etapa y que, si falla, lo apunta en `errores` y deja seguir al grafo.

    Al terminar reescribe `respuestas.csv` con lo que hay (CSV progresivo). En una ejecución con límite de tiempo
    (`Ejecucion`), una etapa que acaba después del corte no deja nada: ni CSV, ni registro, ni estado.
    """

    def nodo(estado: Estado) -> dict:
        ej = _EJECUCIONES.get(estado.get("ejecucion") or "")
        # El informe no se corta a medias: escribe varios archivos, y el cierre los escribiría a la vez
        with ej.candado if ej and nombre == "informe" else nullcontext():
            if ej:
                ej.sigue(nombre)
            escribir_progreso(estado, nombre)
            log.info("%s: empieza", nombre)
            inicio = time.perf_counter()
            try:
                res = dict(funcion(estado))
            except GraphBubbleUp:  # la pausa de la revisión humana no es un fallo
                raise
            except Exception as e:  # noqa: BLE001 - una etapa rota no puede dejarnos sin CSV
                log.debug("%s: detalle del fallo", nombre, exc_info=True)
                res = si_falla(estado, e)
                res["errores"] = [f"{nombre}: {type(e).__name__}: {e}", *res.get("errores", [])]
            res["tiempos"] = {nombre: time.perf_counter() - inicio}
            with ej.candado if ej else nullcontext():
                if ej:
                    ej.sigue()  # cortada mientras corría: lo suyo ya no vale
                for aviso in res.get("avisos", []):
                    log.warning(aviso)
                for error in res.get("errores", []):
                    log.error(error)
                ahora = aplicar(estado, res)
                filas = None if nombre == "informe" else escribir_parcial(ahora)  # el informe escribe el final
                log.info("%s: %.1f s · %d requisitos · %d hallazgos%s", nombre, res["tiempos"][nombre],
                         len(ahora.get("requisitos", [])), len(ahora.get("hallazgos", [])),
                         "" if filas is None else f" · CSV {filas} filas")
                if ej:
                    ej.ultimo = ahora
        return res

    return nodo


def aplicar(estado: dict, res: dict) -> dict:
    """El estado tras una etapa, como lo deja LangGraph: `errores` y `avisos` se suman y `tiempos` se acumula."""
    ahora = {**estado, **res}
    for clave in ("errores", "avisos"):
        if clave in res:
            ahora[clave] = [*estado.get(clave, []), *res[clave]]
    if "tiempos" in res:
        ahora["tiempos"] = _sumar(estado.get("tiempos", {}), res["tiempos"])
    return ahora


def verificado(estado: dict) -> dict:
    """El estado con las citas comprobadas si la trazabilidad no ha pasado aún: un CSV a medias filtra como el final."""
    if estado.get("trazabilidad_hecha") or not estado.get("hallazgos"):
        return estado
    try:
        return {**estado, **trazabilidad.nodo(estado)}
    except Exception:  # noqa: BLE001 - p. ej. sin normativa: sale sin comprobar, como antes
        log.debug("CSV parcial: no se han podido comprobar las citas", exc_info=True)
        return estado


def escribir_parcial(estado: dict) -> int | None:
    """CSV progresivo: `respuestas.csv` con lo que hay ahora, sustituido entero y solo si es válido. Filas, o None."""
    try:
        return entregar(verificado(estado), parcial=True)["filas"]
    except Exception as e:  # noqa: BLE001 - el CSV de progreso nunca para la auditoría: se queda el anterior
        log.warning("CSV parcial: no se ha podido escribir, se queda el anterior (%s: %s)", type(e).__name__, e)
        return None


# ---------------------------------------------------------------- Progreso (progreso.json) y criba

PROGRESO = "progreso.json"
CRIBA = "criba"  # etapa de `progreso.json` antes del extractor (si la hay)
EN_CURSO, TERMINADO, ERROR, EN_REVISION = "en_curso", "terminado", "error", "esperando_revision"


def etapas_de(estado: dict) -> list[str]:
    return [*([CRIBA] if estado.get("criba") else []), *ETAPAS]


def escribir_progreso(estado: dict, etapa: str, situacion: str = EN_CURSO, error: str | None = None) -> None:
    """`progreso.json` en la carpeta de salida: en qué etapa va, de cuántas, desde cuándo y con cuántos PDF.

    Se sustituye entero (os.replace): quien lo lea a la vez ve el anterior o el nuevo, nunca uno a medias. Si no se
    puede escribir, la auditoría sigue igual (solo queda en el log)."""
    import json
    from datetime import datetime

    etapas = etapas_de(estado)
    arranque = estado.get("arranque") or time.time()
    datos = {
        "estado": situacion,
        "etapa": etapa,
        "orden": etapas.index(etapa) + 1 if etapa in etapas else len(etapas),
        "total": len(etapas),
        "etapas": etapas,
        "inicio": datetime.fromtimestamp(arranque).isoformat(timespec="seconds"),
        "actualizado": datetime.now().isoformat(timespec="seconds"),
        "segundos": round(time.time() - arranque, 1),
        "documentos": len(estado.get("documentos") or []),
        "descartados": len(estado.get("descartados") or []),
        "error": error,
    }
    try:
        carpeta = carpeta_salida(estado)
        carpeta.mkdir(parents=True, exist_ok=True)
        destino = carpeta / PROGRESO
        tmp = destino.with_suffix(f".{os.getpid()}-{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
        sustituir(tmp, destino)  # Veld puede estar leyéndolo: en Windows, os.replace falla mientras tanto
    except Exception as e:  # noqa: BLE001 - el progreso nunca para la auditoría
        log.warning("progreso.json: no se ha podido escribir (%s: %s)", type(e).__name__, e)


def progreso_final(estado: dict) -> None:
    """`progreso.json` al acabar: terminado, error (con su motivo) o esperando la revisión humana."""
    if "__interrupt__" in estado:
        escribir_progreso(estado, "revision_humana", EN_REVISION)
    elif estado.get("error_grave"):
        escribir_progreso(estado, "informe", ERROR, estado["error_grave"])
    else:
        escribir_progreso(estado, "informe", TERMINADO)


def _clave_ruta(r: str | Path) -> str:
    return os.path.normcase(os.path.abspath(r))


def pasar_criba(documentos: list[str] | str, rutas: list[str], carpeta: Path) -> dict:
    """La criba (`src/criba.py`, sin Azure) sobre lo elegido. Devuelve lo que cambia en la entrada del grafo: los PDF
    que pasan (en el orden de `rutas`, el mismo que sin criba), los descartados (sin rutas de la máquina), avisos y
    errores. Escribe `criba.json` en `carpeta`.

    Modo desatendido: entran los que se auditan y los dudosos (escaneados sin código: lo dirá el OCR); quedan fuera
    los duplicados, los ilegibles, los PDF de texto sin código y los que no son PDF. Los avisos empiezan por «criba: »
    para que `salud` no los atribuya a ningún PDF.
    """
    from src import criba as cr

    resultado = cr.cribar([documentos] if isinstance(documentos, str) else list(documentos))
    try:
        cr.guardar(resultado, carpeta)
    except OSError as e:
        log.warning("criba.json: no se ha podido escribir (%s: %s)", type(e).__name__, e)
    # La criba lista lo mismo que `buscar_pdf` (`listar_pdf`): todo lo de `rutas` tiene su entrada
    entran = {_clave_ruta(e.ruta) for e in resultado.entradas if e.decision in ("auditar", "dudoso")}
    quedan = [r for r in rutas if _clave_ruta(r) in entran]
    descartados = [cr.sin_rutas(e) for e in resultado.entradas if e.decision == "descartar"]
    avisos = [f"criba: {cr.nombre(e)} no se audita ({e.motivo})" for e in descartados]
    avisos += [f"criba: {cr.nombre(e)} entra aunque es dudoso ({e.motivo})"
               for e in resultado.entradas if e.decision == "dudoso"]
    avisos += [f"criba: {a}" for a in resultado.avisos]
    r = resultado.resumen
    log.info("criba: %d de %d PDF se auditan (%d dudosos) · %d descartados (%d páginas que no se leen) · %d páginas "
             "al OCR · %.1f s", len(quedan), len(rutas), r.dudosos, len(descartados), r.paginas_descartadas,
             r.paginas_ocr, r.segundos)
    res = {"documentos": quedan, "descartados": descartados, "avisos": avisos, "errores": []}
    if not quedan:  # como cuando el extractor no puede leer ninguno: no hay auditoría que valga
        res["error_grave"] = "Ningún PDF pasa la criba: no hay nada que auditar y el CSV sale vacío"
    return res


NO_ELEGIDO = "no elegido para auditar"


def usar_criba_previa(fichero: str | Path, rutas: list[str]) -> dict:
    """Una criba ya hecha (`--criba-previa`, la que escribe Veld antes de que la persona elija): con `--sin-criba`, sus
    PDF que no están entre `rutas` salen como descartados en el informe (sin rutas de la máquina). Los que la criba
    mandaba auditar y no se han elegido llevan el motivo «no elegido para auditar». No cambia qué se audita: eso lo
    dice la lista.

    Cada ruta auditada se empareja con su entrada por el SHA-256 del archivo (las rutas de la criba y de la lista pueden
    estar escritas de otra forma: relativas a otra carpeta, absolutas…). Con varias del mismo SHA-256 (duplicados),
    la de la misma ruta, si no la que acaba igual ('carpeta/archivo') y si no la primera; sin SHA-256 (no se pudo
    leer al cribar), solo por la ruta."""
    from src import criba as cr

    resultado = esquemas.Criba.model_validate_json(Path(fichero).read_bytes())
    quedan = list(resultado.entradas)
    for r in rutas:
        try:
            sha = extractor._sha(Path(r))
        except OSError:
            sha = ""
        posix = Path(os.path.abspath(r)).as_posix().lower()
        misma_ruta = [e for e in quedan if _clave_ruta(e.ruta) == _clave_ruta(r)]
        mismo_sha = [e for e in quedan if sha and e.sha256 == sha]
        elegida = (next((e for e in mismo_sha if any(e is x for x in misma_ruta)), None)
                   or next((e for e in mismo_sha if posix.endswith("/" + cr.nombre(e).lower())), None)
                   or next(iter(mismo_sha), None)
                   or next((e for e in misma_ruta if not e.sha256), None))
        if elegida is not None:
            quedan = [e for e in quedan if e is not elegida]
    descartados = []
    for e in quedan:
        if e.decision != "descartar":
            e = e.model_copy(update={"decision": "descartar", "motivo": NO_ELEGIDO})
        descartados.append(cr.sin_rutas(e))
    avisos = [f"criba: {cr.nombre(e)} no se audita ({e.motivo})" for e in descartados]
    return {"descartados": descartados, "avisos": avisos}


def fuera_de_la_lista(documentos: list[str] | str | None) -> list[EntradaCriba]:
    """Los PDF de lo elegido que `listar_pdf` deja fuera sin abrirlos (ocultos), como descartados sin rutas de la
    máquina: sin criba tampoco se auditan, y el informe tiene que decirlo."""
    from src import criba as cr

    return [cr.sin_rutas(cr.entrada_fuera(p)) for p in listar_pdf(documentos) if p.motivo]


def avisos_ocultas(documentos: list[str] | str | None, auditados: list[str]) -> list[str]:
    """«criba: …» por cada PDF de `auditados` que está dentro de una carpeta oculta de lo elegido ('.git/…',
    '__MACOSX/…'): la CLI lo audita, pero la página de Veld no lo subiría. No cambia qué se audita."""
    claves = {_clave_ruta(r) for r in auditados}
    return [f"criba: {ruta_publica(p.ruta, f'{p.carpeta}/{p.ruta.name}')} se audita aunque está en una carpeta oculta "
            f"({p.carpeta}); la página de Veld no lo subiría"
            for p in listar_pdf(documentos) if not p.motivo and en_carpeta_oculta(p) and _clave_ruta(p.ruta) in claves]


def leer_lista(fichero: str | Path) -> list[str]:
    """Rutas a auditar de un fichero (`--lista`): una por línea, sin líneas vacías ni comentarios (#). Lanza
    FileNotFoundError, con la línea, si el fichero o alguna ruta no existe."""
    f = Path(fichero)
    if not f.is_file():
        raise FileNotFoundError(f"--lista: no existe el fichero {fichero}")
    rutas, faltan = [], []
    for n, linea in enumerate(f.read_text(encoding="utf-8-sig").splitlines(), start=1):
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        if Path(linea).exists():
            rutas.append(linea)
        else:
            faltan.append(f"línea {n}: {linea}")
    if faltan:
        raise FileNotFoundError(f"--lista {f.name}: no existe{'n' if len(faltan) > 1 else ''} " + "; ".join(faltan))
    if not rutas:
        raise FileNotFoundError(f"--lista {f.name}: no tiene ninguna ruta")
    return rutas


@contextmanager
def registro(carpeta: Path, modo: str = "w"):
    """Log por etapa en la consola y en `ejecucion.log` (este, con el detalle de los fallos)."""
    carpeta.mkdir(parents=True, exist_ok=True)
    consola = logging.StreamHandler()
    consola.setLevel(logging.INFO)
    fichero = logging.FileHandler(carpeta / "ejecucion.log", mode=modo, encoding="utf-8", errors="replace")
    for manejador in (consola, fichero):
        manejador.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
        log.addHandler(manejador)
    log.setLevel(logging.DEBUG)
    try:
        yield
    finally:
        for manejador in (consola, fichero):
            log.removeHandler(manejador)
            manejador.close()


def _memoria() -> InMemorySaver:
    """Punto de control que declara nuestros modelos: LangGraph avisa al leer tipos sin declarar y piensa bloquearlos."""
    tipos = [t for t in vars(esquemas).values() if isinstance(t, type) and t.__module__ == esquemas.__name__]
    try:
        return InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=tipos))
    except TypeError:  # langgraph-checkpoint anterior a este parámetro
        return InMemorySaver()


def construir():
    g = StateGraph(Estado)
    g.add_node("supervisor", supervisor)
    for nombre, (funcion, si_falla) in ETAPAS.items():
        g.add_node(nombre, con_red(nombre, funcion, si_falla))

    g.add_edge(START, "supervisor")
    g.add_conditional_edges("supervisor", lambda e: e["siguiente"], [*ETAPAS, END])
    for nombre in ETAPAS:
        g.add_edge(nombre, "supervisor")
    return g.compile(checkpointer=_memoria())


def cargar_normativa() -> list[Clausula]:
    """Part-IS real (datos/normativa.json). Sin ella no se puede verificar ninguna cita: error antes de empezar."""
    orden = "genera la normativa con `python -m src.normativa.cargar <xml>`"
    if not NORMATIVA.exists():
        raise FileNotFoundError(f"No está {NORMATIVA}: {orden}")
    try:
        return TypeAdapter(list[Clausula]).validate_json(NORMATIVA.read_bytes())
    except ValidationError as e:
        raise ValueError(f"{NORMATIVA} no es válida ({e.error_count()} errores): {orden}") from e


def buscar_pdf(documentos: list[str] | str | None) -> list[str]:
    """Rutas a auditar (`src.rutas.listar_pdf`, la misma lista que usa la criba). Una carpeta = todos sus PDF, con la
    extensión en mayúsculas o en minúsculas, salvo los que empiezan por punto (salen en `fuera_de_la_lista`)."""
    return [str(p.ruta) for p in listar_pdf(documentos, exigir=True) if not p.motivo]


def ejecutar(documentos: list[str] | str | None = None, demo: bool = False, auto_aprobar: bool = False,
             parte: str = PARTE_POR_DEFECTO, *, modo_lote: bool = False, salida: str | Path | None = None,
             sin_auditor: bool = False, sin_figuras: bool = False, grafo=None, tiempo_max: float | None = None,
             inicio: float | None = None, criba: bool = False,
             criba_previa: str | Path | None = None) -> tuple[dict, dict]:
    """Ejecuta el grafo. Sin `modo_lote` se para en la revisión humana: pasa tu `grafo` para poder `reanudar`.

    Fuera de `demo` trabaja con la normativa real y ningún fixture. Si faltan los PDF o la normativa falla antes de
    empezar, sin tocar la carpeta de salida; después, siempre deja un CSV válido de esta ejecución.
    `tiempo_max`: minutos desde `inicio` (un `time.monotonic()`; por defecto, ahora). Al llegar, se cierra con lo que
    haya (`_cerrar`). La revisión humana de después (`reanudar`) no cuenta.
    `criba`: antes del extractor, los PDF pasan por `pasar_criba` (la CLI la hace salvo con --sin-criba; en demo no).
    `criba_previa`: sin `criba`, un criba.json ya hecho del que salen los descartados del informe (`usar_criba_previa`).
    """
    inicio = time.monotonic() if inicio is None else inicio
    rutas = buscar_pdf(documentos)
    entrada = {"documentos": rutas, "parte": parte, "demo": demo, "modo_lote": modo_lote or auto_aprobar,
               "sin_auditor": sin_auditor, "sin_figuras": sin_figuras, "criba": criba and not demo,
               "arranque": time.time()}
    if salida:
        entrada["salida"] = str(salida)
    if not demo:
        entrada["clausulas"] = cargar_normativa()
    grafo = construir() if grafo is None else grafo
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    estado, causa = None, RuntimeError("ejecución interrumpida")
    with registro(carpeta_salida(entrada)):
        log.info("%d PDF encontrados%s", len(rutas), " (modo demo)" if demo else "")
        for ruta in rutas:
            log.debug("PDF: %s", ruta)
        if entrada["criba"]:
            escribir_progreso(entrada, CRIBA)
            entrada.update(pasar_criba(documentos, rutas, carpeta_salida(entrada)))
            entrada["avisos"] += avisos_ocultas(documentos, entrada["documentos"])
            for aviso in entrada["avisos"]:
                log.warning(aviso)
            if entrada.get("error_grave"):
                log.error(entrada["error_grave"])
        elif not demo:  # solo cambia lo que dice el informe de los que no se auditan: nunca para la auditoría
            fuera = {"descartados": [], "avisos": []}
            if criba_previa:
                try:
                    fuera = usar_criba_previa(criba_previa, rutas)
                except (OSError, ValueError) as e:
                    log.warning("--criba-previa: no se ha podido leer (%s)", type(e).__name__)
            ya = {e.ruta for e in fuera["descartados"]}
            ocultos = [e for e in fuera_de_la_lista(documentos) if e.ruta not in ya]
            fuera["descartados"] += ocultos
            fuera["avisos"] += [f"criba: {e.ruta} no se audita ({e.motivo})" for e in ocultos]
            fuera["avisos"] += avisos_ocultas(documentos, rutas)
            if fuera["descartados"]:
                entrada["descartados"] = fuera["descartados"]
            if fuera["avisos"]:
                entrada["avisos"] = fuera["avisos"]
            for aviso in fuera["avisos"]:
                log.warning(aviso)
        if tiempo_max is not None:
            segundos = tiempo_max * 60 - (time.monotonic() - inicio)
            estado = _con_limite(grafo, entrada, config, segundos, partial(_cerrar, grafo, tiempo_max))
            progreso_final(estado)
            return estado, config
        try:
            estado = grafo.invoke(entrada, config)
        except Exception as e:  # noqa: BLE001 - GraphRecursionError, fallo del punto de control…
            causa = e
            log.debug("grafo: detalle del fallo", exc_info=True)
        finally:
            if estado is None:
                estado = _rescate(grafo, config, entrada, causa)
            progreso_final(estado)
    return estado, config


def _rescate(grafo, config: dict, entrada: dict, causa: BaseException, estado: dict | None = None) -> dict:
    """El grafo ha reventado o se ha cortado: el CSV sale con `estado` o, si no lo hay, con lo que haya en el último
    punto de control, con las citas comprobadas, y se valida."""
    grave = f"El grafo no ha terminado ({type(causa).__name__}: {causa}): el CSV sale con lo que había hasta ese momento"
    log.error(grave)
    if estado is None:
        try:
            estado = {**entrada, **grafo.get_state(config).values}
        except Exception as e:  # noqa: BLE001
            log.error("grafo: no se puede leer el último punto de control: %s", e)
            estado = entrada
    estado = verificado(estado)
    entrega = rescatar(estado)
    problemas = validar_csv(entrega["entrega"])
    return {**estado, "informe": entrega, "error_grave": grave,
            "errores": [*estado.get("errores", []), *entrega["errores"], *problemas]}


# ---------------------------------------------------------------- Límite de tiempo (--tiempo-max)
# El grafo corre en un hilo y el que llama vigila el reloj. Un hilo no se puede matar: al llegar al límite se le marca
# como cortado (desde entonces no escribe nada) y se cierra en otro hilo con el estado de la última etapa terminada.


class Cortado(Exception):
    """La ejecución se ha cortado por tiempo: lo que haga después ya no cuenta."""


@dataclass
class Ejecucion:
    """Lo que comparten el hilo que corre el grafo y el que vigila el reloj. Todo cambio, con `candado`."""

    candado: threading.RLock = field(default_factory=threading.RLock)
    cortada: bool = False
    etapa: str = "arranque"  # la que está corriendo
    ultimo: dict | None = None  # estado tras la última etapa terminada

    def sigue(self, etapa: str | None = None) -> None:
        if self.cortada:
            raise Cortado(f"cortada durante «{self.etapa}»")
        if etapa:
            self.etapa = etapa


_EJECUCIONES: dict[str, Ejecucion] = {}  # el estado del grafo solo lleva la clave: tiene que poder serializarse


def _con_limite(grafo, entrada: dict, config: dict, segundos: float, al_cortar) -> dict:
    """Corre el grafo en otro hilo durante `segundos` como mucho. Si no termina, `al_cortar(ejecucion, entrada)`.

    Si termina antes, o falla, o llega Ctrl+C, es como sin límite: el estado final o el rescate.
    """
    clave = str(uuid.uuid4())
    ej = _EJECUCIONES[clave] = Ejecucion()
    entrada = {**entrada, "ejecucion": clave}
    fin: dict = {}

    def correr():
        try:
            fin["estado"] = grafo.invoke(entrada, config)
        except BaseException as e:  # noqa: BLE001 - lo trata el hilo que vigila
            fin["error"] = e
        finally:
            _EJECUCIONES.pop(clave, None)

    hilo = threading.Thread(target=correr, name=HILO + clave[:8], daemon=True)
    limite = time.monotonic() + segundos
    hilo.start()
    try:
        while hilo.is_alive() and (queda := limite - time.monotonic()) > 0:
            hilo.join(min(queda, 0.5))  # a trozos: en Windows, Ctrl+C no interrumpe una espera larga
    except KeyboardInterrupt as e:
        with ej.candado:
            ej.cortada = True
        _rescate(grafo, config, entrada, e, ej.ultimo or entrada)
        raise
    with ej.candado:
        ej.cortada = hilo.is_alive()
    if ej.cortada:
        return al_cortar(ej, entrada)
    if "estado" in fin:
        return fin["estado"]
    estado = _rescate(grafo, config, entrada, fin["error"])
    if not isinstance(fin["error"], Exception):
        raise fin["error"]  # Ctrl+C dentro del grafo: el CSV ya está, y se para como sin límite
    return estado


def _cerrar(grafo, minutos: float, ej: Ejecucion, entrada: dict) -> dict:
    """Se ha acabado el tiempo con `ej.etapa` a medias. Lo que falta se hace sin LLM sobre el estado de la última etapa
    terminada: reglas, trazabilidad, crítico e informe, unos segundos. Sin auditor ni figuras, si no habían acabado,
    y sin reevaluar. Si ni siquiera ha terminado la extracción, no hay nada que auditar: CSV vacío y error grave.

    El hilo cortado sigue hasta que vuelva su llamada, pero ya no escribe nada (`Ejecucion.sigue`).
    """
    ultimo = ej.ultimo or entrada
    if ultimo.get("informe") is not None:
        return ultimo  # había terminado justo al llegar al límite
    motivo = f"Tiempo agotado (--tiempo-max {minutos:g} min) durante «{ej.etapa}»"
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    if not ultimo.get("extraccion_hecha"):
        return _rescate(grafo, config, entrada, TimeoutError(f"{motivo}: no hay requisitos que auditar"), ultimo)
    error = f"{motivo}: se cierra con lo que había, sin más llamadas al LLM (auditor, figuras ni reevaluación)"
    log.error(error)
    cierre = {**ultimo, "sin_auditor": True, "sin_figuras": True, "modo_lote": True, "cierre": motivo,
              "errores": [*ultimo.get("errores", []), error]}
    return _con_limite(grafo, cierre, config, RESERVA_CIERRE, partial(_sin_cierre, grafo, config))


def _sin_cierre(grafo, config: dict, ej: Ejecucion, entrada: dict) -> dict:
    """Tampoco el cierre ha terminado a tiempo: vale el CSV de la última etapa que sí terminó."""
    causa = TimeoutError(f"el cierre tampoco ha terminado en {RESERVA_CIERRE:g} s")
    return _rescate(grafo, config, entrada, causa, ej.ultimo or entrada)


def quedan_hilos() -> bool:
    """¿Sigue vivo el hilo de alguna ejecución cortada? (esperando a una llamada al LLM que ya no cuenta)"""
    return any(h.name.startswith(HILO) and h.is_alive() for h in threading.enumerate())


def reanudar(grafo, config: dict, decisiones: dict) -> dict:
    # Con un diccionario vacío LangGraph no reanuda: "" no es ningún hallazgo, así que todo queda pendiente
    with registro(carpeta_salida(grafo.get_state(config).values), modo="a"):
        final = grafo.invoke(Command(resume=decisiones or {"": {}}), config)
        progreso_final(final)
        return final


def revisar_en_consola(hallazgos: list[dict], leer=None) -> dict[str, dict]:
    """Decisiones de `--revisar` (los «Cumple» no se preguntan). Enter deja el hallazgo pendiente.

    Sin nadie al teclado, o con Ctrl+C, se acaba la revisión y el resto queda pendiente: el CSV sale igual.
    """
    leer = leer or input
    teclas = {"a": "aprobado", "r": "rechazado", "c": "corregido"}
    decisiones = {}
    for h in hallazgos:
        if h["veredicto"] == Veredicto.CUMPLE.value:
            continue
        donde = h["ubicacion"] or ", ".join(h["requisito_ids"])
        print(f"\n{h['id']} · {h['documento'] or 'sin documento'} · {donde} · {h['veredicto']}\n  {h['justificacion']}")
        try:
            tecla = leer("  [a]probar, [r]echazar, [c]orregir, Enter = pendiente: ").strip().lower()[:1]
            if tecla in teclas:
                decisiones[h["id"]] = {"estado": teclas[tecla]}
                decisiones[h["id"]]["comentario"] = leer("  Comentario: ").strip() or None
        except (EOFError, OSError, RuntimeError, KeyboardInterrupt):  # input() falla así sin consola, según el sistema
            break
    return decisiones


def imprimir_resumen(final: dict, segundos: float, problemas: list[str]) -> None:
    requisitos, entrega = final.get("requisitos", []), final["informe"]
    etapas = " · ".join(f"{e} {s:.1f} s" for e, s in final.get("tiempos", {}).items())
    print(f"Tiempo: {segundos:.1f} s ({etapas})")
    print(f"Documentos: {len(final.get('documentos', []))} PDF · {len({r.documento for r in requisitos})} con requisitos")
    print(f"Requisitos: {len(requisitos)} · Hallazgos: {len(final.get('hallazgos', []))} · {entrega['resumen']}")
    print(f"Cláusulas sin cubrir: {', '.join(final.get('clausulas_sin_cubrir', [])) or 'ninguna'}")
    for nombre in ("avisos", "errores"):
        if final.get(nombre):
            print(f"{nombre.capitalize()} ({len(final[nombre])}):\n  " + "\n  ".join(final[nombre]))
    print(f"Informe: {entrega.get('html', 'no generado')} · Entrega (CSV oficial): {entrega['entrega']}")
    print(f"Filas del CSV: {entrega['filas']}")
    print("Formato del CSV: OK" if not problemas else "Formato del CSV con problemas:\n  " + "\n  ".join(problemas))


def main(argv: list[str] | None = None) -> int:
    """CLI desatendida: 0 solo si la auditoría ha terminado y el CSV es válido."""
    arranque = time.monotonic()  # --tiempo-max cuenta desde aquí, con la comprobación de Azure incluida
    p = argparse.ArgumentParser(prog="python -m src.grafo", description="Auditoría de cumplimiento")
    p.add_argument("documentos", nargs="*", help="PDF o carpetas a auditar (p. ej. datos/corpus)")
    p.add_argument("--lista", metavar="FICHERO",
                   help="Fichero con las rutas a auditar, una por línea (sin vacías ni comentarios #); se suma a las "
                        "de la línea de comandos")
    p.add_argument("--sin-criba", action="store_true",
                   help="No pasar por la criba: todos los PDF van al extractor, como antes (los sin código los "
                        "descarta él después de leerlos)")
    p.add_argument("--criba-previa", metavar="FICHERO",
                   help="Con --sin-criba: criba.json ya hecho (p. ej. por Veld); sus PDF que no se auditan salen como "
                        "descartados en el informe")
    p.add_argument("--salida", metavar="DIR", help="Carpeta de salida (por defecto, salidas/)")
    p.add_argument("--revisar", action="store_true", help="Parar en la revisión humana (por defecto, modo lote)")
    p.add_argument("--sin-auditor", action="store_true", help="No llamar al auditor (no cuenta como error)")
    p.add_argument("--sin-figuras", action="store_true",
                   help="No llamar a la visión de figuras (no cuenta como error); con --sin-auditor, solo reglas")
    p.add_argument("--demo", action="store_true", help="Usar fixtures/ sin Azure")
    p.add_argument("--parte", default=PARTE_POR_DEFECTO, choices=PARTES_FILTRO, help="Part aplicable (IS.I.OR por defecto)")
    p.add_argument("--tiempo-max", type=float, metavar="MIN",
                   help="Minutos como máximo desde que arranca: al llegar, se corta la etapa en curso, se cierra sin "
                        "más llamadas al LLM con lo que había y se valida el CSV")
    args = p.parse_args(argv)
    if args.criba_previa and not args.sin_criba:  # con criba, la previa no se usaría: mejor decirlo que ignorarla
        p.error("--criba-previa solo vale con --sin-criba (con criba, la criba se hace en esta ejecución)")
    if args.lista:
        try:  # antes de empezar: una ruta que no existe es un error claro, no una auditoría a medias
            args.documentos = [*args.documentos, *leer_lista(args.lista)]
        except (OSError, UnicodeDecodeError) as e:
            p.error(str(e))
    if not args.documentos and not args.demo:
        p.error("di qué auditar (p. ej. datos/corpus o --lista FICHERO) o usa --demo")
    if args.tiempo_max is not None and not args.tiempo_max > 0:
        p.error("--tiempo-max tiene que ser un número de minutos mayor que 0")
    for flujo in (sys.stdout, sys.stderr):  # una consola que no sabe escribir «→» no puede tumbar la ejecución
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(errors="replace")
    from src import servicios  # aquí y no arriba: solo la CLI comprueba Azure, y antes de leer ningún PDF

    if args.demo:
        print("Servicios de Azure: no se usan (modo demo)", flush=True)
    else:
        try:
            servicios.informar()
        except Exception as e:  # noqa: BLE001 - es un aviso: nunca para la auditoría
            print(f"Servicios de Azure: no se han podido comprobar ({type(e).__name__})", flush=True)

    inicio = time.perf_counter()
    grafo = construir()
    try:
        final, config = ejecutar(args.documentos, demo=args.demo, modo_lote=not args.revisar, parte=args.parte,
                                 salida=args.salida, sin_auditor=args.sin_auditor, sin_figuras=args.sin_figuras, grafo=grafo,
                                 tiempo_max=args.tiempo_max, inicio=arranque, criba=not args.sin_criba,
                                 criba_previa=args.criba_previa)
        if "__interrupt__" in final:
            final = reanudar(grafo, config, revisar_en_consola(final["__interrupt__"][0].value["hallazgos"]))
    except Exception as e:  # noqa: BLE001 - faltan los PDF o la normativa, o no se puede escribir en la salida
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    problemas = validar_csv(final["informe"]["entrega"])
    imprimir_resumen(final, time.perf_counter() - inicio, problemas)
    if final.get("error_grave"):
        print(f"ERROR: {final['error_grave']}", file=sys.stderr)
    if limpio := entrega_limpia(final["informe"]["entrega"]):
        print(f"FICHERO A ENTREGAR: {limpio.resolve()}", flush=True)
    return 1 if problemas or final.get("error_grave") else 0


if __name__ == "__main__":
    codigo = main()
    if quedan_hilos():  # una etapa cortada por --tiempo-max espera aún al LLM: el CSV ya está escrito y validado
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(codigo)
    sys.exit(codigo)
