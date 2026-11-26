"""Figuras con modelo de visión (VLM) · puesto 4 (nivel 4 · multimodal).

Los defectos de figura se repiten en forma: el texto AFIRMA algo y el diagrama lo contradice u omite. Un
diagrama conecta sistemas externos directamente a la zona operativa aunque el texto diga que todo termina en la
DMZ; omite un paso que el texto exige (aprobación, recuperación, autenticación mutua…) o lo cambia de orden; o
dibuja sin protección un flujo que el texto exige proteger. Por eso cada figura se revisa con una sola llamada
al modelo de visión, con la imagen, su pie y la prosa del documento (primero el párrafo que la presenta: en los
procedimientos los pasos están en otro apartado). El modelo devuelve la descripción y las inconsistencias; el
código no se fía de él: la frase citada tiene que estar literalmente en la prosa del documento (misma función que
trazabilidad) y la cláusula tiene que ser un punto IS.I.OR.2xx de la normativa.

Entrada (la produce el puesto 1 con `extractor.exportar_figuras(docs, carpeta)`, formato acordado el 25/11):
  figuras.json · lista de {documento, pagina, pie, apartado, ubicacion, sha256} (+ archivo, bbox, que aquí no se usan)
  *.png        · un PNG recortado por figura, en la misma carpeta
El PNG de cada entrada se localiza por su sha256 (no depende del nombre del archivo).

En el grafo (`nodo`), figuras.json se genera en cada ejecución en `<salida>/figuras/` llamando a la función del
puesto 1 con los `documentos_info` del estado: así nunca se describe un figuras.json de otro corpus. Si el extractor
no tiene esa función, se usa `salidas/extraccion/figuras/figuras.json`, solo con los documentos de esta ejecución.

Salida del `nodo` (va DESPUÉS del auditor; el auditor solo juzga prosa). Devuelve SOLO lo nuevo y el grafo lo une:
- requisitos: los de figura. El extractor ya crea un `Requisito` por pie «Figura N.»; aquí se COMPLETA (texto
  'pie — Pasos: a → b' o 'pie — Elementos: …' y `figuras` con el tipo) con el mismo (documento, id), así que el grafo
  debe SUSTITUIR el que tenga con esa clave. Una figura que el extractor no tenía va como requisito nuevo.
- hallazgos: solo los de figura, como mucho uno por figura (Inconsistencia, ubicación de la figura, origen 'vlm',
  cita literal del documento). Con confianza < UMBRAL_CONFIANZA o cita no literal: Requiere revisión (no va al CSV).

- La visión es una función sustituible (`Vision`): en los tests y en demo se pasa una simulada.
  La real (`vision_azure`) crea el cliente solo con `src/config.py` y usa `despliegue("vision")`.
- Hasta PARALELO llamadas a la vez: la latencia es el cuello de botella, no la cuota (evaluacion/NOTAS.md).
- Caché en cache/figuras.json por imagen, contexto y versión del prompt: el VLM es lento y caro.
- Si la visión falla con una figura, se apunta en el log y se sigue con las demás.

Uso:  python -m src.agentes.figuras [figuras.json] [--requisitos salidas/extraccion/requisitos.json] [--hallazgos h.json]
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import logging
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from src.agentes.trazabilidad import verificar_en_documento
from src.config import DATOS, FIXTURES, RAIZ, SALIDAS
from src.esquemas import Cita, Clausula, Hallazgo, Requisito, TipoClausula, TipoHallazgo, Veredicto

log = logging.getLogger(__name__)

FIGURAS_JSON = SALIDAS / "extraccion" / "figuras" / "figuras.json"
NORMATIVA = DATOS / "normativa.json"
CACHE = RAIZ / "cache" / "figuras.json"
PARALELO = 8  # llamadas de visión a la vez
MAX_CONTEXTO = 24_000  # caracteres de prosa por figura (~6.000 tokens)
UMBRAL_CONFIANZA = 0.6  # el mismo que el crítico: por debajo, Requiere revisión
CLAUSULA_RESIDUAL = "IS.I.OR.210"  # si el modelo no da un punto válido (misma decisión que el auditor)
VERSION_PROMPT = "v5-comparar"  # forma parte de la clave de la caché: cambiar el prompt invalida lo guardado
RE_PUNTO = re.compile(r"^IS\.I\.OR\.2\d\d$")
ultima = {"figuras": 0, "revisadas": 0}  # de la última `revisar()`: el nodo avisa si se quedó alguna sin revisar

# ---------------------------------------------------------------- Prompt (ejemplos inventados, nunca de la clave)
PROMPT_SISTEMA = """Eres auditor de documentación de ciberseguridad aeronáutica. Recibes la imagen de UNA figura de un
documento, su pie, la lista de puntos de Part-IS (IS.I.OR) y la prosa del documento: primero el párrafo que presenta
la figura y después el resto.

