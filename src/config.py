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

# override: el .env manda sobre las variables que ya tenga la sesión (una terminal abierta antes de cambiarlo
# guarda los AZURE_* viejos, p. ej. VS Code con python.terminal.useEnvFile). Sin .env, se usan las de la sesión.
load_dotenv(RAIZ / ".env", override=True)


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


# ---------------------------------------------------------------- Normativa aplicable (dataset oficial, 25/11)
# Los 5 documentos del reto se auditan contra Part-IS.I.OR (Reglamento 2023/203). Valores de Clausula.parte
# que entran en la búsqueda según la Part del documento (ver src/normativa/NOTAS.md).
PARTE_POR_DEFECTO = "IS.I.OR"
PARTES_FILTRO = {
    "IS.I.OR": ("IS.I.OR", "2023/203"),
    "IS.D.OR": ("IS.D.OR", "2022/1645"),
}


def filtro_busqueda(parte: str = PARTE_POR_DEFECTO) -> str:
    """Filtro OData de Azure AI Search para la Part del documento, p. ej. "parte eq 'IS.I.OR' or parte eq '2023/203'"."""
    return " or ".join(f"parte eq '{p}'" for p in PARTES_FILTRO[parte])


# ---------------------------------------------------------------- OCR (puesto 1: escaneados con Document Intelligence)
CACHE = RAIZ / "cache"


@lru_cache
def cliente_ocr():
    """Cliente de Azure AI Document Intelligence (modelo 'prebuilt-layout' para los PDF escaneados)."""
    from azure.ai.documentintelligence import DocumentIntelligenceClient
    from azure.core.credentials import AzureKeyCredential

    return DocumentIntelligenceClient(
        endpoint=var("AZURE_DOCINTEL_ENDPOINT"),
        credential=AzureKeyCredential(var("AZURE_DOCINTEL_KEY")),
    )
