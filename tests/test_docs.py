"""Forma de docs/decisiones.md: una decisión por línea y el archivo acabado en salto de línea."""
import re
from pathlib import Path

DECISIONES = Path(__file__).resolve().parent.parent / "docs" / "decisiones.md"
ENTRADA = re.compile(r"- \d{2}/\d{2} · ")


def test_decisiones_acaba_en_salto_de_linea():
    # si no, la siguiente línea que se añada al final queda pegada a la última
    assert DECISIONES.read_bytes().endswith(b"\n")


def test_decisiones_una_entrada_por_linea():
    texto = DECISIONES.read_text(encoding="utf-8")
    pegadas = [l[:80] for l in texto.splitlines() if len(ENTRADA.findall(l)) > 1]
    assert not pegadas, f"Entradas pegadas en una línea: {pegadas}"
