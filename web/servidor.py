"""Servidor de la interfaz web (Veld) · puesto 4, acordado con el puesto 5.

Sirve `web/index.html` y, de la carpeta de salidas, solo los tres JSON que lee la página. Guarda las decisiones del
revisor en `revision.json` con las mismas funciones que el panel de Streamlit (`src/informe/revision.py`), así que las
dos interfaces comparten archivo y clave. No ejecuta el grafo, no llama a Azure y no regenera `respuestas.csv`.

Ejecutar: python -m web.servidor [--salidas DIR] [--puerto 8000]   → http://localhost:8000
Rutas:
  GET  /                          la página
  GET  /salidas/<archivo>.json    informe.json, documentos_info.json, revision.json (nada más)
  GET  /api/estado                {"asistente": true|false, "hallazgos": n}
  POST /api/revision              {"id", "documento", "estado": aprobado|rechazado|pendiente, "revisor", "comentario"}
                                  «pendiente» deshace la decisión (la quita de revision.json)
  POST /api/ayuda                 {"id", "documento", "modo": explicar|corregir} → ayuda de Azure OpenAI (web/ayuda.py)
                                  Solo si el chat de Azure está configurado en .env y no se arranca con --sin-ia
"""

from __future__ import annotations

import argparse
import json
import logging
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from src.config import SALIDAS
from src.esquemas import InformeAuditoria
from src.informe import indexar
from src.informe.revision import ARCHIVO, clave, decidir, guardar, leer
from web.ayuda import Asistente, AyudaNoDisponible

PAGINA = Path(__file__).resolve().parent / "index.html"
PUBLICOS = ("informe.json", "documentos_info.json", ARCHIVO)  # lo único de salidas/ que se sirve
MAX_CUERPO = 64 * 1024
_ESCRIBIENDO = Lock()  # dos revisores a la vez no se pisan revision.json


def cargar_informe(carpeta: Path) -> InformeAuditoria:
    return InformeAuditoria.model_validate_json((carpeta / "informe.json").read_bytes())


def registrar(carpeta: Path, cuerpo: dict) -> dict:
    """Aplica una decisión de la página. ValueError con el motivo si no se puede (la página lo enseña)."""
    estado = cuerpo.get("estado")
    if estado not in ("aprobado", "rechazado", "pendiente"):
        raise ValueError("Estado no válido: aprobado, rechazado o pendiente")
    informe = cargar_informe(carpeta)
    h = next((x for x in informe.hallazgos if x.id == cuerpo.get("id")), None)
    # Los H-xxx cambian en cada ejecución: si el documento no cuadra, la página tiene un informe viejo
    if h is None or (cuerpo.get("documento") and h.documento and h.documento != cuerpo["documento"]):
        raise LookupError("Ese aviso ya no está en informe.json: recarga la página")
    indice = indexar(informe.requisitos)
    k = clave(h, indice)
    with _ESCRIBIENDO:
        if estado == "pendiente":
            quitar(carpeta, k)
            return {"clave": k, "estado": "pendiente"}
        d = decidir(h, indice, estado, str(cuerpo.get("revisor") or ""), str(cuerpo.get("comentario") or ""))
        guardar(carpeta, k, d)
    return {"clave": k, **d.model_dump(mode="json", exclude_none=True)}


