"""Agente Auditor · puesto 2.

Juzga los requisitos de prosa con el LLM: si una obligación contradice la Part-IS (IS.I.OR) o
STD-SEC-001, y si dos requisitos del mismo documento se contradicen entre sí.

Jerarquía (enunciado): Part-IS → STD-SEC-001 (valores corporativos; no tiene defectos) →
LISTA-DOC (versión en vigor) → políticas/procedimientos/especificaciones → registros.
Un documento **más exigente** que el estándar no incumple. Señalar de más penaliza.

Cómo funciona `auditar()`:
1. Marco fijo en el mensaje de sistema: instrucciones, los 13 puntos IS.I.OR.200-260 enteros
   (`normas_isior()`, sin RAG: caben en ~7 000 tokens) y los parámetros del STD vigente. Es igual
   en todas las llamadas, así que el proveedor lo cachea como prefijo.
2. Requisitos de prosa agrupados por documento en lotes de `TAM_LOTE`: una llamada por lote →
   `RespuestaLote` (lista de `DefectoLLM`; vacía es válida).
3. Contradicciones: una llamada por documento con todos sus requisitos (los pares suelen estar
   en apartados lejanos y no caerían en el mismo lote). Ubicación 'A (§x) ↔ B (§y)', Inconsistencia.
4. `DefectoLLM` → `Hallazgo` en código: la ubicación se reconstruye con la del requisito (el LLM solo
   elige el ID), la cláusula se valida contra los 13 puntos, dos citas (requisito y norma).
`AUDITOR_CONCURRENCIA` llamadas a la vez (por defecto `MAX_PARALELO`), hasta `MAX_REINTENTOS` reintentos ante 429 y
errores transitorios (Retry-After o espera exponencial; 2 si se agota el tiempo de la llamada), un reintento si la respuesta no valida y caché por hash en
`datos/cache/auditor/`. Una llamada que falla del todo se anota en `consumo["errores"]` y lo que tenía que revisar
queda en Requiere revisión: la ejecución sigue. El `usage` de cada llamada va a `datos/costes/auditor.jsonl`.

No es de este agente (`reglas.py`, puesto 3): «se recomienda/debería», referencias rotas, IDs
duplicados y toda comparación de cifras con el STD (plazos, longitudes, versiones).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import random
import re
import threading
import time
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from src.agentes.comun import cargar_fixture
from src.config import DATOS
from src.esquemas import (Cita, Clausula, Documento, Hallazgo, Parametro, Requisito, TipoClausula, TipoHallazgo,
                          Veredicto)

log = logging.getLogger("auditor")

UMBRAL_CONFIANZA = 0.6
UMBRAL_TRAZABILIDAD = 0.8  # corregir la cláusula que declara el propio documento exige más seguridad
BONO_CITAS = 0.05  # si las dos citas se verifican literalmente en código (las reglas salen con 0,9)
TAM_LOTE = 10
MAX_PARALELO = 8  # llamadas a la vez por defecto; se cambia con la variable AUDITOR_CONCURRENCIA (ver `concurrencia`)
MAX_REINTENTOS = 5  # ante 429 y errores transitorios (5xx, 408, 409, conexión)
MAX_REINTENTOS_TIEMPO = 2  # ante tiempo agotado: cada intento cuesta hasta TIEMPO_MAX_LLAMADA
ESPERA_BASE = 1.0  # segundos: 1, 2, 4, 8, 16 (con variación aleatoria) si el servicio no manda Retry-After
ESPERA_MAX = 60.0
TIEMPO_MAX_LLAMADA = 120.0  # s; sin él el SDK espera hasta 600 s a una llamada colgada (visto el 26/11)
ESTADOS_TRANSITORIOS = {408, 409, 429, 500, 502, 503, 504}
ESFUERZO_RAZONAMIENTO = "low"  # se omite si el despliegue no lo acepta
RUTA_NORMATIVA = DATOS / "normativa.json"
RUTA_CACHE = DATOS / "cache" / "auditor"
RUTA_COSTES = DATOS / "costes" / "auditor.jsonl"  # una línea por llamada real con su `usage` (no se sube: datos/)
RE_PUNTO_ISIOR = re.compile(r"^IS\.I\.OR\.2\d\d$")
RE_PUNTO = re.compile(r"IS\.I\.OR\.2\d\d")


# ---------------------------------------------------------------- Prompts (ejemplos inventados)

PROMPT_SISTEMA = """Eres auditor de cumplimiento de seguridad de la información en aviación. Juzgas requisitos \
de documentos de una organización frente a la Part-IS de EASA (puntos IS.I.OR) y frente a su estándar \
corporativo STD-SEC-001. Jerarquía: Part-IS > STD-SEC-001 > documentos de la organización.

Para cada requisito del lote decide si su obligación CONTRADICE o DEBILITA lo que exige la Part-IS o el estándar \
(tipo "No cumple"). Solo señalas defectos claros, con evidencia literal; ante la duda, no lo señales.

Señala además como tipo "No verificable" el requisito cuya obligación entera se reduce a una cualidad sin criterio \
comprobable: no nombra un control, un objeto o un resultado concreto que se pueda inspeccionar o probar, solo un \
adjetivo o una intención («de la mejor manera posible», «con la máxima diligencia», «en todo momento», «óptimo»). \
NO es No verificable:
- un requisito que exige un control concreto aunque use un calificativo («una configuración de referencia \
documentada y verificada periódicamente», «la competencia adecuada a su función», «personal suficiente»: es la \
redacción de la propia Part-IS y se verifica con evidencias);
- un requisito con valores medibles, aunque sean laxos (eso lo compara el código con el estándar);
- un requisito redactado como recomendación («se recomienda», «debería»): lo revisa el código.
En "No verificable", `clausula` es el punto del tema del requisito y `cita_norma` un fragmento literal de ese punto.

Señala como tipo "Trazabilidad incorrecta" el requisito cuya cláusula declarada (la de su cola «Tipo: … · \
IS.I.OR.2xx · Verif.: …», que el lote indica como «cláusula declarada») NO corresponde a lo que exige: su obligación \
pertenece claramente a otro punto de la Part-IS y no encaja razonablemente en el declarado. Compara el contenido del \
requisito con el texto del punto declarado y con la guía de puntos de `clausula`. El apartado (y el punto que declara) \
y la etiqueta «Tipo:» son pistas del tema, no prueba: un requisito puede estar en un apartado de otro tema y declarar \
bien su punto. En "Trazabilidad incorrecta", `clausula` es el punto CORRECTO según el contenido (distinto del \
declarado), `cita_literal` un fragmento del requisito que muestra su tema y `cita_norma` un fragmento literal del \
punto correcto. NO es Trazabilidad incorrecta:
- un contenido que encaja razonablemente en el punto declarado, aunque también encaje en otro o el apartado sea de \
otro tema; si declara varios puntos, basta con que encaje en uno;
- un requisito con otro defecto (No cumple, No verificable): señala solo ese, con sus reglas (No verificable lleva \
la cláusula declarada).

