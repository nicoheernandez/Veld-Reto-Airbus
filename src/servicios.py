"""Servicios de Azure: cuáles tienen configuración y si conectan · puesto 5.

La CLI lo escribe al empezar (`informar`), antes de leer ningún PDF: así se ve en el primer segundo si falta algo, y no
al final por un auditor que no ha dicho nada. Nunca escribe valores, solo el servicio, el nombre de las variables que
faltan y el código HTTP o el tipo de error (el texto del error puede llevar la dirección del recurso).
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from src import config

ESPERA = 30  # segundos como mucho por servicio, sin reintentos; los tres a la vez (medido el 26/11: 4–8 s)
VERSION_OCR = "2024-11-30"  # versión GA de la API de Document Intelligence (la de azure-ai-documentintelligence 1.0)
_OPENAI = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_API_VERSION")
VARIABLES = {  # servicio → variables que necesita (las que lee src/config.py)
    "chat": (*_OPENAI, "AZURE_OPENAI_DEPLOYMENT_CHAT"),
    "visión": (*_OPENAI, "AZURE_OPENAI_DEPLOYMENT_VISION"),
    "OCR": ("AZURE_DOCINTEL_ENDPOINT", "AZURE_DOCINTEL_KEY"),
}
# PNG blanco de 64 × 64: el despliegue de visión tiene que aceptar una imagen, no solo texto
PNG = ("iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAACXBIWXMAAA7EAAAOxAGVKw4bAAAAXklEQVR4nO3PMQ0AMAzAsPInvYLYYVWKESTzjhsd"
       "8KsBrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0BrQGtAa0BbQHKU9LC7/CP1AAAAABJRU5ErkJggg==")


def faltan(servicio: str) -> list[str]:
    """Variables del servicio que no están o están vacías (sus nombres)."""
    return [v for v in VARIABLES[servicio] if not os.getenv(v)]


def _llm():
    return config.cliente_llm().with_options(timeout=ESPERA, max_retries=0)


def probar_chat() -> None:
    # Sin temperature ni límite de tokens: hay modelos que solo admiten los valores por defecto
    _llm().chat.completions.create(model=config.despliegue("chat"),
                                   messages=[{"role": "user", "content": "Responde solo: ok"}])


def probar_vision() -> None:
    imagen = {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{PNG}"}}
    _llm().chat.completions.create(model=config.despliegue("vision"), messages=[
        {"role": "user", "content": [{"type": "text", "text": "¿De qué color es la imagen? Una palabra."}, imagen]}])


def probar_ocr() -> None:
    """GET /info del recurso: comprueba la dirección y la clave sin analizar ningún documento (no gasta páginas)."""
    from azure.core.rest import HttpRequest

    respuesta = config.cliente_ocr().send_request(HttpRequest("GET", "/info", params={"api-version": VERSION_OCR}),
                                                  retry_total=0, connection_timeout=ESPERA, read_timeout=ESPERA)
    respuesta.raise_for_status()


SONDAS: dict[str, Callable[[], None]] = {"chat": probar_chat, "visión": probar_vision, "OCR": probar_ocr}


def _estado_http(e: Exception) -> int | None:
    return getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)


def motivo(e: Exception) -> str:
    """Por qué no conecta, sin el texto del error."""
    estado, tipo = _estado_http(e), type(e).__name__
    if estado in (401, 403):
        return f"{estado}, clave o permisos"
    if estado == 404:
        return "404, dirección del recurso, despliegue o versión de la API"
    if estado:
        return f"{estado} ({tipo})"
    if "Timeout" in tipo:
        return f"no responde en {ESPERA} s"
    if "Connect" in tipo or "ServiceRequest" in tipo:
        return "no llega al recurso (red o dirección)"
    return tipo


def comprobar(sonda: Callable[[], None]) -> tuple[bool, str]:
    """(conecta, texto para la consola). Un 429 cuenta como que conecta: el servicio está, pero saturado."""
    inicio = time.perf_counter()
    try:
        sonda()
    except Exception as e:  # noqa: BLE001 - cualquier fallo se cuenta y ninguno para la CLI
        if _estado_http(e) == 429:
            return True, "conecta, pero con límite de peticiones (429)"
        return False, f"NO CONECTA: {motivo(e)}"
    return True, f"conecta ({time.perf_counter() - inicio:.1f} s)"


def _escribir(texto: str) -> None:
    print(texto, flush=True)


def informar(escribir: Callable[[str], None] = _escribir,
             sondas: dict[str, Callable[[], None]] | None = None) -> dict[str, bool | None]:
    """Escribe qué servicios tienen configuración y, de esos, si conectan. No para la CLI.

    Devuelve servicio → True (conecta), False (no conecta) o None (sin configurar).
    """
    sondas = sondas or SONDAS
    sin = {s: faltan(s) for s in VARIABLES}
    escribir("Servicios de Azure: " + " · ".join(
        f"{s} SIN CONFIGURAR (falta {', '.join(sin[s])})" if sin[s] else f"{s} configurado" for s in VARIABLES))
    resultado: dict[str, bool | None] = dict.fromkeys(VARIABLES)
    listos = [s for s in VARIABLES if not sin[s]]
    if listos:
        with ThreadPoolExecutor(len(listos)) as pool:
            pruebas = {s: pool.submit(comprobar, sondas[s]) for s in listos}
            for s in listos:
                resultado[s], texto = pruebas[s].result()
                escribir(f"  {s}: {texto}")
    if not all(resultado.values()):
        escribir("  Revisa .env: manda sobre las variables de la terminal.")
    return resultado
