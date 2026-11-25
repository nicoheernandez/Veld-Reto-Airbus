"""XML de las Easy Access Rules (EASA) → lista de `Clausula` · puesto 1.

El XML es un documento Word en formato "flat OPC" (`pkg:package`). Dos partes importan:
- `/customXml/item9.xml`: índice de la EASA (`er:document` → `er:toc`/`er:heading`/`er:topic`).
  Cada `er:topic` trae título, tipo de contenido y fuente reglamentaria, y un `sdt-id`.
- `/word/document.xml`: el texto. Cada tema es un control `w:sdt` cuyo `w:id` es ese `sdt-id`.

Los AMC/GM aparecen en el índice dentro de un `er:toc` que va justo detrás de su norma:
el padre se saca de ese anidamiento y se contrasta con el propio ID.

Uso: python -m src.normativa.cargar datos/<archivo>.xml [--salida datos/normativa.json]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from lxml import etree

from src.config import DATOS
from src.esquemas import Clausula, TipoClausula

PKG = "http://schemas.microsoft.com/office/2006/xmlPackage"
ER = "http://www.easa.europa.eu/erules-export"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

MESES = ["January", "February", "March", "April", "May", "June", "July",
         "August", "September", "October", "November", "December"]

# Reglamento al que pertenece cada bloque, según el encabezado de primer nivel.
RE_REGLAMENTO = re.compile(r"(?:Implementing|Delegated) Regulation \(EU\) (\d{4}/\d+)")
# Part del anexo (los apéndices se repiten por Part, incluso dentro del mismo reglamento).
RE_PARTE = re.compile(r"\[PART-(IS\.[A-Z.]+?)\]")

# Valores válidos de Clausula.parte: son los del filtro de búsqueda. Cualquier otro lo rompería.
PARTES_VALIDAS = ("IS.AR", "IS.I.OR", "IS.D.OR", "2023/203", "2022/1645")
RE_PARTE_DE_ID = re.compile(r"^(IS\.(?:AR|I\.OR|D\.OR))\.\d+$")

# ID oficial al principio del título: prefijo AMCn/GMn opcional + base + apartados.
_APARTADOS = r"(?:\([0-9a-zA-Z]+\))+"
RE_ID = re.compile(
    r"^(?P<prefijo>(?:AMC|GM)\d+ )?"
    r"(?P<base>IS\.(?:AR|I\.OR|D\.OR)\. ?\d+|Article \d+|Appendix [IVXLC]+\b)"  # "IS.D.OR. 215": errata del XML
    rf"(?P<apartados>{_APARTADOS}(?:\s?&\s?{_APARTADOS})*)?"
)


def w(etiqueta: str) -> str:
    return f"{{{W}}}{etiqueta}"


def limpiar(texto: str) -> str:
    """NFKC (quita espacios no separables), espacios repetidos fuera; respeta saltos de línea."""
    texto = unicodedata.normalize("NFKC", texto).replace("­", "")
    lineas = (re.sub(r"[ \t]+", " ", linea).strip() for linea in texto.split("\n"))
    return "\n".join(linea for linea in lineas if linea)


# ---------------------------------------------------------------- Lectura del paquete


def _parte(raiz: etree._Element, nombre: str) -> etree._Element:
    for parte in raiz.iter(f"{{{PKG}}}part"):
        if parte.get(f"{{{PKG}}}name") == nombre:
            return parte
    raise ValueError(f"El XML no tiene la parte {nombre}: ¿es el export de Easy Access Rules?")


def leer_paquete(ruta: str | Path) -> tuple[etree._Element, etree._Element]:
    """Devuelve (er:document, w:body)."""
    raiz = etree.parse(str(ruta), etree.XMLParser(huge_tree=True, remove_blank_text=False)).getroot()
    documento = raiz.find(f".//{{{ER}}}document")
    if documento is None:
        raise ValueError("No encuentro er:document (índice de la EASA) en el XML")
    cuerpo = _parte(raiz, "/word/document.xml").find(f".//{w('body')}")
    if cuerpo is None:
        raise ValueError("No encuentro w:body en /word/document.xml")
    return documento, cuerpo


# ---------------------------------------------------------------- Texto de un tema


def _texto_parrafo(p: etree._Element) -> str:
    trozos = []
    for el in p.iter(w("t"), w("tab"), w("br"), w("cr"), w("noBreakHyphen")):
        if el.tag == w("t"):
            trozos.append(el.text or "")
        elif el.tag == w("tab"):
            trozos.append(" ")
        elif el.tag == w("noBreakHyphen"):
            trozos.append("-")
        else:
            trozos.append("\n")
    return "".join(trozos)


def _estilo(p: etree._Element) -> str:
    estilo = p.find(f"{w('pPr')}/{w('pStyle')}")
    return estilo.get(w("val"), "") if estilo is not None else ""


def _texto_tabla(tabla: etree._Element) -> list[str]:
    filas = []
    for tr in tabla.iter(w("tr")):
        if next(tr.iterancestors(w("tbl"))) is not tabla:
            continue  # fila de una tabla anidada: ya sale dentro de su celda
        celdas = []
        for tc in tr.findall(w("tc")):
            celda = " ".join(limpiar(_texto_parrafo(p)).replace("\n", " ") for p in tc.iter(w("p")))
            celdas.append(celda.strip())
        if any(celdas):
            filas.append(" | ".join(celdas))
    return filas


def texto_tema(sdt: etree._Element) -> tuple[str, str]:
    """(encabezado, texto) de un tema. El texto excluye el encabezado y la fuente (Dxshortdesc)."""
    contenido = sdt.find(w("sdtContent"))
    encabezado, lineas = "", []
    for el in contenido.iter(w("p"), w("tbl")):
        if any(a.tag == w("tbl") for a in el.iterancestors()):
            continue  # está dentro de una tabla: lo recoge _texto_tabla
        if el.tag == w("tbl"):
            lineas.extend(_texto_tabla(el))
            continue
        texto = _texto_parrafo(el)
        estilo = _estilo(el)
        if not encabezado and estilo.startswith("Heading") and texto.strip():
            encabezado = texto
        elif estilo == "Dxshortdesc":
            continue
        else:
            lineas.append(texto)
    return limpiar(encabezado).replace("\n", " "), limpiar("\n".join(lineas))


# ---------------------------------------------------------------- IDs y tipos


@dataclass
class IdOficial:
    id: str
    base: str  # norma o artículo al que se refiere, sin AMC/GM ni apartados
    prefijo: str  # "AMC", "GM" o ""
    titulo: str


def parsear_id(titulo: str, reglamento: str | None, parte: str | None = None) -> IdOficial | None:
    """ID oficial. Artículos: '(2023/203)' detrás; apéndices: '(Part-IS.I.OR)' detrás."""
    titulo = limpiar(titulo).replace("\n", " ")
    titulo = re.sub(r"^\d+(?=(?:AMC|GM)\d)", "", titulo)  # basura numérica pegada al prefijo
    m = RE_ID.match(titulo)
    if not m:
        return None
    prefijo = (m.group("prefijo") or "").strip()
    base = m.group("base").replace(" ", "") if m.group("base").startswith("IS.") else m.group("base")
    apartados = re.sub(r"\s", "", m.group("apartados") or "")
    resto = titulo[m.end():].strip().lstrip("-–— ").strip()
    if not base.startswith("IS."):
        # Los artículos se repiten en los dos reglamentos y los apéndices en cada Part.
        ambito = f"Part-{parte}" if base.startswith("Appendix") else reglamento
        if ambito is None or (base.startswith("Appendix") and parte is None):
            return None
        base = f"{base} ({ambito})"
        id_ = f"{prefijo} {m.group('base')}{apartados} ({ambito})".strip()
    else:
        id_ = f"{prefijo} {base}{apartados}".strip()
    return IdOficial(id=id_, base=base, prefijo=re.sub(r"\d+", "", prefijo), titulo=resto or id_)


def calcular_parte(oficial: IdOficial, reglamento: str | None, parte_anexo: str | None) -> tuple[str | None, str | None]:
    """(parte, aviso). IS.* → su Part según el ID; apéndices → Part del anexo; artículos → reglamento."""
    if m := RE_PARTE_DE_ID.match(oficial.base):
        parte = m.group(1)
        if parte_anexo is not None and parte_anexo != parte:
            return parte, f"{oficial.id}: el ID es de {parte} pero está en el anexo de {parte_anexo}"
    elif oficial.base.startswith("Appendix"):
        parte = parte_anexo
    else:
        parte = reglamento
    if parte not in PARTES_VALIDAS:
        return parte, f"{oficial.id}: parte {parte!r} no es ninguna de {', '.join(PARTES_VALIDAS)}"
    return parte, None


def tipo_contenido(tipo: str) -> TipoClausula | None:
    tipo = (tipo or "").strip()
    if tipo.startswith(("IR ", "DR ")):
        return TipoClausula.NORMA
    if tipo.startswith("AMC"):
        return TipoClausula.AMC
    if tipo.startswith("GM"):
        return TipoClausula.GM
    return None  # portada, aviso legal, índice, anexos de enmienda…


# ---------------------------------------------------------------- Recorrido del índice


@dataclass
class Tema:
    topic: etree._Element
    reglamento: str | None
    parte: str | None
    ancestros: list[etree._Element]  # temas de los que cuelga, del más cercano al más lejano


def recorrer_indice(documento: etree._Element) -> list[Tema]:
    temas: list[Tema] = []

    def visitar(nodo, reglamento, parte, ancestros):
        ultimo_tema = None
        for hijo in nodo:
            nombre = etree.QName(hijo).localname
            if nombre == "topic":
                temas.append(Tema(hijo, reglamento, parte, ancestros))
                ultimo_tema = hijo
            elif nombre == "heading":
                # Un heading va al lado del toc que lo desarrolla, no lo contiene:
                # su reglamento o su Part valen para todos los hermanos que le siguen.
                titulo = hijo.get("title") or ""
                if (m := RE_REGLAMENTO.search(titulo)) and not ancestros and "Cover" not in titulo:
                    reglamento, parte = m.group(1), None
                elif titulo.upper().startswith("ANNEX"):
                    m = RE_PARTE.search(titulo)
                    parte = m.group(1) if m else None
                visitar(hijo, reglamento, parte, ancestros)
            elif nombre == "toc":
                # Un toc cuelga del tema que lo precede.
                visitar(hijo, reglamento, parte, ([ultimo_tema] if ultimo_tema is not None else []) + ancestros)

    visitar(documento, None, None, [])
    return temas


@dataclass
class Resultado:
    clausulas: list[Clausula]
    avisos: list[str] = field(default_factory=list)
    descartados: list[str] = field(default_factory=list)


def nombre_fuente(documento: etree._Element) -> str:
    titulo = documento.get("source-title") or "Easy Access Rules"
    try:
        fecha = datetime.fromisoformat((documento.get("pub-time") or "").replace("Z", "+00:00"))
        return f"{titulo} · Revision from {MESES[fecha.month - 1]} {fecha.year}"
    except ValueError:
        return titulo


def cargar(ruta: str | Path) -> Resultado:
    documento, cuerpo = leer_paquete(ruta)
    fuente_doc = nombre_fuente(documento)

    sdts = {}
    for sdt in cuerpo.iter(w("sdt")):
        id_ = sdt.find(f"{w('sdtPr')}/{w('id')}")
        if id_ is not None:
            sdts[id_.get(w("val"))] = sdt

    res = Resultado(clausulas=[])
    ids_por_topic: dict[int, IdOficial] = {}
    tipos_por_topic: dict[int, TipoClausula] = {}

    for tema in recorrer_indice(documento):
        t = tema.topic
        titulo_indice = t.get("source-title") or ""
        tipo = tipo_contenido(t.get("TypeOfContent"))
        sdt = sdts.get(t.get("sdt-id"))
        if tipo is None:
            res.descartados.append(titulo_indice or f"(sin título, sdt {t.get('sdt-id')})")
            continue
        if sdt is None:
            res.avisos.append(f"Sin texto en el cuerpo: {titulo_indice!r} (sdt {t.get('sdt-id')})")
            continue
        encabezado, texto = texto_tema(sdt)
        oficial = (parsear_id(encabezado, tema.reglamento, tema.parte)
                   or parsear_id(titulo_indice, tema.reglamento, tema.parte))
        if oficial is None:
            res.descartados.append(titulo_indice or encabezado or f"(sin título, sdt {t.get('sdt-id')})")
            continue
        if not texto:
            # Sin texto no se puede citar (p. ej. el Appendix VI son solo imágenes).
            res.avisos.append(f"{oficial.id}: sin texto (¿solo imágenes?), no se incluye")
            res.descartados.append(oficial.id)
            continue

        # Contraste tipo del índice ↔ prefijo del ID (los apéndices son GM sin prefijo).
        # Si chocan manda el ID: es el oficial y el índice tiene erratas.
        esperado = {"AMC": TipoClausula.AMC, "GM": TipoClausula.GM}.get(oficial.prefijo, TipoClausula.NORMA)
        if esperado != tipo and not (oficial.base.startswith("Appendix") and tipo == TipoClausula.GM):
            res.avisos.append(f"{oficial.id}: el índice dice {tipo.value}; se usa {esperado.value}, según el ID")
            tipo = esperado

        padre = None
        if tipo != TipoClausula.NORMA:
            norma = next((ids_por_topic[id(a)] for a in tema.ancestros
                          if id(a) in ids_por_topic and tipos_por_topic[id(a)] == TipoClausula.NORMA), None)
            if norma is not None:
                padre = norma.id
                if not oficial.base.startswith("Appendix") and norma.id != oficial.base:
                    res.avisos.append(f"{oficial.id}: cuelga de {norma.id} en el índice; el ID apunta a {oficial.base}")
            elif not oficial.base.startswith("Appendix"):
                padre = oficial.base  # sin anidamiento: se deduce del ID

        parte, aviso = calcular_parte(oficial, tema.reglamento, tema.parte)
        if aviso:
            res.avisos.append(aviso)

        fuente_reg = limpiar(t.get("RegulatorySource") or "").rstrip(";")
        fuente = f"{fuente_doc} · {fuente_reg}" if fuente_reg and fuente_reg != "n/a" else fuente_doc
        ids_por_topic[id(t)] = oficial
        tipos_por_topic[id(t)] = tipo
        res.clausulas.append(
            Clausula(id=oficial.id, titulo=oficial.titulo, texto=texto, tipo=tipo, padre=padre,
                     parte=parte, fuente=fuente)
        )

    repetidos = [i for i, n in Counter(c.id for c in res.clausulas).items() if n > 1]
    for i in repetidos:
        res.avisos.append(f"ID repetido: {i} ({sum(c.id == i for c in res.clausulas)} veces)")
    return res


def guardar(clausulas: list[Clausula], salida: str | Path) -> None:
    Path(salida).parent.mkdir(parents=True, exist_ok=True)
    datos = [c.model_dump(mode="json") for c in clausulas]
    Path(salida).write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def _salida_utf8() -> None:
    """La consola de Windows usa cp1252 y no sabe escribir «→» ni «·»: se pasa la salida a UTF-8."""
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # flujo sustituido (p. ej. capturado en tests)
            pass


def main(argv: list[str] | None = None) -> int:
    _salida_utf8()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("xml", help="Export XML de las Easy Access Rules")
    parser.add_argument("--salida", default=str(DATOS / "normativa.json"))
    args = parser.parse_args(argv)

    res = cargar(args.xml)
    guardar(res.clausulas, args.salida)

    tipos = Counter(c.tipo.value for c in res.clausulas)
    print(f"{len(res.clausulas)} cláusulas → {args.salida}")
    print("  " + " · ".join(f"{t}: {tipos.get(t, 0)}" for t in ("norma", "amc", "gm")))
    partes = Counter(c.parte for c in res.clausulas)
    print("  partes: " + " · ".join(f"{p}: {n}" for p, n in sorted(partes.items(), key=lambda x: str(x[0]))))
    print(f"  {len(res.descartados)} temas descartados (no son normativa)")
    for aviso in res.avisos:
        print(f"AVISO: {aviso}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
