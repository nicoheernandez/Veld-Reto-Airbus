"""Criba de un lote de PDF antes de auditarlo: qué se audita y qué no, mirando solo la portada.

Sin Azure ni LLM: se lee la capa de texto de la página 1 con las mismas funciones del extractor (`cabecera`,
`codigo_portada`, `_nivel`, `es_escaneado`, `_codigo_fichero`), así que la criba decide lo mismo que decidiría la
extracción completa, pero sin leer el documento entero ni pasar los escaneados por el OCR.

Por cada archivo .pdf (sin ocultos ni __MACOSX):
1. No empieza por «%PDF-» → «no es un PDF».
2. Mismo SHA-256 que otro anterior → «duplicado de <archivo>» (se queda el primero).
3. No se abre (contraseña, dañado, sin páginas) → «ilegible».
4. Portada: con código → se audita; PDF de texto sin código → descartado; escaneado con código en el nombre → se
   audita con ese código; escaneado sin código en el nombre → dudoso (haría falta OCR para saberlo).
5. Información del lote (nunca descarta): falta la lista maestra o el estándar, código en la lista maestra, mismo
   código en varios PDF, páginas totales y páginas que irán al OCR.

Uso: `python -m src.criba <carpetas o PDF> [--salida DIR]` imprime la tabla y el resumen y escribe `criba.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import time
from collections import defaultdict
from pathlib import Path

from src.agentes import extractor
from src.esquemas import Criba, Documento, EntradaCriba, ResumenCriba

CABECERA_PDF = b"%PDF-"
CARPETAS_IGNORADAS = {"__MACOSX"}

SE_AUDITA = "se audita"
SE_AUDITA_NOMBRE = "se audita (código del nombre del archivo)"
NO_ES_PDF = "no es un PDF"
SIN_CODIGO = "sin código de documento en la portada"
DUDOSO = "dudoso: escaneado sin código; haría falta OCR para saberlo"
SIN_LISTA = ("Falta la lista maestra de documentos entre los elegidos: no se sabrá qué versión está en vigor ni se "
             "detectarán documentos obsoletos o sin listar.")
SIN_ESTANDAR = ("Falta el estándar corporativo entre los elegidos: no se compararán los plazos y valores de los "
                "documentos con él.")


# ---------------------------------------------------------------- Archivos

def _oculto(p: Path) -> bool:
    if p.name.startswith("."):
        return True
    atributos = getattr(p.stat(), "st_file_attributes", 0)  # Windows
    return bool(atributos & getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0))


def _ignorado(p: Path, raiz: Path) -> bool:
    """Oculto o dentro de __MACOSX / de una carpeta oculta (mirando solo por debajo de la raíz elegida)."""
    try:
        partes = p.relative_to(raiz).parts
    except ValueError:
        partes = (p.name,)
    if any(x in CARPETAS_IGNORADAS or x.startswith(".") for x in partes):
        return True
    try:
        return _oculto(p)
    except OSError:
        return True


def archivos(rutas: list[str | Path] | str | Path) -> list[tuple[Path, str]]:
    """(ruta, carpeta relativa) de cada .pdf (sin mirar mayúsculas), en el mismo orden que `extractor.rutas_pdf`:
    por argumento y, dentro de una carpeta, ordenados. Sin ocultos, sin __MACOSX y sin repetir la misma ruta."""
    if isinstance(rutas, (str, Path)):
        rutas = [rutas]
    out, vistos = [], set()
    for r in rutas:
        p = Path(r)
        if p.is_dir():
            encontrados = [(f, f.parent.relative_to(p).as_posix()) for f in sorted(p.rglob("*"))
                           if f.suffix.lower() == ".pdf" and f.is_file() and not _ignorado(f, p)]
        elif p.is_file() and p.suffix.lower() == ".pdf" and not _ignorado(p, p.parent):
            encontrados = [(p, "")]
        else:
            encontrados = []
        for f, carpeta in encontrados:
            k = os.path.normcase(str(f.resolve()))
            if k not in vistos:
                vistos.add(k)
                out.append((f, "" if carpeta == "." else carpeta))
    return out


def nombre(e: EntradaCriba) -> str:
    """'carpeta/archivo' relativo a lo elegido: lo que se enseña (nunca la ruta de la máquina)."""
    return f"{e.carpeta}/{e.archivo}" if e.carpeta else e.archivo


# ---------------------------------------------------------------- Un archivo

def _portada(ruta: Path) -> tuple[int, str]:
    """(páginas, texto de la página 1, el mismo que lee el extractor). Lanza `PdfIlegible` si no se puede abrir."""
    with extractor.PYMUPDF:
        doc = extractor.abrir_pdf(ruta)
        try:
            return doc.page_count, extractor.IndicePagina(doc[0]).texto()
        finally:
            doc.close()


def cribar_archivo(ruta: Path, carpeta: str = "", vistos: dict[str, EntradaCriba] | None = None) -> EntradaCriba:
    """Decide un archivo. `vistos` ({sha256: entrada}) detecta los duplicados del lote y se actualiza."""
    e = EntradaCriba(archivo=ruta.name, carpeta=carpeta, ruta=str(ruta), familia=extractor._familia(ruta))
    try:
        e.tamano = ruta.stat().st_size
        with open(ruta, "rb") as f:
            cabecera_pdf = f.read(len(CABECERA_PDF))
    except OSError as err:
        return e.model_copy(update={"motivo": f"ilegible ({extractor.motivo_error(err, ruta)})", "auditable": False})
    if cabecera_pdf != CABECERA_PDF:
        return e.model_copy(update={"motivo": NO_ES_PDF, "auditable": False})
    e.sha256 = extractor._sha(ruta)  # cacheado por ruta y fecha: el extractor no lo vuelve a calcular
    if vistos is not None:
        if (original := vistos.get(e.sha256)) is not None:
            return e.model_copy(update={"motivo": f"duplicado de {nombre(original)}", "duplicado_de": nombre(original),
                                        "paginas": original.paginas, "escaneado": original.escaneado})
        vistos[e.sha256] = e  # se rellena abajo (páginas, escaneado): el duplicado las copia
    try:
        e.paginas, texto = _portada(ruta)
    except extractor.PdfIlegible as err:
        return e.model_copy(update={"motivo": f"ilegible ({err})", "auditable": False})
    except Exception as err:  # noqa: BLE001 - un PDF puede fallar de mil maneras
        return e.model_copy(update={"motivo": f"ilegible ({extractor.motivo_error(err, ruta)})", "auditable": False})
    e.escaneado = extractor.es_escaneado(ruta)
    titulo, cab = extractor.cabecera(texto)
    codigo, _ = extractor.codigo_portada(texto, cab)
    e.titulo = titulo
    e.version = extractor.version_portada(cab.get(extractor.CAB_VERSION))
    nivel = extractor._nivel(cab.get(extractor.CAB_TIPO, ""), titulo or ruta.stem.replace("_", " "))
    fichero = extractor._codigo_fichero(ruta)
    if e.escaneado and fichero:
        # Lo mismo que la extracción: en un escaneado manda el código del nombre (el de la portada pasa por el OCR).
        e.codigo, e.codigo_de, e.decision, e.motivo = fichero, "nombre", "auditar", SE_AUDITA_NOMBRE
    elif codigo:
        e.codigo, e.codigo_de, e.decision, e.motivo = codigo, "portada", "auditar", SE_AUDITA
    elif e.escaneado:
        e.decision, e.motivo = "dudoso", DUDOSO
    else:
        e.motivo = SIN_CODIGO
    if e.decision != "descartar":  # en un PDF ajeno, el «nivel» que saldría del título no significa nada
        e.nivel = nivel
    return e


# ---------------------------------------------------------------- El lote

def _lista_maestra(e: EntradaCriba) -> dict[str, list[dict]] | None:
    """Tabla de la lista maestra (con el extractor, desde su caché si ya se leyó). None si está escaneada (haría falta
    OCR) o no se puede leer."""
    if e.escaneado:
        return None
    doc = Documento(codigo=e.codigo, version=e.version, nivel=e.nivel, ruta=e.ruta)
    try:
        return extractor.lista_maestra([doc]) or None
    except Exception:  # noqa: BLE001
        return None


def cribar(rutas: list[str | Path] | str | Path) -> Criba:
    """Criba de un lote (carpetas y PDF sueltos)."""
    inicio = time.perf_counter()
    vistos: dict[str, EntradaCriba] = {}
    entradas = [cribar_archivo(f, carpeta, vistos) for f, carpeta in archivos(rutas)]
    entran = [e for e in entradas if e.decision == "auditar"]
    avisos: list[str] = []

    listas = [e for e in entran if e.nivel == "lista_maestra"]
    estandares = [e for e in entran if e.nivel == "estandar"]
    lista = None
    if not listas:
        avisos.append(SIN_LISTA)
    else:
        lista = _lista_maestra(listas[0])
        if lista is None:
            avisos.append(f"{listas[0].codigo}: no se puede leer su tabla sin la extracción completa (escaneada o "
                          f"dañada); en la criba no se cruza con ella.")
    if not estandares:
        avisos.append(SIN_ESTANDAR)

    if lista is not None:
        for e in entradas:
            if e.codigo and e.decision != "descartar" and e is not listas[0]:  # la propia lista: None, no se cruza consigo
                e.en_lista = e.codigo in lista or extractor.RE_SUFIJO_VERSION.sub("", e.codigo) in lista
        fuera = [e.codigo for e in entran if e.en_lista is False and e.nivel != "lista_maestra"]
        if fuera:
            avisos.append(f"{len(fuera)} documento(s) no aparecen en la lista maestra: {', '.join(sorted(set(fuera)))}.")

    por_codigo: dict[str, list[EntradaCriba]] = defaultdict(list)
    for e in entradas:
        if e.codigo and e.decision != "descartar":
            por_codigo[e.codigo].append(e)
    for codigo, mismas in por_codigo.items():
        if len(mismas) > 1:
            for e in mismas:
                e.mismo_codigo = [nombre(o) for o in mismas if o is not e]
            avisos.append(f"{codigo}: mismo código en {len(mismas)} PDF distintos ({', '.join(nombre(e) for e in mismas)}); "
                          f"pueden ser versiones.")

    legibles = [e for e in entradas if e.auditable and e.paginas]
    dudosos = [e for e in entradas if e.decision == "dudoso"]
    descartados = [e for e in entradas if e.decision == "descartar"]
    resumen = ResumenCriba(
        archivos=len(entradas), auditar=len(entran), dudosos=len(dudosos), descartados=len(descartados),
        paginas=sum(e.paginas for e in legibles),
        paginas_auditar=sum(e.paginas for e in entran),
        paginas_ocr=sum(e.paginas for e in entran if e.escaneado),
        paginas_dudosas=sum(e.paginas for e in dudosos),
        paginas_descartadas=sum(e.paginas for e in descartados),
        segundos=round(time.perf_counter() - inicio, 2),
    )
    return Criba(entradas=entradas, avisos=avisos, resumen=resumen,
                 lista_maestra=listas[0].codigo if listas else None,
                 estandar=estandares[0].codigo if estandares else None)


def rutas_a_auditar(criba: Criba, con_dudosos: bool = True) -> list[str]:
    """Rutas que pasan la criba (en su orden): las que se auditan y, si `con_dudosos`, las dudosas."""
    entran = {"auditar", "dudoso"} if con_dudosos else {"auditar"}
    return [e.ruta for e in criba.entradas if e.decision in entran]


def sin_rutas(e: EntradaCriba) -> EntradaCriba:
    """La entrada con `ruta` relativa a la carpeta de trabajo ('datos/corpus/…') o, si queda fuera (otra unidad,
    '../…'), solo 'carpeta/archivo': lo que se escribe en la salida no dice nada de la máquina."""
    if not e.ruta:
        return e
    try:
        relativa = Path(os.path.relpath(e.ruta)).as_posix()
    except ValueError:
        relativa = ".."
    publica = nombre(e) if relativa.startswith("..") else relativa
    return e.model_copy(update={"ruta": publica})


def guardar(criba: Criba, carpeta: str | Path) -> Path:
    """Escribe `criba.json` en `carpeta` (de forma atómica), sin rutas de la máquina (`sin_rutas`)."""
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / "criba.json"
    tmp = destino.with_suffix(f".{os.getpid()}.tmp")
    publica = criba.model_copy(update={"entradas": [sin_rutas(e) for e in criba.entradas]})
    tmp.write_text(publica.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, destino)
    return destino


# ---------------------------------------------------------------- CLI

def _corta(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


def imprimir(criba: Criba, salida=None) -> None:
    out = salida or sys.stdout
    marca = {"auditar": "✓", "dudoso": "?", "descartar": "✗"}
    print(f"{'':2}{'archivo':44} {'código':20} {'nivel':14} {'pág':>4} {'esc':3} {'lista':5}  motivo", file=out)
    for e in criba.entradas:
        lista = {True: "sí", False: "no", None: "—"}[e.en_lista]
        print(f"{marca[e.decision]:2}{_corta(nombre(e), 44):44} {_corta(e.codigo or '—', 20):20} {e.nivel:14} "
              f"{e.paginas:>4} {'sí' if e.escaneado else '':3} {lista:5}  {e.motivo}", file=out)
    r = criba.resumen
    print(file=out)
    for a in criba.avisos:
        print(f"AVISO: {a}", file=out)
    print(f"\n{r.archivos} PDF · {r.auditar} se auditan ({r.paginas_auditar} páginas, {r.paginas_ocr} al OCR) · "
          f"{r.dudosos} dudosos ({r.paginas_dudosas} páginas) · {r.descartados} descartados "
          f"({r.paginas_descartadas} páginas que se ahorran) · {r.segundos:.2f} s", file=out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m src.criba", description="Criba de PDF antes de auditar (sin Azure)")
    p.add_argument("rutas", nargs="+", help="Carpetas o PDF")
    p.add_argument("--salida", metavar="DIR", default="salidas", help="Carpeta donde se escribe criba.json (salidas/)")
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    criba = cribar(a.rutas)
    imprimir(criba)
    print(f"→ {guardar(criba, a.salida)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
