"""Recorta el XML completo de las Easy Access Rules a unos pocos temas reales · puesto 1.

Genera `fixtures/normativa_extracto.xml`, el fixture de `tests/test_normativa.py`. Se regenera
cuando cambie la revisión de la norma o haga falta cubrir un caso nuevo (añádelo a TEMAS).

Uso:
  python -m src.normativa.extracto datos/<archivo>.xml [--salida fixtures/normativa_extracto.xml]

Qué conserva:
- Solo dos partes del paquete: el índice de la EASA (/customXml/item9.xml) y el texto
  (/word/document.xml). Fuera imágenes, estilos, cabeceras…
- En el índice, los temas elegidos, sus er:toc y los er:heading que les dan contexto
  (reglamento y Part).
- En el cuerpo, solo los w:sdt de los temas elegidos.

Si cambias TEMAS, revisa ESPERADO en tests/test_normativa.py.
"""

from __future__ import annotations

import argparse
import sys

from lxml import etree

from src.config import FIXTURES
from src.normativa.cargar import ER, PKG, w

# Prefijo del título en el índice. Se coge el primer tema que encaje
# (Article 5 está en los dos reglamentos: el primero es el de 2023/203).
TEMAS = (
    "Disclaimer",                 # se descarta: no es normativa
    "Article 5 ",                 # artículo → ID con reglamento
    "GM1 Article 5(1)",           # GM de un artículo
    "IS.I.OR.205 ",               # norma
    "AMC1 IS.I.OR.205(a)",        # AMC (título con espacio no separable)
    "GM1 IS.I.OR.205 ",           # GM
    "IS.D.OR.215 ",               # norma del Reglamento Delegado
    "GM3 IS.D.OR. 215(a)&(b)",    # errata: espacio dentro del ID
    "IS.D.OR.225 ",               # norma
    "AMC1 IS.D.OR.225",           # errata: el índice lo marca como GM
)
PARTES = ("/customXml/item9.xml", "/word/document.xml")


def _tiene_temas(el: etree._Element) -> bool:
    return el.find(f".//{{{ER}}}topic") is not None


def recortar(origen: str, temas: tuple[str, ...] = TEMAS) -> etree._Element:
    raiz = etree.parse(origen, etree.XMLParser(huge_tree=True)).getroot()
    for parte in list(raiz):
        if parte.get(f"{{{PKG}}}name") not in PARTES:
            raiz.remove(parte)

    documento = raiz.find(f".//{{{ER}}}document")
    elegidos, vistos = [], set()
    for t in documento.iter(f"{{{ER}}}topic"):
        titulo = (t.get("source-title") or "").replace(" ", " ") + " "
        for prefijo in temas:
            if titulo.startswith(prefijo) and prefijo not in vistos:
                vistos.add(prefijo)
                elegidos.append(t)
    if faltan := [p for p in temas if p not in vistos]:
        raise ValueError(f"No encuentro estos temas en el índice: {faltan}")
    ids = {t.get("sdt-id") for t in elegidos}

    for t in list(documento.iter(f"{{{ER}}}topic")):
        if t not in elegidos:
            t.getparent().remove(t)
    cambiado = True
    while cambiado:  # quitar toc/heading vacíos, salvo headings que dan contexto al toc siguiente
        cambiado = False
        for el in list(documento.iter(f"{{{ER}}}toc", f"{{{ER}}}heading")):
            if _tiene_temas(el):
                continue
            siguiente = el.getnext()
            if etree.QName(el).localname == "heading" and siguiente is not None and _tiene_temas(siguiente):
                continue
            el.getparent().remove(el)
            cambiado = True

    cuerpo = raiz.find(f".//{w('body')}")
    sdts = [s for s in cuerpo.iter(w("sdt"))
            if (i := s.find(f"{w('sdtPr')}/{w('id')}")) is not None and i.get(w("val")) in ids]
    for hijo in list(cuerpo):
        cuerpo.remove(hijo)
    for s in sdts:
        cuerpo.append(s)
    return raiz


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("xml", help="Export XML completo de las Easy Access Rules")
    parser.add_argument("--salida", default=str(FIXTURES / "normativa_extracto.xml"))
    args = parser.parse_args(argv)

    raiz = recortar(args.xml)
    etree.ElementTree(raiz).write(args.salida, xml_declaration=True, encoding="utf-8")
    print(f"{len(TEMAS)} temas → {args.salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
