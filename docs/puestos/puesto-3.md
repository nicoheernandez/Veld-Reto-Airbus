# Puesto 3 · Reglas en código y registros (nivel 3)

Eres el puesto 3. Lo tuyo es todo lo que se **calcula**: plazos, fechas, recuentos, P × I y cruces entre registros. El enunciado lo dice: "haced que el agente calcule con código en lugar de «leer» la tabla". En la clave de desarrollo es el bloque más grande y el más fácil de generalizar.

## Tus archivos
`src/agentes/reglas.py`, `tests/test_reglas.py`.

## Entradas y salidas
- Recibes `Requisito` con `columnas` (filas de tabla, del puesto 1), `Documento` (fecha de corte) y `Parametro` de STD-SEC-001.
- Entregas `Hallazgo` con `origen="regla"`, ubicación exacta de la fila y una cita literal de la celda.
- Hechas: recomendación («se recomienda/debería»), referencia rota, ID duplicado, P × I mal calculado, residual > inherente, `comparar_parametro`.
- Pendientes (por orden de rendimiento):
  1. Valores de requisitos frente a STD-SEC-001 (revocación, bloqueo de sesión, revisión de accesos, parcheo, retención, rotación de claves, TLS…).
  2. Registros con fecha de corte: vulnerabilidades fuera de plazo o vencidas, copias y pruebas de restauración, revisiones de acceso, hallazgos de auditoría vencidos o cerrados sin evidencia.
  3. Cruces: REG-PER ↔ REG-ACC (bajas sin revocar, cuentas de personas que no existen), REG-ACC ↔ REG-FOR (acceso antes de la formación, sin formación), REG-VUL ↔ REG-EXC / REG-CAM (excepción vencida o inexistente, RFC inexistente o con otra fecha).
  4. Resumen que no cuadra con la tabla de detalle (recuentos), fechas imposibles (corrección antes de detección), versiones de referencias frente a LISTA-DOC.
- Reglas **generales** (por cabecera de columna y tipo de registro), nunca por nombre de documento: la nota final es sobre otro corpus.

## Cómo se comprueba
- `python -m pytest -q tests/test_reglas.py` y `/evaluar --sin-nucleo` mirando el recall por canal "tabla" y "cruzado".

## No es tuyo
La extracción de tablas (1), el juicio en prosa (2), `src/esquemas.py` (5).
