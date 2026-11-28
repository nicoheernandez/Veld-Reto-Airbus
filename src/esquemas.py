"""Contrato de datos entre agentes.

Cambiar este archivo afecta a todo el equipo: avisa en el canal, actualiza
fixtures/ y ejecuta `python -m pytest -q` antes de subirlo.

Dataset del reto (versión del 25/11 tarde): 75 documentos PDF de NIMBUS en 11 familias,
auditados contra (de mayor a menor rango) Part-IS → STD-SEC-001 → LISTA-DOC → políticas,
procedimientos y especificaciones → registros, informes y declaraciones.
La entrega es un CSV con una fila por **defecto**: documento, ubicacion, tipo, clausula, justificacion.
"""

from __future__ import annotations

import re
import unicodedata
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------- Normativa


class TipoClausula(str, Enum):
    NORMA = "norma"  # requisito obligatorio (p. ej. IS.I.OR.205)
    AMC = "amc"  # Acceptable Means of Compliance
    GM = "gm"  # Guidance Material
    ESTANDAR = "estandar"  # STD-SEC-001: valores corporativos (plazos, longitudes, periodos)
    DOCUMENTO = "documento"  # otro documento del corpus (p. ej. la política, un registro)


class Clausula(BaseModel):
    """Una cláusula de Part-IS (o un apartado de STD-SEC-001), tal y como se indexa."""

    id: str = Field(description="Identificador oficial, p. ej. 'IS.I.OR.205', 'AMC1 IS.I.OR.205' o 'STD-SEC-001 §4.2'")
    titulo: str
    texto: str
    tipo: TipoClausula
    padre: str | None = Field(default=None, description="ID de la norma a la que desarrolla un AMC/GM")
    parte: str | None = Field(
        default=None,
        description="Part o reglamento para filtrar: 'IS.AR', 'IS.I.OR', 'IS.D.OR', '2023/203', '2022/1645'; 'STD' en el estándar",
    )
    fuente: str = Field(description="Documento y revisión, p. ej. 'EAR Information Security · dic 2025'")


class Parametro(BaseModel):
    """Un valor corporativo de STD-SEC-001 (o de Part-IS) con el que se comparan los documentos y registros.

    Lo extrae el puesto 1 del estándar; lo usan las reglas (puesto 3) y el auditor (puesto 2).
    """

    clave: str = Field(description="Nombre estable, p. ej. 'revocacion_accesos', 'parcheo_critica', 'retencion_registros_isms'")
    valor: float
    unidad: Literal["minutos", "horas", "dias", "meses", "anios", "caracteres", "porcentaje", "version", "otro"]
    texto: str = Field(description="Frase literal del estándar")
    fuente: str = Field(description="'STD-SEC-001 v3.0 §x' o 'IS.I.OR.245'")
    clausula: str | None = Field(default=None, description="Punto de Part-IS al que se asocia, p. ej. 'IS.I.OR.210'")
    comparacion: Literal["max", "min", "igual"] = Field(
        default="max", description="'max': el documento no puede superar el valor (plazos); 'min': no puede quedarse por debajo (retención)"
    )


# ---------------------------------------------------------------- Corpus


Nivel = Literal["norma", "estandar", "lista_maestra", "politica", "procedimiento", "especificacion", "registro", "otro"]


class Documento(BaseModel):
    """Un documento del corpus (cabecera y vigencia)."""

    codigo: str = Field(description="Código del documento, p. ej. 'SRS-SEC-C2L'. Es la columna `documento` del CSV")
    titulo: str = ""
    version: str | None = None
    fecha: str | None = Field(default=None, description="ISO 8601 si se conoce; las reglas de plazos la usan como fecha de corte")
    familia: str | None = Field(default=None, description="Carpeta: '01_especificaciones', '05_registros_operativos'…")
    nivel: Nivel = "otro"
    ruta: str | None = None
    vigente: bool | None = Field(default=None, description="Según LISTA-DOC; None si no aparece en ella")
    escaneado: bool = Field(default=False, description="True si hace falta OCR")


EstadoSalud = Literal["verde", "ambar", "rojo"]


