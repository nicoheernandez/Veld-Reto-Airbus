# Notas · src/normativa

## Hecho
- `cargar.py`: XML de las Easy Access Rules → `datos/normativa.json` (lista de `Clausula`).
  `python -m src.normativa.cargar datos/<archivo>.xml`
- Revisión de diciembre de 2025: **318 cláusulas** (61 norma · 91 AMC · 166 GM), 23 temas descartados.
- Tests en `tests/test_normativa.py` sobre `fixtures/normativa_extracto.xml`, que son 10 temas reales
  recortados del XML completo: Disclaimer, Article 5 + GM1 Article 5(1), IS.I.OR.205 + AMC1(a) + GM1,
  IS.D.OR.215 + GM3, IS.D.OR.225 + AMC1.

## Estructura del XML (lo aprendido)
- No es un XML propio de la EASA: es un **Word en "flat OPC"** (`pkg:package`, 32 MB, con imágenes en base64).
  Solo importan dos partes:
  - `/customXml/item9.xml` → `er:document` (espacio de nombres `http://www.easa.europa.eu/erules-export`):
    el índice, con 341 `er:topic`, cada uno con `source-title`, `TypeOfContent`, `RegulatorySource`,
    `ParentIR` y `sdt-id`.
  - `/word/document.xml` → el texto. Cada tema es un `w:sdt` (alias `topic`) cuyo `w:id` = `sdt-id`.
    Casan 341/341 y ningún tema está dentro de otro.
- **Jerarquía**: `er:toc` / `er:heading` / `er:topic`. Un `er:toc` va *justo detrás* del topic o heading
  del que cuelga (es su hermano, no su hijo). Así se saca el padre de los AMC/GM y el reglamento o la Part
  de cada bloque.
- `ParentIR` guarda el **título** del padre, no su ID, y en la parte del Reglamento Delegado 2022/1645
  viene vacío. No sirve: el padre sale del anidamiento (y se contrasta con el ID).
- **Dos reglamentos en un solo XML**: Ejecución 2023/203 (artículos 1–16, Annex I Part-IS.AR, Annex II
  Part-IS.I.OR; los anexos III–IX son enmiendas a otros reglamentos, sin texto propio) y Delegado
  2022/1645 (artículos 1–8, Annex Part-IS.D.OR). IS.I.OR e IS.D.OR tienen textos casi iguales.
- **Tipos** (`TypeOfContent`): `IR`/`DR` → norma, `AMC to IR/DR` → AMC, `GM to IR/DR` → GM; el resto
  (portada, aviso legal, índice, acrónimos, considerandos, firma, memorando) → se descarta.
- **Texto de cada tema**: el 1.er párrafo con estilo `Heading*` es "ID + título"; el párrafo con estilo
  `Dxshortdesc` es la fuente reglamentaria (`Regulation (EU) 2023/203`, `ED Decision 2023/009/R`), a veces
  dentro de un `w:sdt` "Regulatory source" y a veces no. Las letras de los apartados son texto literal
  seguido de `w:tab` (sin pasar el tab a espacio sale `(a)The…`). Los bullets no llevan carácter.
- Las tablas están sobre todo en las definiciones y los apéndices. Se guardan una fila por línea, con las
  celdas separadas por ` | `.

## Erratas del XML (el conversor las maneja y avisa)
- Título del índice con basura delante: `5378459906000GM1 IS.AR.215(c) …` → se usa el encabezado del texto.
- `GM3 IS.D.OR. 215(a)&(b)`: espacio de más en el ID → se normaliza a `GM3 IS.D.OR.215(a)&(b)`.
- `AMC1 IS.D.OR.225` aparece como GM en el índice → manda el prefijo del ID (AMC), con aviso.
- Espacios no separables (U+00A0) y rayas (– —) en los títulos → NFKC.
- `Appendix VI` (ECSF) son 17 imágenes sin texto → se descarta con aviso (haría falta visión para usarlo).

## IDs
- IS.*: formato oficial tal cual (`IS.I.OR.205`, `AMC1 IS.I.OR.205(a)`, `GM1 IS.AR.215(b)&(c)`).
- Artículos: con el reglamento detrás → `Article 3 (2023/203)`, `GM1 Article 5(1) (2023/203)`.
- Apéndices: con la Part detrás → `Appendix I (Part-IS.I.OR)`. Con el reglamento no bastaba, porque el
  2023/203 tiene dos juegos: tras Part-IS.AR (I–IV) y tras Part-IS.I.OR (I–VI).
- El conversor avisa si algún ID sale repetido (ahora mismo, ninguno).

## Campo `parte` y regla de filtrado
- `Clausula.parte` toma solo estos valores: `IS.AR`, `IS.I.OR`, `IS.D.OR`, `2023/203`, `2022/1645`.
  `cargar.py` avisa si sale cualquier otro (por ejemplo `Part-IS.I.OR`), porque rompería los filtros.
  - IS.* y sus AMC/GM: la Part del ID (`AMC1 IS.I.OR.205(a)` → `IS.I.OR`). Se contrasta con el anexo
    en el que está; si no coinciden, avisa.
  - Apéndices: la Part del anexo en el que están (`Appendix I (Part-IS.AR)` → `IS.AR`).
  - Artículos y sus GM: el reglamento (`GM1 Article 3 (2023/203)` → `2023/203`).
- Revisión de dic 2025: IS.AR 72 · IS.I.OR 107 · IS.D.OR 105 · 2023/203 21 · 2022/1645 13.
- **Regla de filtrado al buscar** (para no perder los artículos, como las definiciones del Article 3):
  - Documento sujeto a **IS.I.OR** → `parte` en (`IS.I.OR`, `2023/203`): 128 cláusulas.
  - Documento sujeto a **IS.D.OR** → `parte` en (`IS.D.OR`, `2022/1645`): 118 cláusulas.
  - `IS.AR` son requisitos para las autoridades competentes, no para las organizaciones: solo entra si
    se audita a una autoridad.

## Pendiente
- `indexar.py` (puesto 2): índice de Azure AI Search. Por defecto se filtra IS.I.OR (`config.filtro_busqueda()`): los 5 documentos del reto son Reg. 2023/203.
- Si el gold cita los artículos sin reglamento (`Article 3`), habrá que mapearlo al evaluar.
- Viñetas automáticas (ver "Numeración automática"): de momento no se reconstruyen.
- El fixture se regenera con `python -m src.normativa.extracto datos/<archivo>.xml` (los temas están en
  `TEMAS`; si cambian, revisar `ESPERADO` en `tests/test_normativa.py`).

## Numeración automática de Word (medido el 24/11, revisión dic 2025)
- En el cuerpo solo hay 2 `w:numPr` directos, ambos con `numId=0` (= sin numeración). Toda la numeración
  automática viene de los **estilos** `bullet0`, `bullet1` y `bullet2`, y son **viñetas**, nunca números.
  Las letras y números de los apartados (`(a)`, `(1)`, `(i)`) son siempre texto literal: aparecen en
  40 normas, 52 AMC y 48 GM.
- Afecta a **61 de 318 cláusulas** (57 GM, 4 AMC, 0 normas): 907 párrafos fuera de tablas y 30 dentro.
  25 cláusulas tienen viñetas de segundo nivel (`bullet1`).
- Qué se pierde: el símbolo "•" y el nivel de sangría. El texto de cada viñeta queda entero y en su
  propia línea, así que las citas literales no se ven afectadas.

## Decisiones
- 24/11 · IDs de artículos con reglamento y de apéndices con Part (ver arriba) · son únicos y se mantiene el formato oficial.
