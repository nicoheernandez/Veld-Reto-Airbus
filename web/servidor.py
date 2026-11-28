"""Servidor de la interfaz web (Veld) · puesto 4, acordado con el puesto 5.

Sirve `web/index.html` y, de la carpeta de salidas, solo los tres JSON que lee la página. Guarda las decisiones del
revisor en `revision.json` con las mismas funciones que el panel de Streamlit (`src/informe/revision.py`), así que las
dos interfaces comparten archivo y clave. Nunca regenera `respuestas.csv` ni `respuestas_entrega.csv`.
El grafo solo lo ejecuta en un subproceso cuando la página lanza una auditoría («Nueva auditoría», web/analisis.py), y
Azure solo se llama desde ese subproceso y desde la ayuda (POST /api/ayuda, si el chat está configurado y sin --sin-ia).

Ejecutar: python -m web.servidor [--salidas DIR] [--puerto 8000] [--conservar 20]   → http://localhost:8000
Rutas:
  GET  /                          la página
  GET  /salidas/<archivo>.json    informe.json, documentos_info.json, revision.json (nada más); informe.json lleva la
                                  cabecera X-Veld-Ejecucion con el identificador de la ejecución que se sirve
  GET  /api/estado                {"asistente": true|false, "hallazgos": n, "ejecucion": identificador o null}
  POST /api/revision              {"id", "documento", "estado": aprobado|rechazado|pendiente, "revisor", "comentario"}
                                  «pendiente» deshace la decisión (la quita de revision.json)
  POST /api/ayuda                 {"id", "documento", "modo": explicar|corregir} → ayuda de Azure OpenAI (web/ayuda.py)
                                  Solo si el chat de Azure está configurado en .env y no se arranca con --sin-ia
  Las tres que escriben (/api/revision, /api/entrega, /api/ayuda) llevan además "ejecucion": el identificador que la
  página recibió con su informe.json. Si no es el de la ejecución que sirve ahora el servidor (o falta): 409
  {"error": "La ejecución ha cambiado: recarga la página", "recargar": true}, sin escribir nada.
API de datos (contrato v1.1, sección 7; la lógica está en web/datos.py):
  GET  /api/resumen               totales con las decisiones aplicadas
  GET  /api/hallazgos             filtros familia, documento, tipo, veredicto, clausula, origen, salud, estado_revision,
                                  texto; paginación limite/desde
  GET  /api/hallazgos/<id>?documento=   detalle (409 si el aviso ya no está)
  GET  /api/documentos            fichas con requisitos, hallazgos, auditado y salud (null sin semáforo)
  GET  /api/informe.html          informe regenerado con las decisiones
  POST /api/revision              además: "estado": "corregido" con "correccion" {veredicto, tipo, ubicacion, clausula,
                                  justificacion}
  POST /api/entrega               {"alcance": todo|aprobados} → respuestas_revisado.csv y respuestas_entrega_revisado.csv
                                  (la única ruta que escribe CSV; nunca toca respuestas.csv ni respuestas_entrega.csv)
Auditar desde la página (la lógica está en web/analisis.py):
  GET  /api/estado                además "servicios": {"chat", "vision", "ocr"}, solo true o false
  POST /api/lotes                 crea un lote en datos/entradas/<lote>/ → {"id", "max_ruta"} (el id lo pone el
                                  servidor; max_ruta: lo que cabe en la ruta relativa de un PDF sin pasar de MAX_PATH)
  PUT  /api/lotes/<lote>/archivos?ruta=<ruta relativa>   el PDF en el cuerpo (application/pdf y Origin propio
                                  obligatorios); conserva las subcarpetas
  POST /api/lotes/<lote>/criba    la criba del lote (src.criba), con rutas relativas al lote
  POST /api/lotes/<lote>/auditar  {"archivos": [rutas del lote], "auditor": bool, "figuras": bool} → lanza el grafo
                                  en un subproceso, en una carpeta nueva (salidas/ejecuciones/<lote>/<ejecucion>);
                                  409 si ya hay una en marcha
  GET  /api/ejecucion             id (de la ejecución), lote, estado, etapa, orden, total, segundos y el final del log
  POST /api/ejecucion/cancelar    termina el subproceso (progreso.json queda «cancelado»)
  Al terminar bien, el servidor pasa a servir esa carpeta; si falla o se cancela, sigue con la de antes. Ctrl+C en la
  consola del servidor no le llega al grafo (otro grupo de procesos): lo para el servidor y queda «cancelado».
Un solo Veld a la vez (`arrancar`): el puerto, exclusivo también en Windows, y el cerrojo de salidas/ejecuciones. Si
otro tiene cualquiera de los dos, sale con una frase sin tocar nada. Solo entonces, las ejecuciones que quedaron en
marcha porque su servidor murió (sin Ctrl+C) quedan «interrumpida» y, si su proceso sigue vivo, se termina (en Windows
el subproceso muere con el servidor: Job Object); y se borran las ejecuciones que pasan de --conservar (20).
Solo su propia página (contrato v1.3, §6): Host 127.0.0.1, localhost o [::1] (o el de --host) con su puerto, si no 403;
en POST, además, Origin de esos mismos (o ninguno; si no, 403) y Content-Type application/json (si no, 415). En PUT, el
Origin es obligatorio (403) y el Content-Type, application/pdf (415). El tipo se compara entero (con parámetros
opcionales tras «;»), no por el principio. Una conexión que no manda nada en TIMEOUT segundos se cierra.
"""