class SaludDocumento(BaseModel):
    """Semáforo de un documento (`src/agentes/salud.py`, puesto 1): sin LLM y sin filas en el CSV.

    Lo pide el grafo justo después del extractor y no cambia qué se audita. Sale en `informe.json`, en el HTML y en el
    panel. 'Ámbar', 'ámbar' o 'AMBAR' se aceptan como 'ambar'.
    """

    archivo: str = Field(description="Nombre del PDF, p. ej. 'SRS-SEC-C2L.pdf'")
    codigo: str = Field(default="", description="Código del documento si se ha leído; vacío si no")
    estado: EstadoSalud
    motivos: list[str] = Field(default_factory=list, description="Por qué no está en verde, una frase por motivo")
    confianza_ocr: float | None = Field(default=None, ge=0, le=1,
                                        description="Confianza media de las palabras del OCR (0–1); None si no es "
                                                    "escaneado o no se ha medido. La usa el crítico (OCR dudoso)")

    @field_validator("estado", mode="before")
    @classmethod
    def _sin_tilde(cls, v):
        if isinstance(v, str):
            return unicodedata.normalize("NFKD", v).encode("ascii", "ignore").decode().strip().lower()
        return v


Canal = Literal["prosa", "tabla", "figura", "cruzado"]


class TipoRequisito(str, Enum):
    FUNCIONAL = "funcional"
    SEGURIDAD = "seguridad"
    ORGANIZATIVO = "organizativo"
    PROCESO = "proceso"
    INTERFAZ = "interfaz"
    OTRO = "otro"


class Requisito(BaseModel):
    """Una unidad auditable de un documento: requisito, apartado, fila de tabla o figura.

    `ubicacion` es lo que se escribe en el CSV y lo que empareja con la clave: debe contener el
    identificador más preciso (ID de requisito o de fila) y, si aplica, la tabla, figura o apartado.
    Ejemplos reales: 'C2L-SEC-025 (§6.4)', 'Tabla 1, cuenta u1005', 'Tabla 3 (§5), R-17', 'Figura 1 (§2.3)', '§13'.
    """

    id: str = Field(description="ID estable dentro del documento (ID de requisito/fila o, si no hay, el apartado)")
    texto: str = Field(description="Texto literal (o la fila de la tabla como 'col: valor · …')")
    tipo: TipoRequisito = TipoRequisito.OTRO
    seccion: str | None = None
    pagina: int | None = None
    figuras: list[str] = Field(default_factory=list, description="Descripción de figuras asociadas (VLM)")
    documento: str | None = Field(default=None, description="Código del documento, p. ej. 'SRS-SEC-NIMBUS-GCS'")
    ubicacion: str | None = Field(default=None, description="Ubicación para el CSV; si falta se usa `id`")
    canal: Canal = Field(default="prosa", description="De dónde sale: prosa, fila de tabla o figura")
    tabla: str | None = Field(default=None, description="'Tabla 3' o 'Figura 1'")
    columnas: dict[str, str] = Field(default_factory=dict, description="Fila de tabla como {cabecera: valor}, para las reglas")
    clausula_declarada: str | None = Field(
        default=None, description="Cláusula que el propio documento dice aplicar (puede estar mal: 'Trazabilidad incorrecta')"
    )
    referencias: list[str] = Field(default_factory=list, description="IDs o documentos a los que remite")
    celdas_dudosas: dict[str, str] = Field(
        default_factory=dict,
        description="Celdas de la fila que el OCR probablemente leyó mal {cabecera: motivo}; las reglas no las comparan",
    )


# ---------------------------------------------------------------- Hallazgos


class Veredicto(str, Enum):
    """¿Hay defecto? Solo los NO_CUMPLE salen en el CSV; CUMPLE y REVISAR quedan para el panel y la revisión humana."""

    CUMPLE = "Cumple"
    NO_CUMPLE = "No cumple"
    REVISAR = "Requiere revisión"