Haz dos cosas.

1. descripcion: describe lo que se VE.
- tipo: «flujo», «arquitectura», «ciclo», «topología», «secuencia» u «otro».
- elementos: cajas, zonas, actores, sistemas y controles, con su etiqueta literal. Incluye las conexiones como
  «A → B (etiqueta)» cuando la flecha o la línea tenga nombre.
- pasos: SOLO en flujos, ciclos y secuencias, en el orden del dibujo y con su etiqueta literal. En el resto, vacía.
Copia las etiquetas exactamente. No inventes nada que no esté dibujado.

2. inconsistencias: compara la figura con la prosa. Hay inconsistencia SOLO si la prosa AFIRMA explícitamente algo
que la figura contradice u omite:
- la prosa exige un paso, control o actividad y la figura no lo dibuja, o lo dibuja en otro orden;
- la prosa dice que algo pasa por un elemento (DMZ, cortafuegos, pasarela…) y la figura dibuja un camino que lo evita;
- la prosa exige una protección (cifrado, autenticación…) y la figura dibuja ese flujo sin ella o con una etiqueta que
  la niega.
NO es inconsistencia:
- que la figura tenga más detalle que la prosa, o que la prosa sea genérica y la figura la cumpla de forma concreta;
- una flecha o conexión SIN etiqueta: no dice que el canal vaya sin protección. Solo cuenta una etiqueta que la niegue
  o la contradiga (p. ej. «sin cifrar» o un protocolo en claro);
- una etiqueta distinta pero de la misma naturaleza que lo que pide la prosa (otra versión de un protocolo cifrado,
  otro método de autenticación fuerte), sobre todo si la prosa admite alternativas («o equivalente»);
- que la figura no dibuje un detalle que exige OTRO requisito (etiquetar, registrar, autorizar, conservar…): una figura
  es un resumen. Solo cuenta que falte o esté desordenado un elemento de la secuencia o la estructura que la prosa
  enumera para lo que la figura representa (los pasos del procedimiento, las etapas del ciclo, el camino por la DMZ…);
- que la prosa diga que algo es opcional y la figura lo dibuje como un paso más (si hay defecto, es de la prosa);
- que la figura siga tal cual la secuencia que enumera el párrafo que la presenta, aunque otra frase más general del
  documento la resuma de otra forma: manda ese párrafo;
- sinónimos o diferencias de redacción, o tu opinión sobre si el diseño es bueno.
Para cada una:
- explicacion: una frase «La prosa dice … pero la figura …».
- cita_texto: el fragmento de la PROSA que la figura contradice, copiado literalmente, sin cambiar una letra. Nunca
  texto de la figura.
- clausula: el punto IS.I.OR.2xx de la lista que mejor encaja; si ninguno es más específico, IS.I.OR.210.
- confianza: de 0 a 1; por debajo de 0,6 si dudas de cómo se lee la imagen.
Si no hay ninguna, lista vacía. Es mejor no señalar nada que señalar algo dudoso.

Ejemplo 1 (inventado). Pie: «Figura 4. Proceso de baja de usuarios». Prosa: «La baja se comunica, la aprueba el
responsable de sistemas y la cuenta se bloquea en 24 horas.» La figura dibuja Comunicar baja → Bloquear cuenta →
Archivar registro.
{"descripcion": {"tipo": "flujo", "elementos": ["Comunicar baja", "Bloquear cuenta", "Archivar registro"],
  "pasos": ["Comunicar baja", "Bloquear cuenta", "Archivar registro"]},
 "inconsistencias": [{"explicacion": "La prosa exige la aprobación del responsable de sistemas, pero la figura pasa de
  comunicar la baja a bloquear la cuenta sin ese paso.", "cita_texto": "la aprueba el responsable de sistemas",
  "clausula": "IS.I.OR.210", "confianza": 0.85}]}

