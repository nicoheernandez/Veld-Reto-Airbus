"""Informe exportable y evidencia en HTML · puesto 5.

Un solo archivo sin JavaScript ni recursos externos: se abre sin red, se manda por correo y se imprime.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime
from html import escape

from src.esquemas import Documento, FilaSalida, Hallazgo, InformeAuditoria, TipoClausula, TipoHallazgo, Veredicto
from src.informe import APROBADOS, SIN_FAMILIA, clausula_principal, donde, elegir, familias, indexar, lote, requisitos_de

# ---------------------------------------------------------------- Texto resaltado

_CLASES = {**dict.fromkeys("-‐‑‒–—―−", "[-‐-―−]"), **dict.fromkeys("'‘’´`", "['‘’´`]"),
           **dict.fromkeys('"“”«»', '["“”«»]')}  # tipografía que cambia entre el PDF y lo que escribe el LLM


def _tramos(texto: str, fragmento: str) -> list[tuple[int, int]]:
    """Dónde aparece un fragmento, sin depender de mayúsculas, espacios, guiones ni comillas."""
    palabras = fragmento.split()
    if len("".join(palabras)) < 2:  # marcar un carácter suelto no ayuda a nadie
        return []
    patron = r"\s+".join("".join(_CLASES.get(c) or re.escape(c) for c in p) for p in palabras)
    # Si empieza o acaba en letra o cifra, va suelto: «30 días» no está en «130 días»
    patron = (r"(?<!\w)" if palabras[0][0].isalnum() else "") + patron + (r"(?!\w)" if palabras[-1][-1].isalnum() else "")
    return [m.span() for m in re.finditer(patron, texto, re.IGNORECASE)]


def resaltar(texto: str, fragmentos: Iterable[str]) -> str:
    """HTML del texto, escapado y con los fragmentos dentro de <mark>.

    Una cita de varias celdas («a · b») que no está seguida en el texto se marca celda a celda.
    """
    tramos = []
    for f in fragmentos:
        tramos += _tramos(texto, f) or [t for parte in f.split(" · ") for t in _tramos(texto, parte)]
    salida, fin = [], 0
    for a, b in sorted(tramos):
        if b <= fin:
            continue
        a = max(a, fin)  # tramos que se pisan: se marca lo que queda
        salida += [escape(texto[fin:a]), "<mark>", escape(texto[a:b]), "</mark>"]
        fin = b
    return "".join([*salida, escape(texto[fin:])])


def fragmentos(h: Hallazgo) -> list[str]:
    """Lo que hay que resaltar del documento: el texto que incumple y las citas del propio documento."""
    return [f for f in (h.texto_resaltado, *(c.texto_literal for c in h.citas if c.tipo == TipoClausula.DOCUMENTO)) if f]


# ---------------------------------------------------------------- Informe

QUE_ES = {
    TipoHallazgo.NO_CUMPLE: "incumple Part-IS o STD-SEC-001",
    TipoHallazgo.INCONSISTENCIA: "no cuadra con una tabla, una figura u otro documento",
    TipoHallazgo.COBERTURA: "falta un paso u obligación que la norma exige",
    TipoHallazgo.TRAZABILIDAD: "cláusula mal asignada, ID duplicado o referencia rota",
    TipoHallazgo.NO_VERIFICABLE: "requisito vago, sin criterio medible",
}

ESTILO = """
:root{color-scheme:light dark;--fondo:#f9f9f9;--papel:#fff;--tinta:#191919;--gris:#666;--linea:#e7e7e7;--serie:#257de0;--marca:#ffe08a}
@media (prefers-color-scheme:dark){:root{--fondo:#0b0b0b;--papel:#191919;--tinta:#efefef;--gris:#9c9c9c;--linea:#303030;--serie:#338ced;--marca:#6b5300}}
@media print{:root{color-scheme:light;--fondo:#fff;--papel:#fff;--tinta:#191919;--gris:#666;--linea:#e7e7e7;--serie:#257de0;--marca:#ffe08a}
 *{print-color-adjust:exact;-webkit-print-color-adjust:exact}article,tr{break-inside:avoid}}
*{box-sizing:border-box}
body{margin:0 auto;max-width:70rem;padding:2rem 1.25rem;background:var(--fondo);color:var(--tinta);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
h1{font-size:1.7rem;margin:0}h2{font-size:1.15rem;margin:0 0 .75rem}h3{font-size:1.05rem;margin:2rem 0 .5rem;overflow-wrap:anywhere}
a{color:inherit}small,.gris{color:var(--gris)}
section{background:var(--papel);border:1px solid var(--linea);border-radius:8px;padding:1rem 1.25rem;margin-top:1rem;overflow-x:auto}
.aviso{border-left:3px solid #fbb315;padding-left:.6rem}
.cifras{display:grid;grid-template-columns:repeat(auto-fit,minmax(9rem,1fr));gap:1rem;margin-top:1.25rem}
.cifras div{background:var(--papel);border:1px solid var(--linea);border-radius:8px;padding:.75rem 1rem}
.cifras b{display:block;font-size:1.6rem;font-weight:600;line-height:1.2}.cifras .lider b{font-size:3rem}.cifras .lider{grid-row:span 2}
.dos{display:grid;grid-template-columns:repeat(auto-fit,minmax(22rem,1fr));gap:0 1rem}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.3rem .6rem;border-bottom:1px solid var(--linea);vertical-align:middle;font-weight:400}
thead th{color:var(--gris);font-size:.85rem;vertical-align:bottom}tbody tr:last-child>*{border-bottom:0}
.n{text-align:right;font-variant-numeric:tabular-nums}.cero{color:var(--gris)}
.barra{width:55%;min-width:8rem}.barra i{display:inline-block;height:14px;width:calc(var(--v)*(100% - 3rem));min-width:2px;background:var(--serie);border-radius:0 4px 4px 0;vertical-align:middle}
.barra b{margin-left:.5rem;font-weight:600;font-variant-numeric:tabular-nums}.barra:hover i{filter:brightness(1.12)}
.calor{background:color-mix(in oklab,var(--serie) calc(var(--v)*50%),var(--papel));box-shadow:inset 0 0 0 1px var(--papel)}
article{border-top:1px solid var(--linea);padding:.75rem 0}article p{margin:.35rem 0}
.etiquetas{display:flex;flex-wrap:wrap;gap:.25rem .75rem;align-items:baseline;font-size:.9rem;color:var(--gris)}.etiquetas b{color:var(--tinta);font-size:1rem}
.v::before{content:"●";margin-right:.3rem}.NO_CUMPLE::before{color:#dc3c3d}.REVISAR::before{color:#fbb315}.CUMPLE::before{color:#0aac23}
blockquote{margin:.5rem 0;padding:.4rem .8rem;border-left:3px solid var(--linea);overflow-wrap:anywhere}
mark{background:var(--marca);color:inherit}ul{margin:.35rem 0;padding-left:1.1rem}summary{cursor:pointer;color:var(--gris);font-size:.9rem}
"""


def a_html(inf: InformeAuditoria, documentos: Sequence[Documento] = ()) -> str:
    """Informe completo: cifras, familias × tipos, cláusulas más incumplidas, documentos y detalle de cada hallazgo.

    Un «defecto» es una fila del CSV de entrega: las cifras del informe y las de `respuestas.csv` son las mismas.
    """
    indice = indexar(inf.requisitos)
    filas = elegir(inf.hallazgos, inf.requisitos)
    por_documento = defaultdict(list)  # documento → [(posición, hallazgo)]
    for n, h in enumerate(inf.hallazgos):
        por_documento[donde(h, indice)[0]].append((n, h))
    codigos, sin_auditar = lote(inf, documentos)
    de = familias(list(documentos))
    familia = {c: de.get(c, SIN_FAMILIA) for c in codigos}
    defectos = Counter(f.documento for f in filas.values())
    # Los de más defectos, primero; sin documento, al final
    orden = sorted(codigos, key=lambda c: (-defectos[c], c)) + ([""] if por_documento.get("") else [])
    ancla = {c: f"d{n}" for n, c in enumerate(orden)}
    cuerpo = [
        _cabecera(inf, codigos, sin_auditar), _cifras(inf, filas, codigos), _salud(inf), _descartados(inf),
        _por_familia(filas.values(), familia, sin_auditar),
        '<div class="dos">',
        _barras("Tipos de defecto", "Tipo", [(t.value, sum(f.tipo == t for f in filas.values()), QUE_ES[t]) for t in TipoHallazgo]),
        _barras("Cláusulas más incumplidas", "Cláusula", [(c, n, "referencia rota" if c == "—" else "")
                                                         for c, n in Counter(f.clausula for f in filas.values()).items()]),
        "</div>",
        _por_documento(inf, orden, familia, defectos, por_documento, sin_auditar, ancla),
        _detalle(inf, orden, documentos, por_documento, filas, indice, ancla),
    ]
    return (f'<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>Informe de auditoría</title><style>{ESTILO}</style></head><body>{''.join(cuerpo)}</body></html>")


def _n(valor: int, clase: str = "n") -> str:
    return f'<td class="{clase}{"" if valor else " cero"}">{valor}</td>'


def _cabecera(inf: InformeAuditoria, codigos: list[str], sin_auditar: list[str]) -> str:
    huella = f" · SHA-256 {inf.sha256_documento[:16]}…" if inf.sha256_documento else ""
    aviso = (f'<p class="aviso">⚠ {len(sin_auditar)} documento{"s" if len(sin_auditar) > 1 else ""} sin auditar (no se ha extraído ningún requisito): '
             f"{escape(', '.join(sin_auditar))}.</p>" if sin_auditar else "")
    return (f"<header><h1>Informe de auditoría de cumplimiento</h1><p class='gris'>{len(codigos)} documentos · "
            f"{len(inf.requisitos)} requisitos · Normativa: {escape(inf.normativa)}{huella} · "
            f"Generado el {datetime.now():%d/%m/%Y a las %H:%M}</p>{aviso}</header>")


def _cifras(inf: InformeAuditoria, filas: dict[int, FilaSalida], codigos: list[str]) -> str:
    cuenta = Counter(h.veredicto for h in inf.hallazgos)
    citas = [c for h in inf.hallazgos if h.veredicto != Veredicto.CUMPLE for c in h.citas]
    con_defectos = len({f.documento for f in filas.values()})
    aprobados = sum(inf.hallazgos[n].revision_humana in APROBADOS for n in filas)
    cifras = [(len(filas), "defectos (filas del CSV)"), (f"{con_defectos} de {len(codigos)}", "documentos con defectos"),
              (cuenta[Veredicto.REVISAR], "hallazgos que requieren revisión"), (cuenta[Veredicto.CUMPLE], "comprobaciones conformes"),
              (f"{sum(c.verificada for c in citas)} de {len(citas)}", "citas verificadas en la fuente"),
              (f"{aprobados} de {len(filas)}", "defectos aprobados por un revisor")]
    cajas = "".join(f'<div{" class=lider" if not n else ""}><b>{v}</b><small>{t}</small></div>' for n, (v, t) in enumerate(cifras))
    sin_cita = inf.clausulas_sin_cubrir
    cobertura = (f"<details><summary>{len(sin_cita)} cláusulas de la norma sin ninguna cita en los hallazgos</summary>"
                 f'<p class="gris">{escape(", ".join(sin_cita))}</p></details>' if sin_cita else "")
    return f'<div class="cifras">{cajas}</div>{cobertura}'


SEMAFORO = {"rojo": ("Rojo", "#dc3c3d"), "ambar": ("Ámbar", "#fbb315"), "verde": ("Verde", "#0aac23")}


def _salud(inf: InformeAuditoria) -> str:
    """Semáforo por documento: cuántos hay de cada color y por qué los que no están en verde. No son defectos."""
    if not inf.salud:
        return ""
    cuenta = Counter(s.estado for s in inf.salud)
    resumen = " · ".join(f'<span style="color:{color}">●</span> {cuenta[e]} {nombre.lower()}'
                         for e, (nombre, color) in SEMAFORO.items())
    orden = sorted((s for s in inf.salud if s.estado != "verde"), key=lambda s: (s.estado != "rojo", s.codigo or s.archivo))
    cuerpo = "".join(
        f'<tr><th scope="row">{escape(s.codigo or s.archivo)}</th>'
        f'<td><span style="color:{SEMAFORO[s.estado][1]}">●</span> {SEMAFORO[s.estado][0]}</td>'
        f'<td>{"<br>".join(escape(m) for m in s.motivos) or "<span class=gris>sin motivo</span>"}</td></tr>' for s in orden)
    tabla = ('<table><thead><tr><th scope="col">Documento</th><th scope="col">Estado</th><th scope="col">Motivos</th></tr>'
             f"</thead><tbody>{cuerpo}</tbody></table>" if cuerpo else '<p class="gris">Todos en verde.</p>')
    return (f'<section><h2>Salud de los documentos</h2><p>{resumen} <small class="gris">(semáforo sin LLM; no son '
            f"defectos ni salen en el CSV)</small></p>{tabla}</section>")


def _descartados(inf: InformeAuditoria) -> str:
    """PDF que la criba ha dejado fuera antes de leerlos (duplicados, ilegibles, sin código), con su motivo."""
    if not inf.descartados:
        return ""
    cuerpo = "".join(
        f'<tr><th scope="row">{escape(f"{e.carpeta}/{e.archivo}" if e.carpeta else e.archivo)}</th>'
        f"<td>{e.paginas or ''}</td><td>{escape(e.motivo)}</td></tr>" for e in inf.descartados)
    paginas = sum(e.paginas for e in inf.descartados)
    return (f'<section><h2>PDF que no se auditan</h2><p>{len(inf.descartados)} PDF descartados por la criba, sin '
            f'leerlos enteros ni pasarlos por el OCR ({paginas} páginas). <small class="gris">No son defectos ni salen '
            f'en el CSV.</small></p><table><thead><tr><th scope="col">Archivo</th><th scope="col">Páginas</th>'
            f'<th scope="col">Motivo</th></tr></thead><tbody>{cuerpo}</tbody></table></section>')


def _por_familia(filas: Iterable[FilaSalida], familia: dict[str, str], sin_auditar: list[str]) -> str:
    """Mapa familia × tipo: el color solo repite la cifra de la celda."""
    if set(familia.values()) <= {SIN_FAMILIA}:
        return ""
    celda = Counter((familia[f.documento], f.tipo) for f in filas)
    tope = max(celda.values(), default=1)
    cuerpo = ""
    for nombre in sorted(set(familia.values()), key=lambda x: (x == SIN_FAMILIA, x)):
        valores = [celda[nombre, t] for t in TipoHallazgo]
        calor = "".join(f'<td class="n calor{"" if v else " cero"}" style="--v:{v / tope:.2f}" '
                        f'title="{escape(nombre)} · {t.value}: {v}">{v}</td>' for t, v in zip(TipoHallazgo, valores))
        falta = _n(sum(familia[c] == nombre for c in sin_auditar)) if sin_auditar else ""
        cuerpo += (f'<tr><th scope="row">{escape(nombre)}</th>{_n(sum(f == nombre for f in familia.values()))}{falta}{calor}'
                   f"{_n(sum(valores))}</tr>")
    falta = '<th class="n" scope="col">Sin auditar</th>' if sin_auditar else ""
    tipos = "".join(f'<th class="n" scope="col">{t.value}</th>' for t in TipoHallazgo)
    return (f'<section><h2>Defectos por familia y tipo</h2><table><thead><tr><th scope="col">Familia</th>'
            f'<th class="n" scope="col">Documentos</th>{falta}{tipos}<th class="n" scope="col">Total</th></tr></thead>'
            f"<tbody>{cuerpo}</tbody></table></section>")


def _barras(titulo: str, columna: str, datos: list[tuple[str, int, str]]) -> str:
    """Barras horizontales ordenadas, con la cifra en la punta."""
    datos = sorted(datos, key=lambda d: (-d[1], d[0]))
    tope = max((n for _, n, _ in datos), default=0) or 1
    cuerpo = "".join(
        f'<tr><th scope="row">{escape(nombre)}{f"<br><small>{escape(nota)}</small>" if nota else ""}</th>'
        f'<td class="barra" title="{escape(nombre)}: {n}"><i style="--v:{n / tope:.3f}"></i><b>{n}</b></td></tr>'
        for nombre, n, nota in datos)
    cuerpo = cuerpo or '<tr><td colspan="2" class="gris">Ninguna</td></tr>'
    return (f'<section><h2>{titulo}</h2><table><thead><tr><th scope="col">{columna}</th><th scope="col">Defectos</th></tr></thead>'
            f"<tbody>{cuerpo}</tbody></table></section>")


def _por_documento(inf, orden, familia, defectos, por_documento, sin_auditar, ancla) -> str:
    requisitos = Counter(r.documento for r in inf.requisitos)
    tope = max(defectos.values(), default=0) or 1
    cuerpo = ""
    for codigo in orden:
        cuenta = Counter(h.veredicto for _, h in por_documento.get(codigo, []))
        nombre = escape(codigo or "Sin documento")
        if cuenta[Veredicto.NO_CUMPLE] or cuenta[Veredicto.REVISAR]:  # solo estos tienen detalle
            nombre = f'<a href="#{ancla[codigo]}">{nombre}</a>'
        n = defectos[codigo]
        if codigo in sin_auditar:  # un cero en cada columna diría que se ha mirado y está bien
            cuerpo += (f'<tr><th scope="row">{nombre}</th><td>{escape(familia[codigo])}</td>'
                       '<td class="aviso" colspan="4">⚠ sin auditar</td></tr>')
            continue
        cuerpo += (f'<tr><th scope="row">{nombre}</th><td>{escape(familia.get(codigo, SIN_FAMILIA))}</td>{_n(requisitos[codigo])}'
                   f'<td class="barra" style="width:30%"><i style="--v:{n / tope:.3f}"></i><b>{n}</b></td>'
                   f"{_n(cuenta[Veredicto.REVISAR])}{_n(cuenta[Veredicto.CUMPLE])}</tr>")
    return ('<section><h2>Por documento</h2><table><thead><tr><th scope="col">Documento</th><th scope="col">Familia</th>'
            '<th class="n" scope="col">Requisitos</th><th scope="col">Defectos</th><th class="n" scope="col">Requiere revisión</th>'
            f'<th class="n" scope="col">Conformes</th></tr></thead><tbody>{cuerpo}</tbody></table></section>')


def _detalle(inf, orden, documentos, por_documento, filas, indice, ancla) -> str:
    """Los hallazgos de cada documento. Los «Cumple» solo se cuentan: pueden ser miles y están en hallazgos.json."""
    fichas = {d.codigo: d for d in reversed(documentos)}
    bloques = []
    for codigo in orden:
        hallazgos = [(n, h) for n, h in por_documento.get(codigo, []) if h.veredicto != Veredicto.CUMPLE]
        if not hallazgos:
            continue
        ficha = fichas.get(codigo)
        titulo = " · ".join(escape(x) for x in (codigo or "Sin documento", ficha.titulo if ficha else "",
                                                f"v{ficha.version}" if ficha and ficha.version else "") if x)
        hallazgos.sort(key=lambda x: (x[0] not in filas, x[0]))  # primero lo que sale en el CSV
        bloques.append(f'<h3 id="{ancla[codigo]}">{titulo}</h3>' + "".join(_hallazgo(h, filas.get(n), indice) for n, h in hallazgos))
    return f"<section><h2>Hallazgos por documento</h2>{''.join(bloques) or '<p class=gris>Ninguno</p>'}</section>"


def _hallazgo(h: Hallazgo, fila: FilaSalida | None, indice) -> str:
    documento, ubicacion, _ = donde(h, indice)
    etiquetas = [f"<b>{escape(ubicacion)}</b>", f'<span class="v {h.veredicto.name}">{h.veredicto.value}</span>', h.tipo.value,
                 clausula_principal(h), f"confianza {h.confianza:.0%}", f"revisión: {h.revision_humana}", escape(h.id)]
    if h.veredicto == Veredicto.NO_CUMPLE and fila is None:
        motivo = ("" if h.revision_humana == "rechazado" else " (le falta el documento)" if not documento else
                  " (le falta la ubicación)" if not ubicacion else " (otro hallazgo señala lo mismo)")
        etiquetas.append(f"no sale en el CSV{motivo}")
    partes = ['<div class="etiquetas">' + "".join(e if e.startswith("<") else f"<span>{e}</span>" for e in etiquetas) + "</div>",
              f"<p>{escape(h.justificacion)}</p>"]
    marcas = fragmentos(h)
    for r in requisitos_de(h, indice):
        pagina = f", página {r.pagina}" if r.pagina else ""
        partes.append(f"<blockquote><small>{escape(r.documento or '')} {escape(r.ubicacion or r.id)}{pagina}</small><br>"
                      f"{resaltar(r.texto, marcas)}</blockquote>")
    if h.citas:
        partes.append("<ul>" + "".join(
            f"<li>{escape(c.clausula_id)} <small>({c.tipo.value}, {'verificada' if c.verificada else 'sin verificar'})</small>: "
            f"«{escape(c.texto_literal)}»</li>" for c in h.citas) + "</ul>")
    if h.recomendacion:
        partes.append(f"<p>Recomendación: {escape(h.recomendacion)}</p>")
    if h.comentario_revisor:
        partes.append(f"<p>Comentario del revisor: {escape(h.comentario_revisor)}</p>")
    if h.traza:
        partes.append("<details><summary>Pasos de los agentes</summary><ul>" + "".join(f"<li>{escape(p)}</li>" for p in h.traza)
                      + "</ul></details>")
    return f"<article>{''.join(partes)}</article>"
