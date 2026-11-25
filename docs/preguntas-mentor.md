# Preguntas para el mentor (miércoles, 17:00)

Apuntar la respuesta debajo de cada pregunta y pasar lo que cambie algo a decisiones.md.

1. El gold: ¿qué formato tiene? ¿Cómo se calcula el F1 (por veredicto de cada requisito, por hallazgo, cuentan las inconsistencias)? ¿"Revisar" cuenta como acierto o como fallo?
2. Trazabilidad: ¿"enlazado correctamente" es la cláusula exacta (IS.I.OR.205) o vale también el AMC/GM o el artículo padre?
3. Normativa: ¿Part-IS completa o un subconjunto? ¿Nos la dan en el volumen o la descargamos? ¿Qué revisión?
4. Documento: ¿cuántos requisitos, qué formato, lleva figuras que haya que analizar?
5. Modelos: ¿qué despliegues hay en Azure OpenAI (chat, embeddings, visión) y con qué límites?
6. Herramientas: ¿podemos usar asistentes de programación como Claude Code? Traemos la estructura del repo preparada: ¿algún problema?
7. Entregables: ¿cuánto dura la exposición? ¿La documentación va en el repo (Markdown) o en otro formato?
8. Prioridades: si tuvieran que elegir, ¿valoran más la auditoría de cumplimiento o la consistencia del documento?

## Tras el dataset nuevo (25/11 tarde)
9. ¿El corpus de la nota final tiene los mismos códigos de documento y patrones de ID (C2L-SEC-nnn, VUL-…), o cambian los sistemas?
10. ¿Cómo se ejecuta nuestra solución sobre el corpus oculto: en nuestra plataforma, con qué tiempo máximo y con qué cuota de Azure OpenAI?
11. La cláusula se compara como texto exacto: ¿para un defecto sin cláusula hay que poner «—» (guion largo)? ¿Y las compuestas como «IS.I.OR.205/.210»?
12. ¿Cuenta algo la columna `tipo` en la nota, o solo documento + ubicación + cláusula?
