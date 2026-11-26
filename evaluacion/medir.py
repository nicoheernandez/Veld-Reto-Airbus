"""Medida de integración en un solo comando · puesto 4.

1. Ejecuta el grafo sobre una carpeta (salvo con --solo-evaluar) y cronometra cuánto tarda.
2. Comprueba que el CSV es de esta ejecución: nunca se mide un CSV viejo. Si `respuestas.csv` estaba abierto
   en Excel, el informe escribe `respuestas_HHMMSS.csv` y se mide ese.
3. Lee `salidas/ejecucion.log`: el grafo sigue aunque falle una etapa (y sale con código 0), así que aquí se
   detectan las etapas caídas y se saca el tiempo de cada una (límite de 45 min). También detecta una ejecución
   degradada sin etapa caída: un servicio de Azure sin configurar o que no conecta (lo escribe la CLI en la consola,
   que aquí se capta sin dejar de verse) o figuras que la visión no ha revisado (avisos del log).
4. Evalúa con el puntuador oficial con y sin núcleo, igual que `evaluacion.evaluar`.
5. El grafo se lanza con PYTHONHASHSEED fija (--semilla, 0 por defecto): el orden de los `set` cambia con la
   semilla y, con él, qué hallazgo gana en algún empate; sin fijarla, dos medidas del mismo código pueden diferir y
   una rama parecería mejor o peor por azar. La línea anota la semilla.
6. Ensayo de la entrega: con --salida DIR la CLI escribe en esa carpeta (como a las 18:30) y se mide ese CSV, su
   log y sus hallazgos; con --frio se apartan antes las cachés compartidas (`cache/` y `datos/cache/`) a una copia
   fuera del repo. Se anotan el tiempo total y el del auditor, con alarma si el total pasa de --alarma-min (30).
   Si la CLI corta por --tiempo-max, la ejecución cuenta como degradada.
7. Imprime la línea para `evaluacion/NOTAS.md` y, con --anotar, la añade en «Referencia en main». Si cayó
   alguna etapa no la anota (sería una referencia falsa), salvo con --aunque-falle, y entonces lo marca.

Uso:
  python -m evaluacion.medir datos/corpus --version main-2130 --anotar
  python -m evaluacion.medir --solo-evaluar --version auditor-v2
  python -m evaluacion.medir datos/corpus --args-grafo=--sin-figuras       # argumentos extra para src.grafo
  (con «=»: si el valor empieza por «--» y va solo, argparse lo toma por otra opción de medir)
  python -m evaluacion.medir datos/corpus --salida ../ensayo_1630 --frio --args-grafo "--tiempo-max 38"   # ensayo
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from evaluacion.evaluar import KIT, RAIZ, evaluar, proteger_salida, registrar

RESPUESTAS = RAIZ / "salidas" / "respuestas.csv"
LOG = RAIZ / "salidas" / "ejecucion.log"
NOTAS = Path(__file__).parent / "NOTAS.md"
SECCION = "## Referencia en main"
PENDIENTE = "- (sin medición real todavía)"

# Formato de `src/grafo.py` (con_red): "HH:MM:SS ERROR <etapa>: <Excepción>: …" y "HH:MM:SS INFO <etapa>: 12.3 s · …"
RE_ERROR = re.compile(r"^\d{2}:\d{2}:\d{2} ERROR (.*)$")
RE_CAIDA = re.compile(r"^(\w+): ([A-Za-z_][\w.]*): ")
RE_TIEMPO = re.compile(r"^\d{2}:\d{2}:\d{2} INFO (\w+): (\d+(?:\.\d+)?) s · ")
RE_AVISO = re.compile(r"^\d{2}:\d{2}:\d{2} WARNING (.*)$")
# Lo que deja una ejecución a medias sin que caiga ninguna etapa (el grafo sigue y sale con 0):
# - en la consola, `src/servicios.py`: «visión SIN CONFIGURAR (falta …)» o «  visión: NO CONECTA: …»;
# - en el log, los avisos de la etapa de figuras cuando la visión no revisa todas.
RE_SERVICIO_MAL = re.compile(r"(\w+) SIN CONFIGURAR|^\s*(\w+): NO CONECTA")
RE_AVISO_DEGRADA = re.compile(r"^figuras: (no se ha revisado ninguna de las \d+|\d+ de \d+ figuras sin revisar)")
RE_TIEMPO_AGOTADO = re.compile(r"Tiempo agotado \(--tiempo-max [^)]*\) durante «[^»]+»")


def version_git() -> str:
    """Hash corto del commit medido (o '?' si git no responde, p. ej. por safe.directory)."""
    try:
        r = subprocess.run(["git", "-c", f"safe.directory={RAIZ.as_posix()}", "rev-parse", "--short", "HEAD"],
                           cwd=RAIZ, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or "?"
    except Exception:
        return "?"


def csv_de_esta_ejecucion(inicio: float, respuestas: Path = RESPUESTAS) -> Path | None:
    """El CSV que ha escrito esta ejecución: `respuestas.csv` o, si estaba bloqueado, el `respuestas_HHMMSS.csv`
    más reciente. None si ninguno es posterior a `inicio`."""
    candidatos = [respuestas, *respuestas.parent.glob(f"{respuestas.stem}_*{respuestas.suffix}")]
    nuevos = [c for c in candidatos if c.exists() and c.stat().st_mtime >= inicio - 1]  # 1 s: resolución del disco
    return max(nuevos, key=lambda c: c.stat().st_mtime) if nuevos else None


def ejecutar_grafo(carpeta: str, extra: list[str], semilla: str = "0",
                   respuestas: Path | None = None) -> tuple[float, Path, str]:
    """Lanza `python -m src.grafo <carpeta>` y devuelve los segundos, el CSV escrito y lo que escribió en la consola
    (se sigue viendo en directo). Si falla, aborta sin evaluar."""
    inicio = time.time()
    entorno = {**os.environ, "PYTHONHASHSEED": semilla}
    proc = subprocess.Popen([sys.executable, "-m", "src.grafo", carpeta, *extra], cwd=RAIZ, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=entorno)
    consola = []
    for linea in proc.stdout:
        print(linea, end="", flush=True)
        consola.append(linea)
    proc.wait()
    duracion = time.time() - inicio
    if proc.returncode != 0:
        raise SystemExit(f"El grafo terminó con error (código {proc.returncode}) tras {duracion:.0f} s: no se mide.")
    respuestas = respuestas or RESPUESTAS
    ruta = csv_de_esta_ejecucion(inicio, respuestas)
    if ruta is None:
        raise SystemExit(f"El grafo no ha escrito {respuestas} en esta ejecución: no se mide un CSV viejo.")
    if ruta != respuestas:
        print(f"AVISO: {respuestas.name} estaba bloqueado (¿abierto en Excel?); se mide {ruta.name}.")
    return duracion, ruta, "".join(consola)


def degradaciones(consola: str, avisos: list[str]) -> list[str]:
    """Servicios de Azure que no están o no conectan (consola de la CLI) y figuras sin revisar (avisos del log)."""
    salida = []
    for linea in consola.splitlines():
        if m := RE_SERVICIO_MAL.search(linea):
            servicio = f"{m.group(1) or m.group(2)} sin servicio"
            if servicio not in salida:
                salida.append(servicio)
    salida += [m.group(0) for a in avisos if (m := RE_AVISO_DEGRADA.match(a))]
    agotado = RE_TIEMPO_AGOTADO.search(consola) or next(filter(None, map(RE_TIEMPO_AGOTADO.search, avisos)), None)
    if agotado:
        salida.append(agotado.group(0))
    return salida


def apartar_caches(destino: Path) -> list[str]:
    """Mueve `cache/` y `datos/cache/` a `destino`, fuera del repo (no se borra nada). Devuelve qué se ha movido."""
    movidas = []
    for origen, nombre in ((RAIZ / "cache", "cache"), (RAIZ / "datos" / "cache", "datos_cache")):
        if origen.exists():
            destino.mkdir(parents=True, exist_ok=True)
            origen.rename(destino / nombre)
            movidas.append(f"{origen.relative_to(RAIZ)} → {destino / nombre}")
    return movidas


def leer_log(ruta: Path = LOG) -> dict:
    """Etapas caídas, otros errores, avisos y segundos por etapa de `ejecucion.log` (el de la última ejecución)."""
    etapas: list[str] = []
    errores: list[str] = []
    avisos: list[str] = []
    tiempos: dict[str, float] = {}
    if not ruta.exists():
        return {"etapas_caidas": etapas, "errores": errores, "avisos": avisos, "tiempos": tiempos}
    try:
        from src.grafo import ETAPAS
        nombres = set(ETAPAS)
    except Exception:  # noqa: BLE001 - sin el grafo importable, vale cualquier «nombre: Excepción: …»
        nombres = None
    for linea in ruta.read_text(encoding="utf-8", errors="replace").splitlines():
        if m := RE_TIEMPO.match(linea):
            tiempos[m.group(1)] = tiempos.get(m.group(1), 0.0) + float(m.group(2))
        elif m := RE_ERROR.match(linea):
            mensaje = m.group(1)
            caida = RE_CAIDA.match(mensaje)
            if caida and (nombres is None or caida.group(1) in nombres):
                if caida.group(1) not in etapas:
                    etapas.append(caida.group(1))
            else:
                errores.append(mensaje)
        elif m := RE_AVISO.match(linea):
            avisos.append(m.group(1))
    return {"etapas_caidas": etapas, "errores": errores, "avisos": avisos, "tiempos": tiempos}


def linea_notas(version: str, commit: str, con: dict, sin: dict, segundos: float | None,
                etapas_caidas: list[str] | None = None, degradada: list[str] | None = None,
                semilla: str | None = None, tiempos: dict[str, float] | None = None,
                alarma_min: float | None = None) -> str:
    def m(r: dict) -> str:
        return (f"F1 {r['f1']:.3f} · P {r['precision']:.3f} · R {r['recall']:.3f} · "
                f"cláusula {r['clausula_correcta']:.0%} · {r['aciertos']}/{r['defectos_clave']}")
    f = sin["fuera_de_clave"]
    partes = [datetime.now().strftime("%Y-%m-%d %H:%M"), f"{version} ({commit})", f"sin núcleo: {m(sin)}",
              f"con núcleo: {m(con)}", f"fuera de clave {f['hallazgos']} hallazgos en {f['documentos']} docs"]
    if segundos is not None:
        partes.append(f"grafo {segundos:.0f} s")
    if tiempos and "auditor" in tiempos:
        partes.append(f"auditor {tiempos['auditor']:.0f} s")
    if segundos is not None and alarma_min is not None and segundos > alarma_min * 60:
        partes.append(f"⚠ ALARMA: más de {alarma_min:g} min")
    if semilla is not None:
        partes.append(f"semilla {semilla}")
    if etapas_caidas:
        partes.append(f"⚠ cayeron: {', '.join(etapas_caidas)}")
    if degradada:
        partes.append(f"⚠ degradada: {'; '.join(degradada)}")
    return "- " + " · ".join(partes)


def anotar(linea: str, notas: Path = NOTAS) -> None:
    """Añade la línea al final de la sección «Referencia en main» (quita el marcador de «sin medición»)."""
    lineas = notas.read_text(encoding="utf-8").splitlines()
    if SECCION not in lineas:
        lineas += ["", SECCION]
    inicio = lineas.index(SECCION)
    fin = next((i for i in range(inicio + 1, len(lineas)) if lineas[i].startswith("## ")), len(lineas))
    while fin > inicio + 1 and not lineas[fin - 1].strip():  # deja la línea en blanco antes de la sección siguiente
        fin -= 1
    lineas.insert(fin, linea)
    lineas = [l for l in lineas if l.strip() != PENDIENTE]
    notas.write_text("\n".join(lineas) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    proteger_salida()  # sus alarmas llevan «⚠»: con la salida en un archivo, en Windows no puede caerse al final
    p = argparse.ArgumentParser(description="Ejecuta el grafo y mide con el puntuador oficial, con y sin núcleo")
    p.add_argument("carpeta", nargs="?", default="datos/corpus", help="PDF o carpeta que se audita")
    p.add_argument("--version", default="sin-etiqueta", help="Etiqueta: 'main-2130', 'auditor-v2'…")
    p.add_argument("--solo-evaluar", action="store_true", help="No ejecuta el grafo: mide el respuestas.csv que haya")
    p.add_argument("--args-grafo", default="", help="Argumentos extra para src.grafo, entre comillas")
    p.add_argument("--anotar", action="store_true", help="Añade la línea a evaluacion/NOTAS.md")
    p.add_argument("--semilla", default="0", help="PYTHONHASHSEED del grafo (por defecto 0: medidas comparables)")
    p.add_argument("--salida", help="Carpeta de salida de la CLI (como en la entrega); se mide su CSV y su log")
    p.add_argument("--frio", action="store_true", help="Aparta antes cache/ y datos/cache/ a una copia fuera del repo")
    p.add_argument("--alarma-min", type=float, default=30, help="Minutos a partir de los que se marca alarma (30)")
    p.add_argument("--aunque-falle", action="store_true",
                   help="Con --anotar: anota aunque haya caído o se haya degradado alguna etapa (la línea lo marca)")
    args = p.parse_args(argv)

    carpeta_salida = Path(args.salida).resolve() if args.salida else RESPUESTAS.parent
    respuestas_esperadas, log = carpeta_salida / "respuestas.csv", carpeta_salida / "ejecucion.log"
    extra = shlex.split(args.args_grafo) + (["--salida", str(carpeta_salida)] if args.salida else [])
    if args.frio and not args.solo_evaluar:
        copia = RAIZ.parent / f"cache_respaldo_medir_{datetime.now():%d%m_%H%M}"
        for m in apartar_caches(copia) or ["no había cachés que apartar"]:
            print(f"En frío: {m}")
    if args.solo_evaluar:
        segundos, respuestas, ejecucion, consola = None, respuestas_esperadas, None, ""
    else:
        print("Comando: " + " ".join(["python", "-m", "src.grafo", args.carpeta, *extra]), flush=True)
        segundos, respuestas, consola = ejecutar_grafo(args.carpeta, extra, args.semilla, respuestas_esperadas)
        ejecucion = leer_log(log)
    if not respuestas.exists():
        print(f"No está {respuestas}: ejecuta antes el grafo.")
        return 1
    clave = KIT / "clave_desarrollo.csv"
    resultados = {}
    for sin_nucleo in (True, False):
        r = evaluar(clave, respuestas, sin_nucleo=sin_nucleo, hallazgos=carpeta_salida / "hallazgos.json")
        registrar(r, args.version, sin_nucleo)
        resultados[sin_nucleo] = r

    caidas = ejecucion["etapas_caidas"] if ejecucion else []
    degradada = degradaciones(consola, ejecucion["avisos"] + ejecucion["errores"]) if ejecucion else []
    if ejecucion:
        if ejecucion["tiempos"]:
            print("Tiempo por etapa: " + " · ".join(f"{e} {s:.0f} s" for e, s in ejecucion["tiempos"].items()))
        for e in caidas:
            print(f"AVISO: la etapa «{e}» cayó y el grafo siguió sin ella (detalle en {log}).")
        for d in degradada:
            print(f"AVISO: ejecución degradada: {d}.")
        if ejecucion["errores"]:
            print(f"{len(ejecucion['errores'])} errores más en el log, p. ej.: {ejecucion['errores'][0]}")
    linea = linea_notas(args.version, version_git(), resultados[False], resultados[True], segundos, caidas, degradada,
                        None if args.solo_evaluar else args.semilla, ejecucion["tiempos"] if ejecucion else None,
                        args.alarma_min)
    if segundos is not None:
        auditor = (ejecucion or {}).get("tiempos", {}).get("auditor")
        print(f"Tiempo total {segundos / 60:.1f} min" + (f" · auditor {auditor / 60:.1f} min" if auditor else "")
              + (f" · ⚠ ALARMA: pasa de {args.alarma_min:g} min" if segundos > args.alarma_min * 60 else " · bajo la alarma"))
    print(linea)
    print("\nFallos para repartir por puesto: python -m evaluacion.evaluar --sin-nucleo")
    if args.anotar:
        if (caidas or degradada) and not args.aunque_falle:
            print("NO se anota: con etapas caídas o degradadas la referencia sería falsa. Arréglalo o usa --aunque-falle.")
            return 2
        anotar(linea)
        print(f"Anotado en {NOTAS.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
