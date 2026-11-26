"""Rellena los datos de demostración de `web/index.html` con la salida de `python -m src.grafo --demo` (fixtures/).

La página abre en demo sin servidor o con `?demo`. Los datos salen solo de `fixtures/`: ni texto del corpus ni de la
clave, que no se suben al repo. Volver a ejecutarlo si cambian los fixtures o el contrato del informe.

Ejecutar: python -m web.demo
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PAGINA = Path(__file__).resolve().parent / "index.html"
FIXTURES = PAGINA.parent.parent / "fixtures"
BLOQUE = re.compile(r'(<script id="demo" type="application/json">)(.*?)(</script>)', re.S)


def datos_demo() -> dict:
    with tempfile.TemporaryDirectory() as tmp:  # nunca en salidas/: no se pisa la ejecución real
        r = subprocess.run([sys.executable, "-m", "src.grafo", "--demo", "--salida", tmp], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", cwd=PAGINA.parent.parent)
        if r.returncode:
            raise SystemExit(f"src.grafo --demo ha fallado:\n{r.stderr[-2000:]}")
        leer = lambda n: json.loads((Path(tmp) / n).read_text(encoding="utf-8"))  # noqa: E731
        informe = leer("informe.json")
        if not informe.get("salud"):  # el semáforo de ejemplo, para que la demo lo enseñe
            informe["salud"] = json.loads((FIXTURES / "salud_ejemplo.json").read_text(encoding="utf-8"))
        return {"informe": informe, "documentos": leer("documentos_info.json"), "revision": {}}


def incrustar(html: str, datos: dict) -> str:
    # «</» dentro de un <script> lo cerraría antes de tiempo; «<\/» es el mismo JSON
    texto = json.dumps(datos, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    nuevo, n = BLOQUE.subn(lambda m: m.group(1) + texto + m.group(3), html, count=1)
    if n != 1:
        raise SystemExit("index.html no tiene el bloque <script id=\"demo\">")
    return nuevo


def main() -> None:
    datos = datos_demo()
    PAGINA.write_text(incrustar(PAGINA.read_text(encoding="utf-8"), datos), encoding="utf-8", newline="\n")
    i = datos["informe"]
    print(f"Demo en {PAGINA.name}: {len(i['hallazgos'])} hallazgos, {len(i['requisitos'])} requisitos (fixtures/)")


if __name__ == "__main__":
    main()