Ejemplo 2 (inventado). Pie: «Figura 2. Zonas de red del centro de mantenimiento». Prosa: «Todo el tráfico desde
Internet atraviesa el cortafuegos perimetral.» La figura dibuja Internet → Cortafuegos perimetral → DMZ y, además,
una flecha «acceso de soporte» de Internet a la Red de taller.
{"descripcion": {"tipo": "arquitectura", "elementos": ["Internet", "Cortafuegos perimetral", "DMZ", "Red de taller",
  "Internet → Cortafuegos perimetral", "Cortafuegos perimetral → DMZ", "Internet → Red de taller (acceso de soporte)"],
  "pasos": []},
 "inconsistencias": [{"explicacion": "La prosa dice que todo el tráfico desde Internet atraviesa el cortafuegos, pero
  la figura dibuja un acceso de soporte de Internet a la Red de taller que lo evita.",
  "cita_texto": "Todo el tráfico desde Internet atraviesa el cortafuegos perimetral", "clausula": "IS.I.OR.210",
  "confianza": 0.9}]}

Ejemplo 3 (inventado, sin inconsistencia). Pie: «Figura 3. Flujo de telemetría». Prosa: «Los datos de telemetría
viajan siempre por canales cifrados.» y, en otro apartado, «Cada exportación se anota en el diario de auditoría.» La
figura dibuja Sensor → Pasarela (TLS 1.2) → Archivo → Exportación, con la última flecha sin etiqueta.
{"descripcion": {"tipo": "flujo", "elementos": ["Sensor", "Pasarela", "Archivo", "Exportación",
  "Sensor → Pasarela (TLS 1.2)", "Pasarela → Archivo", "Archivo → Exportación"],
  "pasos": ["Sensor", "Pasarela", "Archivo", "Exportación"]},
 "inconsistencias": []}
