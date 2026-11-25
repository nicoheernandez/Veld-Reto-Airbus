# Notas · src/informe

## Hecho
- Esqueleto con modo demo (fixtures/).
- 25/11 noche · El CSV se escribe lo primero y no depende del JSON ni del HTML. Si `respuestas.csv` está abierto en Excel, va a `respuestas_<hora>.csv` y se avisa.
- 25/11 noche · `a_filas`: una fila por defecto. Manda el requisito si la ubicación habla de él y su ID es único en el documento; si no, los identificadores de la ubicación (patrón genérico); si no hay, la figura o la ubicación entera. Comprobado con las 213 ubicaciones de la clave: no funde ningún defecto de los documentos puntuables.
- 25/11 noche · Requisitos siempre por `(documento, id)` (`indexar`, `requisitos_de`) en el CSV, el HTML y el panel.

## Pendiente
- Informe visual (paso 12 del plan): resumen por documento y familia. Con 75 PDF, `informe.documento` es una lista larguísima de rutas.
- CSV progresivo por documento (paso 10).

## Decisiones
- Lo que el revisor rechaza no sale en el CSV. Un hallazgo sin documento tampoco: se apunta en `errores`.
