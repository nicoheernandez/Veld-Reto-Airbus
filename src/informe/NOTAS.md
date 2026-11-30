# Notas · src/informe

## Hecho
- Esqueleto con modo demo (fixtures/).
- 25/11 noche · El CSV se escribe lo primero y no depende del JSON ni del HTML. Si `respuestas.csv` está abierto en Excel, va a `respuestas_<hora>.csv` y se avisa.
- 25/11 noche · `a_filas`: una fila por defecto. Manda el requisito si la ubicación habla de él y su ID es único en el documento; si no, los identificadores de la ubicación (patrón genérico); si no hay, la figura o la ubicación entera. Comprobado con las 213 ubicaciones de la clave: no funde ningún defecto de los documentos puntuables.
- 25/11 noche · Requisitos siempre por `(documento, id)` (`indexar`, `requisitos_de`) en el CSV, el HTML y el panel.
- 25/11 noche · Panel (paso 11): decisiones en `salidas/revision.json` (`revision.py`), clave documento + ubicación + tipo, porque los H-xxx cambian entre ejecuciones. El CSV se regenera con todo o solo con lo aprobado y se valida. Las cabeceras de los documentos van aparte, en `documentos_info.json`.
- 25/11 noche · Informe HTML (paso 12, `html.py`): familias × tipos, cláusulas, documentos y detalle con el texto resaltado, en un solo archivo sin JavaScript. Sus cifras son las del CSV: un defecto = una fila (`elegir`).
- 25/11 noche · Lo que no se ha podido leer se ve (`lote`): con los 75 PDF y sin OCR, 13 escaneados no tienen requisitos. El informe y el panel los marcan «sin auditar» en vez de no nombrarlos.
- 25/11 noche · Un PDF dañado no deja el CSV vacío: el grafo se lo salta con un aviso, y sale «sin auditar» con el nombre de su archivo (`ilegibles`).
- 26/11 · `escribir_csv` escribe en un temporal y lo cambia por el anterior con `os.replace`: un corte nunca deja un CSV a medias. Si está abierto (Excel), reintenta dos veces y va a `respuestas_<hora>.csv`. Con `parcial=True` (CSV progresivo del grafo, tras cada etapa) solo sustituye si pasa `validar_csv` y nunca cambia de nombre.

- 30/11 · Estilo de Veld (portfolio): colores de la web, logotipo de Veld, tema del sistema o elegido con el botón de la cabecera como en la web (radios y `:has`, sin JavaScript), secciones plegables desde su título (casilla dentro del `<h2>`), gravedad junto a cada tipo y leyenda del semáforo. Orden como el Inicio de Veld. Al imprimir: claro y todo desplegado. Capturas en `docs/img/rediseno/despues-informe*.png`.

## Pendiente
- CSV progresivo por documento (paso 10): hoy es por etapa; si se corta el auditor se pierde lo de esa etapa.

## Decisiones
- Lo que el revisor rechaza no sale en el CSV. Un «Requiere revisión» solo sale si el revisor lo corrige a «No cumple» y tiene citas. Un hallazgo sin documento tampoco: se apunta en `errores`.