(TLS 1.2 es un canal cifrado y la prosa no exige una versión; las flechas sin etiqueta no dicen que vayan en claro; la
anotación en el diario es un detalle de otro requisito, no un paso del flujo que la figura resume.)
"""


class EntradaFigura(BaseModel):
    """Una línea de figuras.json (la escribe el puesto 1)."""

    documento: str = Field(description="Código de portada, p. ej. 'SRS-SEC-C2L'")
    pagina: int | None = None
    pie: str = Field(description="'Figura 1. …'")
    apartado: str | None = Field(default=None, description="'§2.3'")
    ubicacion: str = Field(description="'Figura 1 (§2.3)', tal cual va al CSV")
    sha256: str


class FiguraDescrita(BaseModel):
    """Lo que se ve en la figura."""

    tipo: str = Field(description="flujo, arquitectura, ciclo, topología, secuencia u otro")
    elementos: list[str] = Field(default_factory=list)
    pasos: list[str] = Field(default_factory=list, description="Pasos en orden, con su etiqueta literal")


class Inconsistencia(BaseModel):
    """Algo que la prosa afirma y la figura contradice u omite."""

    explicacion: str = Field(description="«La prosa dice … pero la figura …»")
    cita_texto: str = Field(description="Fragmento literal de la prosa que la figura contradice")
    clausula: str = Field(description="Punto IS.I.OR.2xx")
    confianza: float = Field(description="De 0 a 1")


class RevisionFigura(BaseModel):
    """Salida estructurada del modelo de visión: una por figura."""

    descripcion: FiguraDescrita
    inconsistencias: list[Inconsistencia] = Field(default_factory=list)


Vision = Callable[[bytes, EntradaFigura, str], RevisionFigura]


# ---------------------------------------------------------------- Visión real (Azure) y simulada (demo)

def vision_azure(png: bytes, figura: EntradaFigura, contexto: str) -> RevisionFigura:
    """Una llamada al despliegue 'vision' con salida estructurada. Un reintento si la respuesta no valida."""
    from src.config import cliente_llm, despliegue

    imagen = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    mensajes = [
        {"role": "system", "content": PROMPT_SISTEMA},
        {"role": "user", "content": [
            {"type": "text", "text": f"Pie: «{figura.pie}». Apartado: {figura.apartado or 'desconocido'}.\n\n{contexto}"},
            {"type": "image_url", "image_url": {"url": imagen}},
        ]},
    ]
    for intento in (1, 2):
        r = cliente_llm().chat.completions.parse(  # sin temperature: gpt-6.x solo admite el valor por defecto (1)
            model=despliegue("vision"), messages=mensajes, response_format=RevisionFigura)
        revision = r.choices[0].message.parsed
        if revision is not None:
            return revision
        log.warning("figuras: respuesta no válida para %s · %s (intento %d)", figura.documento, figura.ubicacion, intento)
    raise ValueError(f"la visión no devolvió una RevisionFigura válida para {figura.ubicacion}")


def vision_demo(png: bytes, figura: EntradaFigura, contexto: str) -> RevisionFigura:
    """Sin red: una descripción fija y ninguna inconsistencia, para el modo demo."""
    return RevisionFigura(descripcion=FiguraDescrita(tipo="flujo", elementos=["Solicitante", "Propietario del activo"],
                                                     pasos=["Solicitud", "Aprobación", "Alta"]))


# ---------------------------------------------------------------- Contexto y normativa

def _sin_paragrafo(seccion: str | None) -> str:
    return (seccion or "").strip().lstrip("§").strip()


def contexto(figura: EntradaFigura, requisitos: list[Requisito], normas: list[Clausula] | None = None,
             maximo: int = MAX_CONTEXTO) -> str:
    """Texto que acompaña a la imagen: puntos IS.I.OR, el párrafo que presenta la figura y el resto de la prosa."""
    prosa = [r for r in requisitos if r.documento == figura.documento and r.canal == "prosa"]
    apartado = _sin_paragrafo(figura.apartado)
    propios = [r for r in prosa if apartado and _sin_paragrafo(r.seccion) == apartado]
    resto = [r for r in prosa if r not in propios]
    partes = []
    if normas:
        partes += ["Puntos de Part-IS:", *(f"- {c.id}: {c.titulo}" for c in normas), ""]
    partes += [f"Párrafo que presenta la figura ({figura.apartado or 'sin apartado'}):",
               *(r.texto for r in propios), "", "Resto de la prosa del documento:",
               *(f"[{r.ubicacion or r.id}] {r.texto}" for r in resto)]
    texto = "\n".join(partes)
    return texto if len(texto) <= maximo else texto[:maximo] + "\n[…]"


def normas_isior(ruta: str | Path | None = None) -> list[Clausula]:
    """Los puntos IS.I.OR.2xx de la normativa (id y título), para que el modelo elija la cláusula."""
    ruta = Path(ruta or NORMATIVA)
    if not ruta.exists():
        log.warning("figuras: no está %s; la cláusula solo se valida por su forma", ruta)
        return []
    todas = TypeAdapter(list[Clausula]).validate_json(ruta.read_bytes())
    return sorted({c.id: c for c in todas if c.tipo == TipoClausula.NORMA and RE_PUNTO.match(c.id)}.values(),
                  key=lambda c: c.id)


# ---------------------------------------------------------------- Conversión a Requisito y a Hallazgo

def a_requisito(figura: EntradaFigura, descrita: FiguraDescrita) -> Requisito:
    nombre = figura.pie.split(".")[0].strip() or figura.ubicacion.split("(")[0].strip()  # 'Figura 1'
    if descrita.pasos:
        descripcion = "Pasos: " + " → ".join(descrita.pasos)
    else:
        descripcion = "Elementos: " + ", ".join(descrita.elementos)
    texto = f"{figura.pie} — {descripcion}"  # el pie dice qué debería mostrar; la descripción, qué muestra
    return Requisito(
        id=nombre, texto=texto, documento=figura.documento, ubicacion=figura.ubicacion, canal="figura",
        tabla=nombre, seccion=figura.apartado, pagina=figura.pagina,
        figuras=[f"{descrita.tipo}: {figura.pie}"],
        referencias=[figura.apartado] if figura.apartado else [],
    )


def _donde_esta(cita: str, documento: str, requisitos: list[Requisito]) -> Requisito | None:
    """El requisito de prosa del documento que contiene la cita literal (misma comprobación que trazabilidad)."""
    for r in requisitos:
        if r.documento == documento and r.canal == "prosa":
            prueba = Cita(clausula_id=f"{documento} {r.id}", texto_literal=cita, tipo=TipoClausula.DOCUMENTO)
            if verificar_en_documento(prueba, {documento: [r.texto]}):
                return r
    return None


def a_hallazgo(figura: EntradaFigura, revision: RevisionFigura, requisitos: list[Requisito],
               validas: set[str], numero: int) -> Hallazgo | None:
    """Como mucho un hallazgo por figura (la clave nunca tiene dos en la misma): el de cita literal y más confianza.

    Sin cita literal en la prosa o con confianza baja, sale como Requiere revisión: el panel lo enseña y el CSV no.
    """
    if not revision.inconsistencias:
        return None
    nombre = figura.pie.split(".")[0].strip() or figura.ubicacion.split("(")[0].strip()
    candidatas = [(i, _donde_esta(i.cita_texto, figura.documento, requisitos)) for i in revision.inconsistencias]
    candidatas.sort(key=lambda x: (x[1] is not None, x[0].confianza), reverse=True)
    elegida, origen_cita = candidatas[0]
    confianza = min(max(float(elegida.confianza), 0.0), 1.0)
    traza = [f"vlm: {len(revision.inconsistencias)} inconsistencia(s) entre la figura y la prosa ({VERSION_PROMPT})"]
    clausula = elegida.clausula.strip()
    if not RE_PUNTO.match(clausula) or (validas and clausula not in validas):
        traza.append(f"vlm: cláusula «{clausula}» no válida → {CLAUSULA_RESIDUAL}")
        clausula = CLAUSULA_RESIDUAL
    citas, veredicto = [], Veredicto.NO_CUMPLE
    if origen_cita is None:
        veredicto = Veredicto.REVISAR
        traza.append("vlm: la cita no está literalmente en la prosa del documento → Requiere revisión")
    else:
        citas = [Cita(clausula_id=f"{figura.documento} {origen_cita.id}", texto_literal=elegida.cita_texto,
                      tipo=TipoClausula.DOCUMENTO, verificada=True)]
        traza.append(f"vlm: cita literal en {origen_cita.ubicacion or origen_cita.id}")
    if confianza < UMBRAL_CONFIANZA:
        veredicto = Veredicto.REVISAR
        traza.append(f"vlm: confianza {confianza:.2f} < {UMBRAL_CONFIANZA} → Requiere revisión")
    traza += [f"vlm: también «{i.explicacion}»" for i, _ in candidatas[1:]]
    return Hallazgo(
        id=f"VLM-{numero:03d}", tipo=TipoHallazgo.INCONSISTENCIA, requisito_ids=[nombre], veredicto=veredicto,
        justificacion=elegida.explicacion, citas=citas, confianza=confianza, documento=figura.documento,
        ubicacion=figura.ubicacion, clausula=clausula, canal="figura", origen="vlm",
        texto_resaltado=elegida.cita_texto, traza=traza,
    )


# ---------------------------------------------------------------- Lectura, caché y bucle

def _sha256(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def cargar_entradas(ruta: str | Path) -> list[EntradaFigura]:
    """Lee figuras.json; las entradas que no validan se apuntan en el log y se saltan."""
    entradas = []
    for i, d in enumerate(json.loads(Path(ruta).read_text(encoding="utf-8"))):
        try:
            entradas.append(EntradaFigura.model_validate(d))
        except ValidationError as e:
            log.error("figuras: entrada %d de %s no válida: %s", i, ruta, e.errors()[0].get("msg"))
    return entradas


def _cache(ruta: Path) -> dict[str, dict]:
    try:
        return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    except json.JSONDecodeError:
        log.warning("figuras: caché %s ilegible, se empieza de cero", ruta)
        return {}


def revisar(figuras_json: str | Path = FIGURAS_JSON, requisitos: list[Requisito] | None = None, demo: bool = False,
            vision: Vision | None = None, cache: str | Path | None = CACHE, documentos: set[str] | None = None,
            paralelo: int = PARALELO, normas: list[Clausula] | None = None) -> list[tuple[EntradaFigura, RevisionFigura]]:
    """Una revisión por figura de figuras.json, en su orden. Las figuras sin PNG o en las que falla la visión se
    saltan. Con `documentos`, solo las de esos documentos (las demás son de otra ejecución)."""
    if demo:
        figuras_json, vision, cache = FIXTURES / "figuras_ejemplo.json", vision or vision_demo, None
    vision = vision or vision_azure
    requisitos = requisitos or []
    figuras_json = Path(figuras_json)
    if not figuras_json.exists():
        log.warning("figuras: no está %s (lo genera el puesto 1); sin figuras", figuras_json)
        return []

    entradas = cargar_entradas(figuras_json)
    if documentos is not None:
        ajenas = [f for f in entradas if f.documento not in documentos]
        if ajenas:
            log.warning("figuras: %d figuras de documentos que no están en esta ejecución, se ignoran", len(ajenas))
        entradas = [f for f in entradas if f.documento in documentos]
    pngs = {_sha256(p.read_bytes()): p for p in figuras_json.parent.glob("*.png")}
    guardado = _cache(Path(cache)) if cache else {}
    revisadas: dict[int, RevisionFigura] = {}
    pendientes: list[tuple[int, EntradaFigura, bytes, str, str]] = []
    for i, f in enumerate(entradas):
        ctx = contexto(f, requisitos, normas)
        clave = f"{VERSION_PROMPT}:{f.sha256}:{_sha256(ctx.encode('utf-8'))}"
        if clave in guardado:
            try:
                revisadas[i] = RevisionFigura.model_validate(guardado[clave])
                continue
            except ValidationError:
                log.warning("figuras: caché no válida para %s · %s, se vuelve a revisar", f.documento, f.ubicacion)
        png = pngs.get(f.sha256)
        if png is None and not demo:
            log.error("figuras: no hay PNG con sha256 %s… (%s · %s)", f.sha256[:12], f.documento, f.ubicacion)
            continue
        pendientes.append((i, f, png.read_bytes() if png else b"", ctx, clave))

    if pendientes:
        with ThreadPoolExecutor(max_workers=max(1, min(paralelo, len(pendientes)))) as hilos:
            futuros = {hilos.submit(vision, png, f, ctx): (i, f, clave) for i, f, png, ctx, clave in pendientes}
            for futuro in as_completed(futuros):
                i, f, clave = futuros[futuro]
                try:
                    revisadas[i] = futuro.result()
                    guardado[clave] = revisadas[i].model_dump()
                except Exception as e:  # una figura que falla no para las demás
                    log.error("figuras: falla la visión en %s · %s: %s: %s",
                              f.documento, f.ubicacion, type(e).__name__, e)
    if cache:
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        Path(cache).write_text(json.dumps(guardado, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("figuras: %d de %d figuras revisadas", len(revisadas), len(entradas))
    ultima.update(figuras=len(entradas), revisadas=len(revisadas))
    return [(f, revisadas[i]) for i, f in enumerate(entradas) if i in revisadas]


def describir(figuras_json: str | Path = FIGURAS_JSON, demo: bool = False, vision: Vision | None = None,
              cache: str | Path | None = CACHE, documentos: set[str] | None = None,
              paralelo: int = PARALELO, requisitos: list[Requisito] | None = None) -> list[Requisito]:
    """Un Requisito por figura revisada (solo la descripción), en el orden de figuras.json."""
    return [a_requisito(f, r.descripcion) for f, r in revisar(figuras_json, requisitos, demo, vision, cache,
                                                              documentos, paralelo)]


def hallazgos_de(revisiones: list[tuple[EntradaFigura, RevisionFigura]], requisitos: list[Requisito],
                 normas: list[Clausula] | None = None, primero: int = 1) -> list[Hallazgo]:
    validas = {c.id for c in normas or []}
    salida = []
    for f, r in revisiones:
        if (h := a_hallazgo(f, r, requisitos, validas, primero + len(salida))) is not None:
            salida.append(h)
    return salida


def completar(requisitos: list[Requisito], descritas: list[Requisito]) -> list[Requisito]:
    """Completa los requisitos de figura del extractor con su descripción, sin duplicarlos.

    Empareja por (documento, ubicación) y, si no, por (documento, id); del requisito del extractor solo cambian
    `texto` y `figuras` (el resto, como sus referencias, se queda). Lo descrito que no empareja se añade al final.
    """
    por_ubicacion = {(d.documento, d.ubicacion): n for n, d in enumerate(descritas)}
    por_id = {(d.documento, d.id): n for n, d in enumerate(descritas)}
    usadas: set[int] = set()
    salida = []
    for r in requisitos:
        if r.canal == "figura":
            n = por_ubicacion.get((r.documento, r.ubicacion), por_id.get((r.documento, r.id)))
            if n is not None and n not in usadas:
                usadas.add(n)
                r = r.model_copy(update={"texto": descritas[n].texto, "figuras": descritas[n].figuras})
        salida.append(r)
    return salida + [d for n, d in enumerate(descritas) if n not in usadas]


def exportar(estado: dict) -> Path | None:
    """figuras.json + PNG de esta ejecución, con la función del puesto 1 (no se toca su archivo).

    None si no hay documentos con ruta, si el extractor no tiene `exportar_figuras` o si falla.
    """
    docs = [d for d in estado.get("documentos_info") or [] if getattr(d, "ruta", None)]
    if not docs:
        return None
    try:
        from src.agentes import extractor
        exportar_figuras = extractor.exportar_figuras
    except (ImportError, AttributeError):
        log.warning("figuras: el extractor no tiene exportar_figuras(); se usa %s si existe", FIGURAS_JSON)
        return None
    carpeta = Path(estado.get("salida") or SALIDAS) / "figuras"
    try:
        exportar_figuras(docs, carpeta)
    except Exception as e:  # noqa: BLE001 - sin figuras se sigue: es la parte que menos recall aporta
        log.error("figuras: falla exportar_figuras: %s: %s", type(e).__name__, e)
        return None
    return carpeta / "figuras.json"


def nodo(estado: dict) -> dict:
    """Para el grafo (lo conecta el puesto 5, DESPUÉS del auditor). Devuelve SOLO lo nuevo:

    - requisitos: los de figura ya completados con su descripción. Llevan el mismo (documento, id) que los que creó
      el extractor: el grafo debe SUSTITUIR los que ya tenga con esa clave (si se queda con el viejo, se pierde la
      descripción). Una figura que el extractor no tenía va como requisito nuevo.
    - hallazgos: solo los de figura (IDs 'VLM-…'); el grafo los añade a los que haya y les pasa la trazabilidad.
    """
    requisitos = list(estado.get("requisitos", []))
    ultima.update(figuras=0, revisadas=0)
    if estado.get("demo", False):
        revisiones, normas = revisar(demo=True), []
    else:
        documentos = ({d.codigo for d in estado.get("documentos_info") or [] if getattr(d, "codigo", None)}
                      | {r.documento for r in requisitos if r.documento})
        normas = normas_isior()
        revisiones = revisar(exportar(estado) or FIGURAS_JSON, requisitos, cache=CACHE,
                             documentos=documentos or None, normas=normas)
    if not revisiones:
        return {}
    descritas = [a_requisito(f, r.descripcion) for f, r in revisiones]
    previos = [r for r in requisitos if r.canal == "figura"]  # solo los de figura: completar no toca los demás
    res = {"requisitos": completar(previos, descritas)}
    nuevos = hallazgos_de(revisiones, requisitos, normas)
    if nuevos:
        res["hallazgos"] = nuevos
    if (faltan := ultima["figuras"] - ultima["revisadas"]) > 0:  # que una visión a medias no pase en silencio
        res["avisos"] = [f"figuras: {faltan} de {ultima['figuras']} figuras sin revisar "
                         "(falla la visión o falta su PNG; detalle en el log de figuras)"]
    return res


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Revisa las figuras con visión y las compara con la prosa")
    p.add_argument("figuras_json", nargs="?", default=str(FIGURAS_JSON))
    p.add_argument("--requisitos", default=str(SALIDAS / "extraccion" / "requisitos.json"),
                   help="Requisitos extraídos (para la prosa de cada documento)")
    p.add_argument("--hallazgos", help="Guarda aquí los hallazgos de figura (JSON)")
    args = p.parse_args(argv)
    ruta = Path(args.requisitos)
    requisitos = TypeAdapter(list[Requisito]).validate_json(ruta.read_bytes()) if ruta.exists() else []
    normas = normas_isior()
    revisiones = revisar(args.figuras_json, requisitos, normas=normas)
    hallazgos = hallazgos_de(revisiones, requisitos, normas)
    for f, r in revisiones:
        print(f"{f.documento} · {f.ubicacion} · {a_requisito(f, r.descripcion).texto[:120]}")
    print(f"\n{len(hallazgos)} hallazgos de figura:")
    for h in hallazgos:
        print(f"  [{h.veredicto.value} · {h.confianza:.2f} · {h.clausula}] {h.documento} · {h.ubicacion}: {h.justificacion}")
    if args.hallazgos:
        Path(args.hallazgos).write_text(json.dumps([h.model_dump(mode="json") for h in hallazgos], ensure_ascii=False,
                                                   indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.exit(main())
