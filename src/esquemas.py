"""Contrato de datos entre agentes.

Cambiar este archivo afecta a todo el equipo: avisa en el canal, actualiza
fixtures/ y ejecuta `python -m pytest -q` antes de subirlo.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


# ---------------------------------------------------------------- Normativa


class TipoClausula(str, Enum):
    NORMA = "norma"  # requisito obligatorio (p. ej. IS.I.OR.205)
    AMC = "amc"  # Acceptable Means of Compliance
    GM = "gm"  # Guidance Material


class Clausula(BaseModel):
    """Una cláusula de la normativa, tal y como se indexa en Azure AI Search."""

    id: str = Field(description="Identificador oficial, p. ej. 'IS.I.OR.205' o 'AMC1 IS.I.OR.205'")
    titulo: str
    texto: str
    tipo: TipoClausula
    padre: str | None = Field(default=None, description="ID de la norma a la que desarrolla un AMC/GM")
    parte: str | None = Field(
        default=None,
        description="Part o reglamento para filtrar: 'IS.AR', 'IS.I.OR', 'IS.D.OR', o '2023/203' / '2022/1645' en los artículos",
    )
    fuente: str = Field(description="Documento y revisión, p. ej. 'EAR Information Security · dic 2025'")


# ---------------------------------------------------------------- Documento


class TipoRequisito(str, Enum):
    FUNCIONAL = "funcional"
    SEGURIDAD = "seguridad"
    ORGANIZATIVO = "organizativo"
    PROCESO = "proceso"
    INTERFAZ = "interfaz"
    OTRO = "otro"


OrigenRequisito = Literal["texto", "tabla", "figura"]


class Requisito(BaseModel):
    """Un requisito (o fila, sección o respuesta) extraído de un documento a auditar.

    El dataset tiene 5 documentos de tipos distintos; no todos tienen IDs propios:
    SRS → 'SEC-REQ-025' · proveedor → 'P-03' · registro → 'INC-2026-003' ·
    política y procedimiento (sin IDs) → '<código doc> §<sección>[ <tabla/fila>]',
    p. ej. 'ISMS-POL-NIMBUS §11 Tabla 4 Registros de incidentes'. Ver docs/decisiones.md.
    """

    id: str = Field(description="ID literal del documento o el construido según la convención de arriba")
    texto: str = Field(description="Texto literal del requisito (o la fila de la tabla como 'col: valor · …')")
    tipo: TipoRequisito = TipoRequisito.OTRO
    seccion: str | None = None
    pagina: int | None = None
    figuras: list[str] = Field(default_factory=list, description="Descripción de figuras asociadas (VLM)")
    # Campos nuevos (dataset oficial, 25/11). Opcionales para no romper a nadie.
    documento: str | None = Field(default=None, description="Código del documento, p. ej. 'SRS-SEC-NIMBUS-GCS'")
    origen: OrigenRequisito = Field(default="texto", description="De dónde sale: prosa, fila de tabla o figura")
    tabla: str | None = Field(default=None, description="Tabla o figura de la que sale, p. ej. 'Tabla 3' o 'Figura 1'")
    clausula_declarada: str | None = Field(
        default=None, description="Cláusula que el propio documento dice aplicar (puede estar mal: es un defecto típico)"
    )
    referencias: list[str] = Field(
        default_factory=list, description="IDs u otros documentos a los que remite (p. ej. 'SEC-REQ-099', 'ISMS-POL-NIMBUS Tabla 3')"
    )


# ---------------------------------------------------------------- Hallazgos


class Veredicto(str, Enum):
    CUMPLE = "Cumple"
    NO_CUMPLE = "No cumple"
    REVISAR = "Requiere revisión"  # texto exacto del formato oficial de salida


class TipoHallazgo(str, Enum):
    CUMPLIMIENTO = "cumplimiento"  # requisito frente a la norma
    CONTRADICCION = "contradiccion"  # dos o más requisitos incompatibles
    AMBIGUEDAD = "ambiguedad"  # requisito no verificable o vago
    DETALLE_DESIGUAL = "detalle_desigual"  # nivel de detalle no homogéneo
    FIGURA_VS_TEXTO = "figura_vs_texto"  # la figura omite o contradice lo que dice la prosa
    REFERENCIA_ROTA = "referencia_rota"  # remite a un requisito, tabla o documento que no existe


class Cita(BaseModel):
    clausula_id: str
    texto_literal: str = Field(description="Fragmento literal de la cláusula que respalda el veredicto")
    tipo: TipoClausula = TipoClausula.NORMA
    verificada: bool = Field(default=False, description="True si el código confirmó que el texto existe en la cláusula")


EstadoRevision = Literal["pendiente", "aprobado", "rechazado", "corregido"]


class Hallazgo(BaseModel):
    id: str = Field(description="ID del hallazgo, p. ej. 'H-001'")
    tipo: TipoHallazgo
    requisito_ids: list[str] = Field(min_length=1)
    veredicto: Veredicto
    justificacion: str
    citas: list[Cita] = Field(default_factory=list)
    confianza: float = Field(ge=0.0, le=1.0)
    recomendacion: str | None = Field(default=None, description="Cómo debería redactarse para cumplir")
    texto_resaltado: str | None = Field(default=None, description="Fragmento del requisito que incumple")
    revision_humana: EstadoRevision = "pendiente"
    comentario_revisor: str | None = None
    rondas_reflexion: int = 0
    traza: list[str] = Field(default_factory=list, description="Pasos de los agentes, para transparencia")
    documentos: list[str] = Field(
        default_factory=list, description="Documentos implicados; más de uno = hallazgo entre documentos"
    )

    @model_validator(mode="after")
    def _sin_cita_no_hay_veredicto(self) -> "Hallazgo":
        if self.tipo == TipoHallazgo.CUMPLIMIENTO and self.veredicto != Veredicto.REVISAR and not self.citas:
            raise ValueError("Un veredicto Cumple/No cumple necesita al menos una cita; si no hay evidencia, usa Requiere revisión")
        return self


class FilaSalida(BaseModel):
    """Una fila del formato de entrega oficial: requisito_id | veredicto | clausula | justificacion.

    Se genera desde los `Hallazgo` en `src/informe` (`salidas/entrega.json`). Es lo que puntúa el jurado:
    un acierto solo cuenta si `clausula` es el punto IS.I.OR correcto.
    """

    requisito_id: str
    veredicto: Veredicto
    clausula: str | None = Field(default=None, description="Punto de la norma, p. ej. 'IS.I.OR.245'; nunca AMC/GM")
    justificacion: str
    documento: str | None = None


class InformeAuditoria(BaseModel):
    documento: str = Field(description="Documento o lista de documentos auditados (texto)")
    sha256_documento: str
    normativa: str
    sha256_normativa: str | None = None
    requisitos: list[Requisito]
    hallazgos: list[Hallazgo]
    clausulas_sin_cubrir: list[str] = Field(default_factory=list)
    documentos: list[str] = Field(default_factory=list, description="Códigos de los documentos auditados")
