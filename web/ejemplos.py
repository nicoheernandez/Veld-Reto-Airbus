"""Ejemplos de la API de datos (contrato v1.1, 7.4) sacados del servidor real · puesto 5.

Arranca `web.servidor` en un hilo sobre una copia temporal de `fixtures/veld/salida_demo/` (la salida de
`python -m src.grafo --demo`) con el semáforo de `fixtures/salud_ejemplo.json`, como `web.demo`, hace las 15 peticiones
en orden (lecturas, después la corrección y por último las entregas) y escribe `fixtures/veld/<nombre>.json` con
`peticion`, `codigo` y `respuesta`. La fecha se fija para que el fichero no cambie en cada ejecución.

Uso: python -m web.ejemplos            → reescribe los 15 ejemplos
     python -m web.ejemplos --comprobar → solo dice si los de fixtures/veld/ tienen los mismos campos
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from src.config import FIXTURES

DEMO = FIXTURES / "veld" / "salida_demo"
DESTINO = FIXTURES / "veld"
FECHA = "2026-11-26T19:50:00+01:00"

# (nombre, método, ruta, cuerpo): el orden importa (entrega_aprobados va después de revision_corregir)
PETICIONES = [
    ("resumen", "GET", "/api/resumen", None),
    ("hallazgos_filtro", "GET", "/api/hallazgos?origen=regla&limite=2", None),
    ("hallazgos_texto", "GET", "/api/hallazgos?texto=retencion", None),
    ("hallazgos_filtro_invalido_400", "GET", "/api/hallazgos?tipo=Defecto", None),
    ("hallazgo_detalle", "GET", "/api/hallazgos/H-002?documento=SRS-SEC-DEMO", None),
    ("hallazgo_sin_documento_400", "GET", "/api/hallazgos/H-002", None),
    ("hallazgo_no_existe_409", "GET", "/api/hallazgos/H-999?documento=SRS-SEC-DEMO", None),
    ("hallazgo_otro_documento_409", "GET", "/api/hallazgos/H-002?documento=STD-DEMO", None),
    ("documentos", "GET", "/api/documentos", None),
    ("revision_corregir", "POST", "/api/revision",
     {"id": "H-101", "documento": "SRS-SEC-DEMO", "estado": "corregido", "revisor": "Auditora ISMS",
      "comentario": "Tipo revisado con el responsable",
      "correccion": {"tipo": "No cumple",
                     "justificacion": "«Adecuadamente seguro» no fija amenazas ni criterio de aceptación: el requisito "
                                      "no es exigible tal como está."}}),
    ("revision_correccion_invalida_400", "POST", "/api/revision",
     {"id": "H-002", "documento": "SRS-SEC-DEMO", "estado": "aprobado", "revisor": "Auditora ISMS",
      "correccion": {"clausula": "IS.I.OR.205"}}),
    ("entrega_todo", "POST", "/api/entrega", {"alcance": "todo"}),
    ("entrega_aprobados", "POST", "/api/entrega", {"alcance": "aprobados"}),
    ("entrega_alcance_invalido_400", "POST", "/api/entrega", {"alcance": "algo"}),
    ("sin_informe_404", "GET", "/api/resumen", None),  # en una carpeta sin informe.json
]
NOMBRES = [p[0] for p in PETICIONES]


def _pedir(url: str, metodo: str, ruta: str, cuerpo) -> tuple[int, object]:
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    req = urllib.request.Request(url + ruta, data=datos, method=metodo, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _fijar_fecha(objeto):
    if isinstance(objeto, dict):
        return {k: (FECHA if k == "fecha" and isinstance(v, str) else _fijar_fecha(v)) for k, v in objeto.items()}
    if isinstance(objeto, list):
        return [_fijar_fecha(x) for x in objeto]
    return objeto


def _servidor(carpeta: Path):
    from web.servidor import crear_manejador

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), crear_manejador(carpeta))
    servidor.RequestHandlerClass.log_message = lambda *a: None
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return servidor


def generar() -> dict[str, dict]:
    """Los 15 ejemplos, pidiéndolos al servidor real (sin tocar fixtures/)."""
    ejemplos = {}
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as vacia:
        carpeta = Path(tmp)
        for f in DEMO.iterdir():
            shutil.copy(f, carpeta / f.name)
        informe = json.loads((carpeta / "informe.json").read_text(encoding="utf-8"))
        if not informe.get("salud"):  # el semáforo de ejemplo, como web.demo
            informe["salud"] = json.loads((FIXTURES / "salud_ejemplo.json").read_text(encoding="utf-8"))
            (carpeta / "informe.json").write_text(json.dumps(informe, ensure_ascii=False), encoding="utf-8")
        servidores = {"datos": _servidor(carpeta), "vacia": _servidor(Path(vacia))}
        try:
            for nombre, metodo, ruta, cuerpo in PETICIONES:
                s = servidores["vacia" if nombre == "sin_informe_404" else "datos"]
                url = f"http://127.0.0.1:{s.server_address[1]}"
                if metodo == "POST":  # como la página: la ejecución que tiene cargada (contrato, 409 si ha cambiado)
                    cuerpo = {**cuerpo, "ejecucion": _pedir(url, "GET", "/api/estado", None)[1]["ejecucion"]}
                codigo, respuesta = _pedir(url, metodo, ruta, cuerpo)
                peticion = {"metodo": metodo, "ruta": ruta} | ({"cuerpo": cuerpo} if cuerpo is not None else {})
                ejemplos[nombre] = {"peticion": peticion, "codigo": codigo, "respuesta": _fijar_fecha(respuesta)}
        finally:
            for s in servidores.values():
                s.shutdown()
                s.server_close()
    return ejemplos


def forma(objeto, ruta: str = "") -> set[str]:
    """Los campos de una respuesta, con su ruta (las listas cuentan por la unión de sus elementos)."""
    campos: set[str] = set()
    if isinstance(objeto, dict):
        for k, v in objeto.items():
            campos.add(f"{ruta}{k}")
            campos |= forma(v, f"{ruta}{k}.")
    elif isinstance(objeto, list):
        for x in objeto:
            campos |= forma(x, f"{ruta}[].")
    return campos


def diferencias(generados: dict[str, dict], guardados: dict[str, dict]) -> list[str]:
    """Qué no cuadra entre dos juegos de ejemplos: código HTTP o campos de la respuesta."""
    out = []
    for n in NOMBRES:
        a, b = generados.get(n), guardados.get(n)
        if a is None or b is None:
            out.append(f"{n}: falta en {'el servidor' if a is None else 'fixtures/veld/'}")
            continue
        if a["codigo"] != b["codigo"]:
            out.append(f"{n}: código {a['codigo']} en el servidor, {b['codigo']} en el ejemplo")
        fa, fb = forma(a["respuesta"]), forma(b["respuesta"])
        if fa != fb:
            out.append(f"{n}: solo en el servidor {sorted(fa - fb)}; solo en el ejemplo {sorted(fb - fa)}")
    return out


def guardados() -> dict[str, dict]:
    return {n: json.loads((DESTINO / f"{n}.json").read_text(encoding="utf-8"))
            for n in NOMBRES if (DESTINO / f"{n}.json").exists()}


def main() -> int:
    p = argparse.ArgumentParser(description="Ejemplos de la API de datos de Veld desde el servidor real")
    p.add_argument("--comprobar", action="store_true", help="no escribe: compara campos con fixtures/veld/")
    args = p.parse_args()
    ejemplos = generar()
    if args.comprobar:
        problemas = diferencias(ejemplos, guardados())
        print("\n".join(problemas) or "Los 15 ejemplos tienen los mismos campos que el servidor")
        return 1 if problemas else 0
    for n, e in ejemplos.items():
        (DESTINO / f"{n}.json").write_text(json.dumps(e, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                                           newline="\n")
    print(f"{len(ejemplos)} ejemplos escritos en {DESTINO}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
