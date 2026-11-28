"""Auditar desde Veld: lotes de PDF subidos, su criba y una ejecución del grafo en un subproceso.

- Lote: `datos/entradas/<lote>/`, con los PDF en sus subcarpetas (la familia sale del nombre de la carpeta, «01_…»).
  El id lo genera el servidor. La criba del lote (`src/criba.py`, sin Azure) se guarda en `criba.json` dentro del
  lote, con rutas relativas a la carpeta del proyecto; a la página van relativas al lote, nunca rutas de la máquina.
- Ejecución: cada una tiene su id y su carpeta, `salidas/ejecuciones/<lote>/<ejecucion>/`, que empieza vacía (sin
  `revision.json`). `python -m src.grafo --lista … --sin-criba --criba-previa … --salida <esa carpeta>` corre en un
  subproceso, con PYTHONHASHSEED=0 (CSV reproducible) y una sola a la vez. Al terminar bien (código 0, informe.json y
  progreso «terminado»), `carpeta` pasa a ser la de esa ejecución y el servidor la sirve; si falla o se cancela, sigue
  la de antes. Nunca se escribe en la carpeta que se está sirviendo.
- `proceso.json` (pid y hora de creación del subproceso) deja saber, al arrancar otra vez el servidor, qué ejecuciones
  se quedaron a medias (`recuperar`): si su proceso sigue vivo y es el mismo, se termina; se marcan «interrumpida».
  En Windows, además, el subproceso va en un Job Object que lo mata cuando muere el servidor, aunque sea a la fuerza.
- El lanzador (`subprocess.Popen` por defecto) se sustituye en los tests: no hace falta Azure ni el grafo real.

Los errores son `ErrorAnalisis(codigo HTTP, frase)`: la frase va a la página tal cual, sin rutas ni trazas.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import secrets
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
WINDOWS = os.name == "nt"
MAX_RUTA_WINDOWS = 259  # MAX_PATH (260) menos el nulo final, en unidades UTF-16 como las cuenta Windows
MAX_CARPETA_WINDOWS = 247  # CreateDirectory deja sitio a un nombre 8.3 (MAX_PATH - 12 - el nulo)
TROZO = 1024 * 1024
LINEAS_LOG = 40
CABECERA_PDF = b"%PDF-"
CRIBA = "criba.json"
LISTA = "lista.txt"
CONSOLA = "consola.log"  # salida estándar y de errores del subproceso (lo de antes de que exista ejecucion.log)
PROCESO = "proceso.json"
RE_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")  # lotes y ejecuciones
RE_LOTE = RE_ID
PROHIBIDOS = set('<>:"|?*')  # «:» también quita las unidades («C:») y los flujos alternativos de NTFS
# Controles de dirección (pueden hacer que «gpj.pdf» se vea como «fdp.jpg»): U+202A–U+202E, U+2066–U+2069 y las marcas
# U+200E, U+200F y U+061C
BIDI = {*map(chr, range(0x202A, 0x202F)), *map(chr, range(0x2066, 0x206A)), "\u200e", "\u200f", "\u061c"}
RESERVADOS = {"con", "prn", "aux", "nul", "conin$", "conout$",
              *(f"{d}{i}" for d in ("com", "lpt") for i in [*"0123456789", "\u00b9", "\u00b2", "\u00b3"])}
LARGA_WINDOWS = "La ruta del archivo es demasiado larga para Windows: acorta los nombres o quita subcarpetas"
EN_CURSO, TERMINADO, ERROR, CANCELADO, INTERRUMPIDA = "en_curso", "terminado", "error", "cancelado", "interrumpida"
INTERRUMPIDA_FRASE = "El servidor se paró con la auditoría en marcha"


class ErrorAnalisis(Exception):
    def __init__(self, codigo: int, frase: str):
        super().__init__(frase)
        self.codigo = codigo


# ---------------------------------------------------------------- Rutas

def _reservado(nombre: str) -> bool:
    """CON, NUL, COM1, LPT¹, CONIN$…: Windows los trata como dispositivos con cualquier extensión («con.pdf») y aunque
    lleven espacios o puntos antes de ella («con .pdf»)."""
    return nombre.split(".")[0].rstrip(" .").lower() in RESERVADOS


def limpiar_ruta(ruta: str | None) -> str:
    """Ruta relativa de un PDF dentro del lote ('familia/archivo.pdf'), o ErrorAnalisis(400). Admite «\\» como
    separador; rechaza «..», «.», rutas absolutas, unidades, caracteres de control (también los de dirección) y de
    Windows no válidos, nombres reservados (CON, NUL, COM¹, CONIN$…), ocultos («.x», __MACOSX) y lo que no acaba en
    .pdf. La página (`motivoRuta` en web/index.html) aplica las mismas reglas."""
    if not ruta or len(ruta) > MAX_RUTA:
        raise ErrorAnalisis(400, "Ruta del archivo vacía o demasiado larga")
    if any(ord(c) < 32 or ord(c) == 127 for c in ruta):
        raise ErrorAnalisis(400, "La ruta del archivo tiene caracteres de control")
    if BIDI & set(ruta):
        raise ErrorAnalisis(400, "La ruta del archivo tiene caracteres que cambian la dirección del texto")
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
        if _reservado(p):
            raise ErrorAnalisis(400, f"«{p}» es un nombre reservado en Windows")
        if p.startswith(".") or p == "__MACOSX":
            raise ErrorAnalisis(400, "La ruta del archivo tiene una carpeta o un archivo oculto")
        if len(p.encode("utf-8")) > 255:
            raise ErrorAnalisis(400, "Un nombre de la ruta es demasiado largo")
    if not partes[-1].lower().endswith(".pdf"):
        raise ErrorAnalisis(400, "Solo se suben archivos .pdf")
    return "/".join(partes)


def _utf16(texto: str) -> int:
    return len(texto.encode("utf-16-le")) // 2


def max_ruta(lote: Path) -> int:
    """Caracteres (UTF-16) que le caben a la ruta relativa de un PDF de `lote` sin pasar de MAX_PATH en Windows. Sin
    Windows, MAX_RUTA. La página lo recibe al crear el lote y no manda lo que no cabe."""
    if not WINDOWS:
        return MAX_RUTA
    return max(0, min(MAX_RUTA, MAX_RUTA_WINDOWS - _utf16(os.path.abspath(lote)) - 1))


def _cabe_en_windows(lote: Path, rel: str) -> bool:
    if not WINDOWS:
        return True
    archivo = os.path.abspath(lote / rel)
    return _utf16(archivo) <= MAX_RUTA_WINDOWS and _utf16(os.path.dirname(archivo)) <= MAX_CARPETA_WINDOWS


def _demasiado_larga(err: OSError) -> bool:
    return err.errno == errno.ENAMETOOLONG or getattr(err, "winerror", None) in (3, 206)  # 3: ruta, 206: nombre


def _nombre(e: EntradaCriba) -> str:
    return f"{e.carpeta}/{e.archivo}" if e.carpeta else e.archivo


def _desde_raiz(ruta: Path) -> str:
    """La ruta relativa a la carpeta del proyecto (con la que el grafo se ejecuta) o, si queda fuera, la absoluta: va a
    la lista del subproceso, que no se sirve nunca."""
    try:
        return ruta.resolve().relative_to(RAIZ).as_posix()
    except ValueError:
        return str(ruta.resolve())


def _escribir(destino: Path, texto: str | bytes) -> None:
    tmp = destino.with_name(f".{destino.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    if isinstance(texto, bytes):
        tmp.write_bytes(texto)
    else:
        tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, destino)


# Una ruta absoluta de Windows («C:\…», «\\servidor\…»): las carpetas pueden tener espacios entre palabras («Mis
# documentos\»); el último nombre, no (se queda solo su primera palabra, que es lo que se conserva con lo que le sigue)
_PALABRA_WIN = r"[^\s\\/\"'<>|:*?]+"
_CARPETA_WIN = rf"{_PALABRA_WIN}(?: {_PALABRA_WIN})*[\\/]+"
RE_RUTA_WIN = re.compile(rf"(?:\b[A-Za-z]:[\\/]+|\\\\)(?:{_CARPETA_WIN})*[^\s\\/\"'<>|:*?]*")
_PALABRA_POSIX = r"[^\s/\"'<>|]+"
_CARPETA_POSIX = rf"{_PALABRA_POSIX}(?: {_PALABRA_POSIX})*/+"
RE_RUTA_POSIX = re.compile(rf"(?<![\w.~])/(?:home|Users|tmp|var|mnt|opt|private|root|srv)/(?:{_CARPETA_POSIX})*[^\s/\"'<>|]*")


def _ultimo(m: re.Match) -> str:
    return re.split(r"[\\/]", m.group(0).rstrip("\\/"))[-1]


def sin_rutas_maquina(texto: str) -> str:
    """Una línea del log sin rutas de esta máquina: la carpeta del proyecto se quita (queda 'datos/…') y cualquier
    otra ruta absoluta se queda solo en su último nombre, también con espacios en las carpetas."""
    for base in (RAIZ, Path.home()):
        for forma in {str(base), base.as_posix()}:
            texto = re.sub(re.escape(forma) + r"[\\/]?", "", texto, flags=re.IGNORECASE)
    return RE_RUTA_POSIX.sub(_ultimo, RE_RUTA_WIN.sub(_ultimo, texto))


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


# ---------------------------------------------------------------- Qué ejecución se sirve

_HUELLAS: dict[tuple, str] = {}


def identificador(etiqueta: str, informe: bytes) -> str:
    """El identificador de lo que se sirve: de qué carpeta es y la huella de su informe.json. Lo lleva la página en
    las peticiones que escriben; si ya no es el del servidor, 409 (la página tiene otra ejecución cargada)."""
    return f"{etiqueta}:{hashlib.sha256(informe).hexdigest()[:24]}"


# ---------------------------------------------------------------- Procesos

def lanzar_proceso(orden: list[str], cwd: Path, env: dict, salida) -> subprocess.Popen:
    return subprocess.Popen(orden, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=salida, stderr=subprocess.STDOUT)


if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
    _k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _k32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    _k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    _k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _CONSULTA, _TERMINAR, _SINCRONIZAR, _VIVO = 0x1000, 0x0001, 0x00100000, 259

    class _Basica(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class _Extendida(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _Basica), ("IoInfo", ctypes.c_uint64 * 6),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


def creado(pid: int | None) -> int | None:
    """Cuándo se creó el proceso `pid` (un número que no se repite para otro proceso con el mismo pid), o None si no
    está vivo o no se puede saber. Windows: GetProcessTimes; Linux: el campo 22 de /proc/<pid>/stat."""
    if not pid:
        return None
    if WINDOWS:
        h = _k32.OpenProcess(_CONSULTA, False, pid)
        if not h:
            return None
        try:
            codigo = wintypes.DWORD()
            if not _k32.GetExitCodeProcess(h, ctypes.byref(codigo)) or codigo.value != _VIVO:
                return None
            t = [wintypes.FILETIME() for _ in range(4)]
            if not _k32.GetProcessTimes(h, *map(ctypes.byref, t)):
                return None
            return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
        finally:
            _k32.CloseHandle(h)
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return int(stat.rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def _es_grafo(pid: int) -> bool:
    """En Linux, la línea de órdenes dice si es `src.grafo`; en Windows basta la hora de creación (`creado`)."""
    if WINDOWS:
        return True
    try:
        return b"src.grafo" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False


def terminar(pid: int, espera: float = 10) -> bool:
    """Termina el proceso `pid` y espera a que muera. True si ha muerto."""
    if WINDOWS:
        h = _k32.OpenProcess(_TERMINAR | _SINCRONIZAR | _CONSULTA, False, pid)
        if not h:
            return False
        try:
            _k32.TerminateProcess(h, 1)
            return _k32.WaitForSingleObject(h, int(espera * 1000)) == 0
        finally:
            _k32.CloseHandle(h)
    import signal

    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    limite = time.monotonic() + espera
    while time.monotonic() < limite:
        if creado(pid) is None:
            return True
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    return creado(pid) is None


class Atadura:
    """En Windows, un Job Object con «matar al cerrar»: los procesos que se le asignan mueren cuando se cierra su último
    handle, es decir, cuando muere el servidor, aunque sea por el administrador de tareas. Fuera de Windows no hace
    nada (al arrancar, `Analisis.recuperar` termina lo que haya quedado)."""

    def __init__(self):
        self._job = None
        if not WINDOWS:
            return
        job = _k32.CreateJobObjectW(None, None)
        info = _Extendida()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if job and _k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):  # 9: Extended
            self._job = job

    def atar(self, proceso) -> bool:
        handle = getattr(proceso, "_handle", None)
        return bool(self._job and handle and _k32.AssignProcessToJobObject(self._job, int(handle)))


# ---------------------------------------------------------------- Ejecución

@dataclass
class Ejecucion:
    id: str
    lote: str
    carpeta: Path
    proceso: subprocess.Popen | None  # None: una de antes de arrancar el servidor (`recuperar`)
    archivos: int
    auditor: bool
    figuras: bool
    inicio: float = field(default_factory=time.time)
    estado: str = EN_CURSO  # el final lo pone `_vigilar`
    codigo: int | None = None
    cancelada: bool = False
    vigilante: threading.Thread | None = None


def _nuevo_id() -> str:
    return f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"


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
        self._lotes: dict[str, threading.Lock] = {}  # subir, cribar y auditar un mismo lote no se pisan
        self._atadura: Atadura | None = None  # se crea con la primera ejecución
        self.ejecucion: Ejecucion | None = None

    # ------------------------------------------------ Servicios

    def servicios(self) -> dict[str, bool]:
        """Solo sí o no por servicio (nunca valores)."""
        return {"chat": not self._faltan("chat"), "vision": not self._faltan("visión"), "ocr": not self._faltan("OCR")}

    # ------------------------------------------------ Lo que se sirve

    def etiqueta(self, carpeta: Path) -> str | None:
        """'<lote>/<ejecucion>' si `carpeta` es una ejecución lanzada desde Veld; None si es la del arranque."""
        try:
            partes = Path(carpeta).relative_to(self.ejecuciones).parts
        except ValueError:
            return None
        return "/".join(partes) if len(partes) == 2 else None

    def servida(self) -> tuple[Path, str | None]:
        """(carpeta que se sirve, su identificador) o (carpeta, None) si aún no tiene informe.json."""
        with self._cerrojo:
            carpeta = self.carpeta
        ruta = carpeta / "informe.json"
        try:
            st = ruta.stat()
            k = (str(ruta), st.st_mtime_ns, st.st_size)
            if k not in _HUELLAS:
                if len(_HUELLAS) > 64:
                    _HUELLAS.clear()
                _HUELLAS[k] =identificador(self.etiqueta(carpeta) or "salidas", ruta.read_bytes())
            return carpeta, _HUELLAS[k]
        except OSError:
            return carpeta, None

    # ------------------------------------------------ Lotes

    def crear_lote(self) -> dict:
        self.entradas.mkdir(parents=True, exist_ok=True)
        for _ in range(5):
            id_ = _nuevo_id()
            try:
                (self.entradas / id_).mkdir()
                return {"id": id_, "max_ruta": max_ruta(self.entradas / id_)}
            except FileExistsError:
                continue
        raise ErrorAnalisis(500, "No se ha podido crear el lote: repite")

    def _lote(self, id_: str) -> Path:
        if not RE_ID.match(id_ or "") or not (self.entradas / id_).is_dir():
            raise ErrorAnalisis(404, "No existe ese lote: crea uno nuevo")
        return self.entradas / id_

    def _cerrojo_lote(self, id_: str) -> threading.Lock:
        with self._cerrojo:
            return self._lotes.setdefault(id_, threading.Lock())

    def _en_marcha(self, id_: str | None = None) -> bool:
        """Hasta que `_vigilar` la cierra (y, si ha ido bien, cambia la carpeta), la ejecución sigue en marcha."""
        e = self.ejecucion
        return e is not None and e.estado == EN_CURSO and (id_ is None or e.lote == id_)

    def _cupo(self, lote: Path, destino: Path, largo: int) -> tuple[int, int, int | None]:
        """(archivos, bytes) del lote y el tamaño de lo que hay en `destino`; ErrorAnalisis(413) si no cabe."""
        actuales = {p: p.stat().st_size for p in lote.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"}
        previo = next((t for p, t in actuales.items() if os.path.normcase(p) == os.path.normcase(destino)), None)
        if previo is None and len(actuales) >= MAX_ARCHIVOS:
            raise ErrorAnalisis(413, f"El lote ya tiene {MAX_ARCHIVOS} archivos")
        if sum(actuales.values()) - (previo or 0) + largo > MAX_LOTE:
            raise ErrorAnalisis(413, f"El lote pasaría de {MAX_LOTE // (1024 * 1024)} MB")
        return len(actuales), sum(actuales.values()), previo

    def subir(self, id_: str, ruta: str | None, largo: int, leer: Callable[[int], bytes]) -> dict:
        """Guarda un PDF del lote en `ruta` (relativa; las subcarpetas se conservan). `leer(n)` da el cuerpo.

        El cuerpo se lee a un temporal sin el cerrojo del lote: una subida lenta o a medias no para las demás ni la
        criba. El cerrojo solo se coge para comprobar el lote y mover el temporal a su sitio."""
        lote = self._lote(id_)
        rel = limpiar_ruta(ruta)
        if largo <= 0:
            raise ErrorAnalisis(400, "El archivo está vacío")
        if largo > MAX_ARCHIVO:
            raise ErrorAnalisis(413, f"El archivo pasa de {MAX_ARCHIVO // (1024 * 1024)} MB")
        destino = lote / rel
        if not _cabe_en_windows(lote, rel):
            raise ErrorAnalisis(400, LARGA_WINDOWS)
        if self._en_marcha(id_):
            raise ErrorAnalisis(409, "Ese lote se está auditando: espera a que acabe o cancela")
        self._cupo(lote, destino, largo)  # antes de leer nada: lo que no cabe no se recibe
        tmp = lote / f".subiendo-{secrets.token_hex(6)}"  # sin .pdf: la criba no lo ve si se queda a medias
        try:
            try:
                with open(tmp, "wb") as f:  # se lee entero (≤ MAX_ARCHIVO) para que la respuesta llegue siempre
                    quedan = largo
                    while quedan:
                        trozo = leer(min(TROZO, quedan))
                        if not trozo:
                            raise ErrorAnalisis(400, "El archivo ha llegado incompleto")
                        f.write(trozo)
                        quedan -= len(trozo)
            except OSError:  # incluye el timeout del socket
                raise ErrorAnalisis(400, "El archivo ha llegado incompleto") from None
            with open(tmp, "rb") as f:
                if f.read(len(CABECERA_PDF)) != CABECERA_PDF:
                    raise ErrorAnalisis(400, "No es un PDF: no empieza por %PDF-")
            with self._cerrojo_lote(id_):
                # Contra enlaces o uniones dentro del lote: se resuelve la carpeta existente más cercana, dentro del
                # cerrojo. Fuera, otra subida podía estar creando esa misma carpeta y, en Windows, resolver una ruta a
                # medio crear daba a veces otra forma de la ruta (un «sale del lote» falso, 1 de cada 6 subidas).
                existente = next(p for p in (destino.parent, *destino.parent.parents) if p.is_dir())
                try:
                    existente.resolve().relative_to(lote.resolve())
                except ValueError:
                    raise ErrorAnalisis(400, "La ruta del archivo sale del lote") from None
                if self._en_marcha(id_):
                    raise ErrorAnalisis(409, "Ese lote se está auditando: espera a que acabe o cancela")
                archivos, total, previo = self._cupo(lote, destino, largo)
                try:
                    destino.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(tmp, destino)
                except PermissionError:
                    raise ErrorAnalisis(409, "Ese archivo está abierto en otro programa: ciérralo y repite") from None
                except OSError as err:
                    if _demasiado_larga(err):
                        raise ErrorAnalisis(400, LARGA_WINDOWS) from None
                    raise
                (lote / CRIBA).unlink(missing_ok=True)  # la criba anterior ya no vale
        finally:
            tmp.unlink(missing_ok=True)
        return {"ruta": rel, "tamano": largo, "archivos": archivos + (previo is None),
                "bytes": total - (previo or 0) + largo}

    # ------------------------------------------------ Criba

    def _cribar(self, lote: Path) -> tuple[Criba, bytes]:
        """La criba del lote y lo que se guarda en criba.json (con el cerrojo del lote ya cogido)."""
        from src import criba as cr

        resultado = cr.cribar([lote])
        disco = resultado.model_copy(update={"entradas": [
            e.model_copy(update={"ruta": _desde_raiz(Path(e.ruta)) if _dentro(Path(e.ruta)) else _nombre(e)})
            for e in resultado.entradas]})
        datos = disco.model_dump_json(indent=2).encode("utf-8")
        _escribir(lote / CRIBA, datos)
        return resultado, datos

    def cribar(self, id_: str) -> dict:
        """La criba del lote (`src.criba`), guardada en el lote. A la página, con rutas relativas al lote."""
        lote = self._lote(id_)
        with self._cerrojo_lote(id_):
            resultado, _ = self._cribar(lote)
        return publica(resultado)

    def _criba_guardada(self, lote: Path) -> tuple[Criba, bytes]:
        """La criba de criba.json o, si no está o no vale, una nueva (con el cerrojo del lote ya cogido)."""
        try:
            datos = (lote / CRIBA).read_bytes()
            return Criba.model_validate_json(datos), datos
        except (OSError, ValueError):
            resultado, datos = self._cribar(lote)
            return Criba.model_validate_json(datos), datos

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
        if self._en_marcha():
            raise ErrorAnalisis(409, "Ya hay una auditoría en marcha: espera a que acabe o cancélala")
        # Con el cerrojo del lote, de la validación al lanzamiento: una subida no puede cambiar ni borrar criba.json
        # entre medias, y lo que se copia a la ejecución es lo mismo que se ha validado
        with self._cerrojo_lote(id_):
            criba, datos_criba = self._criba_guardada(lote)
            por_nombre = {_nombre(e): e for e in criba.entradas}
            if ajenos := [a for a in rutas if a not in por_nombre]:
                raise ErrorAnalisis(400, f"No son archivos del lote: {', '.join(ajenos[:5])}")
            if no := [a for a in rutas if not por_nombre[a].auditable]:
                raise ErrorAnalisis(400, "No se pueden auditar (no son PDF, no se abren, son duplicados o no tienen "
                                         f"código): {', '.join(no[:5])}")
            servicios = self.servicios()
            auditor = opciones["auditor"] and servicios["chat"]
            figuras = opciones["figuras"] and servicios["vision"]
            with self._cerrojo:
                if self._en_marcha():
                    raise ErrorAnalisis(409, "Ya hay una auditoría en marcha: espera a que acabe o cancélala")
                self.ejecucion = self._lanzar_ejecucion(id_, lote, rutas, datos_criba, auditor, figuras)
                self.ejecucion.vigilante.start()
        avisos = []
        if opciones["auditor"] and not auditor:
            avisos.append("El chat de Azure no está configurado: se audita sin el auditor (solo reglas)")
        if opciones["figuras"] and not figuras:
            avisos.append("La visión de Azure no está configurada: se audita sin mirar las figuras")
        return {**self.estado(), "avisos": avisos}

    def _lanzar_ejecucion(self, lote_id: str, lote: Path, rutas: list[str], datos_criba: bytes, auditor: bool,
                          figuras: bool) -> Ejecucion:
        """Carpeta nueva para la ejecución, su lista, su criba y el subproceso (con los dos cerrojos cogidos)."""
        try:
            (self.ejecuciones / lote_id).mkdir(parents=True, exist_ok=True)
            for _ in range(5):
                id_ = _nuevo_id()
                salida = self.ejecuciones / lote_id / id_
                try:
                    salida.mkdir()
                    break
                except FileExistsError:
                    continue
            else:
                raise ErrorAnalisis(500, "No se ha podido crear la carpeta de la ejecución: repite")
            _escribir(salida / LISTA, "".join(f"{_desde_raiz(lote / a)}\n" for a in rutas))
            _escribir(salida / CRIBA, datos_criba)
            orden = [sys.executable, "-m", "src.grafo", "--lista", _desde_raiz(salida / LISTA), "--sin-criba",
                     "--criba-previa", _desde_raiz(salida / CRIBA), "--salida", _desde_raiz(salida)]
            orden += [] if auditor else ["--sin-auditor"]
            orden += [] if figuras else ["--sin-figuras"]
            env = {**os.environ, "PYTHONHASHSEED": "0", "PYTHONIOENCODING": "utf-8"}
            consola = open(salida / CONSOLA, "wb")
        except OSError as err:
            raise ErrorAnalisis(500, f"No se ha podido preparar la ejecución ({type(err).__name__})") from None
        try:
            proceso = self._lanzar(orden, cwd=RAIZ, env=env, salida=consola)
        except OSError as err:
            raise ErrorAnalisis(500, f"No se ha podido lanzar la auditoría ({type(err).__name__})") from None
        finally:
            consola.close()  # el subproceso tiene su propia copia
        if self._atadura is None:
            self._atadura = Atadura()
        self._atadura.atar(proceso)
        anotar_proceso(salida, proceso)
        e = Ejecucion(id_, lote_id, salida, proceso, len(rutas), auditor, figuras)
        e.vigilante = threading.Thread(target=self._vigilar, args=(e,), daemon=True, name=f"veld-{id_}")
        return e

    def _vigilar(self, e: Ejecucion) -> None:
        """Espera al subproceso y deja su final en `e`, en progreso.json y, si ha ido bien, en `carpeta`."""
        codigo = e.proceso.wait()
        with self._cerrojo:
            e.codigo = codigo
            progreso = leer_progreso(e.carpeta)
            if e.cancelada:
                e.estado = CANCELADO
                _cerrar_progreso(e.carpeta, e.inicio, e.archivos, progreso, CANCELADO, "Cancelada desde Veld")
            elif codigo == 0 and progreso.get("estado") == TERMINADO and (e.carpeta / "informe.json").is_file():
                e.estado = TERMINADO
                self.carpeta = e.carpeta
            else:
                e.estado = ERROR
                if progreso.get("estado") == ERROR and progreso.get("error"):
                    return  # el grafo ya ha dicho por qué
                motivo = ("La auditoría ha terminado, pero el CSV no ha pasado la validación"
                          if progreso.get("estado") == TERMINADO else "La auditoría se ha parado antes de acabar")
                _cerrar_progreso(e.carpeta, e.inicio, e.archivos, progreso, ERROR, f"{motivo} (código {codigo})")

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

    # ------------------------------------------------ Al arrancar

    def recuperar(self) -> list[str]:
        """Las ejecuciones que quedaron en marcha cuando se paró el servidor (sin Ctrl+C: matado, apagón…). Si su
        proceso sigue vivo y es el mismo `src.grafo` que se lanzó (pid y hora de creación de `proceso.json`), se
        termina. Todas quedan «interrumpida» en su progreso.json. La última pasa a ser la que enseña
        /api/ejecucion. Devuelve '<lote>/<ejecucion>' de cada una. Nunca falla por un archivo abierto."""
        hechas = []
        for anotado in sorted(self.ejecuciones.glob(f"*/*/{PROCESO}")):
            carpeta = anotado.parent
            progreso = leer_progreso(carpeta)
            if progreso.get("estado") in (TERMINADO, ERROR, CANCELADO, INTERRUMPIDA):
                continue  # acabó (bien o mal) o ya se marcó
            try:
                datos = json.loads(anotado.read_text(encoding="utf-8"))
                pid, hora = int(datos.get("pid") or 0), datos.get("creado")
            except (OSError, ValueError, TypeError, AttributeError):
                pid, hora = 0, None
            terminado = False
            if pid and hora is not None and creado(pid) == hora and _es_grafo(pid):
                terminado = terminar(pid)
            frase = INTERRUMPIDA_FRASE + (": se ha terminado el proceso que seguía" if terminado else "")
            try:
                inicio = os.path.getmtime(anotado)
            except OSError:
                inicio = time.time()
            _cerrar_progreso(carpeta, inicio, int(progreso.get("documentos") or 0), progreso, INTERRUMPIDA, frase)
            hechas.append(carpeta)
        if hechas:
            c = hechas[-1]
            with self._cerrojo:
                if self.ejecucion is None:
                    self.ejecucion = Ejecucion(c.name, c.parent.name, c, None, 0, True, True, estado=INTERRUMPIDA)
        return [f"{c.parent.name}/{c.name}" for c in hechas]

    # ------------------------------------------------ Estado

    def estado(self) -> dict:
        """Lo que enseña la página mientras audita: estado, etapa, orden, total, segundos y el final del log."""
        with self._cerrojo:
            e = self.ejecucion
            sirviendo = self.etiqueta(self.carpeta)
            if e is None:
                return {"id": None, "estado": "ninguna", "sirviendo": sirviendo}
            progreso = leer_progreso(e.carpeta)
            vivo = e.estado == EN_CURSO
        log = ultimas_lineas(e.carpeta / "ejecucion.log") or ultimas_lineas(e.carpeta / CONSOLA)
        return {
            "id": e.id,
            "lote": e.lote,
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


def anotar_proceso(carpeta: Path, proceso) -> None:
    """`proceso.json`: pid y hora de creación del subproceso, para reconocerlo si el servidor muere sin cancelarlo."""
    pid = getattr(proceso, "pid", None)
    try:
        _escribir(carpeta / PROCESO, json.dumps({"pid": pid, "creado": creado(pid)}))
    except OSError:
        pass


def _cerrar_progreso(carpeta: Path, inicio: float, archivos: int, progreso: dict, estado: str, error: str) -> None:
    datos = {"estado": estado, "etapa": None, "orden": 0, "total": 0, "etapas": [],
             "inicio": datetime.fromtimestamp(inicio).isoformat(timespec="seconds"),
             "segundos": round(time.time() - inicio, 1), "documentos": archivos, "descartados": 0, **progreso}
    try:  # hasta ahora, desde el arranque del grafo (el «segundos» de progreso es el de su última etapa)
        desde = datetime.fromisoformat(progreso["inicio"]).timestamp()
    except (KeyError, TypeError, ValueError):
        desde = inicio
    segundos = max(round(time.time() - desde, 1), progreso.get("segundos") or 0)
    datos.update(estado=estado, error=error, segundos=segundos, actualizado=datetime.now().isoformat(timespec="seconds"))
    try:
        _escribir(carpeta / "progreso.json", json.dumps(datos, ensure_ascii=False, indent=2))
    except OSError:
        pass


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