class TipoHallazgo(str, Enum):
    """Los 5 tipos de defecto del enunciado: es la columna `tipo` del CSV (texto exacto)."""

    NO_CUMPLE = "No cumple"  # incumple Part-IS o STD-SEC-001
    INCONSISTENCIA = "Inconsistencia"  # texto vs tabla, figura u otro documento
    COBERTURA = "Cobertura faltante"  # falta un paso u obligación que la norma exige
    TRAZABILIDAD = "Trazabilidad incorrecta"  # cláusula mal asignada, ID duplicado, referencia rota
    NO_VERIFICABLE = "No verificable"  # requisito vago, sin criterio medible


class Cita(BaseModel):
    """Evidencia literal. Puede ser de Part-IS, de STD-SEC-001 o de otro documento del corpus."""

    clausula_id: str = Field(description="'IS.I.OR.245', 'STD-SEC-001 §4.2' o '<código doc> <ubicación>'")
    texto_literal: str = Field(description="Fragmento literal que respalda el hallazgo")
    tipo: TipoClausula = TipoClausula.NORMA
    verificada: bool = Field(default=False, description="True si el código confirmó que el texto existe en la fuente")


EstadoRevision = Literal["pendiente", "aprobado", "rechazado", "corregido"]
Origen = Literal["regla", "auditor", "critico", "vlm", "humano"]


class Hallazgo(BaseModel):
    id: str = Field(description="ID del hallazgo, p. ej. 'H-001'")
    tipo: TipoHallazgo
    requisito_ids: list[str] = Field(min_length=1)
    veredicto: Veredicto
    justificacion: str = Field(description="Una frase con la evidencia («Revocación en 30 días; el estándar exige 24 horas»)")
    citas: list[Cita] = Field(default_factory=list)
    confianza: float = Field(ge=0.0, le=1.0)
    documento: str | None = Field(default=None, description="Código del documento donde está el defecto (columna del CSV)")
    ubicacion: str | None = Field(default=None, description="Ubicación exacta (columna del CSV); si falta se toma del requisito")
    clausula: str | None = Field(
        default=None, description="Punto de Part-IS para el CSV ('IS.I.OR.210' o '—'); si falta se deduce de las citas"
    )
    canal: Canal | None = None
    origen: Origen = "auditor"
    documentos: list[str] = Field(default_factory=list, description="Otros documentos implicados (cruces)")
    recomendacion: str | None = Field(default=None, description="Cómo debería redactarse para cumplir")
    texto_resaltado: str | None = Field(default=None, description="Fragmento que incumple")
    revision_humana: EstadoRevision = "pendiente"
    comentario_revisor: str | None = None
    rondas_reflexion: int = 0
    traza: list[str] = Field(default_factory=list, description="Pasos de los agentes, para transparencia")

    @model_validator(mode="after")
    def _sin_evidencia_no_hay_veredicto(self) -> "Hallazgo":
        if self.veredicto != Veredicto.REVISAR and not self.citas:
            raise ValueError("Un veredicto Cumple/No cumple necesita al menos una cita; si no hay evidencia, usa Requiere revisión")
        return self


RE_CLAUSULA = re.compile(r"IS\.I\.OR\.2\d\d")


class FilaSalida(BaseModel):
    """Una fila del CSV de entrega: documento, ubicacion, tipo, clausula, justificacion (+ columnas extra).

    Guía oficial (§4): la cláusula es **un único punto** con tres dígitos, sin apartados ni letras
    ('IS.I.OR.210'); '—' solo si es una referencia rota sin punto aplicable. Se compara por igualdad exacta.
    Las columnas extra (confianza, pagina, evidencia) van al final: el puntuador las ignora y el jurado las ve.
    """

    documento: str
    ubicacion: str
    tipo: TipoHallazgo
    clausula: str = Field(description="'IS.I.OR.210' o '—'")
    justificacion: str
    confianza: float | None = None
    pagina: int | None = None
    evidencia: str | None = Field(default=None, description="Cita literal que respalda el hallazgo")

    @field_validator("clausula", mode="before")
    @classmethod
    def _un_solo_punto(cls, v: str | None) -> str:
        """'IS.I.OR.205/.210' → 'IS.I.OR.205'; 'IS.I.OR.245(a)' → 'IS.I.OR.245'; nada válido → '—'."""
        m = RE_CLAUSULA.search((v or "").replace(" ", ""))
        return m.group(0) if m else "—"