def quitar(carpeta: Path, k: str) -> None:
    """Deshacer: la decisión sale del archivo, sin tocar las demás (misma escritura atómica que `guardar`)."""
    decisiones = leer(carpeta)
    if decisiones.pop(k, None) is None:
        return
    provisional = carpeta / f"{ARCHIVO}.tmp"
    provisional.write_text(json.dumps({x: d.model_dump(mode="json", exclude_none=True) for x, d in sorted(decisiones.items())},
                                      indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(provisional, carpeta / ARCHIVO)
    try:  # registro encadenado aparte (src/seguridad/registro.py), solo tras borrar con éxito; nunca rompe el deshacer
        from src.seguridad.registro import anotar

        anotar(carpeta, "deshacer", k)
    except Exception as e:  # noqa: BLE001 — la misma línea que revision.guardar: solo el tipo de error
        logging.getLogger("auditoria").error("revision_registro: %s", type(e).__name__)


def asistente_configurado() -> bool:
    """True si .env tiene lo que necesita el chat de Azure (solo los nombres de las variables, sin llamar)."""
    from src.servicios import faltan

    return not faltan("chat")


def crear_manejador(carpeta: Path, asistente: Asistente | None = None) -> type[BaseHTTPRequestHandler]:
    carpeta = Path(carpeta)

    class Manejador(BaseHTTPRequestHandler):
        server_version = "Veld"

        def log_message(self, formato, *args):  # una línea por petición, sin cuerpos (pueden llevar nombres); ASCII: consola cp1252
            print(f"{self.command} {self.path.split('?')[0]} -> {args[1] if len(args) > 1 else ''}", flush=True)

        def _enviar(self, codigo: int, datos: bytes, tipo: str) -> None:
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(datos)

        def _json(self, codigo: int, objeto) -> None:
            self._enviar(codigo, json.dumps(objeto, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            ruta = self.path.split("?")[0].split("#")[0]
            if ruta in ("/", "/index.html"):
                return self._enviar(200, PAGINA.read_bytes(), "text/html; charset=utf-8")
            if ruta == "/api/estado":
                try:
                    n = len(cargar_informe(carpeta).hallazgos)
                except (OSError, ValueError):
                    n = None
                return self._json(200, {"asistente": asistente is not None, "hallazgos": n})
            nombre = ruta.removeprefix("/salidas/")
            if ruta.startswith("/salidas/") and nombre in PUBLICOS:  # lista cerrada: ni rutas ni otros archivos
                archivo = carpeta / nombre
                if archivo.is_file():
                    return self._enviar(200, archivo.read_bytes(), "application/json; charset=utf-8")
            return self._json(404, {"error": "No encontrado"})

        def do_POST(self):
            ruta = self.path.split("?")[0]
            if ruta not in ("/api/revision", "/api/ayuda") or (ruta == "/api/ayuda" and asistente is None):
                return self._json(404, {"error": "No encontrado"})
            try:
                largo = int(self.headers.get("Content-Length") or 0)
                if not 0 < largo <= MAX_CUERPO:
                    raise ValueError("Petición vacía o demasiado grande")
                cuerpo = json.loads(self.rfile.read(largo))
                if not isinstance(cuerpo, dict):
                    raise ValueError("Se esperaba un objeto JSON")
                if ruta == "/api/ayuda":
                    return self._json(200, asistente.responder(cargar_informe(carpeta), cuerpo))
                return self._json(200, registrar(carpeta, cuerpo))
            except AyudaNoDisponible as e:
                return self._json(503, {"error": str(e)})
            except LookupError as e:
                return self._json(409, {"error": str(e)})
            except FileNotFoundError:
                return self._json(404, {"error": "No hay informe.json en la carpeta de salidas"})
            except ValueError as e:  # incluye JSON roto, revisor vacío y revision.json dañado
                return self._json(400, {"error": str(e)})

    return Manejador


def main() -> None:
    p = argparse.ArgumentParser(description="Interfaz web de la auditoría (Veld)")
    p.add_argument("--salidas", default=str(SALIDAS), help="carpeta con informe.json (por defecto salidas/)")
    p.add_argument("--puerto", type=int, default=8000)
    p.add_argument("--host", default="127.0.0.1", help="127.0.0.1 = solo este equipo")
    p.add_argument("--sin-ia", action="store_true", help="sin la ayuda de Azure OpenAI aunque .env la tenga")
    args = p.parse_args()
    carpeta = Path(args.salidas).resolve()
    if not (carpeta / "informe.json").is_file():
        print(f"Aviso: {carpeta} no tiene informe.json; la página abrirá en modo demo. "
              "Antes: python -m src.grafo datos/corpus (o --demo)", flush=True)
    asistente = None if args.sin_ia or not asistente_configurado() else Asistente()
    servidor = ThreadingHTTPServer((args.host, args.puerto), crear_manejador(carpeta, asistente))
    print(f"Veld en http://localhost:{args.puerto} | datos: {carpeta} | ayuda IA: {'si' if asistente else 'no'}"
          " | Ctrl+C para parar", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()


if __name__ == "__main__":
    main()
