"""Grafo de agentes en LangGraph · puesto 5.

Supervisor → Extractor → Auditor (LLM) → Reglas (código) → Trazabilidad → Crítico ⇄ Auditor
(reflexión) → Revisión humana (interrupt) → Informe (CSV de entrega).

El supervisor es determinista y solo mira banderas de etapa, nunca si hay datos: cero requisitos
o cero hallazgos es un resultado válido y llega al informe (CSV vacío).
Uso: `python -m src.grafo --demo` (datos de fixtures/). La CLI va en modo lote: no espera a nadie ni
da nada por aprobado; `--revisar` activa la pausa para el humano.
"""

from __future__ import annotations

import argparse
import logging
import operator
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import TypeAdapter, ValidationError

from src import esquemas
from src.agentes import auditor, critico, extractor, reglas, trazabilidad
from src.agentes.comun import cargar_fixture
from src.config import DATOS, PARTE_POR_DEFECTO
from src.esquemas import Clausula, Documento, Hallazgo, Parametro, Requisito, Veredicto
from src.informe import carpeta_salida, generar, rescatar, validar_csv

NORMATIVA = DATOS / "normativa.json"
log = logging.getLogger("auditoria")


def _sumar(a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    """Une `tiempos`: una etapa puede correr varias veces (bucle crítico ⇄ auditor)."""
    return {k: a.get(k, 0.0) + b.get(k, 0.0) for k in {**a, **b}}


class Estado(TypedDict, total=False):
    # Configuración
    demo: bool
    modo_lote: bool  # ejecución desatendida: sin pausa para el humano y sin aprobar nada
    auto_aprobar: bool  # alias antiguo de modo_lote (compatibilidad)
    documento: str | None  # un documento (compatibilidad)
    documentos: list[str]  # rutas de los PDF: se auditan juntos (cruce entre documentos)
    parte: str  # Part aplicable; por defecto IS.I.OR (config.PARTE_POR_DEFECTO)
    # Datos
    requisitos: list[Requisito]
    documentos_info: list[Documento]  # cabecera de cada documento (código, versión, fecha de corte, familia)
    parametros: list[Parametro]  # valores de STD-SEC-001
    clausulas: list[Clausula]
    hallazgos: list[Hallazgo]
    clausulas_sin_cubrir: list[str]
    # Control del flujo: una bandera por etapa
    siguiente: str
    extraccion_hecha: bool
    auditor_hecho: bool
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
    tiempos: Annotated[dict[str, float], _sumar]


def supervisor(estado: Estado) -> dict:
    if not estado.get("extraccion_hecha"):
        paso = "extractor"
    elif not estado.get("auditor_hecho") or estado.get("reevaluar"):
        paso = "auditor"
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


def paso_extractor(estado: Estado) -> dict:
    """Extractor. Red de seguridad: si su `nodo` no deja `documentos_info` o `parametros`, se piden aparte."""
    res = {"requisitos": [], **extractor.nodo(estado), "extraccion_hecha": True}
    if res.get("clausulas"):  # apartados de STD-SEC-001: se suman a la normativa, no la sustituyen
        normativa = estado.get("clausulas", [])
        ids = {c.id for c in normativa}
        res["clausulas"] = normativa + [c for c in res["clausulas"] if c.id not in ids]
    rutas = estado.get("documentos") or ([estado["documento"]] if estado.get("documento") else [])
    errores = []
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
    return {**res, "errores": [*res.get("errores", []), *errores]}


def paso_reglas(estado: Estado) -> dict:
    entrada = {**estado, "requisitos": estado.get("requisitos", []), "hallazgos": estado.get("hallazgos", []),
               "documentos_obj": estado.get("documentos_info", [])}  # nombre que usa la rama issue-13 (puesto 3)
    res = reglas.nodo(entrada)
    return {**res, "hallazgos": ids_unicos(res.get("hallazgos", entrada["hallazgos"])), "reglas_hechas": True}


def paso_critico(estado: Estado) -> dict:
    res = dict(critico.nodo(estado))
    if "hallazgos" in res:
        res["hallazgos"] = ids_unicos(res["hallazgos"])
    return res


def paso_auditor(estado: Estado) -> dict:
    """Auditor. En las reevaluaciones cuenta las rondas: el bucle con el crítico termina siempre."""
    pendientes = set(estado.get("reevaluar") or [])
    if not pendientes:
        res = auditor.nodo(estado)
        return {**res, "hallazgos": ids_unicos(res.get("hallazgos", [])), "auditor_hecho": True}
    antes, nota = estado.get("hallazgos", []), None
    rondas = {h.id: h.rondas_reflexion for h in antes}
    try:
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
    return {"requisitos": [], "hallazgos": [], "extraccion_hecha": True, "auditor_hecho": True, "reglas_hechas": True,
            "trazabilidad_hecha": True, "critica_hecha": True, "revision_hecha": True,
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
    "auditor": (paso_auditor, _sin_auditor),
    "reglas": (paso_reglas, lambda estado, e: {"hallazgos": estado.get("hallazgos", []), "reglas_hechas": True}),
    "trazabilidad": (trazabilidad.nodo, lambda estado, e: {"trazabilidad_hecha": True}),
    "critico": (paso_critico, lambda estado, e: {"critica_hecha": True, "reevaluar": []}),
    "revision_humana": (revision_humana, lambda estado, e: {"revision_hecha": True}),
    "informe": (informe, _sin_informe),
}


def con_red(nombre: str, funcion, si_falla):
    """Nodo que mide y registra la etapa y que, si falla, lo apunta en `errores` y deja seguir al grafo."""

    def nodo(estado: Estado) -> dict:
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
        segundos = time.perf_counter() - inicio
        for error in res.get("errores", []):
            log.error(error)
        ahora = {**estado, **res}
        log.info("%s: %.1f s · %d requisitos · %d hallazgos", nombre, segundos, len(ahora.get("requisitos", [])),
                 len(ahora.get("hallazgos", [])))
        return {**res, "tiempos": {nombre: segundos}}

    return nodo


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


def ejecutar(documentos: list[str] | str | None = None, demo: bool = False, auto_aprobar: bool = False,
             parte: str = PARTE_POR_DEFECTO, *, modo_lote: bool = False, grafo=None) -> tuple[dict, dict]:
    """Ejecuta el grafo. Sin `modo_lote` se para en la revisión humana: pasa tu `grafo` para poder `reanudar`.

    Fuera de `demo` trabaja con la normativa real y ningún fixture.
    """
    if isinstance(documentos, str):
        documentos = [documentos]
    # Una carpeta = todos sus PDF (así funciona igual en Windows, sin comodines)
    rutas = []
    for d in documentos or []:
        rutas += sorted(str(x) for x in Path(d).rglob("*.pdf")) if Path(d).is_dir() else [d]
    documentos = rutas
    grafo = construir() if grafo is None else grafo
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    entrada = {"documentos": documentos or [], "parte": parte, "demo": demo, "modo_lote": modo_lote or auto_aprobar}
    if not demo:
        entrada["clausulas"] = cargar_normativa()
    estado, causa = None, RuntimeError("ejecución interrumpida")
    with registro(carpeta_salida(entrada)):
        try:
            estado = grafo.invoke(entrada, config)
        except Exception as e:  # noqa: BLE001 - GraphRecursionError, fallo del punto de control…
            causa = e
            log.debug("grafo: detalle del fallo", exc_info=True)
        finally:
            if estado is None:
                estado = _rescate(grafo, config, entrada, causa)
    return estado, config


def _rescate(grafo, config: dict, entrada: dict, causa: Exception) -> dict:
    """El grafo ha reventado o se ha cortado: el CSV sale con lo que haya en el último punto de control, y se valida."""
    grave = f"El grafo no ha terminado ({type(causa).__name__}: {causa}): el CSV sale con lo que había hasta ese momento"
    log.error(grave)
    try:
        estado = {**entrada, **grafo.get_state(config).values}
    except Exception as e:  # noqa: BLE001
        log.error("grafo: no se puede leer el último punto de control: %s", e)
        estado = entrada
    entrega = rescatar(estado)
    problemas = validar_csv(entrega["entrega"])
    return {**estado, "informe": entrega, "error_grave": grave,
            "errores": [*estado.get("errores", []), *entrega["errores"], *problemas]}


def reanudar(grafo, config: dict, decisiones: dict) -> dict:
    # Con un diccionario vacío LangGraph no reanuda: "" no es ningún hallazgo, así que todo queda pendiente
    with registro(carpeta_salida(grafo.get_state(config).values), modo="a"):
        return grafo.invoke(Command(resume=decisiones or {"": {}}), config)


def revisar_en_consola(hallazgos: list[dict], leer=input) -> dict[str, dict]:
    """Decisiones de `--revisar` (los «Cumple» no se preguntan). Enter, o quedarse sin entrada, deja el hallazgo pendiente."""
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
        except EOFError:
            break
    return decisiones


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m src.grafo", description="Auditoría de cumplimiento")
    p.add_argument("documentos", nargs="*", help="PDF o carpetas a auditar (p. ej. datos/corpus)")
    p.add_argument("--demo", action="store_true", help="Usar fixtures/ sin Azure")
    p.add_argument("--revisar", action="store_true", help="Parar en la revisión humana (por defecto, modo lote)")
    p.add_argument("--parte", default=PARTE_POR_DEFECTO, help="Part aplicable (IS.I.OR por defecto)")
    args = p.parse_args(argv)
    grafo = construir()
    final, config = ejecutar(args.documentos, demo=args.demo, modo_lote=not args.revisar, parte=args.parte, grafo=grafo)
    if "__interrupt__" in final:
        final = reanudar(grafo, config, revisar_en_consola(final["__interrupt__"][0].value["hallazgos"]))
    resumen = final["informe"]["resumen"]
    print(f"Requisitos: {len(final['requisitos'])} · Hallazgos: {len(final['hallazgos'])} · {resumen}")
    print(f"Cláusulas sin cubrir: {', '.join(final.get('clausulas_sin_cubrir', [])) or 'ninguna'}")
    print(f"Informe: {final['informe'].get('html', 'no generado')} · Entrega (CSV oficial): {final['informe']['entrega']}")
    problemas = validar_csv(final["informe"]["entrega"])
    print("Formato del CSV: OK" if not problemas else "Formato del CSV con problemas:\n  " + "\n  ".join(problemas))
    if final.get("error_grave"):
        print(f"ERROR: {final['error_grave']}", file=sys.stderr)
    return 1 if problemas or final.get("error_grave") else 0


if __name__ == "__main__":
    sys.exit(main())