# ---------------------------------------------------------------- Criba (antes de extraer)

DecisionCriba = Literal["auditar", "dudoso", "descartar"]


class EntradaCriba(BaseModel):
    """Un archivo .pdf elegido y qué se hace con él, decidido solo con la portada (`src/criba.py`, sin Azure ni LLM).

    `auditable` es False cuando auditarlo no daría nada aunque se quisiera: no es un PDF, no se puede abrir, está oculto,
    es un duplicado (solo añadiría filas repetidas) o es un PDF de texto sin código (el extractor lo descarta). La
    página no le pone casilla: solo los dudosos se pueden forzar.
    """

    archivo: str = Field(default="", description="Nombre del archivo")
    carpeta: str = Field(default="", description="Subcarpeta dentro de lo elegido ('' si está en la raíz)")
    ruta: str = Field(default="", description="Ruta con la que se pasa al grafo")
    decision: DecisionCriba = "descartar"
    motivo: str = Field(default="", description="Por qué, en una frase: 'se audita', 'duplicado de …', 'ilegible'…")
    auditable: bool = True
    codigo: str = ""
    codigo_de: Literal["portada", "nombre", ""] = Field(default="", description="De dónde sale el código")
    titulo: str = ""
    version: str | None = None
    nivel: Nivel = "otro"
    familia: str | None = None
    paginas: int = 0
    escaneado: bool = False
    tamano: int = Field(default=0, description="Bytes")
    sha256: str = ""
    duplicado_de: str | None = Field(default=None, description="Archivo (carpeta/nombre) del que es copia exacta")
    en_lista: bool | None = Field(default=None, description="El código está en la lista maestra; None si no hay lista")
    mismo_codigo: list[str] = Field(default_factory=list, description="Otros PDF distintos con el mismo código")


class ResumenCriba(BaseModel):
    archivos: int = 0
    auditar: int = 0
    dudosos: int = 0
    descartados: int = 0
    paginas: int = Field(default=0, description="Páginas de todos los PDF legibles")
    paginas_auditar: int = 0
    paginas_ocr: int = Field(default=0, description="Páginas escaneadas entre los que se auditan: irán al OCR")
    paginas_dudosas: int = Field(default=0, description="Páginas de los dudosos (escaneados: OCR si se marcan)")
    paginas_descartadas: int = Field(default=0, description="Páginas que se ahorran (descartados legibles)")
    segundos: float = 0.0


class Criba(BaseModel):
    """Resultado de la criba de un lote: una entrada por archivo .pdf, avisos del lote y resumen (`criba.json`)."""

    entradas: list[EntradaCriba] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list, description="Del lote: nunca descartan nada")
    lista_maestra: str | None = Field(default=None, description="Código de la lista maestra elegida, si hay")
    estandar: str | None = Field(default=None, description="Código del estándar corporativo elegido, si hay")
    resumen: ResumenCriba = Field(default_factory=ResumenCriba)


class InformeAuditoria(BaseModel):
    documento: str = Field(description="Documentos auditados (texto)")
    sha256_documento: str
    normativa: str
    sha256_normativa: str | None = None
    requisitos: list[Requisito]
    hallazgos: list[Hallazgo]
    clausulas_sin_cubrir: list[str] = Field(default_factory=list)
    documentos: list[str] = Field(default_factory=list, description="Códigos de los documentos auditados")
    salud: list[SaludDocumento] = Field(default_factory=list, description="Semáforo por documento; vacío si no se ha calculado")
    descartados: list[EntradaCriba] = Field(default_factory=list,
                                            description="PDF que la criba deja fuera, con su motivo (sin rutas de la máquina)")
    avisos_criba: list[str] = Field(default_factory=list,
                                    description="Avisos de la criba («criba: …»): lo que no se audita, lo dudoso que "
                                                "entra y los PDF que se auditan dentro de carpetas ocultas")
