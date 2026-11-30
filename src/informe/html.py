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

# Colores de Veld (web/index.html): neutros zinc, verde de la marca y gravedad Alta/Media/Baja. El tema oscuro se define una
# vez y se aplica en pantalla con el del sistema o con el selector de la cabecera (radios + :has, sin JavaScript); al imprimir, claro.
_CLARO = ("--fondo:#fafafa;--papel:#fff;--chip:#f4f4f5;--tinta:#09090b;--tinta2:#3f3f46;--gris:#71717a;--linea:#e4e4e7;"
          "--marca-verde:#1e9e62;--grad:linear-gradient(90deg,#6eaa0a,#1e9e62 40%,#0f85b5 75%,#1f4fe0);--calor:#1e9e62;--grad-logo:linear-gradient(70deg,#6eaa0a 6.9%,#1e9e62 41.5%,#0f85b5 71.7%,#1f4fe0 93.3%);--marca:#fde68a;"
          "--alta:#e5484d;--alta-t:#c62a2f;--alta-bg:#feebec;--media:#f76b15;--media-t:#b54708;--media-bg:#fff1e7;"
          "--baja:#0090ff;--baja-t:#0b68cb;--baja-bg:#e8f3ff;--verde:#30a46c;--ambar:#f5a524;--aviso-bg:#fff1e7;color-scheme:light")
_OSCURO = ("--fondo:#09090b;--papel:#0f0f11;--chip:#18181b;--tinta:#fafafa;--tinta2:#d4d4d8;--gris:#a1a1aa;--linea:#27272a;"
           "--marca-verde:#3dd68c;--grad:linear-gradient(90deg,#c6f432,#3dd68c 40%,#19a9db 75%,#2457f5);--calor:#3dd68c;--grad-logo:linear-gradient(70deg,#c6f432 6.9%,#3dd68c 41.5%,#19a9db 71.7%,#2457f5 93.3%);--marca:#6b5300;"
           "--alta-t:#ff9592;--alta-bg:rgba(229,72,77,.16);--media-t:#ffa057;--media-bg:rgba(247,107,21,.16);"
           "--baja-t:#70b8ff;--baja-bg:rgba(0,144,255,.16);--aviso-bg:rgba(247,107,21,.14);color-scheme:dark")
GRAVEDAD = {TipoHallazgo.NO_CUMPLE: ("alta", "Alta"), TipoHallazgo.INCONSISTENCIA: ("media", "Media"),
            TipoHallazgo.TRAZABILIDAD: ("media", "Media"), TipoHallazgo.COBERTURA: ("baja", "Baja"), TipoHallazgo.NO_VERIFICABLE: ("baja", "Baja")}
