"""Extractor · columnas que el OCR funde en una (issue-64; tarea del puesto 1 hecha por el puesto 5). Datos inventados."""

import pymupdf

from src.agentes import extractor as ex


def _tabla(filas):
    return ex.Tabla(pagina=1, bbox=(0, 0, 100, 100), filas=[list(f) for f in filas])


FUNDIDA = [["Fecha", "Equipo", "Incidencia", "Arreglada Prueba hecha"],
           ["2025-02-01 10:00", "AAA", "Fallo de verificación", "2025-02-01 12:30 Sí"],
           ["2025-02-03 08:15", "BBB", "Soporte lleno", "2025-02-04 09:15 No"],
           ["2025-02-07 22:40", "CCC", "Copia incompleta", "2025-02-08 01:40 Sí"],
           ["2025-02-09 11:05", "DDD", "Fallo de verificación", ""]]


def test_la_columna_fundida_se_parte_con_las_cabeceras_de_otra_tabla():
    fundida = _tabla(FUNDIDA)
    buena = _tabla([["Fecha", "Equipo", "Incidencia", "Arreglada", "Prueba hecha"], ["2025-03-01 10:00", "AAA", "x", "y", "Sí"]])
    ex.partir_columnas_fundidas([fundida, buena])
    assert fundida.filas[0] == ["Fecha", "Equipo", "Incidencia", "Arreglada", "Prueba hecha"]
    assert fundida.filas[1] == ["2025-02-01 10:00", "AAA", "Fallo de verificación", "2025-02-01 12:30", "Sí"]
    assert fundida.filas[2][3:] == ["2025-02-04 09:15", "No"]
    assert fundida.filas[4][3:] == ["", ""]  # la celda vacía se queda vacía en las dos


def test_sin_otra_tabla_la_primera_palabra_va_al_valor():
    fundida = _tabla(FUNDIDA)
    ex.partir_columnas_fundidas([fundida])
    assert fundida.filas[0][3:] == ["Arreglada", "Prueba hecha"]


def test_una_columna_de_texto_con_varias_palabras_no_se_parte():
    filas = [["Equipo", "Incidencia detectada", "Responsable de turno"],
             ["AAA", "Fallo de verificación", "J. Pérez"], ["BBB", "Soporte lleno", "M. Gil"],
             ["CCC", "Copia incompleta", "R. Sanz"], ["DDD", "Fallo de conexión", "L. Ruiz"]]
    t = _tabla(filas)
    ex.partir_columnas_fundidas([t])
    assert t.filas == filas


def test_una_sola_celda_con_forma_doble_no_parte_la_columna():
    una = [["Fecha", "Arreglada Prueba hecha"], ["x", "2025-02-01 12:30 Sí"], ["y", ""], ["z", "—"]]
    mezcla = [["Fecha", "Arreglada Prueba hecha"], ["x", "2025-02-01 12:30 Sí"], ["y", "2025-02-04"],
              ["z", "pendiente de verificar"], ["w", "2025-02-06 10:00 Sí"]]
    for filas in (una, mezcla):  # una sola celda, o no todas: no se parte
        t = _tabla(filas)
        assert ex.partir_columnas_fundidas([t]) == 0 and t.filas == filas


def test_marcas_o_formas_variadas_no_se_parten():
    variadas = [["Fecha", "Valor Unidad"], *[["x", f"12.{i} {u}"] for i, u in enumerate(["kg", "m", "s", "h", "ms"])]]
    formas = [["Fecha", "Arreglada Prueba hecha"], ["x", "2025-02-01 12:30 Sí"], ["y", "ayer Sí"], ["z", "2025-02-06 No"]]
    for filas in (variadas, formas):
        t = _tabla(filas)
        assert ex.partir_columnas_fundidas([t]) == 0 and t.filas == filas


def test_una_celda_con_columnspan_repetida_por_el_html_se_reparte_en_su_par_sin_columnas_de_mas():
    t = _tabla([["Equipo", "Arreglada Prueba hecha", "Arreglada Prueba hecha", "Nota"],
                ["AAA", "2025-02-01 12:30 Sí", "2025-02-01 12:30 Sí", "x"],
                ["BBB", "2025-02-04 09:15", "No", "y"],  # esta fila ya venía partida
                ["CCC", "2025-02-08 01:40 Sí", "2025-02-08 01:40 Sí", "z"]])
    assert ex.partir_columnas_fundidas([t]) == 1
    assert t.filas == [["Equipo", "Arreglada", "Prueba hecha", "Nota"], ["AAA", "2025-02-01 12:30", "Sí", "x"],
                       ["BBB", "2025-02-04 09:15", "No", "y"], ["CCC", "2025-02-08 01:40", "Sí", "z"]]


def test_por_cabeceras_conocidas_se_parte_aunque_no_todas_las_celdas_tengan_la_forma():
    fundida = _tabla([["Fecha", "Arreglada Prueba hecha"], ["x", "2025-02-01 12:30 Sí"], ["y", "—"]])
    buena = _tabla([["Fecha", "Arreglada", "Prueba hecha"]])
    assert ex.partir_columnas_fundidas([fundida, buena]) == 1
    assert fundida.filas == [["Fecha", "Arreglada", "Prueba hecha"], ["x", "2025-02-01 12:30", "Sí"], ["y", "—", ""]]


def test_una_tabla_nativa_no_pasa_por_el_arreglo(tmp_path, monkeypatch):
    llamadas = []
    monkeypatch.setattr(ex, "partir_columnas_fundidas", lambda tablas: llamadas.append(tablas))
    ruta = tmp_path / "nativo.pdf"
    doc = pymupdf.open()
    pagina = doc.new_page()
    for i, fila in enumerate(FUNDIDA):
        pagina.insert_text((50, 80 + 16 * i), " | ".join(fila), fontsize=9)
    doc.save(ruta)
    pdf = ex._leer_cache.__wrapped__(str(ruta), 0.0)
    assert not pdf.escaneado and llamadas == []