from __future__ import annotations

import argparse
import errno
import json
import logging
import os
import re
import socket
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from contextlib import nullcontext
from urllib.parse import parse_qs, unquote

from src.config import SALIDAS
from src.esquemas import InformeAuditoria
from src.informe import indexar
from src.informe.revision import ARCHIVO, clave, decidir, guardar, leer
from web import datos
from web.analisis import (CONSERVAR, DIAS_LOTE, WINDOWS, Analisis, CarpetaOcupada, ErrorAnalisis, identificador,
                          tomar_cerrojo)
from web.ayuda import Asistente, AyudaNoDisponible

PAGINA = Path(__file__).resolve().parent / "index.html"
PUBLICOS = ("informe.json", "documentos_info.json", ARCHIVO)  # lo único de salidas/ que se sirve
MAX_CUERPO = 64 * 1024
MAX_DRENAR = 8 * 1024 * 1024  # un cuerpo rechazado se lee y se tira hasta aquí; más grande, se cierra la conexión
TIMEOUT = 30  # segundos sin recibir nada en una conexión (también a mitad de una subida): se cierra
ESCRITURAS = ("/api/revision", "/api/ayuda", "/api/entrega")  # llevan "ejecucion" (409 si ha cambiado)
CAMBIADA = "La ejecución ha cambiado: recarga la página"
CABECERA_EJECUCION = "X-Veld-Ejecucion"
RE_ARCHIVOS = re.compile(r"/api/lotes/([^/]+)/archivos")
RE_LOTE_ACCION = re.compile(r"/api/lotes/([^/]+)/(criba|auditar)")
_ESCRIBIENDO = datos.ESCRIBIENDO  # dos revisores a la vez no se pisan revision.json; tampoco una entrega
_sin_cerrojo = nullcontext()  # las lecturas no esperan a nadie (los JSON se sustituyen con os.replace)
LECTURAS = {"/api/resumen": lambda c, q: datos.resumen(c), "/api/hallazgos": datos.hallazgos,
            "/api/documentos": datos.documentos}


def cargar_informe(carpeta: Path) -> InformeAuditoria:
    ruta = carpeta / "informe.json"
    if not ruta.is_file():  # la frase va a la página: sin rutas de esta máquina
        raise FileNotFoundError("No hay informe.json en la carpeta de salidas")
    return InformeAuditoria.model_validate_json(ruta.read_bytes())


def registrar(carpeta: Path, cuerpo: dict) -> dict:
    """Aplica una decisión de la página. ValueError con el motivo si no se puede (la página lo enseña)."""
    estado = cuerpo.get("estado")
    if estado not in ("aprobado", "rechazado", "pendiente", "corregido"):
        raise ValueError("Estado no válido: aprobado, rechazado, corregido o pendiente")
    campos = datos.correccion(cuerpo)  # solo con «corregido»; ValueError si no encaja
    informe = cargar_informe(carpeta)
    h = next((x for x in informe.hallazgos if x.id == cuerpo.get("id")), None)
    # Los H-xxx cambian en cada ejecución: si el documento no cuadra, la página tiene un informe viejo
    if h is None or (cuerpo.get("documento") and h.documento and h.documento != cuerpo["documento"]):
        raise LookupError("Ese aviso ya no está en informe.json: recarga la página")
    indice = indexar(informe.requisitos)
    k = clave(h, indice)
    with _ESCRIBIENDO:
        try:
            if estado == "pendiente":
                quitar(carpeta, k)
                return {"clave": k, "estado": "pendiente"}
            # «corregido» es aprobar con campos cambiados (revision.decidir); sin ningún cambio real queda «aprobado»
            d = decidir(h, indice, "aprobado" if estado == "corregido" else estado, str(cuerpo.get("revisor") or ""),
                        str(cuerpo.get("comentario") or ""), campos=campos)
            guardar(carpeta, k, d)
        except PermissionError:  # Windows no deja sustituir un archivo abierto en otro programa → 409 (en _datos)
            raise PermissionError(f"{ARCHIVO} está abierto en otro programa: ciérralo y repite") from None
    # Un «No cumple» sin ninguna cita no llega aquí: decidir da ValueError (400), así que nunca sale en el CSV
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


