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
- 25/11 tarde · Dataset nuevo (75 PDF, STD-SEC-001, LISTA-DOC, kit con puntuar.py y clave de desarrollo): sustituye a los 5 documentos de la mañana. Anula las decisiones de hoy sobre entrega.json, evaluación por requisito_id, convención de IDs y gold de práctica.
- 25/11 tarde · Entrega = salidas/respuestas.csv con documento, ubicacion, tipo, clausula, justificacion (FilaSalida); una fila por defecto, solo veredicto No cumple · formato del enunciado.
- 25/11 tarde · TipoHallazgo = los 5 tipos del enunciado; Veredicto sigue siendo Cumple / No cumple / Requiere revisión (decide si sale en el CSV) · separa "¿hay defecto?" de "¿de qué tipo?".
- 25/11 tarde · Se mide solo con el puntuar.py oficial y clave_desarrollo.csv (datos/kit, sin subir); referencia en --sin-nucleo · es lo que puntúa la nota final.
- 25/11 tarde · Plazos, fechas, recuentos y P × I con reglas en código (src/agentes/reglas.py), nodo propio en el grafo · lo pide el enunciado y generaliza al corpus oculto.
- 25/11 tarde · Las citas pueden ser de Part-IS, de STD-SEC-001 o del propio documento (TipoClausula estandar / documento) y se verifican en código · muchos defectos se prueban con el estándar o con otro registro.
- 25/11 tarde · Puestos por niveles: 1 lectura de PDF y catálogo, 2 auditor y RAG, 3 reglas y registros, 4 evaluación y multimodal, 5 orquestación, trazabilidad, crítico, panel y pitch.
- 25/11 tarde · Guía oficial: la cláusula del CSV se normaliza a un único punto IS.I.OR.2xx (o «—»); columnas extra confianza, pagina, evidencia al final; validar_csv antes de entregar · §4 y §11 de 01_Guia_Reto_Airbus.
- 25/11 noche · La CLI va en modo lote: no espera a nadie ni da nada por aprobado (`auto_aprobar` es solo un alias); `--revisar` para el grafo y lo rechazado no sale en el CSV · ejecución desatendida sin fingir una revisión humana.
- 25/11 noche · El grafo envuelve el `nodo` de cada agente; `parametros` y `documentos_info` viajan en el estado y cada `nodo` los lee de ahí · cada dueño mantiene su archivo.
- 25/11 noche · Los duplicados del CSV se quitan por documento y por lo que señalan (requisito o identificadores de la ubicación, con un patrón propio), sin mirar el tipo · lo que sobra cuenta como error y puntuar.py no tiene por qué estar en la ejecución final.
- 25/11 noche · Lo que el extractor devuelve sin código de documento no se audita (aviso en el log) · puede haber un enunciado u otro PDF ajeno en la carpeta del corpus oculto.
- 25/11 noche · Una cita con apartado (IS.I.OR.210(a)) se verifica contra su punto, y la de varias celdas contra una misma fila · la normativa se indexa por punto y la evidencia de una tabla no siempre es contigua.
- 25/11 noche · Las decisiones del revisor van en `salidas/revision.json` con clave documento + ubicación + tipo, quién y cuándo · los H-xxx cambian entre ejecuciones y la revisión no se puede perder al volver a ejecutar.
- 25/11 noche · El panel lee también `documentos_info.json` y `revision.json` (no solo `informe.json`) · la familia sale de las cabeceras y no se toca el contrato `InformeAuditoria`.
- 25/11 noche · Un documento sin requisitos extraídos sale «sin auditar» en el informe y en el panel · con 13 escaneados sin OCR, no nombrarlos parecería que cumplen.
- 25/11 noche · Extractor (puesto 1): `Documento.fecha` es la fecha de corte si el documento la declara; si no, la de la versión actual, la de aprobación, la de emisión, el fin del periodo o (solo registros) la última entrada · el puesto 3 la usa como corte de los registros.
- 25/11 noche · Extractor: cada tabla da un `Requisito` por fila (`columnas` = {cabecera: valor}, ubicación 'Tabla N (§x), <clave>') y otro por la tabla entera ('Tabla N (§x)'). Clave de fila: el código de la primera columna identificativa, «texto» si no es un código, y si se repite se desempata con la fecha de la fila ('C2L (2026-05-11)') u otra columna · es el formato de la clave de desarrollo.
- 25/11 noche · Extractor: `Parametro.clave` se genera del nombre del parámetro en el estándar ('revocacion_tras_baja_o_cambio_de_funcion'), sin lista fija; LISTA-DOC se cruza por código y versión (admite sufijo '-Vn') · generaliza a otro corpus.
- 25/11 noche · Si el extractor falla con todos los PDF, el grafo los prueba uno a uno, se salta los que fallen (aviso) y repite con el resto junto · un PDF dañado no puede dejar el CSV vacío, y la versión en vigor y las referencias cruzan documentos.
- 25/11 noche · `streamlit>=1.57` · el panel usa selección de filas, `st.pills` y pestañas con estado.
- 26/11 00:30 · `load_dotenv(override=True)`: el `.env` manda sobre las `AZURE_*` de la sesión, y la CLI escribe al empezar qué servicios tienen configuración y si conectan (sin valores) · VS Code (`python.terminal.useEnvFile`) copia el `.env` al abrir la terminal, y una terminal anterior al cambio del `.env` tumbaba el auditor sin avisar.
