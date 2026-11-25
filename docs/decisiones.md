# Decisiones del equipo

Una línea por decisión: fecha y hora · decisión · motivo (dato o fuente). Claude Code lee este archivo.

- 24/11 · Grafo en LangGraph con supervisor determinista + Extractor, Auditor, Trazabilidad, Crítico · arquitectura que propone Airbus y que puntúa (15 %).
- 24/11 · Veredictos Cumple / No cumple / Revisar; sin cita no hay Cumple/No cumple · criterio de justificaciones (15 %).
- 24/11 · Las citas se verifican en código contra el texto de la cláusula · trazabilidad (20 %).
- 24/11 · Panel en Streamlit · cubre lo que pide la maqueta de Airbus con el menor coste.
- 24/11 · Normativa: IDs oficiales para IS.* ("IS.I.OR.205", "AMC1 IS.I.OR.205(a)"); artículos con reglamento ("Article 3 (2023/203)") y apéndices con Part ("Appendix I (Part-IS.I.OR)"); IS.I.OR e IS.D.OR como cláusulas distintas · el gold usará IDs oficiales y artículos/apéndices se repiten entre reglamentos y Parts.
- 24/11 · Clausula.parte (opcional) con valores IS.AR / IS.I.OR / IS.D.OR / 2023/203 / 2022/1645; un documento IS.I.OR se busca con parte en (IS.I.OR, 2023/203) y uno IS.D.OR con (IS.D.OR, 2022/1645) · filtrar por Part sin perder los artículos (definiciones).
- 25/11 · Fichas por puesto en docs/puestos/ y CLAUDE.local.md por persona; esquemas.py solo lo edita el puesto 5; indexar.py al puesto 2 (pendiente de confirmar) · trabajar 5 en paralelo sin pisarse.
- 25/11 · Dataset oficial: normativa por defecto IS.I.OR (filtro parte en IS.I.OR, 2023/203) · los 5 documentos declaran Reg. 2023/203 y el jurado solo puntúa IS.I.OR.
- 25/11 · Veredicto "Revisar" pasa a "Requiere revisión" y la entrega es salidas/entrega.json (FilaSalida: requisito_id, veredicto, clausula, justificacion) · formato oficial del README.
- 25/11 · Evaluación por requisito_id: un acierto exige veredicto No cumple y el punto IS.I.OR correcto (AMC/GM se reducen a su punto); se reporta también F1 de detección sin cláusula · así puntúa el jurado.
- 25/11 · Una fila de tabla = un Requisito (origen "tabla"); figuras con VLM (src/agentes/figuras.py) como Requisito de origen "figura"; ambas en el puesto 1 · 20 de 41 defectos están en tablas o figuras.
- 25/11 · IDs sin ID propio: '<código doc> §<sección>' y, en tablas, '<código doc> §<sección> Tabla N <1.ª celda>' (p. ej. 'ISMS-POL-NIMBUS §11 Tabla 4 Registros de incidentes') · política y procedimiento no tienen IDs; pendiente confirmar con el mentor.
- 25/11 · Los 5 documentos se auditan juntos en una ejecución; el crítico (puesto 3) cruza documentos · el README pide auditoría entre documentos.
- 25/11 · El GOLD_SET del jurado que llegó por error no se usa ni se sube (.gitignore lo bloquea); gold de práctica propio en evaluacion/gold_practica.json, mantenido por el puesto 4 · juego limpio.