Reglas:
- Un requisito más exigente que la norma o el estándar NO es defecto. Que un requisito no trate un tema tampoco: \
juzga lo que dice, no lo que le falta.
- Solo es defecto si el requisito PERMITE algo que la norma o el estándar prohíben, o DEJA DE EXIGIR algo que \
exigen. Admitir una alternativa «equivalente» aprobada, remitir a otro documento o dar más detalle no lo es.
- NO compares cifras con los valores de STD-SEC-001 (plazos, longitudes, periodos, versiones): eso lo calcula \
el código. Sí señala una obligación que contradiga lo que el texto de la Part-IS exige expresamente.
- Un requisito que fija lo mismo que el parámetro equivalente del estándar, o algo más estricto, NO es defecto, \
aunque lo redacte de otra forma o añada condiciones («y ante cambios significativos», «como mínimo»).
- Probar o verificar un cambio «tras cada cambio, antes de su puesta en servicio» equivale a probarlo antes de \
implantarlo: no es defecto. Solo lo es si se prueba o se evalúa DESPUÉS de implantarlo, o si se permite implantarlo \
sin probar.
- Juzga cada requisito por separado: que uno tenga un defecto no dice nada del siguiente. Si dos requisitos seguidos \
tienen defectos, señala los dos, cada uno con su ubicación; la `cita_literal` debe estar en el texto del requisito \
de esa `ubicacion`.
- NO señales la redacción como recomendación («se recomienda», «debería»), las referencias a otros IDs ni los \
IDs repetidos: lo revisa el código.
- `ubicacion`: copia exactamente la ubicación del requisito tal como aparece en el lote.
- `clausula`: un único punto IS.I.OR.2xx, el que fundamenta el defecto por su contenido (no por la cláusula \
que declara el apartado). Guía: medidas de protección (control de accesos, autenticación, criptografía, red, \
vulnerabilidades y parches, clasificación de la información, copias de seguridad) y tratamiento del riesgo, \
incluida la aceptación del riesgo residual → IS.I.OR.210; identificación y evaluación de riesgos → IS.I.OR.205; reporte interno → IS.I.OR.215; detección, respuesta y recuperación de \
incidentes → IS.I.OR.220; notificación a la autoridad → IS.I.OR.230; contratación de actividades a terceros → \
IS.I.OR.235; personal, competencia y formación → IS.I.OR.240; conservación de registros → IS.I.OR.245; cambios \
→ IS.I.OR.255; mejora continua y hallazgos de auditoría → IS.I.OR.260; sistema de gestión y gobierno → IS.I.OR.200.
- `justificacion`: una frase en español: qué dice el requisito y qué exige la norma.
- `cita_literal`: fragmento copiado letra a letra del texto del requisito.
- `cita_norma`: fragmento copiado letra a letra del texto de la Part-IS (en inglés) o del estándar.
- `confianza`: 0.9 si la contradicción es explícita; 0.6 si requiere interpretación.
- Si ningún requisito tiene defecto, devuelve `defectos` vacía.

Ejemplos (inventados):
1. «EJ-SEC-014 (§5.2)»: «Solo el equipo de seguridad podrá comunicar debilidades detectadas; el resto del personal \
no dispone de canal para hacerlo.» → No cumple, IS.I.OR.215: el esquema de reporte interno debe permitir que \
cualquier persona comunique eventos y debilidades.
2. «EJ-SEC-022 (§6.1)»: «Los permisos de red se revisarán cada trimestre.» con un estándar que pide revisarlos \
al menos una vez al año → más exigente: sin defecto.
3. «EJ-SEC-031 (§6.6)»: «La gestión de las copias de seguridad la realizará el proveedor de alojamiento.» → \
sin defecto: contratar una actividad está permitido; solo sería defecto si se dijera que la organización deja \
de ser responsable de ella.
4. «EJ-SEC-052 (§6.9)»: «El sistema garantizará una disponibilidad óptima en cualquier circunstancia.» → \
No verificable: no fija objetivo, medida ni método con que comprobarlo.
5. «EJ-SEC-053 (§6.9)»: «Los registros de auditoría se revisarán periódicamente por el responsable de seguridad.» → \
sin defecto como No verificable: nombra un control concreto y un responsable, y se comprueba con evidencias.
6. «EJ-SEC-061 (§6.4)», cláusula declarada IS.I.OR.260: «Las cuentas privilegiadas se revisarán cada seis meses y \
se retirarán las que no estén justificadas.» → Trazabilidad incorrecta, IS.I.OR.210: es una medida de control de \
accesos, no de mejora continua.
7. «EJ-SEC-066 (§6.9)», apartado que declara IS.I.OR.240, cláusula declarada IS.I.OR.245: «Las actas de los cursos \
de seguridad se conservarán durante seis años.» → sin defecto de trazabilidad: conservar registros es IS.I.OR.245, \
aunque el apartado trate de personal.
8. «EJ-SEC-072 (§6.3)»: «El inventario de soportes se revisará cada 4 meses y siempre que cambie la instalación.» \
con un estándar que pide revisarlo al menos cada 6 meses y ante cambios relevantes → sin defecto: mismo control y \
más estricto.
9. «EJ-SEC-081 (§6.10)»: «Cada modificación del firmware se ensayará en el banco de pruebas antes de cargarla en los \
equipos de vuelo.» → sin defecto: la prueba es previa a la implantación. En cambio, «la modificación se cargará y \
después se comprobará su efecto» sí lo sería (IS.I.OR.255).
"""

PROMPT_COBERTURA = """Eres auditor de cumplimiento de seguridad de la información en aviación. Recibes TODOS los \
requisitos de un documento, agrupados por apartado, y los puntos de la Part-IS (IS.I.OR) que cada apartado declara \
desarrollar. Tu tarea: encontrar obligaciones de esos puntos declarados que NINGÚN requisito del documento cubre \
(tipo "Cobertura faltante").

Reglas:
- Primero lee el ALCANCE DECLARADO del documento (título y apartado de objeto o alcance): solo son exigibles las \
obligaciones de los puntos declarados que caen dentro de ese alcance. Un documento de un solo tema (una política o un \
procedimiento de un control concreto, un anexo sobre un tipo de relación, un manual que remite el detalle a otros \
documentos) no tiene que cubrir los demás temas de un punto ni de la Part-IS. Una especificación de un sistema \
sí debe cubrir lo que los puntos declarados exigen al sistema y a su operación (protección, detección, respuesta, \
recuperación, notificación de incidentes, tratamiento de riesgos…), pero no las obligaciones que solo puede cumplir la \
organización en su conjunto ante la autoridad o ante otras organizaciones (cooperar en investigaciones ajenas, actuar \
sobre hallazgos o medidas de la autoridad, derechos del personal sobre sus registros).
- Solo cuenta que falte una fase ENTERA del propio tema del documento (en incidentes: detectar, responder, recuperar, \
notificar; en riesgos: identificar, evaluar, tratar; en cambios: evaluar, aprobar, probar). Las obligaciones \
accesorias del texto del punto (comunicar resultados, establecer una política general, cooperar con otros, facilitar \
el acceso a los registros, documentar o archivar) NO son cobertura faltante.
- Parte de los puntos que el documento declara desarrollar y de las fases de su tema. Busca obligaciones sustantivas \
y enteras, por ejemplo: la recuperación tras un incidente (además de detección y respuesta), la notificación a la \
autoridad competente (además del reporte interno), la definición de medidas de tratamiento de los riesgos \
evaluados (además de su evaluación).
- Que falte un detalle, un plazo o un matiz NO es cobertura faltante. Tampoco lo es una obligación que otro \
requisito cubre con otras palabras, ni una que el título o la introducción del apartado mencionan: cuenta lo que \
exigen los requisitos.
- Solo si es claro: lee todos los requisitos antes de afirmar que algo falta. Ante la duda, no lo señales.
- Como mucho una entrada por apartado: la fase ausente más clara. Si no falta nada, devuelve `faltantes` vacía.
- `clausula`: el punto IS.I.OR.2xx de la obligación que FALTA, no el general del apartado ni del documento, aunque el \
documento no declare ese punto: medidas de tratamiento de los riesgos → IS.I.OR.210; detección, respuesta o \
recuperación de incidentes → IS.I.OR.220; reporte interno → IS.I.OR.215; notificación a la autoridad competente → \
IS.I.OR.230; evaluación o aprobación de cambios → IS.I.OR.255; identificación o evaluación de riesgos → IS.I.OR.205.
- `apartado`: el apartado del documento donde debería estar («§6.6»), tal como aparece en la lista.
- `justificacion`: una frase en español: qué cubre el documento y qué obligación falta.
- `cita_norma`: fragmento copiado letra a letra del texto (en inglés) del punto IS.I.OR con la obligación ausente.
- `confianza`: 0.9 si ningún requisito trata nada parecido; 0.6 si alguno lo roza.

Ejemplo (inventado): un documento cuyo apartado «§4.3» declara IS.I.OR.215 y cuyos requisitos solo regulan quién \
analiza los eventos notificados, sin dar a nadie un canal para notificarlos → faltante: el canal de reporte \
interno para todo el personal, IS.I.OR.215, apartado «§4.3».
Ejemplo (inventado): una «Política de uso de soportes extraíbles», cuyo alcance son los soportes de la organización y \
que declara IS.I.OR.210 → no le falta el cifrado de las comunicaciones ni la gestión de parches: son otros temas de \
IS.I.OR.210, fuera de su alcance.

