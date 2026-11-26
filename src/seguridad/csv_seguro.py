"""CSV a prueba de inyección · puesto 4, issue-401.

El CSV de Veld lo abre después otra persona u otro sistema (Excel, una base de datos). La justificación y la evidencia
llevan texto copiado del PDF, así que lo que escriba el autor del documento acaba en una celda. Riesgos (OWASP, «CSV
Injection»):
- Fórmulas: una celda que empieza por `=`, `+`, `-`, `@`, tabulador o retorno de carro se ejecuta como fórmula en
  Excel o LibreOffice (puede abrir un enlace que saca datos o lanzar un comando).
- Caracteres de control y campos enormes, que rompen o tumban al lector.

`sanear_celda` aplica la recomendación de OWASP: antepone `'` a esas celdas (la hoja de cálculo la muestra como
texto), quita los caracteres de control y recorta lo que pase de `MAX_CELDA`. No toca nada más: el resto del texto
queda igual, así que el puntuador (que compara documento y ubicación como texto exacto) no nota la diferencia; en el
corpus de desarrollo ningún código ni ubicación empieza por esos caracteres y «—» (cláusula de referencia rota) es una
raya U+2014, no un guion. `comprobar_csv` solo LEE un CSV y cuenta las celdas de riesgo.

Para conectarlo (puesto 5, `src/informe`): en `escribir_csv` y `escribir_entrega`, escribir
`{c: sanear_celda(v) for c, v in fila.items()}` en lugar de la fila tal cual, y medir con
`python -m evaluacion.evaluar --sin-nucleo` que el F1 no cambia. Para quien cargue el CSV en una base de datos:
consultas parametrizadas, nunca texto concatenado en el SQL (eso no se arregla desde el CSV).
"""

from __future__ import annotations

import argparse
import csv
import logging
import re
import sys
from pathlib import Path

from pydantic import BaseModel, Field

INICIO_PELIGROSO = ("=", "+", "-", "@", "\t", "\r")  # OWASP
RE_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")  # controles C0 y DEL, menos \t \n \r
MAX_CELDA = 4000  # caracteres; en el corpus de desarrollo la celda más larga es una justificación de 440


_log = logging.getLogger("auditoria")  # el mismo que src/informe: va a ejecucion.log


def sanear_celda(valor, max_largo: int = MAX_CELDA, donde: str | None = None) -> str:
    """Una celda segura para abrir en una hoja de cálculo. None → «»; números y demás → texto.

    Si recorta y se da `donde` (documento, ubicación y columna), deja UNA línea en el log con eso y la longitud,
    nunca con el texto: lo pudo escribir el autor del PDF. `sanear_fila` siempre lo da."""
    texto = "" if valor is None else str(valor)
    texto = RE_CONTROL.sub("", texto)
    if len(texto) > max_largo:
        if donde:
            _log.warning("CSV: celda recortada a %d caracteres (tenía %d): %s", max_largo, len(texto), donde)
        texto = texto[: max_largo - 1] + "…"
    if texto.startswith(INICIO_PELIGROSO):
        texto = "'" + texto
    return texto


COLUMNAS_TEXTO = ("justificacion", "evidencia")  # texto libre: lo único que se sanea (puesto 5, 26/11)


def sanear_fila(fila: dict, columnas=COLUMNAS_TEXTO, max_largo: int = MAX_CELDA) -> dict:
    """La misma fila con las columnas de texto libre pasadas por `sanear_celda`. El resto (documento, ubicacion, tipo,
    clausula, confianza, pagina) sale TAL CUAL, con su tipo: es la clave del puntuador y no se toca nunca.

    Una celda recortada deja una línea en el log con documento, ubicación y columna (ver `sanear_celda`).
    `escribir_entrega` sanea celda a celda sin ese dato, pero siempre va detrás de `escribir_csv`, que ya avisa."""
    donde = f"{fila.get('documento', '')} · {fila.get('ubicacion', '')}"
    return {c: sanear_celda(v, max_largo, f"{donde} · {c}") if c in columnas and v is not None else v
            for c, v in fila.items()}


