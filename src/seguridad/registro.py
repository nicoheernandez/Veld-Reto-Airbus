"""Registro de solo añadir, encadenado con SHA-256 · puesto 4, issue-401.

Hoy `salidas/revision.json` guarda la decisión de cada revisor, pero es un archivo editable: cualquiera puede escribir
«aprobado por la Auditora ISMS» con la fecha que quiera, y deshacer borra la entrada sin rastro. Part-IS pide conservar
los registros (IS.I.OR.245), y lo que vendemos es que «decide una persona».

Este módulo es la pieza para arreglarlo, sin tocar `revision.json`: un archivo JSON Lines (una línea JSON por evento)
al que solo se añaden líneas. Cada línea guarda la huella de la anterior, así que cambiar, borrar o reordenar una línea
rompe la cadena desde ese punto y `verificar` dice cuál. Deshacer es un evento nuevo, nunca un borrado.

Qué protege y qué no (para decirlo con honestidad):
- Sin clave (SHA-256): detecta cambios a mano y accidentes («arreglar» el archivo). Quien sepa cómo se calcula puede
  recalcular la cadena entera.
- Con clave (HMAC-SHA256, una huella que solo puede calcular quien tiene la clave; variable `VELD_REGISTRO_CLAVE`,
  que va en `.env`): sin la clave no se puede rehacer la cadena.
- Borrar las ÚLTIMAS líneas no rompe la cadena: para eso, `huella_final()` se anota fuera (en el informe, en el MR o
  en un sistema aparte) y `verificar(..., huella_esperada=...)` la compara.
- No autentica a nadie: el revisor sigue siendo un nombre. En producción, el nombre sale del SSO.

Para conectarlo (panel del puesto 5 y web): al guardar una decisión, `anadir(ruta, {"accion": "decidir", "clave": k,
**decision})`; al deshacer, `anadir(ruta, {"accion": "deshacer", "clave": k, "revisor": ...})`. `decisiones_vigentes()`
reconstruye el estado actual a partir de los eventos.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

GENESIS = "0" * 64  # huella «anterior» de la primera línea
VARIABLE_CLAVE = "VELD_REGISTRO_CLAVE"
ARCHIVO = "revision_registro.jsonl"  # junto a revision.json, en la carpeta de salidas
ESPERA_MAX = 5.0  # segundos que se espera el cerrojo antes de rendirse (nunca se queda colgado)
CERROJO_VIEJO = 30.0  # un cerrojo de archivo más antiguo que esto es de un programa que murió: se retira
_CERROJOS: dict[str, threading.Lock] = {}
_CERROJO_GLOBAL = threading.Lock()
_log = logging.getLogger("seguridad.registro")


class Verificacion(BaseModel):
    archivo: str
    entradas: int = 0
    integro: bool = True
    primera_alterada: int | None = None  # número de línea (1, 2…) donde se rompe la cadena
    motivo: str = ""
    huella_final: str = GENESIS

    def resumen(self) -> str:
        if self.integro:
            return f"Registro íntegro: {self.entradas} entradas | huella final {self.huella_final[:16]}…"
        return f"Registro ALTERADO en la línea {self.primera_alterada}: {self.motivo}"


def _canonico(datos: dict) -> bytes:
    """JSON canónico (claves ordenadas, sin espacios): la misma entrada da siempre los mismos bytes."""
    return json.dumps(datos, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _huella(cuerpo: dict, clave: bytes | None) -> str:
    datos = _canonico(cuerpo)
    return hmac.new(clave, datos, hashlib.sha256).hexdigest() if clave else hashlib.sha256(datos).hexdigest()


def _clave(clave: str | bytes | None) -> bytes | None:
    if clave is None:
        clave = os.environ.get(VARIABLE_CLAVE) or None
    return clave.encode("utf-8") if isinstance(clave, str) else clave


def _cerrojo_hilos(ruta: Path) -> threading.Lock:
    with _CERROJO_GLOBAL:
        return _CERROJOS.setdefault(str(ruta.resolve()), threading.Lock())


@contextmanager
def _cerrojo(ruta: Path, espera: float = ESPERA_MAX):
    """Exclusión entre hilos Y entre programas (Streamlit y la web escriben el mismo registro).

    Entre programas: un archivo `<registro>.lock` creado con `O_CREAT | O_EXCL`, que es atómico en Windows, macOS y
    Linux y no necesita librerías de cada sistema. Si otro lo tiene, se reintenta hasta `espera` segundos y luego
    TimeoutError: nunca se queda colgado. Un `.lock` de más de CERROJO_VIEJO segundos es de un programa que murió
    a medias y se retira.
    """
    hilos = _cerrojo_hilos(ruta)
    if not hilos.acquire(timeout=espera):
        raise TimeoutError(f"registro ocupado más de {espera:g} s")
    marca = ruta.with_name(ruta.name + ".lock")
    limite = time.monotonic() + espera
    fd = None
    try:
        while fd is None:
            try:
                fd = os.open(marca, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    if time.time() - marca.stat().st_mtime > CERROJO_VIEJO:
                        marca.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                if time.monotonic() >= limite:
                    raise TimeoutError(f"registro ocupado por otro programa más de {espera:g} s") from None
                time.sleep(0.02)
            except PermissionError:  # Windows: el .lock se está borrando en ese instante
                if time.monotonic() >= limite:
                    raise TimeoutError(f"registro ocupado por otro programa más de {espera:g} s") from None
                time.sleep(0.02)
        yield
    finally:
        if fd is not None:
            os.close(fd)
            try:
                marca.unlink()
            except OSError:
                pass
        hilos.release()


def _ultima_linea(ruta: Path) -> str | None:
    if not ruta.is_file():
        return None
    ultima = None
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            if linea.strip():
                ultima = linea
    return ultima


def anadir(ruta, evento: dict, clave: str | bytes | None = None, espera: float = ESPERA_MAX) -> dict:
    """Añade `evento` al final del registro y devuelve la entrada escrita (n, fecha, evento, anterior, huella).

    Seguro entre hilos y entre programas (`_cerrojo`, con espera máxima `espera`). Escribe una línea entera con
    `flush` y `fsync`: un corte deja como mucho una última línea incompleta, que `verificar` señala.
    """
    if not isinstance(evento, dict):
        raise TypeError("El evento tiene que ser un diccionario")
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    k = _clave(clave)
    with _cerrojo(ruta, espera):
        ultima = _ultima_linea(ruta)
        if ultima is None:
            n, anterior = 1, GENESIS
        else:
            previa = json.loads(ultima)
            n, anterior = int(previa["n"]) + 1, str(previa["huella"])
        cuerpo = {"n": n, "fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  "evento": evento, "anterior": anterior}
        entrada = {**cuerpo, "huella": _huella(cuerpo, k)}
        with open(ruta, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
    return entrada


def leer(ruta) -> list[dict]:
    """Las entradas del registro, en orden (vacío si no existe). Lanza ValueError si una línea no es JSON."""
    ruta = Path(ruta)
    if not ruta.is_file():
        return []
    with open(ruta, encoding="utf-8") as f:
        return [json.loads(linea) for linea in f if linea.strip()]


def verificar(ruta, clave: str | bytes | None = None, huella_esperada: str | None = None) -> Verificacion:
    """Recorre la cadena y dice si está íntegra o en qué línea se rompe. Solo lee; nunca lanza."""
    ruta = Path(ruta)
    v = Verificacion(archivo=str(ruta))
    k = _clave(clave)
    anterior = GENESIS
    try:
        lineas = ruta.read_text(encoding="utf-8").splitlines() if ruta.is_file() else []
    except (OSError, UnicodeDecodeError) as e:
        return v.model_copy(update={"integro": False, "primera_alterada": 1, "motivo": f"no se puede leer: {e}"})
    numero = 0
    for numero, linea in enumerate((x for x in lineas if x.strip()), start=1):
        def roto(motivo: str) -> Verificacion:
            return v.model_copy(update={"entradas": numero - 1, "integro": False, "primera_alterada": numero,
                                        "motivo": motivo, "huella_final": anterior})
        try:
            entrada = json.loads(linea)
            cuerpo = {c: entrada[c] for c in ("n", "fecha", "evento", "anterior")}
            huella = str(entrada["huella"])
        except (ValueError, KeyError, TypeError):
            return roto("la línea no es una entrada válida (JSON roto o campos que faltan)")
        if cuerpo["n"] != numero:
            return roto(f"número de entrada {cuerpo['n']}, se esperaba {numero} (falta, sobra o se movió una línea)")
        if cuerpo["anterior"] != anterior:
            return roto("no enlaza con la línea anterior (se borró, cambió o movió una línea)")
        if not hmac.compare_digest(_huella(cuerpo, k), huella):
            return roto("la huella no coincide con el contenido (se editó la línea" +
                        (" o la clave no es la misma)" if k else ")"))
        anterior = huella
    v = v.model_copy(update={"entradas": numero, "huella_final": anterior})
    if huella_esperada and not hmac.compare_digest(huella_esperada, anterior):
        return v.model_copy(update={"integro": False, "primera_alterada": numero + 1,
                                    "motivo": "la huella final no es la anotada: faltan entradas del final"})
    return v


def huella_final(ruta, clave: str | bytes | None = None) -> str:
    """La huella de la última entrada: anotada fuera, permite detectar que se borraron líneas del final."""
    return verificar(ruta, clave).huella_final


def anotar(carpeta, accion: str, k: str, datos: dict | None = None) -> dict | None:
    """Una línea para conectar el registro: añade {"accion", "clave", **datos} a `carpeta/revision_registro.jsonl`.

    NUNCA lanza: si la cadena falla (disco, permisos, cerrojo ocupado), lo anota en el log y devuelve None, para que
    la decisión o el deshacer funcionen igual. Llamar DESPUÉS de escribir `revision.json` con éxito.
        revision.guardar → anotar(carpeta, "decidir", k, decision.model_dump(mode="json", exclude_none=True))
        servidor.quitar  → anotar(carpeta, "deshacer", k)            (solo si había decisión y se borró)
    """
    try:
        return anadir(Path(carpeta) / ARCHIVO, {"accion": accion, "clave": k, **(datos or {})})
    except Exception as e:  # noqa: BLE001 — el registro nunca rompe la revisión
        _log.error("registro encadenado: no se pudo anotar %s (%s)", accion, type(e).__name__)
        return None


def decisiones_vigentes(entradas: list[dict]) -> dict[str, dict]:
    """{clave del hallazgo: último evento «decidir»} tras aplicar los «deshacer» en orden."""
    vigentes: dict[str, dict] = {}
    for entrada in entradas:
        evento = entrada.get("evento") or {}
        k = evento.get("clave")
        if not k:
            continue
        if evento.get("accion") == "deshacer":
            vigentes.pop(k, None)
        elif evento.get("accion") == "decidir":
            vigentes[k] = {**evento, "fecha_registro": entrada.get("fecha"), "n": entrada.get("n")}
    return vigentes


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m src.seguridad.registro",
                                description="Comprueba un registro encadenado (solo lee).")
    p.add_argument("accion", choices=["verificar"])
    p.add_argument("ruta", help="Archivo .jsonl del registro")
    p.add_argument("--huella", help="Huella final anotada, para detectar líneas borradas del final")
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    v = verificar(a.ruta, huella_esperada=a.huella)
    print(v.resumen())
    return 0 if v.integro else 1


if __name__ == "__main__":
    sys.exit(main())
