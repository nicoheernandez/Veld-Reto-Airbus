"""Figuras con modelo de visión (VLM) · puesto 4 (nivel 4 · multimodal).

Los defectos de figura de la clave se repiten en forma: un diagrama conecta sistemas externos
directamente a la zona operativa sin DMZ ni cortafuegos; omite un paso que el texto exige
(aprobación, recuperación, autenticación mutua…); o dibuja un protocolo sin protección. Siempre
se detectan contrastando la figura con la prosa o con un requisito. Este módulo solo describe la
figura de forma estructurada; la comparación la hacen el auditor o el crítico.

Entrada (la produce el puesto 1, formato acordado el 25/11):
  salidas/extraccion/figuras/figuras.json · lista de {documento, pagina, pie, apartado, ubicacion, sha256}
  salidas/extraccion/figuras/*.png        · un PNG por figura
El PNG de cada entrada se localiza por su sha256 (no depende del nombre del archivo).

Salida: un `Requisito` por figura, con canal="figura", tabla="Figura N", la ubicación del JSON
('Figura 1 (§2.3)') y el texto 'Pasos: a → b → c' (o 'Elementos: …' si no es un flujo).

- La visión es una función sustituible (`Vision`): en los tests y en demo se pasa una simulada.
  La real (`vision_azure`) crea el cliente solo con `src/config.py` y usa `despliegue("vision")`.
- Caché en cache/figuras.json por sha256 de la imagen: el VLM es lento y caro.
- Si la visión falla con una figura, se apunta en el log y se sigue con las demás.

Uso:  python -m src.agentes.figuras [ruta/figuras.json]
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import sys
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field, ValidationError

from src.config import FIXTURES, RAIZ, SALIDAS
from src.esquemas import Requisito

log = logging.getLogger(__name__)

FIGURAS_JSON = SALIDAS / "extraccion" / "figuras" / "figuras.json"
CACHE = RAIZ / "cache" / "figuras.json"

# ---------------------------------------------------------------- Prompt (ejemplos inventados, nunca de la clave)
PROMPT_SISTEMA = """Eres un analista de ciberseguridad que describe diagramas de documentación técnica aeronáutica.
Recibes la imagen de UNA figura, su pie y el apartado donde aparece. Describe lo que se VE, sin interpretar
ni juzgar si cumple nada: otra persona comparará tu descripción con el texto.

Devuelve:
- tipo: uno de «flujo», «arquitectura», «ciclo», «topología», «secuencia» u «otro».
- elementos: cajas, zonas, actores, sistemas y controles dibujados, con su etiqueta literal.
  Incluye las conexiones como «A → B (protocolo)» cuando haya flechas o líneas con nombre.
- pasos: SOLO en flujos, ciclos y secuencias; los pasos en el orden del dibujo, con su etiqueta literal.
  Si una flecha salta un paso o vuelve atrás, respétalo tal cual. En arquitecturas y topologías, lista vacía.

Copia las etiquetas exactamente como aparecen (mayúsculas, abreviaturas y números incluidos).
No inventes elementos que no estén dibujados. Si algo no se lee, no lo incluyas.

Ejemplo 1 (inventado). Pie: «Figura 4. Proceso de baja de usuarios», apartado §5.2.
{"tipo": "flujo", "elementos": ["RR. HH.", "Responsable de sistemas", "Directorio corporativo"],
 "pasos": ["Comunicar baja", "Bloquear cuenta", "Revocar certificados", "Archivar registro"]}

Ejemplo 2 (inventado). Pie: «Figura 2. Zonas de red del centro de mantenimiento», apartado §3.1.
{"tipo": "arquitectura",
 "elementos": ["Internet", "Cortafuegos perimetral", "DMZ", "Servidor de actualizaciones", "Red de taller",
               "Internet → Cortafuegos perimetral", "Cortafuegos perimetral → DMZ (HTTPS)",
               "DMZ → Red de taller (SFTP)"],
 "pasos": []}
