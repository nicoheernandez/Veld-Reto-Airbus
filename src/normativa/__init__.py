"""Normativa · puesto 1 (con el 2 para el índice).

Plan:
1. `cargar.py`: XML de las Easy Access Rules de la EASA → lista de `Clausula`
   (ID oficial, título, texto, tipo norma/AMC/GM, padre). Guardar en datos/normativa.json.
2. `indexar.py`: crear el índice de Azure AI Search (campos id, titulo, texto, tipo,
   padre + vector de embeddings + configuración semántica) y subir las cláusulas.
"""
