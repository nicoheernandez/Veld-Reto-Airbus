"""Decisiones del revisor humano (salidas/revision.json) · puesto 5.

Los H-xxx cambian en cada ejecución, así que un hallazgo se reconoce por documento + ubicación + tipo.
El panel las lee y las guarda; la ejecución desatendida no las usa.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from src.esquemas import RE_CLAUSULA, EstadoRevision, Hallazgo, Requisito, TipoHallazgo, Veredicto
from src.informe import clausula_principal, donde, normalizar

ARCHIVO = "revision.json"
Indice = dict[tuple[str | None, str], Requisito]


class Correccion(BaseModel):
    """Lo que el revisor cambia de la fila del CSV; lo que no toca queda a None."""

    veredicto: Veredicto | None = None
    tipo: TipoHallazgo | None = None
    ubicacion: str | None = None
    clausula: str | None = Field(default=None, pattern=rf"^({RE_CLAUSULA.pattern}|—)$")
    justificacion: str | None = None


class Decision(BaseModel):
    """Qué decidió el revisor sobre un hallazgo, quién y cuándo."""

    documento: str
    ubicacion: str
    tipo: str
    estado: EstadoRevision
    comentario: str | None = None
    revisor: str = Field(min_length=1)
    fecha: str = Field(description="ISO 8601 con zona horaria")
    correccion: Correccion = Field(default_factory=Correccion)


def tipo_clave(h: Hallazgo) -> str:
    """Un «Cumple» no tiene tipo de defecto: aprobarlo no puede aprobar un «No cumple» de la misma ubicación."""
    return Veredicto.CUMPLE.value if h.veredicto == Veredicto.CUMPLE else h.tipo.value


def clave(h: Hallazgo, indice: Indice) -> str:
    """Clave estable entre ejecuciones: documento | ubicación | tipo, sin depender de guiones, espacios ni mayúsculas."""
    documento, ubicacion, _ = donde(h, indice)
    return " | ".join(normalizar(parte) for parte in (documento, ubicacion, tipo_clave(h)))


def leer(carpeta) -> dict[str, Decision]:
    """Decisiones guardadas. Si el archivo está roto lanza ValueError: quien llama no debe escribir encima."""
    ruta = Path(carpeta) / ARCHIVO
    if not ruta.exists():
        return {}
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        # Una cadena suelta es el formato antiguo (H-001: "aprobado"): no dice de qué hallazgo habla
        return {k: Decision.model_validate(v) for k, v in datos.items() if not isinstance(v, str)}
    except (json.JSONDecodeError, UnicodeDecodeError, ValidationError, AttributeError) as e:
        raise ValueError(f"{ruta.name} no es válido ({type(e).__name__}): corrígelo o apártalo") from e


def guardar(carpeta, k: str, decision: Decision) -> None:
    """Guarda una decisión sin perder las demás: relee el archivo y lo sustituye de una vez."""
    carpeta = Path(carpeta)
    decisiones = {**leer(carpeta), k: decision}
    provisional = carpeta / f"{ARCHIVO}.tmp"
    provisional.write_text(json.dumps({x: d.model_dump(mode="json", exclude_none=True) for x, d in sorted(decisiones.items())},
                                      indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(provisional, carpeta / ARCHIVO)
    try:  # registro encadenado aparte (src/seguridad/registro.py); nunca rompe guardar() ni cambia revision.json
        from src.seguridad.registro import anotar

        anotar(carpeta, "decidir", k, decision.model_dump(mode="json", exclude_none=True))
    except Exception as e:  # noqa: BLE001
        logging.getLogger("auditoria").error("revision_registro: %s", type(e).__name__)


def valores(h: Hallazgo, indice: Indice) -> dict[str, str]:
    """Los campos que el revisor puede corregir, tal y como están."""
    return {"veredicto": h.veredicto.value, "tipo": h.tipo.value, "ubicacion": donde(h, indice)[1],
            "clausula": clausula_principal(h), "justificacion": h.justificacion}


def decidir(h: Hallazgo, indice: Indice, estado: EstadoRevision, revisor: str, comentario: str = "",
            campos: dict[str, str] | None = None) -> Decision:
    """Decisión sobre `h`. Aprobar con algún campo cambiado es «corregido». ValueError con lo que haya que arreglar."""
    revisor, cambios = revisor.strip(), {}
    if not revisor:
        raise ValueError("Falta el nombre del revisor")
    if estado == "aprobado":
        original = valores(h, indice)
        cambios = {c: v.strip() for c, v in (campos or {}).items() if v.strip() not in ("", original[c])}
        if (c := cambios.get("clausula")) and c != "—" and not RE_CLAUSULA.fullmatch(c):
            raise ValueError(f"La cláusula «{c}» no tiene el formato IS.I.OR.2xx («—» solo en una referencia rota)")
        if _sin_evidencia(h, cambios.get("veredicto")):
            raise ValueError("Sin ninguna cita el veredicto no puede pasar a «Cumple» ni a «No cumple»")
    documento, ubicacion, _ = donde(h, indice)
    return Decision(documento=documento, ubicacion=ubicacion, tipo=tipo_clave(h),
                    estado="corregido" if cambios else estado, comentario=comentario.strip() or None, revisor=revisor,
                    fecha=datetime.now().astimezone().isoformat(timespec="seconds"), correccion=Correccion(**cambios))


def _sin_evidencia(h: Hallazgo, veredicto: str | None) -> bool:
    return veredicto in (Veredicto.CUMPLE.value, Veredicto.NO_CUMPLE.value) and not h.citas


def aplicar(h: Hallazgo, d: Decision | None) -> Hallazgo:
    """El hallazgo con la decisión puesta (una copia). Quién y cuándo quedan en la traza."""
    if d is None:
        return h
    cambios = {c: v for c, v in d.correccion if v is not None}
    if _sin_evidencia(h, cambios.get("veredicto")):  # en esta ejecución el hallazgo ya no trae citas
        del cambios["veredicto"]
    nota = f"revisión humana: {d.estado} por {d.revisor} ({d.fecha})"
    if cambios:
        nota += f", corrige {', '.join(cambios)}"
    return h.model_copy(update={**cambios, "revision_humana": d.estado, "comentario_revisor": d.comentario,
                                "traza": [*h.traza, nota]})