"""


class EntradaFigura(BaseModel):
    """Una línea de figuras.json (la escribe el puesto 1)."""

    documento: str = Field(description="Código de portada, p. ej. 'SRS-SEC-C2L'")
    pagina: int | None = None
    pie: str = Field(description="'Figura 1. …'")
    apartado: str | None = Field(default=None, description="'§2.3'")
    ubicacion: str = Field(description="'Figura 1 (§2.3)', tal cual va al CSV")
    sha256: str


class FiguraDescrita(BaseModel):
    """Salida estructurada del modelo de visión."""

    tipo: str = Field(description="flujo, arquitectura, ciclo, topología, secuencia u otro")
    elementos: list[str] = Field(default_factory=list)
    pasos: list[str] = Field(default_factory=list, description="Pasos en orden, con su etiqueta literal")


Vision = Callable[[bytes, EntradaFigura], FiguraDescrita]


# ---------------------------------------------------------------- Visión real (Azure) y simulada (demo)

def vision_azure(png: bytes, figura: EntradaFigura) -> FiguraDescrita:
    """Una llamada al despliegue 'vision' con salida estructurada. Un reintento si la respuesta no valida."""
    from src.config import cliente_llm, despliegue

    imagen = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    mensajes = [
        {"role": "system", "content": PROMPT_SISTEMA},
        {"role": "user", "content": [
            {"type": "text", "text": f"Pie: «{figura.pie}». Apartado: {figura.apartado or 'desconocido'}."},
            {"type": "image_url", "image_url": {"url": imagen}},
        ]},
    ]
    for intento in (1, 2):
        r = cliente_llm().chat.completions.parse(  # sin temperature: gpt-6.x solo admite el valor por defecto (1)
            model=despliegue("vision"), messages=mensajes, response_format=FiguraDescrita)
        descrita = r.choices[0].message.parsed
        if descrita is not None:
            return descrita
        log.warning("figuras: respuesta no válida para %s · %s (intento %d)", figura.documento, figura.ubicacion, intento)
    raise ValueError(f"la visión no devolvió una FiguraDescrita válida para {figura.ubicacion}")


def vision_demo(png: bytes, figura: EntradaFigura) -> FiguraDescrita:
    """Sin red: una descripción fija, para el modo demo."""
    return FiguraDescrita(tipo="flujo", elementos=["Solicitante", "Propietario del activo"],
                          pasos=["Solicitud", "Aprobación", "Alta"])


# ---------------------------------------------------------------- Conversión a Requisito

def a_requisito(figura: EntradaFigura, descrita: FiguraDescrita) -> Requisito:
    nombre = figura.pie.split(".")[0].strip() or figura.ubicacion.split("(")[0].strip()  # 'Figura 1'
    if descrita.pasos:
        texto = "Pasos: " + " → ".join(descrita.pasos)
    else:
        texto = "Elementos: " + ", ".join(descrita.elementos)
    return Requisito(
        id=nombre, texto=texto, documento=figura.documento, ubicacion=figura.ubicacion, canal="figura",
        tabla=nombre, seccion=figura.apartado, pagina=figura.pagina,
        figuras=[f"{descrita.tipo}: {figura.pie}"],
        referencias=[figura.apartado] if figura.apartado else [],
    )


# ---------------------------------------------------------------- Lectura, caché y bucle

def _sha256(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def cargar_entradas(ruta: str | Path) -> list[EntradaFigura]:
    """Lee figuras.json; las entradas que no validan se apuntan en el log y se saltan."""
    entradas = []
    for i, d in enumerate(json.loads(Path(ruta).read_text(encoding="utf-8"))):
        try:
            entradas.append(EntradaFigura.model_validate(d))
        except ValidationError as e:
            log.error("figuras: entrada %d de %s no válida: %s", i, ruta, e.errors()[0].get("msg"))
    return entradas


def _cache(ruta: Path) -> dict[str, dict]:
    try:
        return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    except json.JSONDecodeError:
        log.warning("figuras: caché %s ilegible, se empieza de cero", ruta)
        return {}


def describir(figuras_json: str | Path = FIGURAS_JSON, demo: bool = False, vision: Vision | None = None,
              cache: str | Path | None = CACHE) -> list[Requisito]:
    """Un Requisito por figura de figuras.json. Las figuras sin PNG o en las que falla la visión se saltan."""
    if demo:
        figuras_json, vision, cache = FIXTURES / "figuras_ejemplo.json", vision or vision_demo, None
    vision = vision or vision_azure
    figuras_json = Path(figuras_json)
    if not figuras_json.exists():
        log.warning("figuras: no está %s (lo genera el puesto 1); sin figuras", figuras_json)
        return []

    entradas = cargar_entradas(figuras_json)
    pngs = {_sha256(p.read_bytes()): p for p in figuras_json.parent.glob("*.png")}
    guardado = _cache(Path(cache)) if cache else {}
    requisitos = []
    for f in entradas:
        try:
            if f.sha256 in guardado:
                descrita = FiguraDescrita.model_validate(guardado[f.sha256])
            else:
                png = pngs.get(f.sha256)
                if png is None and not demo:
                    log.error("figuras: no hay PNG con sha256 %s… (%s · %s)", f.sha256[:12], f.documento, f.ubicacion)
                    continue
                descrita = vision(png.read_bytes() if png else b"", f)
                guardado[f.sha256] = descrita.model_dump()
            requisitos.append(a_requisito(f, descrita))
        except Exception as e:  # una figura que falla no para las demás
            log.error("figuras: falla la visión en %s · %s: %s: %s", f.documento, f.ubicacion, type(e).__name__, e)
    if cache:
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        Path(cache).write_text(json.dumps(guardado, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("figuras: %d de %d figuras descritas", len(requisitos), len(entradas))
    return requisitos


def nodo(estado: dict) -> dict:
    """Para el grafo (lo conecta el puesto 5): añade las figuras a los requisitos."""
    nuevos = describir(demo=estado.get("demo", False))
    return {"requisitos": list(estado.get("requisitos", [])) + nuevos} if nuevos else {}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for r in describir(sys.argv[1] if len(sys.argv) > 1 else FIGURAS_JSON):
        print(f"{r.documento} · {r.ubicacion} · {r.texto}")