## Part-IS (IS.I.OR)

{normas}
"""

PROMPT_CONTRADICCIONES = """Eres auditor de documentación de seguridad de la información en aviación. Recibes \
TODOS los requisitos de un documento. Busca pares de requisitos que se contradigan entre sí: los dos no pueden \
cumplirse a la vez (uno obliga y otro prohíbe, o fijan cosas incompatibles sobre el mismo objeto).

Reglas:
- Solo contradicciones claras entre dos requisitos concretos. Que uno sea más detallado o más estricto que \
otro sobre cosas distintas NO es contradicción. Ante la duda, no lo señales.
- Las diferencias de cifras entre dos requisitos sí cuentan si se refieren exactamente al mismo objeto.
- `ubicacion`: «<ubicación A> ↔ <ubicación B>», copiando las dos ubicaciones tal como aparecen en la lista.
- `tipo`: "Inconsistencia".
- `clausula`: un único punto IS.I.OR.2xx según el tema de los dos requisitos (lista de puntos abajo).
- `justificacion`: una frase en español con lo que dice cada uno.
- `cita_literal`: fragmento literal del primer requisito; `cita_norma`: fragmento literal del segundo requisito.
- `confianza`: 0.9 si es una contradicción directa; 0.6 si requiere interpretación.
- Si no hay contradicciones, devuelve `defectos` vacía. Cada par, una sola vez.

Ejemplo (inventado):
«EJ-SEC-008 (§6.2)»: «Los soportes extraíbles están prohibidos en las estaciones de operación.» y \
«EJ-SEC-047 (§6.11)»: «Las actualizaciones de las estaciones de operación se cargarán desde memorias USB.» → \
ubicacion «EJ-SEC-008 (§6.2) ↔ EJ-SEC-047 (§6.11)», Inconsistencia, IS.I.OR.210.

Puntos de la Part-IS:
{puntos}
"""

PROMPT_PARES_CERCANOS = """Estos son PARES de requisitos del mismo documento que tratan del mismo objeto aunque estén en \
apartados distintos. Para cada par, decide si se contradicen (uno permite o exime de lo que el otro exige o prohíbe, o \
fijan cosas incompatibles sobre el mismo objeto). También se contradicen si uno permite omitir un control (borrado, \
aprobación, cifrado, revisión, prueba) que el otro exige para el mismo objeto, aunque cada uno hable de un momento o una \
situación distinta: ambos no pueden cumplirse. Si no se contradicen, no lo señales.
Ejemplo (inventado): «Las tarjetas de acceso devueltas podrán entregarse a otro empleado sin desactivarlas.» y «Las \
tarjetas de acceso se desactivarán en cuanto dejen de usarse.» → se contradicen: el primero permite omitir la \
desactivación que exige el segundo."""

PROMPT_LOTE = """Documento: {documento}
Tipo de documento: {tipo}

