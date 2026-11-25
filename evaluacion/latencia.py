"""Latencia, tokens y cuota de Azure OpenAI · puesto 4 (paso 3 de la fase A).

Hace N llamadas mínimas con salida estructurada (como las del auditor) y enseña los segundos, los
tokens y las cabeceras `x-ratelimit-*` de la respuesta, que dicen cuánta cuota queda (y, si Azure las
manda, el límite). Nunca imprime el endpoint ni la clave. Cuesta unos pocos tokens por llamada.

Con la latencia se estima cuánto tardan los 75 PDF: nº de llamadas × latencia / llamadas en paralelo,
siempre que los tokens por minuto quepan en el TPM del despliegue.

Uso:
  python -m evaluacion.latencia               # 3 llamadas al despliegue 'chat'
  python -m evaluacion.latencia --n 5 --tipo vision
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time

from pydantic import BaseModel

from src.config import cliente_llm, despliegue


class Eco(BaseModel):
    respuesta: str


def medir(n: int = 3, tipo: str = "chat") -> dict:
    cliente, modelo = cliente_llm(), despliegue(tipo)
    llamadas, cabeceras = [], {}
    for _ in range(n):
        inicio = time.perf_counter()
        crudo = cliente.chat.completions.with_raw_response.parse(  # sin temperature: gpt-6.x solo admite 1
            model=modelo, response_format=Eco,
            messages=[{"role": "user", "content": "Responde solo con la palabra: ok"}])
        segundos = time.perf_counter() - inicio
        r = crudo.parse()
        cabeceras = {k.lower(): v for k, v in crudo.headers.items() if k.lower().startswith("x-ratelimit")}
        llamadas.append({"segundos": segundos, "entrada": r.usage.prompt_tokens, "salida": r.usage.completion_tokens,
                         "valida": r.choices[0].message.parsed is not None})
    return {"tipo": tipo, "modelo": r.model, "llamadas": llamadas, "cabeceras": cabeceras,
            "latencia_media": statistics.mean(x["segundos"] for x in llamadas)}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Latencia, tokens y cuota del despliegue de Azure OpenAI")
    p.add_argument("--n", type=int, default=3)
    p.add_argument("--tipo", default="chat", help="'chat' o 'vision'")
    args = p.parse_args(argv)
    try:
        m = medir(args.n, args.tipo)
    except RuntimeError as e:  # falta una variable en .env: el mensaje solo dice su nombre
        print(f"Configuración: {e}")
        return 1
    except Exception as e:  # sin el mensaje completo, por si incluyera la URL del recurso
        print(f"Error de Azure: {type(e).__name__} {getattr(e, 'status_code', '')}")
        return 1
    for i, x in enumerate(m["llamadas"], 1):
        print(f"  llamada {i}: {x['segundos']:.2f} s · tokens {x['entrada']} entrada / {x['salida']} salida"
              f" · salida estructurada {'válida' if x['valida'] else 'NO válida'}")
    print(f"{m['tipo']} ({m['modelo']}): latencia media {m['latencia_media']:.2f} s")
    if m["cabeceras"]:
        print("Cabeceras de cuota:")
        for k, v in sorted(m["cabeceras"].items()):
            print(f"  {k}: {v}")
    else:
        print("La respuesta no trae cabeceras x-ratelimit-*: los TPM/RPM hay que mirarlos en el portal de Azure.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
