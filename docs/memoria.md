# Memoria · Verificación automática de cumplimiento normativo mediante IA agéntica

> Plantilla con los apartados que pide Airbus (criterio "Documentación y entregables", 10 %).
> Rellenar durante el hackathon; completa el jueves por la noche.

## 1. Descripción del proyecto
- Problema (en palabras de Airbus): revisión manual lenta, poca trazabilidad hallazgo → regla, inconsistencias, normativa cambiante.
- Qué hace la solución, en un párrafo.
- Caso de uso elegido: auditoría de cumplimiento + consistencia del documento.

## 2. Enfoque y metodología
- Arquitectura: grafo de LangGraph con supervisor y cuatro agentes (Extractor, Auditor, Trazabilidad, Crítico), bucle de reflexión y revisión humana con `interrupt`.
- RAG sobre Azure AI Search (búsqueda híbrida + reordenación semántica) con la Part-IS troceada por cláusula.
- Reglas de calidad: sin cita no hay veredicto; citas verificadas en código; norma frente a AMC/GM.
- Diagrama de la arquitectura.

## 3. Plan de trabajo
| Fase | Cuándo | Resultado | Métrica alcanzada |
| --- | --- | --- | --- |
| RAG base | Mié 17:30–21:00 | | |
| Capa de agentes | Jue 8:00–14:30 | | |
| Calidad, panel y HITL | Jue 15:00–19:00 | | |
| Extras | Jue 19:00–noche | | |
| Cierre | Vie 8:00–10:00 | | |

## 4. Equipo
| Persona | Puesto | Cualificación relevante |
| --- | --- | --- |
| | | |

## 5. Recursos y medios
- Plataforma IndesIA: Azure OpenAI (modelos: …), Azure AI Search, Azure AI services, Databricks, GitLab, Teams.
- Librerías: LangGraph, Pydantic, Streamlit, PyMuPDF, lxml…
- Herramientas de desarrollo: VS Code, Claude Code.
- Datos: documento sintético, Easy Access Rules for Information Security (EASA, revisión …), conjunto gold.

## 6. Justificación de las decisiones de diseño
(Una entrada por decisión importante, con el dato que la respalda. Fuente: docs/decisiones.md y evaluacion/registro.jsonl)
- Por qué trocear por cláusula con el XML de la EASA.
- Por qué búsqueda híbrida + reordenación semántica.
- Por qué supervisor determinista / agentes concretos.
- Por qué el umbral de confianza y el número de rondas de reflexión.

## 7. Trazabilidad y cumplimiento
- Cómo se enlaza cada hallazgo con su cláusula y cómo se verifica la cita.
- Cobertura de reglas: qué cláusulas de la norma no cubre el documento.
- Huella SHA-256 del documento y de la normativa auditados.

## 8. Resultados
| Versión | Precisión | Recall | F1 | Enlazado correcto |
| --- | --- | --- | --- | --- |
| | | | | |

## 9. Visualización
- Capturas del panel: totales, filtros, detalle con texto resaltado y cita, revisión humana, exportación.

## 10. Uso responsable de la IA
- Transparencia: citas verificadas y traza de razonamiento por hallazgo.
- Revisión humana obligatoria antes de cerrar el informe; Revisar cuando hay duda.
- Privacidad: todo dentro de Azure de la plataforma; datos sintéticos.
- Limitaciones conocidas.

## 11. Cómo ejecutarlo
Ver README.md.

## 12. Siguientes pasos
