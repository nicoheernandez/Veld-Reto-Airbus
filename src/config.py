"""Configuración y clientes de Azure. Lee las claves de .env (nunca del código)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
FIXTURES = RAIZ / "fixtures"
DATOS = RAIZ / "datos"
SALIDAS = RAIZ / "salidas"

load_dotenv(RAIZ / ".env")


def var(nombre: str, obligatoria: bool = True) -> str | None:
    valor = os.getenv(nombre)
    if obligatoria and not valor:
        raise RuntimeError(f"Falta la variable {nombre} en .env (ver .env.example)")
    return valor


@lru_cache
def cliente_llm():
    """Cliente de Azure OpenAI (chat, visión y embeddings)."""
    from openai import AzureOpenAI

    return AzureOpenAI(
        azure_endpoint=var("AZURE_OPENAI_ENDPOINT"),
        api_key=var("AZURE_OPENAI_API_KEY"),
        api_version=var("AZURE_OPENAI_API_VERSION"),
    )


@lru_cache
def cliente_busqueda():
    """Cliente de Azure AI Search sobre el índice de la normativa."""
    from azure.core.credentials import AzureKeyCredential
    from azure.search.documents import SearchClient

    return SearchClient(
        endpoint=var("AZURE_SEARCH_ENDPOINT"),
        index_name=var("AZURE_SEARCH_INDEX"),
        credential=AzureKeyCredential(var("AZURE_SEARCH_API_KEY")),
    )


def despliegue(tipo: str) -> str:
    """Nombre del despliegue de Azure OpenAI: 'chat', 'embeddings' o 'vision'."""
    return var(f"AZURE_OPENAI_DEPLOYMENT_{tipo.upper()}")
