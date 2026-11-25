"""Grafo de agentes en LangGraph · puesto 5.

Supervisor → Extractor → Auditor (LLM) → Reglas (código) → Trazabilidad → Crítico ⇄ Auditor
(reflexión) → Revisión humana (interrupt) → Informe (CSV de entrega).

El supervisor es determinista: mira el estado y decide el siguiente paso.
Uso: `python -m src.grafo --demo` (datos de fixtures/, aprueba todo automáticamente).
"""

from __future__ import annotations

import argparse
import uuid
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from src.agentes import auditor, critico, extractor, reglas, trazabilidad
from src.config import PARTE_POR_DEFECTO
from src.esquemas import Clausula, Hallazgo, Requisito
from src.informe import generar


class Estado(TypedDict, total=False):
    # Configuración
    demo: bool
    auto_aprobar: bool
    documento: str | None  # un documento (compatibilidad)
    documentos: list[str]  # los 5 documentos del reto se auditan juntos (cruce entre documentos)
    parte: str  # Part aplicable; por defecto IS.I.OR (config.PARTE_POR_DEFECTO)
    # Datos
    requisitos: list[Requisito]
    clausulas: list[Clausula]
    hallazgos: list[Hallazgo]
    clausulas_sin_cubrir: list[str]
    # Control del flujo
    siguiente: str
    reevaluar: list[str]
    argumentos_critico: dict[str, str]
    auditor_hecho: bool
    reglas_hechas: bool
    trazabilidad_hecha: bool
    critica_hecha: bool
    revision_hecha: bool
    informe: dict[str, Any]


def supervisor(estado: Estado) -> dict:
    if not estado.get("requisitos"):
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
    elif not estado.get("informe"):
        paso = "informe"
    else:
        paso = END
    return {"siguiente": paso}


def revision_humana(estado: Estado) -> dict:
    """Pausa el grafo para que el ingeniero apruebe, rechace o corrija cada hallazgo.

    Se reanuda con Command(resume={hallazgo_id: {"estado": "...", "comentario": "..."}}).
    """
    hallazgos = [h.model_copy(deep=True) for h in estado["hallazgos"]]
    if estado.get("auto_aprobar"):
        decisiones = {h.id: {"estado": "aprobado"} for h in hallazgos}
    else:
        decisiones = interrupt({"hallazgos": [h.model_dump(mode="json") for h in hallazgos]})
    for h in hallazgos:
        d = decisiones.get(h.id, {})
        h.revision_humana = d.get("estado", "pendiente")
        h.comentario_revisor = d.get("comentario")
        h.traza.append(f"revisión humana: {h.revision_humana}")
    return {"hallazgos": hallazgos, "revision_hecha": True}


def informe(estado: Estado) -> dict:
    return {"informe": generar(estado)}


def construir():
    g = StateGraph(Estado)
    g.add_node("supervisor", supervisor)
    g.add_node("extractor", extractor.nodo)
    g.add_node("auditor", auditor.nodo)
    g.add_node("reglas", reglas.nodo)
    g.add_node("trazabilidad", trazabilidad.nodo)
    g.add_node("critico", critico.nodo)
    g.add_node("revision_humana", revision_humana)
    g.add_node("informe", informe)

    g.add_edge(START, "supervisor")
    destinos = ["extractor", "auditor", "reglas", "trazabilidad", "critico", "revision_humana", "informe"]
    g.add_conditional_edges("supervisor", lambda e: e["siguiente"], destinos + [END])
    for nodo in destinos:
        g.add_edge(nodo, "supervisor")
    return g.compile(checkpointer=InMemorySaver())


def ejecutar(documentos: list[str] | str | None = None, demo: bool = False, auto_aprobar: bool = False,
             parte: str = PARTE_POR_DEFECTO) -> tuple[dict, dict]:
    if isinstance(documentos, str):
        documentos = [documentos]
    # Una carpeta = todos sus PDF (así funciona igual en Windows, sin comodines)
    rutas = []
    for d in documentos or []:
        rutas += sorted(str(x) for x in Path(d).rglob("*.pdf")) if Path(d).is_dir() else [d]
    documentos = rutas
    grafo = construir()
    config = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
    entrada = {"documentos": documentos or [], "parte": parte, "demo": demo, "auto_aprobar": auto_aprobar}
    estado = grafo.invoke(entrada, config)
    return estado, config


def reanudar(grafo, config: dict, decisiones: dict) -> dict:
    return grafo.invoke(Command(resume=decisiones), config)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Auditoría de cumplimiento")
    p.add_argument("documentos", nargs="*", help="PDF o carpetas a auditar (p. ej. datos/corpus)")
    p.add_argument("--demo", action="store_true", help="Usar fixtures/ sin Azure y aprobar todo")
    p.add_argument("--parte", default=PARTE_POR_DEFECTO, help="Part aplicable (IS.I.OR por defecto)")
    args = p.parse_args()
    final, _ = ejecutar(args.documentos, demo=args.demo, auto_aprobar=args.demo, parte=args.parte)
    resumen = final["informe"]["resumen"]
    print(f"Requisitos: {len(final['requisitos'])} · Hallazgos: {len(final['hallazgos'])} · {resumen}")
    print(f"Cláusulas sin cubrir: {', '.join(final.get('clausulas_sin_cubrir', [])) or 'ninguna'}")
    print(f"Informe: {final['informe']['html']} · Entrega (CSV oficial): {final['informe']['entrega']}")
    from src.informe import validar_csv

    problemas = validar_csv(final["informe"]["entrega"])
    print("Formato del CSV: OK" if not problemas else "Formato del CSV con problemas:\n  " + "\n  ".join(problemas))
