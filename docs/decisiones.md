# Decisiones del equipo

Una línea por decisión: fecha y hora · decisión · motivo (dato o fuente). Claude Code lee este archivo.

- 24/11 · Grafo en LangGraph con supervisor determinista + Extractor, Auditor, Trazabilidad, Crítico · arquitectura que propone Airbus y que puntúa (15 %).
- 24/11 · Veredictos Cumple / No cumple / Revisar; sin cita no hay Cumple/No cumple · criterio de justificaciones (15 %).
- 24/11 · Las citas se verifican en código contra el texto de la cláusula · trazabilidad (20 %).
- 24/11 · Panel en Streamlit · cubre lo que pide la maqueta de Airbus con el menor coste.
- 24/11 · Normativa: IDs oficiales para IS.* ("IS.I.OR.205", "AMC1 IS.I.OR.205(a)"); artículos con reglamento ("Article 3 (2023/203)") y apéndices con Part ("Appendix I (Part-IS.I.OR)"); IS.I.OR e IS.D.OR como cláusulas distintas · el gold usará IDs oficiales y artículos/apéndices se repiten entre reglamentos y Parts.
- 24/11 · Clausula.parte (opcional) con valores IS.AR / IS.I.OR / IS.D.OR / 2023/203 / 2022/1645; un documento IS.I.OR se busca con parte en (IS.I.OR, 2023/203) y uno IS.D.OR con (IS.D.OR, 2022/1645) · filtrar por Part sin perder los artículos (definiciones).
- 25/11 · Fichas por puesto en docs/puestos/ y CLAUDE.local.md por persona; esquemas.py solo lo edita el puesto 5; indexar.py al puesto 2 (pendiente de confirmar) · trabajar 5 en paralelo sin pisarse.
