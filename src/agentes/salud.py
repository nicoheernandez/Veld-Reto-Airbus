"""Semáforo de salud de la extracción · puesto 1 (issue-12).

Por cada PDF, ¿se ha podido leer bien? Solo informa: no cambia qué se audita ni el CSV. Sin LLM ni Azure: usa lo que
ya da el extractor (documentos, requisitos, avisos, su caché de extracción y la del OCR). La única relectura es la del
detector de inyección (`INYECCION_LEER_PDF`, ~0,2 s por PDF: color y posición del texto, que la caché no guarda).

Salida por documento, en el orden de `rutas_pdf`: {"archivo", "codigo", "estado": verde|ambar|rojo, "motivos": [...],
"confianza_ocr"}. `confianza_ocr`: media de las palabras de Document Intelligence (0–1, 3 decimales); None si el PDF
no es escaneado o no hay OCR en caché.
- rojo: hoy no se puede auditar (no se puede leer, sin código, sin requisitos).
- ámbar: se audita, pero la lectura está degradada (páginas sin texto, OCR poco fiable en el documento o en alguna
  página —«página N: confianza 0,xx»—, caracteres basura, pocos requisitos, avisos del extractor, «posible inyección
  para la IA» del detector de `src/seguridad/`). Confianza y basura solo se miden en los escaneados (texto del OCR).
- verde: nada de lo anterior; `motivos` vacío.
Los umbrales son genéricos (ver `docs/decisiones.md`); ninguno está ajustado a un documento.

Uso: python -m src.agentes.salud datos/corpus [--json salida.json]
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from pathlib import Path

_log = logging.getLogger(__name__)

VERDE, AMBAR, ROJO = "verde", "ambar", "rojo"
_ORDEN = {VERDE: 0, AMBAR: 1, ROJO: 2}

# ---------------------------------------------------------------- Umbrales (genéricos; documentados en decisiones.md)
REQUISITOS_MIN = 1  # menos requisitos que esto → rojo (no hay nada que auditar)
REQUISITOS_POCOS = 3  # menos que esto (pero alguno) → ámbar
CARACTERES_MIN_PAGINA = 40  # una página con menos caracteres (sin espacios) cuenta como «sin texto»
PAGINAS_SIN_TEXTO_AMBAR = 0.25  # proporción de páginas sin texto a partir de la cual → ámbar
CONFIANZA_OCR_AMBAR = 0.80  # confianza media de las palabras de Document Intelligence por debajo → ámbar
UMBRAL_CONF_PAGINA = CONFIANZA_OCR_AMBAR  # lo mismo, pero por página: una página por debajo → ámbar (issue-15)
PAGINAS_MALAS_MAX = 3  # más páginas malas que esto → un solo motivo resumen
CONFIANZA_PALABRA_BAJA = 0.50  # una palabra con confianza menor es «poco fiable»
PALABRAS_BAJAS_AMBAR = 0.10  # proporción de palabras poco fiables a partir de la cual → ámbar
BASURA_AMBAR = 0.05  # proporción de caracteres basura en el texto del OCR a partir de la cual → ámbar
LARGO_AVISO = 90  # el primer aviso se cita recortado a este largo

ES_ILEGIBLE = "no se puede leer"  # el aviso del extractor y del grafo para un PDF que no se audita
SIN_CODIGO = ("sin código", "codigo vacío")  # avisos de código vacío (ya cuentan como rojo)

# Lo que no es basura además de letras (con tildes y ñ), cifras y espacios: puntuación habitual, símbolos de las
# plantillas (§ € ° «») y los de los documentos nativos (flechas, ≥ ≤, ✓ y viñetas).
_NO_BASURA = set(".,;:¿?¡!()[]{}\"'«»‘’“”-‐‑–—_/\\%&@#+*=<>§€$°ºª·•◦▪●○■□…→←↑↓↔⇒≥≤≠±×✓✔✗✘")


def _pct(x: float) -> str:
    return f"{round(x * 100)} %"


def es_basura(c: str) -> bool:
    return not (c.isalnum() or c.isspace() or c in _NO_BASURA)


def proporcion_basura(texto: str) -> float:
    chars = [c for c in texto if not c.isspace()]
    return sum(map(es_basura, chars)) / len(chars) if chars else 0.0


def medidas_ocr(resultado: dict | None) -> dict | None:
    """Confianza de las palabras y texto de un resultado de Document Intelligence (el de `cache/ocr`). Las páginas
    transcritas con visión no traen palabras: no cuentan para la confianza, sí para la basura."""
    if not isinstance(resultado, dict):
        return None
    confianzas: list[float] = []
    textos: list[str] = []
    for p in resultado.get("pages") or []:
        if not isinstance(p, dict):
            continue
        confianzas += [float(w["confidence"]) for w in p.get("words") or []
                       if isinstance(w, dict) and isinstance(w.get("confidence"), (int, float))]
        textos += [str(l.get("content", "")) for l in p.get("lines") or [] if isinstance(l, dict)]
    return {"confianzas": confianzas, "texto": "\n".join(textos)}


def confianza_ocr(resultado: dict | None) -> float | None:
    """Media de la confianza de las palabras de Document Intelligence, con 3 decimales; None si no hay palabras."""
    m = medidas_ocr(resultado)
    if not m or not m["confianzas"]:
        return None
    return round(sum(m["confianzas"]) / len(m["confianzas"]), 3)


def confianzas_pagina(resultado: dict | None) -> list[tuple[int, float]]:
    """(número de página 1-based, media de la confianza de sus palabras) de un resultado de Document Intelligence.
    Las páginas sin palabras (p. ej. transcritas con visión) no salen. Nunca lanza: lo que no tenga la forma esperada
    se ignora."""
    out: list[tuple[int, float]] = []
    if not isinstance(resultado, dict) or not isinstance(resultado.get("pages"), list):
        return out
    for i, p in enumerate(resultado["pages"], 1):
        if not isinstance(p, dict) or not isinstance(p.get("words"), list):
            continue
        conf = [float(w["confidence"]) for w in p["words"]
                if isinstance(w, dict) and isinstance(w.get("confidence"), (int, float))
                and not isinstance(w.get("confidence"), bool)]
        if not conf:
            continue
        n = p.get("pageNumber", p.get("page_number"))
        out.append((n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else i, sum(conf) / len(conf)))
    return out


def _coma(x: float) -> str:
    """0,xx truncado (no redondeado): una página con 0,799 sale «0,79», nunca «0,80» por debajo del umbral."""
    return f"{int(x * 100) / 100:.2f}".replace(".", ",")


def estado_documento(archivo: str, codigo: str = "", n_requisitos: int | None = None,
                     caracteres_pagina: list[int] | None = None, avisos: list[str] | None = None,
                     escaneado: bool = False, ocr: dict | None = None, legible: bool = True) -> dict:
    """Estado de un documento a partir de sus datos ya extraídos (función pura). `legible=False`: el extractor no lo
    pudo leer (el motivo, si lo hay, en `avisos`). Un dato que falta (None) no se evalúa."""
    avisos = [str(a) for a in avisos or []]
    confianza = confianza_ocr(ocr) if escaneado else None
    ilegible = [a for a in avisos if ES_ILEGIBLE in a]
    if not legible or ilegible:
        motivo = ilegible[0].split(ES_ILEGIBLE, 1)[-1] if ilegible else ""
        motivo = re.sub(r"^[\s,;]*(no se audita)?\s*", "", motivo).strip(" ()")
        return {"archivo": archivo, "codigo": codigo or "", "estado": ROJO,
                "motivos": [f"no se puede leer ({motivo})" if motivo else "no se puede leer"],
                "confianza_ocr": confianza}
    rojos: list[str] = []
    ambar: list[str] = []
    if not codigo:
        rojos.append("sin código en la portada")
    if n_requisitos is not None:
        if n_requisitos < REQUISITOS_MIN:
            rojos.append(f"{n_requisitos} requisitos extraídos")
        elif n_requisitos < REQUISITOS_POCOS:
            ambar.append(f"{n_requisitos} requisitos extraídos (< {REQUISITOS_POCOS})")
    if caracteres_pagina:
        sin = sum(c < CARACTERES_MIN_PAGINA for c in caracteres_pagina)
        if sin / len(caracteres_pagina) >= PAGINAS_SIN_TEXTO_AMBAR:
            ambar.append(f"{sin} de {len(caracteres_pagina)} páginas sin texto ({_pct(sin / len(caracteres_pagina))})")
    if escaneado and (m := medidas_ocr(ocr)):
        if conf := m["confianzas"]:
            media = sum(conf) / len(conf)
            if media < CONFIANZA_OCR_AMBAR:
                ambar.append(f"confianza media del OCR {_pct(media)} (< {_pct(CONFIANZA_OCR_AMBAR)})")
            bajas = sum(c < CONFIANZA_PALABRA_BAJA for c in conf) / len(conf)
            if bajas >= PALABRAS_BAJAS_AMBAR:
                ambar.append(f"{_pct(bajas)} de palabras con confianza < {_pct(CONFIANZA_PALABRA_BAJA)}")
        malas = [(n, c) for n, c in confianzas_pagina(ocr) if c < UMBRAL_CONF_PAGINA]
        if len(malas) > PAGINAS_MALAS_MAX:  # muchas: un solo motivo con la peor
            n, c = min(malas, key=lambda x: x[1])
            ambar.append(f"{len(malas)} páginas con confianza < {_coma(UMBRAL_CONF_PAGINA)} (peor: página {n}, {_coma(c)})")
        else:
            ambar += [f"página {n}: confianza {_coma(c)}" for n, c in malas]
        if (basura := proporcion_basura(m["texto"])) >= BASURA_AMBAR:
            ambar.append(f"{_pct(basura)} de caracteres basura en el OCR (≥ {_pct(BASURA_AMBAR)})")
    resto = [a for a in avisos if not any(x in a for x in SIN_CODIGO)]  # el de código vacío ya es rojo
    if resto:
        primero = resto[0] if len(resto[0]) <= LARGO_AVISO else resto[0][:LARGO_AVISO - 1] + "…"
        ambar.append(f"{len(resto)} aviso{'s' if len(resto) > 1 else ''} del extractor: {primero}")
    estado = ROJO if rojos else AMBAR if ambar else VERDE
    return {"archivo": archivo, "codigo": codigo or "", "estado": estado, "motivos": rojos + ambar,
            "confianza_ocr": confianza}


def _ocr_de_cache(ruta: Path) -> dict | None:
    """Resultado de Document Intelligence de `cache/ocr` (por hash del PDF); None si no está."""
    from src.agentes import extractor as ex

    try:
        f = ex._cache_ocr(ex._sha(ruta))
        return json.loads(f.read_text(encoding="utf-8"))["resultado"] if f.exists() else None
    except Exception:  # noqa: BLE001 - sin OCR en caché, sin esas medidas
        return None


def _clave(ruta) -> str:
    try:
        return str(Path(ruta).resolve()).lower()
    except Exception:  # noqa: BLE001
        return str(ruta).lower()


def asignar_avisos(avisos: list[str] | None, pdfs: list[Path],
                   codigos: dict[Path, str | list[str]]) -> dict[Path, list[str]]:
    """Cada aviso a su PDF por lo que lleva delante del primer «: ». Un nombre de archivo (o ruta) va a ese PDF; un
    código, solo si lo lleva un único PDF: si lo comparten varios (versión antigua y nueva) no se sabe de cuál es y no
    se asigna. Los generales del corpus («ESTÁNDAR CORPORATIVO NO LEGIBLE: …») no casan con ninguno."""
    por_nombre: dict[str, list[Path]] = {}
    por_codigo: dict[str, list[Path]] = {}
    for p in pdfs:
        por_nombre.setdefault(p.name.lower(), []).append(p)
        c = codigos.get(p) or []
        for x in dict.fromkeys([c] if isinstance(c, str) else c):
            if x:
                por_codigo.setdefault(x.lower(), []).append(p)
    out: dict[Path, list[str]] = {p: [] for p in pdfs}
    for a in avisos or []:
        a = str(a)
        if ": " not in a:
            continue
        cabeza = a.split(": ", 1)[0].strip().lower()
        destino = por_nombre.get(cabeza) or por_nombre.get(Path(cabeza).name)
        if not destino:
            cand = list(dict.fromkeys(por_codigo.get(cabeza, [])))
            destino = cand if len(cand) == 1 else []
        for p in dict.fromkeys(destino):
            out[p].append(a)
    return out


def evaluar(rutas, documentos=None, requisitos=None, avisos=None) -> list[dict]:
    """Un semáforo por PDF de `rutas` (carpetas incluidas), en el orden de `rutas_pdf`. Nunca lanza; solo relee los PDF
    para el detector de inyección (`INYECCION_LEER_PDF`).

    - documentos: `Documento` del extractor (código definitivo). Si se da y un PDF no tiene el suyo, ese PDF no se
      audita (rojo). None: el código sale de la caché de extracción.
    - requisitos: recuento por documento (`Requisito.documento`). None: de la caché.
    - avisos: los del grafo; cada PDF usa primero los de su propia extracción (caché) y añade los del grafo que
      llevan su nombre de archivo o su código si ese código es solo suyo. None: solo los de su extracción.
    Páginas sin texto: de la caché de extracción; confianza y basura: de `cache/ocr` (solo escaneados)."""
    try:
        from src.agentes import extractor as ex

        pdfs = ex.rutas_pdf(rutas)
    except Exception as e:  # noqa: BLE001 - solo informa: nunca rompe la ejecución
        _log.warning("salud no disponible: %s", e)
        return []
    exts = {}
    for p in pdfs:
        try:
            exts[p] = ex.extraccion_en_cache(p)
        except Exception:  # noqa: BLE001
            exts[p] = None
    try:
        por_ruta = {_clave(d.ruta): d for d in documentos or [] if getattr(d, "ruta", None)}
    except Exception:  # noqa: BLE001
        por_ruta = {}
    docs = {p: (por_ruta.get(_clave(p)) if documentos is not None
                else exts[p].documento if exts[p] is not None else None) for p in pdfs}
    codigos = {p: (getattr(d, "codigo", "") or "") if d is not None else "" for p, d in docs.items()}
    leidos = {p: e.documento.codigo for p, e in exts.items() if e is not None and e.documento.codigo}
    try:
        # Primero los avisos de su propia extracción; los del grafo, solo los que se pueden atribuir a ese PDF.
        suyos = {p: list(exts[p].avisos) if exts[p] is not None else [] for p in pdfs}
        if avisos is not None:
            ambos = {p: [x for x in dict.fromkeys([codigos[p], leidos.get(p, "")]) if x] for p in pdfs}
            for p, extra in asignar_avisos(avisos, pdfs, ambos).items():
                suyos[p] += [a for a in extra if a not in suyos[p]]
    except Exception:  # noqa: BLE001
        suyos = {p: [] for p in pdfs}
    try:
        cuenta = Counter(r.documento for r in requisitos) if requisitos is not None else None
    except Exception:  # noqa: BLE001
        cuenta = None
    repetidos = {c for c, n in Counter(codigos.values()).items() if c and n > 1}

    out = []
    for p in pdfs:
        d, e, codigo = docs[p], exts[p], codigos[p]
        try:
            avs = suyos.get(p, [])
            sin_codigo = any(x in a for a in avs for x in SIN_CODIGO) or (e is not None and not e.documento.codigo)
            legible = d is not None or sin_codigo or (documentos is None and e is not None)
            if codigo in repetidos:  # mismo código en varios PDF: el recuento por código los mezclaría
                n = len(e.requisitos) if e is not None else None
            elif cuenta is not None and codigo:
                n = cuenta.get(codigo, 0)
            else:
                n = len(e.requisitos) if e is not None else None
            escaneado = bool(getattr(d, "escaneado", False) or (e is not None and e.documento.escaneado))
            ocr = _ocr_de_cache(p) if escaneado else None
            out.append(estado_documento(p.name, codigo, n, e.caracteres_pagina if e is not None else None, avs,
                                        escaneado, ocr, legible))
        except Exception as err:  # noqa: BLE001
            out.append({"archivo": p.name, "codigo": codigo, "estado": AMBAR,
                        "motivos": [f"salud no calculable ({type(err).__name__})"]})
            continue
        suyos_req = None
        if e is None and codigo and codigo not in repetidos:  # sin caché: los requisitos del grafo de ese código
            suyos_req = [getattr(r, "texto", "") for r in requisitos or [] if getattr(r, "documento", None) == codigo]
        _inyeccion(out[-1], p, e, ocr, suyos_req)
    return out


INYECCION_LEER_PDF = True  # False: solo el texto ya extraído (gratis, pero sin ver el texto oculto). Ver issue-402


def _inyeccion(resultado: dict, p: Path, e, ocr: dict | None, textos_grafo: list[str] | None = None) -> None:
    """Detector de inyección para la IA (`src/seguridad/inyeccion.py`, puesto 4, issue-402): sus avisos se añaden a
    `motivos` y un verde pasa a ámbar (nunca cambia un rojo). Busca órdenes a la IA y Unicode oculto en el texto ya
    extraído (requisitos de la caché o, si no hay, los del grafo de ese código; y OCR) y, con INYECCION_LEER_PDF, texto oculto en el PDF (color, tamaño, posición). Solo
    informa, como el resto del semáforo: no cambia el CSV. Un fallo del detector nunca tumba la salud."""
    try:
        from src.seguridad.inyeccion import motivos_salud

        textos = [r.texto for r in e.requisitos] if e is not None else list(textos_grafo or [])
        if m := medidas_ocr(ocr):
            textos.append(m["texto"])
        if motivos := motivos_salud(p, textos, leer_pdf=INYECCION_LEER_PDF):
            resultado["motivos"] = list(resultado.get("motivos") or []) + motivos
            if resultado.get("estado") == VERDE:
                resultado["estado"] = AMBAR
    except Exception as err:  # noqa: BLE001
        _log.warning("salud: detector de inyección no disponible (%s)", type(err).__name__)


def resumen(resultados: list[dict]) -> dict[str, int]:
    return {e: sum(r.get("estado") == e for r in resultados) for e in (VERDE, AMBAR, ROJO)}


def tabla(resultados: list[dict]) -> str:
    """Tabla markdown documento → estado (peor primero)."""
    filas = sorted(resultados, key=lambda r: (-_ORDEN.get(r.get("estado"), 0), r.get("archivo", "")))
    lineas = ["| Archivo | Código | Estado | Motivos |", "|---|---|---|---|"]
    lineas += [f"| {r['archivo']} | {r['codigo'] or '—'} | {r['estado']} | {'; '.join(r['motivos']) or '—'} |"
               for r in filas]
    return "\n".join(lineas)


def main(argv: list[str] | None = None) -> None:
    import argparse
    import sys
    import time

    from src.agentes import extractor as ex

    a = argparse.ArgumentParser(description="Semáforo de salud de la extracción por documento")
    a.add_argument("rutas", nargs="+")
    a.add_argument("--json", type=Path, help="guarda los resultados en JSON")
    args = a.parse_args(argv)
    docs = ex.documentos(args.rutas)  # como en el grafo: extrae lo que no esté en caché (una vez)
    reqs = ex.extraer(args.rutas)
    avs = ex.avisos(args.rutas)
    t = time.perf_counter()
    res = evaluar(args.rutas, docs, reqs, avs)
    seg = time.perf_counter() - t
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(tabla(res))
    print(f"\n{resumen(res)} · {len(res)} documentos en {seg:.2f} s")
    if args.json:
        args.json.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