LOCALES = ("127.0.0.1", "localhost", "[::1]")


def tipo_exacto(cabecera: str | None, tipo: str) -> bool:
    """Content-Type `tipo` entero, con parámetros opcionales detrás de «;» (application/json; charset=utf-8)."""
    return (cabecera or "").split(";", 1)[0].strip().lower() == tipo


def crear_manejador(carpeta: Path, asistente: Asistente | None = None,
                    host: str | None = None, analisis: Analisis | None = None) -> type[BaseHTTPRequestHandler]:
    """`host`: el de --host, que también vale en Host y Origin además de 127.0.0.1, localhost y [::1].
    `analisis`: lotes y ejecuciones (por defecto, en datos/entradas y salidas/ejecuciones); su `carpeta` es la que se
    sirve y cambia al terminar bien una auditoría lanzada desde la página."""
    analisis = analisis or Analisis(Path(carpeta))
    nombres = set(LOCALES)

    def analisis_id(c: Path, informe: bytes) -> str:
        return identificador(analisis.etiqueta(c) or "salidas", informe)
    if host:
        nombres.add(f"[{host}]" if ":" in host and not host.startswith("[") else host.lower())

    class Manejador(BaseHTTPRequestHandler):
        server_version = "Veld"
        timeout = TIMEOUT  # StreamRequestHandler lo pone en el socket: una subida a medias no ocupa un hilo para siempre

        def _ajena(self, post: bool, tipo: str = "application/json", con_origen: bool = False) -> bool:
            """Solo su propia página: Host de este equipo (contra el DNS rebinding) y, en POST y PUT, su Origin y su
            tipo de contenido (un fetch no-cors con text/plain desde otra web no tiene preflight). `con_origen`: sin
            Origin también es 403 (la subida de PDF). Si no, responde y da True."""
            puerto = self.server.server_address[1]
            validos = {f"{n}:{puerto}" for n in nombres}
            if (self.headers.get("Host") or "").strip().lower() not in validos:
                return self._rechazar(post, 403, "Petición rechazada: Veld solo atiende a su propia página "
                                                 f"(http://127.0.0.1:{puerto} o http://localhost:{puerto})")
            if not post:
                return False
            origen = self.headers.get("Origin")
            if origen is None and con_origen:
                return self._rechazar(post, 403, "Petición rechazada: la subida de archivos solo se acepta desde la "
                                                 "página de Veld (falta Origin)")
            if origen is not None and origen.strip().lower() not in {f"http://{v}" for v in validos}:
                return self._rechazar(post, 403, "Petición rechazada: viene de otra web, no de la página de Veld")
            if not tipo_exacto(self.headers.get("Content-Type"), tipo):
                frase = "en JSON" if tipo == "application/json" else f"como {tipo}"  # la de JSON, la del contrato
                return self._rechazar(post, 415, f"La petición tiene que ir {frase} (Content-Type: {tipo})")
            return False

        def _rechazar(self, post: bool, codigo: int, frase: str) -> bool:
            if post:
                self._tirar_cuerpo()
            self._json(codigo, {"error": frase})
            return True

        def _tirar_cuerpo(self, leidos: int = 0) -> None:
            """Se lee el cuerpo sin usarlo: si se cierra sin leerlo, Windows corta la conexión antes de la respuesta.
            Si es muy grande, no se lee y la conexión se cierra después de responder."""
            try:
                quedan = int(self.headers.get("Content-Length") or 0) - leidos
            except ValueError:
                quedan = 0
            if quedan > MAX_DRENAR:
                self.close_connection = True
                return
            try:
                while quedan > 0:
                    trozo = self.rfile.read(min(quedan, 64 * 1024))
                    if not trozo:
                        break
                    quedan -= len(trozo)
            except OSError:
                self.close_connection = True

        def log_message(self, formato, *args):  # una línea por petición, sin cuerpos (pueden llevar nombres); ASCII: consola cp1252
            # sin petición leída (p. ej. el timeout de una conexión callada) no hay command ni path
            ruta = (getattr(self, "path", "") or "").split("?")[0]
            print(f"{getattr(self, 'command', None) or '-'} {ruta} -> {args[1] if len(args) > 1 else ''}", flush=True)

        def _enviar(self, codigo: int, datos: bytes, tipo: str, cabeceras: dict | None = None) -> None:
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            for k, v in (cabeceras or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(datos)

        def _json(self, codigo: int, objeto) -> None:
            self._enviar(codigo, json.dumps(objeto, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _datos(self, funcion, *args, html: bool = False, carpeta: Path | None = None):
            """Una ruta de la API de datos, con los errores del contrato (400, 404, 409) y sin trazas. `carpeta`: la
            de la ejecución comprobada (las que escriben); si no, la que se sirve ahora."""
            try:
                with _ESCRIBIENDO if funcion is datos.entregar else _sin_cerrojo:
                    r = funcion(carpeta or analisis.carpeta, *args)
            except FileNotFoundError as e:
                return self._json(404, {"error": str(e) or "No hay informe: ejecuta el grafo primero"})
            except (PermissionError, LookupError) as e:  # archivo abierto en otro programa; aviso que ya no está
                return self._json(409, {"error": str(e)})
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            except Exception as e:  # noqa: BLE001 - la página enseña la frase; el tipo, solo en la consola
                print(f"error en {self.path.split('?')[0]}: {type(e).__name__}", flush=True)
                return self._json(500, {"error": "Error interno del servidor: repite o revisa la consola"})
            if html:
                return self._enviar(200, r.encode("utf-8"), "text/html; charset=utf-8")
            return self._json(200, r)

        def do_GET(self):
            if self._ajena(post=False):
                return
            ruta, _, consulta = self.path.split("#")[0].partition("?")
            q = parse_qs(consulta, keep_blank_values=True)
            if ruta in LECTURAS:
                return self._datos(LECTURAS[ruta], q)
            if ruta.startswith("/api/hallazgos/") and (id_ := unquote(ruta.removeprefix("/api/hallazgos/"))):
                return self._datos(datos.detalle, id_, (q.get("documento") or [None])[-1])
            if ruta == "/api/informe.html":
                return self._datos(datos.informe_html, html=True)
            if ruta in ("/", "/index.html"):
                return self._enviar(200, PAGINA.read_bytes(), "text/html; charset=utf-8")
            if ruta == "/api/estado":
                carpeta, ejecucion = analisis.servida()
                try:
                    n = len(cargar_informe(carpeta).hallazgos)
                except (OSError, ValueError):
                    n = None
                return self._json(200, {"asistente": asistente is not None, "hallazgos": n, "ejecucion": ejecucion,
                                        "servicios": analisis.servicios()})
            if ruta == "/api/ejecucion":
                return self._analisis(analisis.estado)
            nombre = ruta.removeprefix("/salidas/")
            if ruta.startswith("/salidas/") and nombre in PUBLICOS:  # lista cerrada: ni rutas ni otros archivos
                carpeta = analisis.carpeta
                try:
                    contenido = (carpeta / nombre).read_bytes()
                except OSError:
                    return self._json(404, {"error": "No encontrado"})
                extra = {}
                if nombre == "informe.json":  # el identificador va con los mismos bytes que lee la página
                    extra[CABECERA_EJECUCION] = analisis_id(carpeta, contenido)
                return self._enviar(200, contenido, "application/json; charset=utf-8", extra)
            return self._json(404, {"error": "No encontrado"})

        def _analisis(self, funcion, *args, leidos: int = 0):
            """Una ruta de web/analisis.py: ErrorAnalisis lleva su código y su frase; lo demás, 500 sin trazas."""
            try:
                return self._json(200, funcion(*args))
            except ErrorAnalisis as e:
                self._tirar_cuerpo(leidos() if callable(leidos) else leidos)
                return self._json(e.codigo, {"error": str(e)})
            except Exception as e:  # noqa: BLE001 - la página enseña la frase; el tipo, solo en la consola
                print(f"error en {self.path.split('?')[0]}: {type(e).__name__}", flush=True)
                self._tirar_cuerpo(leidos() if callable(leidos) else leidos)
                return self._json(500, {"error": "Error interno del servidor: repite o revisa la consola"})

        def do_PUT(self):
            ruta, _, consulta = self.path.split("#")[0].partition("?")
            m = RE_ARCHIVOS.fullmatch(ruta)
            if self._ajena(post=True, tipo="application/pdf", con_origen=True):
                return
            if not m:
                return self._rechazar(True, 404, "No encontrado")
            if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
                return self._rechazar(True, 411, "Hace falta Content-Length (sin envío por trozos)")
            try:
                largo = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._rechazar(True, 400, "Content-Length no válido")
            leidos, roto = 0, False

            def leer(n: int) -> bytes:
                nonlocal leidos, roto
                try:
                    trozo = self.rfile.read(n)
                except OSError:  # timeout o conexión cortada: no se intenta leer el resto, se cierra al responder
                    roto = self.close_connection = True
                    raise
                leidos += len(trozo)
                return trozo

            ruta_rel = (parse_qs(consulta, keep_blank_values=True).get("ruta") or [None])[-1]
            return self._analisis(analisis.subir, unquote(m.group(1)), ruta_rel, largo, leer,
                                  leidos=lambda: largo if roto else leidos)

        def _post_analisis(self, ruta: str) -> bool:
            """Las rutas POST de web/analisis.py (cuerpo JSON opcional). False si la ruta no es de las suyas."""
            m = RE_LOTE_ACCION.fullmatch(ruta)
            if ruta not in ("/api/lotes", "/api/ejecucion/cancelar") and not m:
                return False
            try:
                largo = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                largo = -1
            if not 0 <= largo <= MAX_CUERPO:
                self._rechazar(True, 400, "Petición demasiado grande")
                return True
            try:
                cuerpo = json.loads(self.rfile.read(largo)) if largo else {}
            except ValueError:
                cuerpo = None
            if not isinstance(cuerpo, dict):
                self._json(400, {"error": "Se esperaba un objeto JSON"})
                return True
            if ruta == "/api/lotes":
                self._analisis(analisis.crear_lote, leidos=largo)
            elif ruta == "/api/ejecucion/cancelar":
                self._analisis(analisis.cancelar, leidos=largo)
            elif m.group(2) == "criba":
                self._analisis(analisis.cribar, unquote(m.group(1)), leidos=largo)
            else:
                self._analisis(analisis.auditar, unquote(m.group(1)), cuerpo, leidos=largo)
            return True

        def do_POST(self):
            if self._ajena(post=True):
                return
            ruta = self.path.split("?")[0]
            if self._post_analisis(ruta):
                return
            if ruta not in ("/api/revision", "/api/ayuda", "/api/entrega") or (ruta == "/api/ayuda" and asistente is None):
                return self._json(404, {"error": "No encontrado"})
            try:
                largo = int(self.headers.get("Content-Length") or 0)
                if not 0 < largo <= MAX_CUERPO:
                    raise ValueError("Petición vacía o demasiado grande")
                cuerpo = json.loads(self.rfile.read(largo))
                if not isinstance(cuerpo, dict):
                    raise ValueError("Se esperaba un objeto JSON")
                # La ejecución que tiene cargada la página tiene que ser la que se sirve: si no, escribiría en otra
                # (los H-xxx y los documentos se repiten entre ejecuciones con otros hallazgos). Sin informe.json no hay
                # ejecución: sigue y da el 404 de siempre.
                carpeta, actual = analisis.servida()
                if actual is not None and cuerpo.get("ejecucion") != actual:
                    return self._json(409, {"error": CAMBIADA, "recargar": True})
                if ruta == "/api/entrega":
                    return self._datos(datos.entregar, cuerpo, carpeta=carpeta)
                if ruta == "/api/revision":  # mismos errores que la API de datos (400, 404, 409, 500 en JSON)
                    return self._datos(registrar, cuerpo, carpeta=carpeta)
                return self._json(200, asistente.responder(cargar_informe(carpeta), cuerpo))
            except AyudaNoDisponible as e:
                return self._json(503, {"error": str(e)})
            except LookupError as e:
                return self._json(409, {"error": str(e)})
            except FileNotFoundError:
                return self._json(404, {"error": "No hay informe.json en la carpeta de salidas"})
            except ValueError as e:  # incluye JSON roto, revisor vacío y revision.json dañado
                return self._json(400, {"error": str(e)})
            except Exception as e:  # noqa: BLE001 - la ayuda nunca deja a la página sin respuesta JSON
                if ruta != "/api/ayuda":
                    raise
                return self._json(503, {"error": f"El asistente no ha podido responder ahora ({type(e).__name__}). "
                                                  "La revisión sigue funcionando."})

    return Manejador


class Servidor(ThreadingHTTPServer):
    """Un solo Veld por puerto. En Windows, SO_REUSEADDR deja que un segundo servidor enlace el mismo puerto (y se
    reparten las conexiones): aquí no se pone y se pide SO_EXCLUSIVEADDRUSE. Fuera de Windows, SO_REUSEADDR solo
    permite reutilizar un puerto en TIME_WAIT, no dos servidores a la vez."""

    allow_reuse_address = not WINDOWS

    def server_bind(self):
        if WINDOWS and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


PUERTO_OCUPADO = (errno.EADDRINUSE, errno.EACCES, 10048, 10013)  # 10048/10013: WSAEADDRINUSE y WSAEACCES (exclusivo)


def arrancar(analisis: Analisis, host: str, puerto: int, asistente: Asistente | None = None):
    """El puerto, luego el cerrojo de la carpeta de ejecuciones y solo entonces `recuperar` y `limpiar`: un segundo
    Veld (mismo puerto u otro) sale con SystemExit y una frase antes de tocar ninguna ejecución.
    Devuelve (servidor, cerrojo); el cerrojo se suelta al cerrarlo (o al morir el proceso)."""
    try:
        servidor = Servidor((host, puerto), crear_manejador(analisis.carpeta, asistente, host=host, analisis=analisis))
    except OSError as e:
        if e.errno in PUERTO_OCUPADO or getattr(e, "winerror", None) in PUERTO_OCUPADO:
            raise SystemExit(f"Error: el puerto {puerto} ya está en uso (¿hay otro Veld abierto?). Ciérralo o usa "
                             "--puerto con otro número. No se ha tocado nada.") from None
        raise
    try:
        cerrojo = tomar_cerrojo(analisis.ejecuciones)
    except CarpetaOcupada as e:
        servidor.server_close()
        raise SystemExit(f"Error: {e}. No se ha tocado nada.") from None
    except BaseException:
        servidor.server_close()
        raise
    for e in analisis.recuperar():  # el servidor que la lanzó murió (sin Ctrl+C) con la auditoría en marcha
        print(f"Auditoria interrumpida al pararse el servidor: {e}", flush=True)
    analisis.limpiar(al_arrancar=True)
    return servidor, cerrojo


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Interfaz web de la auditoría (Veld)")
    p.add_argument("--salidas", default=str(SALIDAS), help="carpeta con informe.json (por defecto salidas/)")
    p.add_argument("--puerto", type=int, default=8000)
    p.add_argument("--host", default="127.0.0.1", help="127.0.0.1 = solo este equipo")
    p.add_argument("--sin-ia", action="store_true", help="sin la ayuda de Azure OpenAI aunque .env la tenga")
    p.add_argument("--conservar", type=int, default=CONSERVAR, metavar="N",
                   help=f"ejecuciones de la página que se guardan (por defecto {CONSERVAR}); al arrancar y al terminar "
                        "cada una se borran las más antiguas y los lotes sin ejecuciones de más de "
                        f"{DIAS_LOTE} días (nunca la que se sirve ni la que está en curso)")
    args = p.parse_args(argv)
    if args.conservar < 0:
        p.error("--conservar tiene que ser 0 o más")
    carpeta = Path(args.salidas).resolve()
    if not (carpeta / "informe.json").is_file():
        print(f"Aviso: {carpeta} no tiene informe.json; la página abrirá en modo demo. "
              "Antes: python -m src.grafo datos/corpus (o --demo)", flush=True)
    asistente = None if args.sin_ia or not asistente_configurado() else Asistente()
    analisis = Analisis(carpeta, conservar=args.conservar)
    servidor, cerrojo = arrancar(analisis, args.host, args.puerto, asistente)
    print(f"Veld en http://localhost:{servidor.server_address[1]} | datos: {carpeta} | ayuda IA: "
          f"{'si' if asistente else 'no'} | Ctrl+C para parar", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()
        # una auditoría lanzada desde la página no se queda huérfana: «cancelado», con la frase de la parada
        if analisis.parar():
            print("Auditoria en marcha cancelada al parar el servidor", flush=True)
        cerrojo.close()


if __name__ == "__main__":
    main()