ESTILO = (f":root{{{_CLARO}}}"
          f"@media screen and (prefers-color-scheme:dark){{:root:not(:has(input[name=tema][value=claro]:checked)){{{_OSCURO}}}}}"
          f"@media screen{{:root:has(input[name=tema][value=oscuro]:checked){{{_OSCURO}}}}}"
          f"@media print{{.tema,.pl::after{{display:none!important}}section>*{{display:revert!important}}"
          "*{print-color-adjust:exact;-webkit-print-color-adjust:exact}article,tr{break-inside:avoid}}" + """
*{box-sizing:border-box}
body{margin:0 auto;max-width:72rem;padding:1.5rem 1.25rem 3rem;background:var(--fondo);color:var(--tinta);
 font:14.5px/1.5 "Geist","Inter",-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;-webkit-font-smoothing:antialiased}
h1{font-size:2rem;line-height:1.1;letter-spacing:-.03em;margin:.75rem 0 .25rem}h2{font-size:.9rem;font-weight:600;color:var(--tinta2);margin:0 0 .75rem}
h3{font-size:1.02rem;margin:1.75rem 0 .5rem;overflow-wrap:anywhere}
a{color:inherit;text-decoration-color:var(--linea);text-underline-offset:3px}a:hover{text-decoration-color:currentColor}small,.gris{color:var(--gris)}
header{display:grid;gap:.25rem}
.marca{display:flex;align-items:center;gap:.85rem;flex-wrap:wrap}
.logo{display:block;flex:none;height:26px;aspect-ratio:4562/2034;background:var(--grad-logo)}.logo svg{display:block;width:100%;height:100%;fill:var(--fondo)}
.lema{padding-left:.75rem;border-left:1px solid var(--linea);font-size:.78rem;font-weight:650;line-height:1.3}.lema b{display:block;font-weight:inherit}
.lema .verde{color:var(--marca-verde)}
.tema{margin-left:auto}.tema input{position:absolute;opacity:0;pointer-events:none}
.tema label{display:none;place-items:center;width:32px;height:32px;border:1px solid var(--linea);border-radius:8px;background:var(--papel);
 color:var(--tinta2);cursor:pointer;transition:transform .16s cubic-bezier(.23,1,.32,1),background-color .15s,color .15s}
.tema label:hover{background:var(--chip);color:var(--tinta)}.tema label:active{transform:scale(.97)}
.tema:has([value=sistema]:checked) label:has([value=claro]),.tema:has([value=claro]:checked) label:has([value=oscuro]),
.tema:has([value=oscuro]:checked) label:has([value=sistema]){display:grid}
svg.i{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round}
@media (prefers-reduced-motion:no-preference){.tema svg{animation:temaIn .42s cubic-bezier(.23,1,.32,1)}}
@keyframes temaIn{from{opacity:0;transform:rotate(-90deg) scale(.5);filter:blur(2px)}}
.tema label:has(:focus-visible),.pl:has(:focus-visible){outline:2px solid var(--marca-verde);outline-offset:2px}
section{background:var(--papel);border:1px solid var(--linea);border-radius:18px;padding:1.1rem 1.25rem;margin-top:1rem;overflow-x:auto}
.pl{display:flex;align-items:center;gap:.5rem;cursor:pointer;border-radius:6px}.pl input{position:absolute;opacity:0;pointer-events:none}
.pl::after{content:"";margin-left:auto;width:7px;height:7px;border:solid var(--gris);border-width:0 1.6px 1.6px 0;transform:translateY(2px) rotate(-135deg);transition:transform .25s}
.pl:has(input:not(:checked))::after{transform:translateY(-2px) rotate(45deg)}
section:has(>h2 input:not(:checked))>:not(h2){display:none}section:has(>h2 input:not(:checked))>h2{margin:0}
.aviso{margin:.5rem 0 0;padding:.6rem .9rem;border-radius:12px;background:var(--aviso-bg)}
.cifras{display:grid;grid-template-columns:repeat(auto-fit,minmax(9.5rem,1fr));gap:.75rem;margin-top:1.25rem}
.cifras div{display:flex;flex-direction:column;gap:.4rem;background:var(--papel);border:1px solid var(--linea);border-radius:18px;padding:1rem 1.1rem}
.cifras b{display:block;font-size:1.75rem;font-weight:650;line-height:1;letter-spacing:-.02em;font-variant-numeric:tabular-nums;white-space:nowrap}
.cifras small{display:block;font-size:.82rem;line-height:1.35}.cifras .lider b{color:var(--marca-verde)}
body,section,.cifras div{transition:background-color .2s,border-color .2s,color .2s}
.dos{display:grid;grid-template-columns:repeat(auto-fit,minmax(22rem,1fr));gap:0 1rem;align-items:start}
details{margin-top:.5rem}summary{cursor:pointer;color:var(--gris);font-size:.88rem}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:.4rem .6rem;border-bottom:1px solid var(--linea);vertical-align:middle;font-weight:400}
thead th{color:var(--gris);font-size:.8rem;vertical-align:bottom}tbody tr:last-child>*{border-bottom:0}tbody th{font-weight:500}
.n{text-align:right;font-variant-numeric:tabular-nums}.cero{color:var(--gris)}
.barra{width:45%;min-width:8rem}.barra i{display:inline-block;height:8px;width:calc(var(--v)*(100% - 3rem));min-width:2px;background:var(--grad);border-radius:99px;vertical-align:middle}
.barra b{margin-left:.5rem;font-weight:600;font-variant-numeric:tabular-nums}
.calor{background:color-mix(in oklab,var(--calor) calc(var(--v)*45%),var(--papel));box-shadow:inset 0 0 0 2px var(--papel);border-radius:8px}
.sev{display:inline-flex;align-items:center;gap:.3rem;margin-left:.4rem;padding:0 .45rem;border-radius:99px;font-size:.75rem;font-weight:500;vertical-align:1px}
.sev::before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}.sev::after{content:attr(data-g)}
.sev.alta{background:var(--alta-bg);color:var(--alta-t)}.sev.media{background:var(--media-bg);color:var(--media-t)}.sev.baja{background:var(--baja-bg);color:var(--baja-t)}
.sem{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:.35rem;vertical-align:1px}
.sem.verde{background:var(--verde)}.sem.ambar{background:var(--ambar)}.sem.rojo{background:var(--alta)}
.leyenda{display:flex;flex-wrap:wrap;gap:.25rem 1rem;font-size:.85rem;color:var(--gris)}
article{border-top:1px solid var(--linea);padding:.85rem 0}article p{margin:.35rem 0}
.etiquetas{display:flex;flex-wrap:wrap;gap:.25rem .75rem;align-items:baseline;font-size:.86rem;color:var(--gris)}.etiquetas b{color:var(--tinta);font-size:1rem}
.v::before{content:"●";margin-right:.3rem}.NO_CUMPLE::before{color:var(--alta)}.REVISAR::before{color:var(--ambar)}.CUMPLE::before{color:var(--verde)}
blockquote{margin:.5rem 0;padding:.5rem .85rem;border-radius:10px;background:var(--fondo);border:1px solid var(--linea);overflow-wrap:anywhere}
mark{background:var(--marca);color:inherit;border-radius:3px;padding:0 1px}ul{margin:.35rem 0;padding-left:1.1rem}
""")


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
        _cabecera(inf, codigos, sin_auditar), _cifras(inf, filas, codigos),
        '<div class="dos">',
        _barras("Tipos de defecto", "Tipo", [(t.value, sum(f.tipo == t for f in filas.values()), QUE_ES[t]) for t in TipoHallazgo],
                gravedad=True),
        _barras("Cláusulas más incumplidas", "Cláusula", [(c, n, "referencia rota" if c == "—" else "")
                                                         for c, n in Counter(f.clausula for f in filas.values()).items()]),
        "</div>",
        _por_documento(inf, orden, familia, defectos, por_documento, sin_auditar, ancla), _salud(inf), _descartados(inf),
        _por_familia(filas.values(), familia, sin_auditar),
        _detalle(inf, orden, documentos, por_documento, filas, indice, ancla),
    ]
    return (f'<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>Informe de auditoría</title><style>{ESTILO}</style></head><body>{''.join(cuerpo)}</body></html>")


def _h2(titulo: str) -> str:
    """Título de sección que la pliega o despliega (casilla dentro de la etiqueta: sin JavaScript ni ids)."""
    return f'<h2><label class="pl"><input type="checkbox" checked>{titulo}</label></h2>'


def _n(valor: int, clase: str = "n") -> str:
    return f'<td class="{clase}{"" if valor else " cero"}">{valor}</td>'


# Logotipo de Veld (el de web/index.html), sin url() ni enlaces: el degradado es el fondo de la caja (CSS) y encima va el
# fondo de la página con la forma del logotipo recortada (un solo trazado par-impar: el rectángulo y las letras).
_LOGO = ('<span class="logo" role="img" aria-label="Veld"><svg viewBox="0 0 4562 2034" aria-hidden="true">'
         '<g transform="translate(260 1750) scale(1 -1)"><path fill-rule="evenodd" d="M-1260 2750H5302V-1284H-1260Z '
         'M0 1056 L387.2 1056 L684.1 473.3 L1344.3 1490 L1755.7 1490 L788.1 0 L538.1 0 Z M1874.8 -24C2130.8 -24 2334.8 122 2373.8 332H2104.8C2077.8 250 1998.8 197 1883.8 197C1728.8 197 1638.8 298 1633.8 454H2384.8V533C2384.8 855 2175.8 1080 1864.8 1080C1561.8 1080 1346.8 849 1346.8 527C1346.8 206 1554.8 -24 1874.8 -24ZM1635.8 642C1651.8 774 1738.8 856 1870.8 856C2003.8 856 2091.8 774 2106.8 642Z M2827.8 1490H2532.8V0H2827.8Z M3436.8 -22C3575.8 -22 3688.8 39 3749.8 162H3750.8V0H4040.8V1490H3746.8V910H3745.8C3677.8 1024 3571.8 1078 3434.8 1078C3164.8 1078 2979.8 853 2979.8 529C2979.8 198 3160.8 -22 3436.8 -22ZM3512.8 218C3369.8 218 3276.8 331 3276.8 529C3276.8 727 3369.8 840 3512.8 840C3661.8 840 3760.8 717 3760.8 529C3760.8 340 3661.8 218 3512.8 218Z"/><path d="M145.5 682.3L524.2 875.3 552.3 820 173.6 627.1Z"/></g></svg></span>')
# Botón de tema como el de Veld: un icono (pantalla, sol o luna) con el tema actual que, al pulsarlo, pasa al siguiente
# (sistema → claro → oscuro → sistema). Sin JavaScript: cada radio va en la etiqueta que se ve con el tema anterior.
_ICONO = {"pantalla": '<rect x="2" y="2.75" width="12" height="8.5" rx="1.5"/><path d="M5.75 13.75h4.5M8 11.25v2.5"/>',
          "sol": '<circle cx="8" cy="8" r="2.75"/><path d="M8 1.75v1.5M8 12.75v1.5M1.75 8h1.5M12.75 8h1.5M3.6 3.6l1.06 1.06M11.34 '
                 '11.34l1.06 1.06M3.6 12.4l1.06-1.06M11.34 4.66l1.06-1.06"/>',
          "luna": '<path d="M13.25 9.6A5.5 5.5 0 0 1 6.4 2.75 5.5 5.5 0 1 0 13.25 9.6z"/>'}
_TEMA = ('<div class="tema" role="radiogroup" aria-label="Tema">' + "".join(
    f'<label title="Tema: {antes} · cambiar a {v}"><input type="radio" name="tema" value="{v}" aria-label="Tema {v}"'
    f'{" checked" if v == "sistema" else ""}><svg class="i" viewBox="0 0 16 16" aria-hidden="true">{_ICONO[icono]}</svg></label>'
    for v, antes, icono in (("sistema", "oscuro", "luna"), ("claro", "sistema", "pantalla"), ("oscuro", "claro", "sol"))) + "</div>")
_MARCA = ('<div class="marca">' + _LOGO + '<span class="lema"><b>Veld coteja cada documento.</b> '
          '<b class="verde">El auditor, por fin, audita.</b></span>' + _TEMA + "</div>")


def _cabecera(inf: InformeAuditoria, codigos: list[str], sin_auditar: list[str]) -> str:
    huella = f" · SHA-256 {inf.sha256_documento[:16]}…" if inf.sha256_documento else ""
    aviso = (f'<p class="aviso">⚠ {len(sin_auditar)} documento{"s" if len(sin_auditar) > 1 else ""} sin auditar (no se ha extraído ningún requisito): '
             f"{escape(', '.join(sin_auditar))}.</p>" if sin_auditar else "")
    return (f"<header>{_MARCA}<h1>Informe de auditoría de cumplimiento</h1><p class='gris'>{len(codigos)} documentos · "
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


SEMAFORO = {"rojo": ("Rojo", "#e5484d"), "ambar": ("Ámbar", "#f5a524"), "verde": ("Verde", "#30a46c")}


def _salud(inf: InformeAuditoria) -> str:
    """Semáforo por documento: cuántos hay de cada color y por qué los que no están en verde. No son defectos."""
    if not inf.salud:
        return ""
    cuenta = Counter(s.estado for s in inf.salud)
    resumen = " · ".join(f'<i class="sem {e}"></i>{cuenta[e]} {nombre.lower()}'
                         for e, (nombre, color) in SEMAFORO.items())
    orden = sorted((s for s in inf.salud if s.estado != "verde"), key=lambda s: (s.estado != "rojo", s.codigo or s.archivo))
    cuerpo = "".join(
        f'<tr><th scope="row">{escape(s.codigo or s.archivo)}</th>'
        f'<td><i class="sem {s.estado}"></i>{SEMAFORO[s.estado][0]}</td>'
        f'<td>{"<br>".join(escape(m) for m in s.motivos) or "<span class=gris>sin motivo</span>"}</td></tr>' for s in orden)
    tabla = ('<table><thead><tr><th scope="col">Documento</th><th scope="col">Estado</th><th scope="col">Motivos</th></tr>'
             f"</thead><tbody>{cuerpo}</tbody></table>" if cuerpo else '<p class="gris">Todos en verde.</p>')
    leyenda = ('<p class="leyenda"><span>Lectura del PDF:</span><span><i class="sem verde"></i>sin problemas</span>'
               '<span><i class="sem ambar"></i>conviene revisarla</span><span><i class="sem rojo"></i>con problemas</span></p>')
    return (f'<section>{_h2("Salud de los documentos")}<p>{resumen} <small class="gris">(semáforo sin LLM; no son '
            f"defectos ni salen en el CSV)</small></p>{leyenda}{tabla}</section>")


def _descartados(inf: InformeAuditoria) -> str:
    """PDF que la criba ha dejado fuera antes de leerlos (duplicados, ilegibles, sin código), con su motivo."""
    if not inf.descartados:
        return ""
    cuerpo = "".join(
        f'<tr><th scope="row">{escape(f"{e.carpeta}/{e.archivo}" if e.carpeta else e.archivo)}</th>'
        f'<td class="n">{e.paginas or ""}</td><td>{escape(e.motivo)}</td></tr>' for e in inf.descartados)
    paginas = sum(e.paginas for e in inf.descartados)
    return (f'<section>{_h2("PDF que no se auditan")}<p>{len(inf.descartados)} PDF descartados por la criba, sin '
            f'leerlos enteros ni pasarlos por el OCR ({paginas} páginas). <small class="gris">No son defectos ni salen '
            f'en el CSV.</small></p><table><thead><tr><th scope="col">Archivo</th><th class="n" scope="col">Páginas</th>'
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
    return (f'<section>{_h2("Defectos por familia y tipo")}<table><thead><tr><th scope="col">Familia</th>'
            f'<th class="n" scope="col">Documentos</th>{falta}{tipos}<th class="n" scope="col">Total</th></tr></thead>'
            f"<tbody>{cuerpo}</tbody></table></section>")


def _barras(titulo: str, columna: str, datos: list[tuple[str, int, str]], gravedad: bool = False) -> str:
    """Barras horizontales ordenadas, con la cifra en la punta. Con `gravedad`, cada tipo lleva su Alta/Media/Baja."""
    datos = sorted(datos, key=lambda d: (-d[1], d[0]))
    tope = max((n for _, n, _ in datos), default=0) or 1
    cuerpo = "".join(
        f'<tr><th scope="row">{escape(nombre)}{_gravedad(nombre) if gravedad else ""}{f"<br><small>{escape(nota)}</small>" if nota else ""}</th>'
        f'<td class="barra" title="{escape(nombre)}: {n}"><i style="--v:{n / tope:.3f}"></i><b>{n}</b></td></tr>'
        for nombre, n, nota in datos)
    cuerpo = cuerpo or '<tr><td colspan="2" class="gris">Ninguna</td></tr>'
    return (f'<section>{_h2(titulo)}<table><thead><tr><th scope="col">{columna}</th><th scope="col">Defectos</th></tr></thead>'
            f"<tbody>{cuerpo}</tbody></table></section>")


def _gravedad(tipo: str) -> str:
    """Etiqueta Alta/Media/Baja de un tipo, como en la web. Va oculta a la lectura de la tabla (solo es presentación)."""
    clase, texto = GRAVEDAD.get(TipoHallazgo(tipo), ("baja", "Baja"))
    return f'<span class="sev {clase}" aria-hidden="true" data-g="{texto}"></span>'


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
    return (f'<section>{_h2("Por documento")}<table><thead><tr><th scope="col">Documento</th><th scope="col">Familia</th>'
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
    return f"<section>{_h2('Hallazgos por documento')}{''.join(bloques) or '<p class=gris>Ninguno</p>'}</section>"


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