def cambios_al_sanear(ruta, columnas=COLUMNAS_TEXTO) -> tuple[int, list[Riesgo]]:
    """(filas, celdas que `sanear_fila` cambiaría) de un CSV ya escrito, sin ejecutar el grafo. Si la lista sale
    vacía, reescribirlo saneado da los mismos bytes: el escritor recibe exactamente los mismos valores."""
    filas, cambios = 0, []
    with open(ruta, encoding="utf-8-sig", newline="") as f:
        for n, fila in enumerate(csv.DictReader(f), start=2):
            filas += 1
            saneada = sanear_fila(fila, columnas)
            for c in fila:
                if saneada[c] != fila[c]:
                    cambios.append(Riesgo(fila=n, columna=str(c), tipo="cambiaria",
                                          muestra=str(fila[c])[:60].encode("unicode_escape").decode("ascii")))
    return filas, cambios


class Riesgo(BaseModel):
    fila: int  # 2 = primera fila de datos (la 1 es la cabecera), como la ve una hoja de cálculo
    columna: str
    tipo: str  # formula | control | larga
    muestra: str


class Comprobacion(BaseModel):
    archivo: str
    filas: int = 0
    riesgos: list[Riesgo] = Field(default_factory=list)
    error: str | None = None

    @property
    def limpio(self) -> bool:
        return self.error is None and not self.riesgos


def comprobar_csv(ruta, max_largo: int = MAX_CELDA) -> Comprobacion:
    """Celdas con fórmula, caracteres de control o más de `max_largo` caracteres. Solo lee; nunca lanza."""
    ruta = Path(ruta)
    resultado = Comprobacion(archivo=str(ruta))
    try:
        with open(ruta, encoding="utf-8-sig", newline="") as f:
            for n, fila in enumerate(csv.DictReader(f), start=2):
                resultado.filas += 1
                for columna, valor in fila.items():
                    valor = valor if isinstance(valor, str) else ""
                    muestra = valor[:60].encode("unicode_escape").decode("ascii")
                    if valor.startswith(INICIO_PELIGROSO):
                        resultado.riesgos.append(Riesgo(fila=n, columna=str(columna), tipo="formula", muestra=muestra))
                    if RE_CONTROL.search(valor):
                        resultado.riesgos.append(Riesgo(fila=n, columna=str(columna), tipo="control", muestra=muestra))
                    if len(valor) > max_largo:
                        resultado.riesgos.append(Riesgo(fila=n, columna=str(columna), tipo="larga",
                                                        muestra=f"{len(valor)} caracteres"))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        resultado.error = f"{type(e).__name__}: {e}"
    return resultado


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m src.seguridad.csv_seguro",
                                description="Cuenta las celdas de un CSV con riesgo de inyección (solo lee).")
    p.add_argument("csv", nargs="+", help="Uno o varios CSV")
    p.add_argument("--saneado", action="store_true",
                   help="En vez de buscar riesgos, cuenta las celdas que sanear_fila cambiaría (0 = mismos bytes)")
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if a.saneado:
        total = 0
        for ruta in a.csv:
            try:
                filas, cambios = cambios_al_sanear(ruta)
            except (OSError, UnicodeDecodeError, csv.Error) as e:
                print(f"{ruta}: no se pudo leer ({type(e).__name__})")
                return 1
            total += len(cambios)
            print(f"{ruta}: {filas} filas | celdas que cambiarían al sanear: {len(cambios)}")
            for r in cambios[:20]:
                print(f"  fila {r.fila} | {r.columna} | {r.muestra}")
        return 0 if total == 0 else 1
    limpio = True
    for ruta in a.csv:
        c = comprobar_csv(ruta)
        if c.error:
            print(f"{ruta}: no se pudo leer ({c.error})")
            limpio = False
            continue
        print(f"{ruta}: {c.filas} filas | celdas de riesgo: {len(c.riesgos)}")
        for r in c.riesgos[:20]:
            print(f"  fila {r.fila} | {r.columna} | {r.tipo} | {r.muestra}")
        limpio = limpio and c.limpio
    return 0 if limpio else 1


if __name__ == "__main__":
    sys.exit(main())
