"""Auditar desde Veld: lotes de PDF subidos, su criba y una ejecución del grafo en un subproceso.

- Lote: `datos/entradas/<id>/`, con los PDF en sus subcarpetas (la familia sale del nombre de la carpeta, «01_…»).
  El id lo genera el servidor. La criba del lote (`src/criba.py`, sin Azure) se guarda en `criba.json` dentro del
  lote, con rutas relativas a la carpeta del proyecto; a la página van relativas al lote, nunca rutas de la máquina.
- Ejecución: `python -m src.grafo --lista … --sin-criba --criba-previa … --salida salidas/ejecuciones/<id>` en un
  subproceso, con PYTHONHASHSEED=0 (CSV reproducible) y una sola a la vez. Al terminar bien (código 0, informe.json
  y progreso «terminado»), `carpeta` pasa a ser la de esa ejecución y el servidor la sirve; si falla o se cancela,
  sigue la de antes.
- El lanzador (`subprocess.Popen` por defecto) se sustituye en los tests: no hace falta Azure ni el grafo real.

Los errores son `ErrorAnalisis(codigo HTTP, frase)`: la frase va a la página tal cual, sin rutas ni trazas.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from src.config import DATOS, RAIZ, SALIDAS
from src.esquemas import Criba, EntradaCriba

ENTRADAS = DATOS / "entradas"
EJECUCIONES = SALIDAS / "ejecuciones"
MAX_ARCHIVO = 50 * 1024 * 1024  # el mayor PDF del corpus pesa 0,5 MB; un escaneado de 100 páginas, unos 20 MB
MAX_LOTE = 500 * 1024 * 1024  # el corpus entero (75 PDF) pesa 14 MB
MAX_ARCHIVOS = 500  # por lote
MAX_RUTA = 400  # caracteres de la ruta relativa
MAX_NIVELES = 8  # subcarpetas + archivo
TROZO = 1024 * 1024
LINEAS_LOG = 40
CABECERA_PDF = b"%PDF-"
CRIBA = "criba.json"
LISTA = "lista.txt"
CONSOLA = "consola.log"  # salida estándar y de errores del subproceso (lo de antes de que exista ejecucion.log)
RE_LOTE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
PROHIBIDOS = set('<>:"|?*')  # «:» también quita las unidades («C:») y los flujos alternativos de NTFS
RESERVADOS = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}
EN_CURSO, TERMINADO, ERROR, CANCELADO = "en_curso", "terminado", "error", "cancelado"


class ErrorAnalisis(Exception):
    def __init__(self, codigo: int, frase: str):
        super().__init__(frase)
        self.codigo = codigo


# ---------------------------------------------------------------- Rutas

def limpiar_ruta(ruta: str | None) -> str:
    """Ruta relativa de un PDF dentro del lote ('familia/archivo.pdf'), o ErrorAnalisis(400). Admite «\\» como
    separador; rechaza «..», «.», rutas absolutas, unidades, caracteres de control y de Windows no válidos, nombres
    reservados (CON, NUL…), ocultos («.x», __MACOSX: la criba no los vería) y lo que no acaba en .pdf."""
    if not ruta or len(ruta) > MAX_RUTA:
        raise ErrorAnalisis(400, "Ruta del archivo vacía o demasiado larga")
    if any(ord(c) < 32 or ord(c) == 127 for c in ruta):
        raise ErrorAnalisis(400, "La ruta del archivo tiene caracteres de control")
    ruta = ruta.replace("\\", "/")
    if ruta.startswith("/"):
        raise ErrorAnalisis(400, "La ruta del archivo tiene que ser relativa al lote")
    partes = [p for p in ruta.split("/") if p]
    if not partes or len(partes) > MAX_NIVELES:
        raise ErrorAnalisis(400, f"La ruta del archivo no puede tener más de {MAX_NIVELES - 1} subcarpetas")
    for p in partes:
        if p in (".", ".."):
            raise ErrorAnalisis(400, "La ruta del archivo no puede tener «.» ni «..»")
        if PROHIBIDOS & set(p):
            raise ErrorAnalisis(400, "La ruta del archivo tiene caracteres no válidos (< > : \" | ? *)")
        if p != p.rstrip(" .") or p != p.lstrip(" "):
            raise ErrorAnalisis(400, "Un nombre de la ruta empieza por espacio o acaba en espacio o punto")
        if p.split(".")[0].lower() in RESERVADOS:
            raise ErrorAnalisis(400, f"«{p}» es un nombre reservado en Windows")
        if p.startswith(".") or p == "__MACOSX":
            raise ErrorAnalisis(400, "La ruta del archivo tiene una carpeta o un archivo oculto")
        if len(p.encode("utf-8")) > 255:
            raise ErrorAnalisis(400, "Un nombre de la ruta es demasiado largo")
    if not partes[-1].lower().endswith(".pdf"):
        raise ErrorAnalisis(400, "Solo se suben archivos .pdf")
    return "/".join(partes)


def _nombre(e: EntradaCriba) -> str:
    return f"{e.carpeta}/{e.archivo}" if e.carpeta else e.archivo


def _desde_raiz(ruta: Path) -> str:
    """La ruta relativa a la carpeta del proyecto (con la que el grafo se ejecuta) o, si queda fuera, la absoluta: va a
    la lista del subproceso, que no se sirve nunca."""
    try:
        return ruta.resolve().relative_to(RAIZ).as_posix()
    except ValueError:
        return str(ruta.resolve())


def _escribir(destino: Path, texto: str) -> None:
    tmp = destino.with_name(f".{destino.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, destino)


def sin_rutas_maquina(texto: str) -> str:
    """Una línea del log sin rutas de esta máquina: la carpeta del proyecto se quita (queda 'datos/…') y cualquier
    otra ruta absoluta se queda solo en su último nombre."""
    for base in (RAIZ, Path.home()):
        for forma in {str(base), base.as_posix()}:
            texto = re.sub(re.escape(forma) + r"[\\/]?", "", texto, flags=re.IGNORECASE)
    texto = re.sub(r"(?:\b[A-Za-z]:[\\/]|\\\\)[^\s\"'<>|]*", lambda m: re.split(r"[\\/]", m.group(0).rstrip("\\/"))[-1],
                   texto)
    return re.sub(r"(?<![\w.~])/(?:home|Users|tmp|var|mnt|opt|private|root|srv)/[^\s\"'<>|]*",
                  lambda m: m.group(0).rstrip("/").rsplit("/", 1)[-1], texto)


def ultimas_lineas(archivo: Path, n: int = LINEAS_LOG) -> list[str]:
    try:
        with open(archivo, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 64 * 1024))
            texto = f.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    return [sin_rutas_maquina(x) for x in texto.splitlines()[-n:] if x.strip()]


def leer_progreso(carpeta: Path) -> dict:
    try:
        datos = json.loads((carpeta / "progreso.json").read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- Ejecución

def lanzar_proceso(orden: list[str], cwd: Path, env: dict, salida) -> subprocess.Popen:
    return subprocess.Popen(orden, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=salida, stderr=subprocess.STDOUT)


@dataclass
class Ejecucion:
    id: str
    carpeta: Path
    proceso: subprocess.Popen
    archivos: int
    auditor: bool
    figuras: bool
    inicio: float = field(default_factory=time.time)
    estado: str = EN_CURSO  # el final lo pone `_vigilar`
    codigo: int | None = None
    cancelada: bool = False
    vigilante: threading.Thread | None = None


class Analisis:
    """Lotes, criba y la ejecución en curso del servidor. `carpeta` es la carpeta de salidas que se sirve."""

    def __init__(self, carpeta: Path, entradas: Path = ENTRADAS, ejecuciones: Path = EJECUCIONES,
                 lanzar: Callable[..., subprocess.Popen] = lanzar_proceso,
                 faltan: Callable[[str], list[str]] | None = None):
        self.carpeta = Path(carpeta)
        self.entradas, self.ejecuciones = Path(entradas), Path(ejecuciones)
        self._lanzar = lanzar
        if faltan is None:
            from src.servicios import faltan
        self._faltan = faltan
        self._cerrojo = threading.Lock()  # la ejecución y el cambio de carpeta
        self._lotes: dict[str, threading.Lock] = {}  # subir y cribar un mismo lote no se pisan
        self.ejecucion: Ejecucion | None = None

    # ------------------------------------------------ Servicios

    def servicios(self) -> dict[str, bool]:
        """Solo sí o no por servicio (nunca valores)."""
        return {"chat": not self._faltan("chat"), "vision": not self._faltan("visión"), "ocr": not self._faltan("OCR")}

    # ------------------------------------------------ Lotes

    def crear_lote(self) -> dict:
        self.entradas.mkdir(parents=True, exist_ok=True)
        for _ in range(5):
            id_ = f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
            try:
                (self.entradas / id_).mkdir()
                return {"id": id_}
            except FileExistsError:
                continue
        raise ErrorAnalisis(500, "No se ha podido crear el lote: repite")

    def _lote(self, id_: str) -> Path:
        if not RE_LOTE.match(id_ or "") or not (self.entradas / id_).is_dir():
            raise ErrorAnalisis(404, "No existe ese lote: crea uno nuevo")
        return self.entradas / id_

    def _cerrojo_lote(self, id_: str) -> threading.Lock:
        with self._cerrojo:
            return self._lotes.setdefault(id_, threading.Lock())

    def _en_marcha(self, id_: str | None = None) -> bool:
        """Hasta que `_vigilar` la cierra (y, si ha ido bien, cambia la carpeta), la ejecución sigue en marcha."""
        e = self.ejecucion
        return e is not None and e.estado == EN_CURSO and (id_ is None or e.id == id_)

    def subir(self, id_: str, ruta: str | None, largo: int, leer: Callable[[int], bytes]) -> dict:
        """Guarda un PDF del lote en `ruta` (relativa; las subcarpetas se conservan). `leer(n)` da el cuerpo."""
        lote = self._lote(id_)
        rel = limpiar_ruta(ruta)
        if largo <= 0:
            raise ErrorAnalisis(400, "El archivo está vacío")
        if largo > MAX_ARCHIVO:
            raise ErrorAnalisis(413, f"El archivo pasa de {MAX_ARCHIVO // (1024 * 1024)} MB")
        destino = lote / rel
        with self._cerrojo_lote(id_):
            # Contra enlaces o uniones dentro del lote: se resuelve la carpeta existente más cercana, dentro del cerrojo.
            # Fuera, otra subida podía estar creando esa misma carpeta y, en Windows, resolver una ruta a medio crear
            # daba a veces otra forma de la ruta (un «sale del lote» falso, 1 de cada 6 subidas del corpus).
            existente = next(p for p in (destino.parent, *destino.parent.parents) if p.is_dir())
            try:
                existente.resolve().relative_to(lote.resolve())
            except ValueError:
                raise ErrorAnalisis(400, "La ruta del archivo sale del lote") from None
            if self._en_marcha(id_):
                raise ErrorAnalisis(409, "Ese lote se está auditando: espera a que acabe o cancela")
            actuales = {p: p.stat().st_size for p in lote.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"}
            previo = next((t for p, t in actuales.items() if os.path.normcase(p) == os.path.normcase(destino)), None)
            if previo is None and len(actuales) >= MAX_ARCHIVOS:
                raise ErrorAnalisis(413, f"El lote ya tiene {MAX_ARCHIVOS} archivos")
            if sum(actuales.values()) - (previo or 0) + largo > MAX_LOTE:
                raise ErrorAnalisis(413, f"El lote pasaría de {MAX_LOTE // (1024 * 1024)} MB")
            destino.parent.mkdir(parents=True, exist_ok=True)
            tmp = lote / f".subiendo-{secrets.token_hex(4)}"  # oculto: la criba no lo ve si se queda a medias
            try:
                with open(tmp, "wb") as f:  # se lee entero (≤ MAX_ARCHIVO) para que la respuesta llegue siempre
                    quedan = largo
                    while quedan:
                        trozo = leer(min(TROZO, quedan))
                        if not trozo:
                            raise ErrorAnalisis(400, "El archivo ha llegado incompleto")
                        f.write(trozo)
                        quedan -= len(trozo)
                with open(tmp, "rb") as f:
                    if f.read(len(CABECERA_PDF)) != CABECERA_PDF:
                        raise ErrorAnalisis(400, "No es un PDF: no empieza por %PDF-")
                os.replace(tmp, destino)
            finally:
                tmp.unlink(missing_ok=True)
            (lote / CRIBA).unlink(missing_ok=True)  # la criba anterior ya no vale
        return {"ruta": rel, "tamano": largo, "archivos": len(actuales) + (previo is None),
                "bytes": sum(actuales.values()) - (previo or 0) + largo}

    # ------------------------------------------------ Criba

    def cribar(self, id_: str) -> dict:
        """La criba del lote (`src.criba`), guardada en el lote. A la página, con rutas relativas al lote."""
        from src import criba as cr

        lote = self._lote(id_)
        with self._cerrojo_lote(id_):
            resultado = cr.cribar([lote])
            disco = resultado.model_copy(update={"entradas": [
                e.model_copy(update={"ruta": _desde_raiz(Path(e.ruta)) if _dentro(Path(e.ruta)) else _nombre(e)})
                for e in resultado.entradas]})
            _escribir(lote / CRIBA, disco.model_dump_json(indent=2))
        return publica(resultado)

    def _criba_guardada(self, id_: str) -> Criba:
        lote = self._lote(id_)
        try:
            return Criba.model_validate_json((lote / CRIBA).read_bytes())
        except (OSError, ValueError):
            self.cribar(id_)
            return Criba.model_validate_json((lote / CRIBA).read_bytes())

    # ------------------------------------------------ Auditar

    def auditar(self, id_: str, cuerpo: dict) -> dict:
        lote = self._lote(id_)
        elegidos = cuerpo.get("archivos")
        if not isinstance(elegidos, list) or not elegidos or not all(isinstance(a, str) for a in elegidos):
            raise ErrorAnalisis(400, "Di qué archivos se auditan: «archivos», una lista de rutas del lote")
        opciones = {k: cuerpo.get(k, True) for k in ("auditor", "figuras")}
        if not all(isinstance(v, bool) for v in opciones.values()):
            raise ErrorAnalisis(400, "«auditor» y «figuras» tienen que ser true o false")
        rutas = []
        for a in elegidos:
            try:
                rutas.append(limpiar_ruta(a))
            except ErrorAnalisis:
                raise ErrorAnalisis(400, "Hay archivos que no son del lote") from None
        rutas = list(dict.fromkeys(rutas))
        with self._cerrojo:
            if self._en_marcha():
                raise ErrorAnalisis(409, "Ya hay una auditoría en marcha: espera a que acabe o cancélala")
        criba = self._criba_guardada(id_)
        por_nombre = {_nombre(e): e for e in criba.entradas}
        if ajenos := [a for a in rutas if a not in por_nombre]:
            raise ErrorAnalisis(400, f"No son archivos del lote: {', '.join(ajenos[:5])}")
        if no := [a for a in rutas if not por_nombre[a].auditable]:
            raise ErrorAnalisis(400, f"No se pueden auditar (no son PDF o no se abren): {', '.join(no[:5])}")
        servicios = self.servicios()
        auditor = opciones["auditor"] and servicios["chat"]
        figuras = opciones["figuras"] and servicios["vision"]
        salida = self.ejecuciones / id_
        with self._cerrojo:
            if self._en_marcha():
                raise ErrorAnalisis(409, "Ya hay una auditoría en marcha: espera a que acabe o cancélala")
            salida.mkdir(parents=True, exist_ok=True)
            for viejo in ("progreso.json", "ejecucion.log", CONSOLA):  # que no se lea el de una ejecución anterior
                (salida / viejo).unlink(missing_ok=True)
            _escribir(salida / LISTA, "".join(f"{_desde_raiz(lote / a)}\n" for a in rutas))
            shutil.copyfile(lote / CRIBA, salida / CRIBA)
            orden = [sys.executable, "-m", "src.grafo", "--lista", _desde_raiz(salida / LISTA), "--sin-criba",
                     "--criba-previa", _desde_raiz(salida / CRIBA), "--salida", _desde_raiz(salida)]
            orden += [] if auditor else ["--sin-auditor"]
            orden += [] if figuras else ["--sin-figuras"]
            env = {**os.environ, "PYTHONHASHSEED": "0", "PYTHONIOENCODING": "utf-8"}
            consola = open(salida / CONSOLA, "wb")
            try:
                proceso = self._lanzar(orden, cwd=RAIZ, env=env, salida=consola)
            except OSError as e:
                raise ErrorAnalisis(500, f"No se ha podido lanzar la auditoría ({type(e).__name__})") from None
            finally:
                consola.close()  # el subproceso tiene su propia copia
            e = Ejecucion(id_, salida, proceso, len(rutas), auditor, figuras)
            e.vigilante = threading.Thread(target=self._vigilar, args=(e,), daemon=True, name=f"veld-{id_}")
            self.ejecucion = e
            e.vigilante.start()
        avisos = []
        if opciones["auditor"] and not auditor:
            avisos.append("El chat de Azure no está configurado: se audita sin el auditor (solo reglas)")
        if opciones["figuras"] and not figuras:
            avisos.append("La visión de Azure no está configurada: se audita sin mirar las figuras")
        return {**self.estado(), "avisos": avisos}

    def _vigilar(self, e: Ejecucion) -> None:
        """Espera al subproceso y deja su final en `e`, en progreso.json y, si ha ido bien, en `carpeta`."""
        codigo = e.proceso.wait()
        with self._cerrojo:
            e.codigo = codigo
            progreso = leer_progreso(e.carpeta)
            if e.cancelada:
                e.estado = CANCELADO
                self._cerrar_progreso(e, progreso, CANCELADO, "Cancelada desde Veld")
            elif codigo == 0 and progreso.get("estado") == TERMINADO and (e.carpeta / "informe.json").is_file():
                e.estado = TERMINADO
                self.carpeta = e.carpeta
            else:
                e.estado = ERROR
                if progreso.get("estado") == ERROR and progreso.get("error"):
                    return  # el grafo ya ha dicho por qué
                motivo = ("La auditoría ha terminado, pero el CSV no ha pasado la validación"
                          if progreso.get("estado") == TERMINADO else "La auditoría se ha parado antes de acabar")
                self._cerrar_progreso(e, progreso, ERROR, f"{motivo} (código {codigo})")

    def _cerrar_progreso(self, e: Ejecucion, progreso: dict, estado: str, error: str) -> None:
        datos = {"estado": estado, "etapa": None, "orden": 0, "total": 0, "etapas": [],
                 "inicio": datetime.fromtimestamp(e.inicio).isoformat(timespec="seconds"),
                 "segundos": round(time.time() - e.inicio, 1), "documentos": e.archivos, "descartados": 0, **progreso}
        try:  # hasta ahora, desde el arranque del grafo (el «segundos» de progreso es el de su última etapa)
            desde = datetime.fromisoformat(progreso["inicio"]).timestamp()
        except (KeyError, TypeError, ValueError):
            desde = e.inicio
        segundos = max(round(time.time() - desde, 1), progreso.get("segundos") or 0)
        datos.update(estado=estado, error=error, segundos=segundos, actualizado=datetime.now().isoformat(timespec="seconds"))
        try:
            _escribir(e.carpeta / "progreso.json", json.dumps(datos, ensure_ascii=False, indent=2))
        except OSError:
            pass

    def cancelar(self) -> dict:
        with self._cerrojo:
            e = self.ejecucion
            if not self._en_marcha() or e.proceso.poll() is not None:  # la segunda: acaba de terminar sola
                raise ErrorAnalisis(409, "No hay ninguna auditoría en marcha")
            e.cancelada = True
            e.proceso.terminate()
        e.vigilante.join(15)
        if e.vigilante.is_alive():  # no ha muerto con terminate
            e.proceso.kill()
            e.vigilante.join(15)
        return self.estado()

    # ------------------------------------------------ Estado

    def estado(self) -> dict:
        """Lo que enseña la página mientras audita: estado, etapa, orden, total, segundos y el final del log."""
        with self._cerrojo:
            e = self.ejecucion
            sirviendo = self.carpeta.name if self.carpeta.parent == self.ejecuciones else None
            if e is None:
                return {"id": None, "estado": "ninguna", "sirviendo": sirviendo}
            progreso = leer_progreso(e.carpeta)
            vivo = e.estado == EN_CURSO
        log = ultimas_lineas(e.carpeta / "ejecucion.log") or ultimas_lineas(e.carpeta / CONSOLA)
        return {
            "id": e.id,
            "estado": EN_CURSO if vivo else e.estado,
            "etapa": progreso.get("etapa"),
            "etapas": [x for x in progreso.get("etapas") or [] if isinstance(x, str)],  # v1.4: la lista que pinta la página
            "orden": progreso.get("orden", 0),
            "total": progreso.get("total", 0),
            "segundos": progreso.get("segundos", round(time.time() - e.inicio, 1)),
            "inicio": progreso.get("inicio") or datetime.fromtimestamp(e.inicio).isoformat(timespec="seconds"),
            "documentos": progreso.get("documentos", e.archivos),
            "descartados": progreso.get("descartados", 0),
            "error": None if vivo else progreso.get("error"),
            "codigo": e.codigo,
            "auditor": e.auditor,
            "figuras": e.figuras,
            "sirviendo": sirviendo,
            "log": log,
        }


def _dentro(ruta: Path) -> bool:
    try:
        ruta.resolve().relative_to(RAIZ)
        return True
    except ValueError:
        return False


def publica(criba: Criba) -> dict:
    """La criba para la página: cada `ruta`, relativa al lote ('familia/archivo.pdf'); nada de la máquina."""
    return criba.model_copy(update={"entradas": [e.model_copy(update={"ruta": _nombre(e)})
                                                 for e in criba.entradas]}).model_dump(mode="json")