Requisitos del lote:
{requisitos}
"""


# ---------------------------------------------------------------- Salida estructurada del LLM


class DefectoLLM(BaseModel):
    """Un defecto tal y como lo devuelve el LLM; se convierte a `Hallazgo` en código."""

    ubicacion: str = Field(description="Ubicación del requisito; en contradicciones 'A (§x) ↔ B (§y)'")
    tipo: Literal["No cumple", "Inconsistencia", "Cobertura faltante", "Trazabilidad incorrecta", "No verificable"]
    clausula: str = Field(description="Un único punto 'IS.I.OR.2xx' que fundamenta el defecto")
    justificacion: str = Field(description="Una frase con la evidencia: qué dice el requisito y qué exige la norma")
    cita_literal: str = Field(description="Fragmento copiado literalmente del requisito")
    cita_norma: str = Field(description="Fragmento copiado literalmente de la Part-IS o de STD-SEC-001 (o del 2.º requisito)")
    confianza: float = Field(description="0 a 1")


class RespuestaLote(BaseModel):
    defectos: list[DefectoLLM] = Field(description="Vacía si no hay defectos")


class FaltanteLLM(BaseModel):
    """Una obligación de un punto declarado que ningún requisito del documento cubre."""

    obligacion: str = Field(description="La obligación ausente, en pocas palabras")
    clausula: str = Field(description="Punto 'IS.I.OR.2xx' al que pertenece")
    apartado: str = Field(description="Apartado del documento donde debería estar, p. ej. '§6.6'")
    justificacion: str = Field(description="Una frase: qué cubre el documento y qué falta")
    cita_norma: str = Field(description="Fragmento literal del punto IS.I.OR con la obligación ausente")
    confianza: float = Field(description="0 a 1")


class RespuestaCobertura(BaseModel):
    faltantes: list[FaltanteLLM] = Field(description="Vacía si no falta nada")


# ---------------------------------------------------------------- Normativa


@lru_cache
def _normas_isior(ruta: str) -> tuple[Clausula, ...]:
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    clausulas = [Clausula.model_validate(c) for c in datos]
    normas = [c for c in clausulas if c.tipo == TipoClausula.NORMA and RE_PUNTO_ISIOR.match(c.id)]
    return tuple(sorted(normas, key=lambda c: c.id))


def normas_isior(ruta: str | Path = RUTA_NORMATIVA) -> list[Clausula]:
    """Los puntos IS.I.OR.200-260 (tipo norma) de `datos/normativa.json`, ordenados por ID.

    Es el marco con el que se juzga cada requisito: va entero en el prompt (unos 7 000 tokens).
    Lo genera `python -m src.normativa.cargar datos/part-is.xml` (puesto 1).
    """
    ruta = Path(ruta)
    if not ruta.exists():
        raise FileNotFoundError(f"No está {ruta}: ejecuta `python -m src.normativa.cargar datos/part-is.xml`")
    return list(_normas_isior(str(ruta.resolve())))


# ---------------------------------------------------------------- Llamada al LLM

_OPCIONES_RECHAZADAS: set[str] = set()  # opciones que el despliegue no acepta (se descubren en la 1.ª llamada)
consumo: dict = {}  # uso de la última `auditar()`: llamadas, caché, tokens, segundos, 429, reintentos, errores
_CANDADO = threading.Lock()  # `consumo` y el registro de costes se tocan desde varios hilos
_EJECUCION = {"id": ""}  # identifica las líneas de una misma `auditar()` en el registro de costes


def _reiniciar_consumo() -> None:
    with _CANDADO:
        consumo.clear()
        consumo.update(llamadas=0, cache=0, entrada=0, entrada_cacheada=0, salida=0, razonamiento=0, segundos=0.0,
                       n429=0, reintentos=0, embeddings=0, errores=[])
        _EJECUCION["id"] = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"


_reiniciar_consumo()


def _sumar(**valores) -> None:
    with _CANDADO:
        for k, v in valores.items():
            consumo[k] = consumo.get(k, 0) + v


def concurrencia() -> int:
    """Llamadas a la vez: variable AUDITOR_CONCURRENCIA (entero ≥ 1); si falta o no vale, `MAX_PARALELO`."""
    valor = os.getenv("AUDITOR_CONCURRENCIA", "").strip()
    if not valor:
        return MAX_PARALELO
    try:
        return max(1, int(valor))
    except ValueError:
        log.warning("auditor: AUDITOR_CONCURRENCIA=%r no es un entero; se usa %d", valor, MAX_PARALELO)
        return MAX_PARALELO


class FalloTransitorio(RuntimeError):
    """El servicio sigue con 429 o errores transitorios tras `MAX_REINTENTOS` reintentos."""


def _estado_transitorio(e: Exception) -> int | None:
    """Código HTTP si el error merece reintento (0 si es de red o tiempo agotado, sin código); None si no."""
    import openai

    if isinstance(e, (openai.APITimeoutError, openai.APIConnectionError)):
        return 0
    estado = getattr(e, "status_code", None)
    return estado if estado in ESTADOS_TRANSITORIOS else None


def _espera(e: Exception, reintento: int) -> float:
    """Segundos antes del reintento n.º `reintento` (0, 1…): el Retry-After del servicio si lo manda; si no, espera
    exponencial con variación aleatoria (para que los hilos no vuelvan todos a la vez)."""
    cabeceras = getattr(getattr(e, "response", None), "headers", None) or {}
    for nombre, escala in (("retry-after-ms", 1000.0), ("retry-after", 1.0)):
        try:
            return min(max(float(cabeceras.get(nombre)) / escala, 0.0), ESPERA_MAX)
        except (TypeError, ValueError):  # falta o es una fecha HTTP: se prueba la siguiente
            continue
    return min(ESPERA_BASE * 2 ** reintento, ESPERA_MAX) * random.uniform(0.5, 1.0)


def _registrar_coste(modelo: str, esquema: type[BaseModel], uso: dict) -> None:
    """Una línea por llamada real en `RUTA_COSTES`. Si no se puede escribir, se avisa y se sigue."""
    linea = {"fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ejecucion": _EJECUCION["id"],
             "modelo": modelo, "esquema": esquema.__name__, "prompt_tokens": uso["entrada"],
             "cached_tokens": uso["entrada_cacheada"], "completion_tokens": uso["salida"],
             "reasoning_tokens": uso["razonamiento"], "segundos": uso["segundos"], "reintentos": uso["reintentos"],
             "n429": uso["n429"]}
    try:
        with _CANDADO:
            RUTA_COSTES.parent.mkdir(parents=True, exist_ok=True)
            with open(RUTA_COSTES, "a", encoding="utf-8") as f:
                f.write(json.dumps(linea, ensure_ascii=False) + "\n")
    except OSError as e:
        log.warning("auditor: no se puede escribir el registro de costes (%s)", e)


def llamar_llm(mensajes: list[dict], esquema: type[BaseModel]) -> tuple[BaseModel, dict]:
    """Una llamada con salida estructurada validada por `esquema`. Devuelve (objeto, uso).

    Pide temperatura 0 y `ESFUERZO_RAZONAMIENTO`; si el despliegue rechaza alguna, la omite desde entonces
    (los modelos de razonamiento no aceptan temperature). Ante 429 y errores transitorios reintenta hasta
    `MAX_REINTENTOS` veces (Retry-After o espera exponencial); los reintentos del SDK se apagan para poder contarlos
    y una llamada que pasa de `TIEMPO_MAX_LLAMADA` cuenta como transitoria, con `MAX_REINTENTOS_TIEMPO` reintentos.
    Después, `FalloTransitorio`. `uso` = entrada, entrada_cacheada, salida, razonamiento, segundos, reintentos, n429;
    se apunta en `RUTA_COSTES`.
    """
    import openai

    from src.config import cliente_llm, despliegue

    cliente, modelo = cliente_llm(), despliegue("chat")
    if hasattr(cliente, "with_options"):
        cliente = cliente.with_options(max_retries=0, timeout=TIEMPO_MAX_LLAMADA)
    opciones = {"temperature": 0, "reasoning_effort": ESFUERZO_RAZONAMIENTO}
    reintentos = n429 = agotadas = 0  # agotadas: intentos que pasan de TIEMPO_MAX_LLAMADA
    t0 = time.perf_counter()
    while True:
        extra = {k: v for k, v in opciones.items() if k not in _OPCIONES_RECHAZADAS}
        try:
            resp = cliente.chat.completions.parse(model=modelo, messages=mensajes, response_format=esquema, **extra)
            break
        except Exception as e:  # noqa: BLE001 - errores del SDK: transitorio, opción rechazada o definitivo
            estado = _estado_transitorio(e)
            if estado is None:
                rechazada = next((k for k in extra if k in str(e)), None)
                if rechazada is None:
                    raise
                _OPCIONES_RECHAZADAS.add(rechazada)
                log.info("auditor: el despliegue %s no acepta %s; se omite", modelo, rechazada)
                continue
            if estado == 429:
                n429 += 1
                _sumar(n429=1)
            colgada = isinstance(e, openai.APITimeoutError)
            agotadas = agotadas + 1 if colgada else agotadas
            if reintentos >= MAX_REINTENTOS or agotadas > MAX_REINTENTOS_TIEMPO:
                raise FalloTransitorio(f"{type(e).__name__} ({estado or 'red'}) tras {reintentos} reintentos: "
                                       f"{str(e)[:150]}") from e
            espera = _espera(e, reintentos)
            reintentos += 1
            _sumar(reintentos=1)
            log.info("auditor: %s (%s), reintento %d/%d en %.1f s", type(e).__name__, estado or "red", reintentos,
                     MAX_REINTENTOS, espera)
            time.sleep(espera)
    msg = resp.choices[0].message
    if msg.parsed is None:
        raise ValueError(f"Respuesta sin objeto válido (refusal={msg.refusal!r})")
    u = resp.usage
    detalle = getattr(u, "completion_tokens_details", None)
    entrada = getattr(u, "prompt_tokens_details", None)
    uso = {
        "entrada": u.prompt_tokens, "salida": u.completion_tokens,
        "razonamiento": getattr(detalle, "reasoning_tokens", 0) or 0,
        "entrada_cacheada": getattr(entrada, "cached_tokens", 0) or 0,
        "segundos": round(time.perf_counter() - t0, 1), "reintentos": reintentos, "n429": n429,
    }
    _registrar_coste(modelo, esquema, uso)
    return msg.parsed, uso


def _llamar_con_cache(mensajes: list[dict], esquema: type[BaseModel], cache: Path | None) -> BaseModel | None:
    """`llamar_llm` con caché por hash y un reintento si la respuesta no vale. None si falla del todo (queda en
    `consumo['errores']`); tras un `FalloTransitorio` no se insiste: `llamar_llm` ya ha reintentado."""
    clave = hashlib.sha256(json.dumps([esquema.__name__, ESFUERZO_RAZONAMIENTO, mensajes],
                                      ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    ruta = cache / f"{clave}.json" if cache else None
    if ruta and ruta.exists():
        _sumar(cache=1)
        return esquema.model_validate_json(ruta.read_text(encoding="utf-8"))
    for intento in (1, 2):
        try:
            obj, uso = llamar_llm(mensajes, esquema)
            obj = esquema.model_validate(obj.model_dump())
        except Exception as e:  # noqa: BLE001 - un lote que falla no para la auditoría
            log.warning("auditor: intento %d fallido: %s", intento, str(e)[:200])
            if intento == 2 or isinstance(e, FalloTransitorio):
                with _CANDADO:
                    consumo["errores"].append(str(e)[:300])
                return None
            continue
        _sumar(llamadas=1, **{k: uso.get(k, 0) for k in ("entrada", "entrada_cacheada", "salida", "razonamiento",
                                                          "segundos")})
        if ruta:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_text(obj.model_dump_json(), encoding="utf-8")
        return obj
    return None


# ---------------------------------------------------------------- Construcción de los prompts


def _ubicacion(r: Requisito) -> str:
    return r.ubicacion or r.id


def _texto_normas(normas: list[Clausula]) -> str:
    return "\n\n".join(f"### {c.id} — {c.titulo}\n{c.texto}" for c in normas)


def _texto_parametros(parametros: list[Parametro]) -> str:
    return "\n".join(f"- [{p.fuente}] {p.texto}" for p in parametros) or "(no disponibles)"


def mensaje_sistema(normas: list[Clausula], parametros: list[Parametro], estandar: list[Clausula] | None = None) -> str:
    """Prefijo fijo de cada llamada. El estándar va por apartados si llegan (`estandar`: texto completo, con las filas
    no numéricas); si no, la lista de `parametros`."""
    std = _texto_normas(estandar) if estandar else _texto_parametros(parametros)
    return (f"{PROMPT_SISTEMA}\n## Part-IS (IS.I.OR)\n\n{_texto_normas(normas)}\n\n"
            f"## STD-SEC-001 (estándar corporativo vigente)\n\n{std}\n")


def _normalizar(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip(" .,;:«»\"").lower()


def _cita_estandar(cita: str, parametros: list[Parametro], estandar: list[Clausula]) -> tuple[str, TipoClausula] | None:
    """(id, tipo) del apartado del estándar o del parámetro que contiene literalmente la cita; None si no está."""
    literal = _normalizar(cita)
    if not literal:
        return None
    for c in estandar:
        if literal in _normalizar(c.texto):
            return c.id, TipoClausula.ESTANDAR
    for p in parametros:
        if literal in _normalizar(p.texto):
            return p.fuente, TipoClausula.ESTANDAR
    return None


def _tipo_documento(codigo: str, documentos: dict[str, Documento]) -> str:
    d = documentos.get(codigo)
    if d is None:
        return "desconocido"
    return " · ".join(x for x in (d.titulo, f"nivel {d.nivel}", d.familia) if x)


def _texto_requisito(r: Requisito, apartados: dict[str, str] | None = None) -> str:
    """Línea del requisito en el lote. `apartados` ({sección: cláusula que declara el apartado}) añade la del apartado
    como pista para Trazabilidad incorrecta; sin él (contradicciones) la línea queda como antes."""
    apartado = f" | apartado: {r.seccion}" if r.seccion else ""
    if apartados and r.seccion in apartados:
        apartado += f" (el apartado declara {apartados[r.seccion]})"
    declarada = f" | cláusula declarada: {r.clausula_declarada}" if r.clausula_declarada else ""
    return f"- «{_ubicacion(r)}»{apartado}{declarada}\n  {r.texto}"


def _declaradas_apartados(rs: list[Requisito]) -> dict[str, str]:
    """{sección: cláusula declarada} de las unidades de apartado sueltas ('§6.8') del documento."""
    return {r.seccion: r.clausula_declarada for r in rs if _es_apartado(r) and r.seccion and r.clausula_declarada}


# ---------------------------------------------------------------- DefectoLLM → Hallazgo


def _requisitos_citados(ubicacion: str, candidatos: list[Requisito]) -> list[Requisito]:
    """Requisitos del lote que nombra la ubicación del LLM, en el orden en que aparecen."""
    encontrados = []
    for r in candidatos:
        m = re.search(rf"(?<![\w-]){re.escape(r.id)}(?![\w-])", ubicacion)
        if m:
            encontrados.append((m.start(), r))
    return [r for _, r in sorted(encontrados, key=lambda x: x[0])]


def _literal_en(cita: str, textos: list[str]) -> bool:
    literal = _normalizar(cita)
    return bool(literal) and any(literal in _normalizar(t) for t in textos)


# Cifra con unidad en un texto: «9 meses», «24 h», «14 caracteres», «80 %». Valores en una unidad común por dimensión.
RE_CIFRA = re.compile(r"(\d+(?:[.,]\d+)?)\s*(minutos?|min\b|horas?|h\b|d[íi]as?|semanas?|meses|mes\b|a[ñn]os?|"
                      r"caracteres|%)", re.IGNORECASE)
_UNIDAD_TEXTO = {"min": ("tiempo", 1 / 60), "hor": ("tiempo", 1), "h": ("tiempo", 1), "dí": ("tiempo", 24),
                 "di": ("tiempo", 24), "sem": ("tiempo", 168), "mes": ("tiempo", 730), "añ": ("tiempo", 8760),
                 "an": ("tiempo", 8760), "car": ("caracteres", 1), "%": ("porcentaje", 1)}
_UNIDAD_PARAMETRO = {"minutos": ("tiempo", 1 / 60), "horas": ("tiempo", 1), "dias": ("tiempo", 24),
                     "meses": ("tiempo", 730), "anios": ("tiempo", 8760), "caracteres": ("caracteres", 1),
                     "porcentaje": ("porcentaje", 1)}


def _cifras(texto: str) -> list[tuple[str, float]]:
    """(dimensión, valor en la unidad común) de cada cifra con unidad del texto."""
    out = []
    for numero, unidad in RE_CIFRA.findall(texto):
        u = unidad.lower()
        clave = next((k for k in sorted(_UNIDAD_TEXTO, key=len, reverse=True) if u.startswith(k)), None)
        if clave:
            dimension, factor = _UNIDAD_TEXTO[clave]
            out.append((dimension, float(numero.replace(",", ".")) * factor))
    return out


def _igual_o_mas_estricto(texto: str, cita: str, parametros: list[Parametro]) -> Parametro | None:
    """El parámetro del estándar que cita el defecto, si el requisito fija lo mismo o algo más estricto: entonces no
    es defecto (un documento más exigente que el estándar no incumple).

    Concepto: la cita lleva una cifra (la objeción es numérica) y cae en el parámetro: si el parámetro tiene varios
    aspectos separados por «;» («previa al acceso; renovación cada 12 meses»), dentro de un solo aspecto con cifra;
    si tiene uno, vale también la cita que contiene el texto entero. Número: todas las cifras del requisito de la misma
    dimensión cumplen su `comparacion` (max: ≤; min: ≥). Si algún candidato no se cumple, o el requisito no trae cifras
    de esa dimensión, no se descarta nada.
    """
    literal = _normalizar(cita)
    if not literal or not _cifras(cita):
        return None

    def casa(p: Parametro) -> bool:
        etiqueta, _, valor = p.texto.partition(":")
        aspectos = [a for a in valor.split(";") if a.strip()] or [valor]
        if len(aspectos) == 1:
            return literal in _normalizar(p.texto) or _normalizar(p.texto) in literal
        return any(_cifras(a) and literal in _normalizar(f"{etiqueta}: {a.strip()}") for a in aspectos)

    candidatos = [p for p in parametros if p.unidad in _UNIDAD_PARAMETRO and p.comparacion in ("max", "min") and casa(p)]
    cifras = _cifras(texto)
    if not candidatos or not cifras:
        return None
    for p in candidatos:
        dimension, factor = _UNIDAD_PARAMETRO[p.unidad]
        valores = [v for d, v in cifras if d == dimension]
        limite = p.valor * factor
        if not valores or not all(v <= limite + 1e-9 if p.comparacion == "max" else v >= limite - 1e-9
                                  for v in valores):
            return None
    return candidatos[0]


def _a_hallazgo(d: DefectoLLM, documento: str, candidatos: list[Requisito], parametros: list[Parametro],
                puntos: set[str], par: bool, estandar: list[Clausula] | None = None,
                normas: list[Clausula] | None = None, apartados: dict[str, str] | None = None) -> Hallazgo | None:
    citados = _requisitos_citados(d.ubicacion, candidatos)
    if par:
        citados = citados[:2]
        if len(citados) != 2:
            log.info("auditor: contradicción descartada, no nombra dos requisitos: %s", d.ubicacion)
            return None
    elif not citados:
        log.info("auditor: defecto descartado, ubicación fuera del lote: %s", d.ubicacion)
        return None
    else:
        citados = citados[:1]
        if not _literal_en(d.cita_literal, [citados[0].texto]):
            # La cita está en otro requisito del lote (p. ej. el vecino): el defecto es de ese, no del nombrado. Solo si
            # está en exactamente uno; si está en varios, no se sabe cuál y se deja la ubicación del LLM.
            con_cita = [r for r in candidatos if _literal_en(d.cita_literal, [r.texto])]
            if len(con_cita) == 1:
                log.info("auditor: ubicación %s → %s (allí está la cita)", d.ubicacion, _ubicacion(con_cita[0]))
                citados = con_cita
    if d.tipo == TipoHallazgo.NO_CUMPLE.value and not par and (p := _igual_o_mas_estricto(citados[0].texto,
                                                                                           d.cita_norma, parametros)):
        log.info("auditor: No cumple descartado en %s: igual o más estricto que «%s»", d.ubicacion, p.texto)
        return None
    ubicacion = " ↔ ".join(_ubicacion(r) for r in citados)
    m = RE_PUNTO.search(d.clausula.replace(" ", ""))
    clausula = m.group(0) if m and m.group(0) in puntos else None
    traza = [f"auditor: {d.tipo} propuesto por el LLM (confianza {d.confianza:.2f})"]
    primero = citados[0]
    declaradas = [p for p in RE_PUNTO.findall(primero.clausula_declarada or "") if p in puntos]
    declarada = declaradas[0] if declaradas else None
    if d.tipo == TipoHallazgo.TRAZABILIDAD.value:
        # Solo hay defecto si el requisito declara un punto y el que propone el LLM por su contenido es otro.
        # Si declara lo mismo que su apartado y lo propuesto no es de ese apartado, el LLM discute el tema de todo el
        # apartado, no una cola mal puesta: el documento lo clasifica así de forma coherente.
        del_apartado = set(RE_PUNTO.findall((apartados or {}).get(primero.seccion or "", "")))
        coherente = bool(del_apartado) and set(declaradas) <= del_apartado and clausula not in del_apartado
        if par or not declaradas or clausula is None or clausula in declaradas or coherente:
            log.info("auditor: trazabilidad descartada en %s: declara %s (apartado %s), propone %s", d.ubicacion,
                     primero.clausula_declarada, " / ".join(sorted(del_apartado)) or "—", d.clausula)
            return None
        traza.append(f"auditor: declara {' / '.join(declaradas)}; por su contenido corresponde {clausula}")
    if d.tipo == TipoHallazgo.NO_VERIFICABLE.value and declarada and declarada != clausula:
        # No verificable no discute el tema del requisito (eso sería Trazabilidad incorrecta): va con la cláusula que
        # el propio requisito declara.
        traza.append(f"auditor: No verificable con la cláusula declarada {declarada} (el LLM proponía {d.clausula})")
        clausula = declarada
    citas = [Cita(clausula_id=f"{documento} {primero.id}", texto_literal=d.cita_literal, tipo=TipoClausula.DOCUMENTO)]
    if par:
        citas.append(Cita(clausula_id=f"{documento} {citados[1].id}", texto_literal=d.cita_norma,
                          tipo=TipoClausula.DOCUMENTO))
    else:
        std = _cita_estandar(d.cita_norma, parametros, estandar or [])
        clausula_id, tipo = std or (clausula or d.clausula, TipoClausula.NORMA)
        citas.append(Cita(clausula_id=clausula_id, texto_literal=d.cita_norma, tipo=tipo))
    confianza = min(max(d.confianza, 0.0), 1.0)
    # Evidencia comprobada en código → +BONO_CITAS: un hallazgo explícito (0,9) y verificado supera a las reglas (0,9)
    # cuando señalan lo mismo; uno interpretativo (0,6) sigue por debajo y, si choca con una regla, gana la regla.
    fuentes_2 = [citados[1].texto] if par else [c.texto for c in (normas or []) + (estandar or [])] + [p.texto for p in parametros]
    if _literal_en(d.cita_literal, [primero.texto]) and _literal_en(d.cita_norma, fuentes_2):
        confianza = round(min(confianza + BONO_CITAS, 1.0), 2)
        traza.append(f"auditor: las dos citas son literales → confianza {confianza:.2f}")
    veredicto = Veredicto.NO_CUMPLE
    if clausula is None:
        veredicto = Veredicto.REVISAR
        traza.append(f"auditor: cláusula «{d.clausula}» no es un punto IS.I.OR.200-260 → Requiere revisión")
    elif confianza < (umbral := UMBRAL_TRAZABILIDAD if d.tipo == TipoHallazgo.TRAZABILIDAD.value else UMBRAL_CONFIANZA):
        veredicto = Veredicto.REVISAR
        traza.append(f"auditor: confianza {confianza:.2f} < {umbral} → Requiere revisión")
    return Hallazgo(
        id="A-000", tipo=d.tipo, requisito_ids=[r.id for r in citados], veredicto=veredicto,
        justificacion=d.justificacion, citas=citas, confianza=confianza, documento=documento,
        ubicacion=ubicacion, clausula=clausula or "—", canal="prosa", origen="auditor",
        texto_resaltado=d.cita_literal, traza=traza,
    )


# ---------------------------------------------------------------- Auditoría


def un_defecto_por_requisito(hallazgos: list[Hallazgo]) -> list[Hallazgo]:
    """Si dos hallazgos comparten requisito (p. ej. 'A' suelto y el par 'A ↔ B'), queda uno. Trazabilidad incorrecta
    cede ante cualquier otro defecto del requisito (el de contenido es el que importa y su cláusula ya es la del
    contenido); entre los demás, el de más confianza y, a igualdad, el par. Un mismo defecto en dos filas cuenta como
    falso positivo. Conserva el orden original."""
    def prioridad(x: tuple[int, Hallazgo]):
        n, h = x
        return h.tipo == TipoHallazgo.TRAZABILIDAD, -h.confianza, -len(h.requisito_ids), n

    orden = sorted(enumerate(hallazgos), key=prioridad)
    usados: set[tuple[str | None, str]] = set()
    elegidos = []
    for n, h in orden:
        ids = {(h.documento, i) for i in h.requisito_ids}
        if ids & usados:
            log.info("auditor: %s descartado, su requisito ya tiene otro defecto", h.ubicacion)
            continue
        usados |= ids
        elegidos.append((n, h))
    return [h for _, h in sorted(elegidos, key=lambda x: x[0])]


def _es_apartado(r: Requisito) -> bool:
    """Unidad de prosa sin ID propio: el extractor la nombra por su apartado ('§1.1', 'Capítulo 6')."""
    return r.id.startswith("§") or r.id.lower().startswith("cap")


def _lotes(requisitos: list[Requisito]) -> dict[str, list[list[Requisito]]]:
    """Prosa por documento en lotes de `TAM_LOTE`. Si el documento tiene requisitos con ID, solo se juzgan esos: sus
    apartados sueltos (introducción, definiciones…) son contexto, no obligaciones, y emparejarlos da contradicciones
    falsas. Los documentos sin IDs se juzgan por apartado."""
    por_doc = _prosa_por_doc(requisitos)
    for doc, rs in por_doc.items():
        con_id = [r for r in rs if not _es_apartado(r)]
        por_doc[doc] = con_id or rs
    return {doc: [rs[i:i + TAM_LOTE] for i in range(0, len(rs), TAM_LOTE)] for doc, rs in por_doc.items()}


def _prosa_por_doc(requisitos: list[Requisito]) -> dict[str, list[Requisito]]:
    """Toda la prosa (requisitos con ID y apartados) por documento; figuras, tablas y registros fuera."""
    por_doc: dict[str, list[Requisito]] = defaultdict(list)
    for r in requisitos:
        if r.canal == "prosa":
            por_doc[r.documento or "SIN-DOCUMENTO"].append(r)
    return dict(por_doc)


def _num_apartado(texto: str) -> str | None:
    m = re.search(r"\d+(?:\.\d+)*", texto or "")
    return m.group(0) if m else None


def _puntos_declarados(rs: list[Requisito]) -> set[str]:
    return {p for r in rs for p in RE_PUNTO.findall(r.clausula_declarada or "")}


RE_ALCANCE = re.compile(r"\b(objeto|alcance|[áa]mbito|prop[óo]sito|finalidad)\b", re.IGNORECASE)
MAX_ALCANCE = 800  # caracteres del apartado de alcance que van al prompt


def alcance_declarado(rs: list[Requisito]) -> str:
    """Texto de los apartados de objeto o alcance del documento (por el título de su sección), recortado. Vacío si no
    hay: el prompt usa entonces el título del documento (va en «Tipo de documento»)."""
    texto = re.sub(r"\s+", " ", " ".join(r.texto for r in rs if RE_ALCANCE.search(r.seccion or ""))).strip()
    return texto[:MAX_ALCANCE] + ("…" if len(texto) > MAX_ALCANCE else "")


def mensaje_cobertura(doc: str, tipo: str, rs: list[Requisito]) -> str | None:
    """Requisitos del documento agrupados por apartado, con los puntos que declara cada apartado. None si el
    documento no declara ningún punto IS.I.OR (no hay contra qué medir su cobertura) o tiene menos de 2 unidades."""
    if len(rs) < 2 or not _puntos_declarados(rs):
        return None
    apartados = {r.seccion: r for r in rs if _es_apartado(r) and r.seccion}
    con_id = [r for r in rs if not _es_apartado(r)]
    bloques: dict[str, list[str]] = defaultdict(list)
    for r in con_id or rs:
        bloques[_num_apartado(r.seccion or r.ubicacion or "") or "?"].append(f"- {_ubicacion(r)}: {r.texto}")
    lineas = []
    for num, items in bloques.items():
        cab = apartados.get(num)
        declara = (cab.clausula_declarada if cab and cab.clausula_declarada else
                   " / ".join(sorted({p for r in con_id if _num_apartado(r.seccion or "") == num
                                      for p in RE_PUNTO.findall(r.clausula_declarada or "")})))
        lineas.append(f"### §{num}" + (f" (declara {declara})" if declara else "") + "\n" + "\n".join(items))
    alcance = alcance_declarado(rs) or "(sin apartado de objeto o alcance: usa el título)"
    return (f"Documento: {doc}\nTipo de documento: {tipo}\nAlcance declarado: {alcance}\n\nRequisitos por apartado:\n\n"
            + "\n\n".join(lineas) + "\n")


def _a_hallazgo_cobertura(f: FaltanteLLM, documento: str, rs: list[Requisito], puntos: set[str]) -> Hallazgo | None:
    """Ubicación con el formato de la clave: 'Capítulo N (documento completo)' si el documento tiene requisitos con ID
    (N = su capítulo); si está organizado por apartados, el '§N' que indica el LLM, si existe en el documento."""
    m = RE_PUNTO.search(f.clausula.replace(" ", ""))
    clausula = m.group(0) if m else None
    # La cláusula es la de lo que falta: puede no estar declarada (si falta la notificación, suele faltar su punto)
    if clausula not in puntos:
        log.info("auditor: cobertura descartada, %s no es un punto IS.I.OR.200-260", f.clausula)
        return None
    con_id = [r for r in rs if not _es_apartado(r)]
    if con_id:
        capitulos = Counter((_num_apartado(r.seccion or "") or "").split(".")[0] for r in con_id)
        capitulo = capitulos.most_common(1)[0][0]
        if not capitulo:
            return None
        ubicacion, rid = f"Capítulo {capitulo} (documento completo)", f"Capítulo {capitulo}"
    else:
        num = _num_apartado(f.apartado)
        unidad = next((r for r in rs if num and _num_apartado(r.seccion or r.ubicacion or "") == num), None)
        if unidad is None:
            log.info("auditor: cobertura descartada, el apartado %s no existe en %s", f.apartado, documento)
            return None
        ubicacion, rid = f"§{num}", unidad.id
    confianza = min(max(f.confianza, 0.0), 1.0)
    traza = [f"auditor: cobertura faltante «{f.obligacion}» ({clausula}, confianza {confianza:.2f})"]
    veredicto = Veredicto.NO_CUMPLE
    if confianza < UMBRAL_CONFIANZA:
        veredicto = Veredicto.REVISAR
        traza.append("auditor: confianza baja → Requiere revisión")
    return Hallazgo(
        id="A-000", tipo=TipoHallazgo.COBERTURA, requisito_ids=[rid], veredicto=veredicto,
        justificacion=f.justificacion, confianza=confianza, documento=documento, ubicacion=ubicacion,
        clausula=clausula, canal="prosa", origen="auditor", traza=traza,
        citas=[Cita(clausula_id=clausula, texto_literal=f.cita_norma, tipo=TipoClausula.NORMA)],
    )


_SIN_AUDITAR = {  # clase de llamada → (tipo, qué no se ha podido revisar)
    "lote": (TipoHallazgo.NO_CUMPLE, "el requisito"),
    "pares": (TipoHallazgo.INCONSISTENCIA, "las contradicciones entre requisitos del documento"),
    "cobertura": (TipoHallazgo.COBERTURA, "la cobertura de los puntos que declara el documento"),
}


def _no_auditados(doc: str, candidatos: list[Requisito], clase: str) -> list[Hallazgo]:
    """Una llamada que ha fallado del todo: lo que tenía que revisar queda en Requiere revisión (nunca sale en el CSV)
    para que el panel lo enseñe. En un lote, uno por requisito; en pares y cobertura, uno por documento."""
    tipo, que = _SIN_AUDITAR[clase]
    justificacion = f"Sin auditar: la llamada al LLM ha fallado tras los reintentos; hay que revisar a mano {que}."
    traza = [f"auditor: llamada de {clase} fallida → Requiere revisión"]
    comun = dict(tipo=tipo, veredicto=Veredicto.REVISAR, justificacion=justificacion, confianza=0.0, documento=doc,
                 clausula="—", canal="prosa", origen="auditor")
    if clase == "lote":
        return [Hallazgo(id="A-000", requisito_ids=[r.id], ubicacion=_ubicacion(r), traza=list(traza), **comun)
                for r in candidatos]
    return [Hallazgo(id="A-000", requisito_ids=[r.id for r in candidatos] or [doc], ubicacion="documento completo",
                     traza=traza, **comun)]


# ---------------------------------------------------------------- Pares cercanos por embeddings (contradicciones)

MIN_REQ_CONTRADICCIONES_EMB = 40  # requisitos de prosa a partir de los que se buscan pares cercanos con embeddings
VECINOS_EMB = 2  # vecinos de cada requisito permisivo
MAX_PARES_EMB = 15  # pares por documento como mucho
RE_COLA = re.compile(r"\s*Tipo\s*:.*$", re.IGNORECASE | re.DOTALL)  # cola «Tipo: … · IS.I.OR.2xx · Verif.: …»
# Un lado de una contradicción suele PERMITIR o EXIMIR («podrán…», «sin aprobación», «no será necesario»)
RE_PERMISIVO = re.compile(r"\b(podr[áa]n?|se permit\w*|permitid\w*|opcional\w*|exent\w+|no se requiere|bastar[áa]|"
                          r"sin (?:necesidad|tratamiento|aprobaci\w+|previ\w+|autorizaci\w+|cifrar|cifrado)|"
                          r"no (?:ser[áa]|es|resulta) (?:necesari\w+|obligatori\w+|precis\w+))\b", re.IGNORECASE)


def _texto_embedding(r: Requisito) -> str:
    """El requisito sin su ID inicial ni la cola de clasificación (igual en todos: no dice nada del tema)."""
    return re.sub(rf"^\s*{re.escape(r.id)}\s*[—–-]?\s*", "", RE_COLA.sub("", r.texto)).strip()


def embeddings(textos: list[str], cache: Path | None = RUTA_CACHE) -> list[list[float]] | None:
    """Vectores de `textos` (una llamada), con caché por hash y los mismos reintentos que el chat. None si falla."""
    clave = hashlib.sha256(json.dumps(["emb", textos], ensure_ascii=False).encode()).hexdigest()
    ruta = cache / f"emb_{clave}.json" if cache else None
    if ruta and ruta.exists():
        return json.loads(ruta.read_text(encoding="utf-8"))
    try:
        from src.config import cliente_llm, despliegue

        cliente, modelo = cliente_llm(), despliegue("embeddings")
        if hasattr(cliente, "with_options"):
            cliente = cliente.with_options(max_retries=0, timeout=TIEMPO_MAX_LLAMADA)
        for reintento in range(MAX_REINTENTOS + 1):
            try:
                vectores = [d.embedding for d in cliente.embeddings.create(model=modelo, input=textos).data]
                break
            except Exception as e:  # noqa: BLE001 - transitorio: se reintenta; el resto sale al except de fuera
                estado = _estado_transitorio(e)
                if estado is None or reintento == MAX_REINTENTOS:
                    raise
                _sumar(reintentos=1, n429=int(estado == 429))
                time.sleep(_espera(e, reintento))
    except Exception as e:  # noqa: BLE001 - sin embeddings se sigue con el resto de la auditoría
        log.warning("auditor: embeddings no disponibles (%s: %s); se sigue sin pares cercanos",
                    type(e).__name__, str(e)[:150])
        with _CANDADO:
            consumo["errores"].append(f"embeddings: {type(e).__name__}")
        return None
    _sumar(embeddings=1)
    if ruta:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(vectores), encoding="utf-8")
    return vectores


def pares_cercanos(rs: list[Requisito], vectores: list[list[float]]) -> list[tuple[Requisito, Requisito]]:
    """Cada requisito permisivo con sus `VECINOS_EMB` más cercanos (coseno) de otros apartados; como mucho
    `MAX_PARES_EMB` pares, los más parecidos primero."""
    def coseno(a, b):
        na, nb = math.sqrt(sum(x * x for x in a)) or 1.0, math.sqrt(sum(x * x for x in b)) or 1.0
        return sum(x * y for x, y in zip(a, b)) / (na * nb)

    candidatos: dict[tuple[int, int], float] = {}
    for i, r in enumerate(rs):
        if not RE_PERMISIVO.search(_texto_embedding(r)):
            continue
        sims = sorted(((coseno(vectores[i], vectores[j]), j) for j in range(len(rs))
                       if j != i and rs[j].seccion != r.seccion), key=lambda x: (-x[0], x[1]))
        for s, j in sims[:VECINOS_EMB]:
            candidatos[(min(i, j), max(i, j))] = s
    elegidos = sorted(candidatos.items(), key=lambda x: (-x[1], x[0]))[:MAX_PARES_EMB]
    return [(rs[i], rs[j]) for (i, j), _ in elegidos]


def pares_cercanos_por_documento(lotes: dict[str, list[list[Requisito]]],
                                 cache: Path | None = RUTA_CACHE) -> dict[str, list[tuple[Requisito, Requisito]]]:
    """{documento: pares cercanos} de los documentos con al menos `MIN_REQ_CONTRADICCIONES_EMB` requisitos de prosa.
    Una llamada de embeddings por documento, `concurrencia()` a la vez; un documento cuyos embeddings fallan, sin pares."""
    grandes = {doc: [r for lote in ls for r in lote] for doc, ls in lotes.items()}
    grandes = {doc: rs for doc, rs in grandes.items() if len(rs) >= MIN_REQ_CONTRADICCIONES_EMB}
    if not grandes:
        return {}
    with ThreadPoolExecutor(max_workers=concurrencia()) as pool:
        vectores = dict(zip(grandes, pool.map(lambda rs: embeddings([_texto_embedding(r) for r in rs], cache),
                                              grandes.values())))
    return {doc: pares_cercanos(rs, vectores[doc]) for doc, rs in grandes.items() if vectores[doc]}


def auditar(requisitos: list[Requisito], parametros: list[Parametro] | None = None,
            documentos: list[Documento] | None = None, demo: bool = False, *, estandar: list[Clausula] | None = None,
            normas: list[Clausula] | None = None, cache: Path | None = RUTA_CACHE) -> list[Hallazgo]:
    """Hallazgos del LLM sobre los requisitos de prosa (No cumple e Inconsistencia entre pares).

    `estandar`: apartados de STD-SEC-001 (`Clausula` tipo estandar, del extractor). Si llegan, van al prompt en lugar
    de `parametros` y las citas del estándar apuntan a su apartado, así trazabilidad puede verificarlas.
    `normas` y `cache` existen para los tests; por defecto, `normas_isior()` y `datos/cache/auditor/`.
    """
    if demo:
        return cargar_fixture("hallazgos_ejemplo", Hallazgo)
    _reiniciar_consumo()
    normas = normas if normas is not None else normas_isior()
    parametros = parametros or []
    docs = {d.codigo: d for d in documentos or []}
    puntos = {c.id for c in normas}
    estandar = [c for c in estandar or [] if c.tipo == TipoClausula.ESTANDAR]
    sistema = mensaje_sistema(normas, parametros, estandar)
    sistema_pares = PROMPT_CONTRADICCIONES.format(puntos="\n".join(f"- {c.id}: {c.titulo}" for c in normas))

    sistema_cobertura = PROMPT_COBERTURA.format(normas=_texto_normas(normas))
    esquemas = {"lote": RespuestaLote, "pares": RespuestaLote, "cobertura": RespuestaCobertura}

    def mensajes(sist: str, usuario: str) -> list[dict]:
        return [{"role": "system", "content": sist}, {"role": "user", "content": usuario}]

    tareas = []  # (documento, candidatos, mensajes, clase)
    prosa = _prosa_por_doc(requisitos)
    cercanos = pares_cercanos_por_documento(_lotes(requisitos), cache)
    for doc, lotes in _lotes(requisitos).items():
        tipo = _tipo_documento(doc, docs)
        apartados = _declaradas_apartados(prosa[doc])
        for lote in lotes:
            usuario = PROMPT_LOTE.format(documento=doc, tipo=tipo,
                                         requisitos="\n".join(_texto_requisito(r, apartados) for r in lote))
            tareas.append((doc, lote, mensajes(sistema, usuario), "lote"))
        todos = [r for lote in lotes for r in lote]
        if len(todos) >= 2:
            usuario = PROMPT_LOTE.format(documento=doc, tipo=tipo, requisitos="\n".join(map(_texto_requisito, todos)))
            tareas.append((doc, todos, mensajes(sistema_pares, usuario), "pares"))
        if cercanos.get(doc):
            # En un documento grande, una contradicción entre apartados lejanos se pierde en la lista entera
            texto = "\n\n".join(f"Par {n}:\n{_texto_requisito(a)}\n{_texto_requisito(b)}"
                                for n, (a, b) in enumerate(cercanos[doc], 1))
            usuario = PROMPT_LOTE.format(documento=doc, tipo=tipo, requisitos=f"{PROMPT_PARES_CERCANOS}\n\n{texto}")
            tareas.append((doc, todos, mensajes(sistema_pares, usuario), "pares"))
        if usuario_cob := mensaje_cobertura(doc, tipo, prosa[doc]):
            tareas.append((doc, prosa[doc], mensajes(sistema_cobertura, usuario_cob), "cobertura"))

    with ThreadPoolExecutor(max_workers=concurrencia()) as pool:
        respuestas = list(pool.map(lambda t: _llamar_con_cache(t[2], esquemas[t[3]], cache), tareas))

    mejores: dict[tuple[str, str], Hallazgo] = {}
    sin_auditar: list[Hallazgo] = []
    for (doc, candidatos, _, clase), resp in zip(tareas, respuestas):
        if resp is None:
            sin_auditar += _no_auditados(doc, candidatos, clase)
            continue
        if clase == "cobertura":
            nuevos = [_a_hallazgo_cobertura(f, doc, candidatos, puntos) for f in resp.faltantes]
        else:
            nuevos = [_a_hallazgo(d, doc, candidatos, parametros, puntos, clase == "pares", estandar, normas,
                                  _declaradas_apartados(prosa[doc])) for d in resp.defectos]
        for h in nuevos:
            if h is None:
                continue
            clave = (doc, h.ubicacion)
            if clave not in mejores or h.confianza > mejores[clave].confianza:
                mejores[clave] = h
    # Lo no auditado va después de deduplicar: no puede quitarle el sitio a un defecto real del mismo requisito
    hallazgos = un_defecto_por_requisito(list(mejores.values())) + sin_auditar
    for n, h in enumerate(hallazgos, 1):
        h.id = f"A-{n:03d}"
    log.info("auditor: %d hallazgos · %s", len(hallazgos), {k: v for k, v in consumo.items() if k != "errores"})
    return hallazgos


def reevaluar(hallazgo: Hallazgo, argumentos_critico: str, demo: bool = False) -> Hallazgo:
    """Vuelve a juzgar un hallazgo cuestionado por el crítico."""
    if demo:
        nuevo = hallazgo.model_copy(deep=True)
        nuevo.rondas_reflexion += 1
        nuevo.traza.append(f"auditor: reevaluado tras crítica ({argumentos_critico})")
        if nuevo.confianza < UMBRAL_CONFIANZA:
            nuevo.veredicto = Veredicto.REVISAR
            nuevo.traza.append("auditor: confianza baja tras reevaluar → Requiere revisión")
        return nuevo
    raise NotImplementedError("Reevaluación real: se implementa en el hackathon")


def nodo(estado: dict) -> dict:
    demo = estado.get("demo", False)
    pendientes = estado.get("reevaluar", [])
    if pendientes:
        hallazgos = [
            reevaluar(h, estado.get("argumentos_critico", {}).get(h.id, ""), demo) if h.id in pendientes else h
            for h in estado["hallazgos"]
        ]
        return {"hallazgos": hallazgos, "reevaluar": [], "trazabilidad_hecha": False, "critica_hecha": False}
    estandar = [c for c in estado.get("clausulas") or [] if c.tipo == TipoClausula.ESTANDAR]
    hallazgos = auditar(estado["requisitos"], parametros=estado.get("parametros"),
                        documentos=estado.get("documentos_info"), demo=demo, estandar=estandar or None)
    for h in hallazgos:
        h.traza.append("auditor: veredicto inicial")
    return {"hallazgos": hallazgos, "auditor_hecho": True}
