"""Panel de auditoría · puesto 5.

Lee salidas/informe.json (y documentos_info.json, para la familia), enseña cada hallazgo con su evidencia, guarda las
decisiones del revisor en salidas/revision.json y regenera salidas/respuestas.csv. No llama a los agentes ni a Azure.
Ejecutar: streamlit run app.py   (antes: python -m src.grafo --demo)
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, get_args

import pandas as pd
import streamlit as st

from src.config import SALIDAS
from src.esquemas import (Canal, Documento, EstadoRevision, InformeAuditoria, SaludDocumento, TipoClausula, TipoHallazgo,
                          Veredicto)
from src.informe import (SIN_FAMILIA, a_filas, a_html, clausula_principal, donde, escribir_csv, familias, indexar,
                         leer_documentos, lote, requisitos_de, validar_csv)
from src.informe.html import fragmentos, resaltar
from src.informe.revision import aplicar, clave, decidir, guardar, leer, valores

VEREDICTOS = [Veredicto.NO_CUMPLE.value, Veredicto.REVISAR.value, Veredicto.CUMPLE.value]
TIPOS = [t.value for t in TipoHallazgo]
ESTADOS = list(get_args(EstadoRevision))
COLOR = {"No cumple": "red", "Requiere revisión": "orange", "Cumple": "green",
         "pendiente": "gray", "aprobado": "green", "corregido": "blue", "rechazado": "red"}
CAMPOS = ("veredicto", "tipo", "ubicacion", "clausula", "justificacion")
TODO, APROBADO = "Todo (lote)", "Solo lo aprobado"
SIN_DATO = "sin dato"  # documento sin semáforo (no se calculó o salud.py no lo da)
SEMAFORO = {"rojo": "🔴 rojo", "ambar": "🟠 ámbar", "verde": "🟢 verde", SIN_DATO: "⚪ sin dato"}


class Datos(NamedTuple):
    informe: InformeAuditoria
    indice: dict  # requisitos por (documento, id): los IDs se repiten entre documentos
    claves: list[str]  # una por hallazgo, estable entre ejecuciones
    familias: dict[str, str]
    documentos: list[Documento]
    salud: dict[str, SaludDocumento]  # semáforo de cada código de documento


def semaforos(salud: list[SaludDocumento], documentos: list[Documento]) -> dict[str, SaludDocumento]:
    """Semáforo de cada código. Si el semáforo no dice el código, se busca por el nombre del PDF en las fichas."""
    por_archivo = {Path(d.ruta).name.lower(): d.codigo for d in documentos if d.ruta}
    de = {}
    for s in salud:
        de.setdefault(s.codigo or por_archivo.get(Path(s.archivo).name.lower()) or Path(s.archivo).stem, s)
    return de


@st.cache_resource(max_entries=4, show_spinner="Cargando el informe…")
def cargar(carpeta: str, sellos: tuple[int, ...]) -> Datos:
    """Lo que no cambia al filtrar o decidir. `sellos` (fechas de los archivos) lo recarga si hay otra ejecución."""
    informe = InformeAuditoria.model_validate_json((Path(carpeta) / "informe.json").read_bytes())
    indice = indexar(informe.requisitos)
    try:
        documentos = leer_documentos(carpeta)
    except ValueError:  # sin familias se puede revisar igual
        documentos = []
    return Datos(informe, indice, [clave(h, indice) for h in informe.hallazgos], familias(documentos), documentos,
                 semaforos(informe.salud, documentos))


def md(texto: str) -> str:
    """Texto de un documento o del LLM tal cual, sin que Markdown lo interprete."""
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", " ".join(texto.split()))


def insignia(texto: str, color: str = "gray") -> str:
    return f":{color}-badge[{md(texto)}]"


def n_filas(n: int) -> str:
    return f"{n} fila" if n == 1 else f"{n} filas"


st.set_page_config(page_title="Auditoría de cumplimiento · Part-IS", page_icon=":material/fact_check:", layout="wide")
st.header("Auditoría de cumplimiento normativo")

ruta_informe = SALIDAS / "informe.json"
if not ruta_informe.exists():
    st.info("No hay informe todavía. Ejecuta `python -m src.grafo --demo` y recarga.")
    st.stop()
try:
    datos = cargar(str(SALIDAS), tuple(r.stat().st_mtime_ns if r.exists() else 0
                                       for r in (ruta_informe, SALIDAS / "documentos_info.json")))
except ValueError as e:
    st.error(f"`informe.json` no es válido ({type(e).__name__}). Vuelve a ejecutar el grafo.")
    st.stop()
try:
    decisiones, revision_rota = leer(SALIDAS), ""
except ValueError as e:
    decisiones, revision_rota = {}, str(e)
    st.error(f"{md(revision_rota)}. Mientras tanto no se guardan decisiones.")

informe, indice = datos.informe, datos.indice
hallazgos = [aplicar(h, decisiones.get(k)) for h, k in zip(informe.hallazgos, datos.claves)]


def salud_de(codigo: str) -> str:
    return s.estado if (s := datos.salud.get(codigo)) else SIN_DATO

# Una fila por hallazgo: es la tabla y lo que miran los filtros
filas = []
for n, h in enumerate(hallazgos):
    documento, ubicacion, r = donde(h, indice)
    filas.append({
        "n": n, "familia": datos.familias.get(documento, SIN_FAMILIA), "documento": documento, "ubicacion": ubicacion,
        "salud": salud_de(documento),
        "tipo": h.tipo.value, "canal": h.canal or ("cruzado" if h.documentos else r.canal if r else "prosa"),
        "clausula": clausula_principal(h), "veredicto": h.veredicto.value, "confianza": h.confianza,
        "revision": h.revision_humana,
        "reglas": {clausula_principal(h), *(c.clausula_id for c in h.citas if c.tipo != TipoClausula.DOCUMENTO)},
    })
filas.sort(key=lambda f: (f["familia"], f["documento"]))

with st.sidebar:
    st.text_input("Revisor", key="revisor", placeholder="Nombre y apellidos",
                  help="Firma cada decisión con la fecha. Sin nombre no se puede decidir.")
    st.header("Filtros")
    f_familia = st.multiselect("Familia", sorted({f["familia"] for f in filas}), key="f_familia", placeholder="Todas")
    f_documento = st.multiselect(
        "Documento", sorted({f["documento"] for f in filas if not f_familia or f["familia"] in f_familia}),
        key="f_documento", placeholder="Todos")
    f_veredicto = st.pills("Veredicto", VEREDICTOS, selection_mode="multi", default=VEREDICTOS[:2], key="f_veredicto")
    f_tipo = st.pills("Tipo", TIPOS, selection_mode="multi", key="f_tipo")
    f_canal = st.pills("Canal", get_args(Canal), selection_mode="multi", key="f_canal")
    f_regla = st.multiselect("Regla o cláusula", sorted({x for f in filas for x in f["reglas"]}), key="f_regla",
                             placeholder="Todas")
    f_revision = st.pills("Revisión", ESTADOS, selection_mode="multi", key="f_revision")
    f_salud = st.pills("Salud del documento", list(SEMAFORO), selection_mode="multi", key="f_salud",
                       format_func=SEMAFORO.get, help="Semáforo por documento, sin LLM. No son defectos ni salen en el CSV."
                       ) if informe.salud else []

filtros = {"familia": f_familia, "documento": f_documento, "veredicto": f_veredicto, "tipo": f_tipo, "canal": f_canal,
           "revision": f_revision, "salud": f_salud}
visibles = [f for f in filas if all(not elegido or f[campo] in elegido for campo, elegido in filtros.items())
            and (not f_regla or f["reglas"].intersection(f_regla))]

# Totales
cuenta = Counter(h.veredicto.value for h in hallazgos)
por_revisar = [h for h, original in zip(hallazgos, informe.hallazgos) if original.veredicto != Veredicto.CUMPLE]
codigos, sin_auditar = lote(informe, datos.documentos)
st.caption(f"{len(codigos)} documentos · {len(informe.requisitos)} requisitos · Normativa: {md(informe.normativa)}"
           f" · SHA-256 {informe.sha256_documento[:16]}…")
if sin_auditar:
    st.warning(f"Sin auditar, porque no se ha extraído ningún requisito ({len(sin_auditar)}): {md(', '.join(sin_auditar))}",
               icon=":material/scan_delete:")
with st.container(horizontal=True):
    for veredicto in VEREDICTOS:
        st.metric(veredicto, cuenta[veredicto], border=True)
    st.metric("Cláusulas sin cubrir", len(informe.clausulas_sin_cubrir), border=True,
              help=md(", ".join(informe.clausulas_sin_cubrir)) or None)
    st.metric("Revisados", f"{sum(h.revision_humana != 'pendiente' for h in por_revisar)} de {len(por_revisar)}",
              border=True, help="Hallazgos con una decisión humana, sin contar los «Cumple».")

tab_hallazgos, tab_documentos, tab_entrega = st.tabs(
    [":material/rule: Hallazgos", ":material/description: Documentos", ":material/send: Entrega"], key="pestana",
    on_change="rerun")

# ---------------------------------------------------------------- Hallazgos


def elegir(ns: list[int]) -> None:
    """Clic en la tabla."""
    if filas_elegidas := st.session_state.tabla["selection"]["rows"]:
        st.session_state.actual = ns[filas_elegidas[0]]


def mover(ns: list[int], paso: int) -> None:
    st.session_state.actual = ns[(ns.index(st.session_state.actual) + paso) % len(ns)]


def decidir_hallazgo(n: int, estado: str) -> None:
    """Botones del formulario: la decisión se guarda antes de repintar, así los totales ya la cuentan."""
    h, campos = informe.hallazgos[n], {c: st.session_state[f"{c}-{n}"] for c in CAMPOS}
    try:
        d = decidir(h, indice, estado, st.session_state.revisor, st.session_state[f"comentario-{n}"], campos)
        guardar(SALIDAS, datos.claves[n], d)
    except (ValueError, OSError) as e:
        st.session_state.error_decision = str(e)
    else:
        st.toast(md(f"{d.documento} · {d.ubicacion}: {d.estado}"), icon=":material/save:")


if tab_hallazgos.open:
    with tab_hallazgos:
        if not visibles:
            st.info("Ningún hallazgo con estos filtros.")
        else:
            ns = [f["n"] for f in visibles]
            if st.session_state.get("actual") not in ns:  # filtrado o ya decidido: el que queda en su sitio
                st.session_state.actual = ns[min(st.session_state.get("posicion", 0), len(ns) - 1)]
            n = st.session_state.actual
            st.session_state.posicion = posicion = ns.index(n)
            if st.session_state.get("tabla", {}).get("selection", {}).get("rows") != [posicion]:
                st.session_state.tabla = {"selection": {"rows": [posicion], "columns": [], "cells": []}}
            tabla = pd.DataFrame(visibles).drop(columns=["n", "reglas"])
            tabla["salud"] = tabla["salud"].map(SEMAFORO.get)
            st.dataframe(
                tabla, key="tabla", hide_index=True, height=285,
                on_select=lambda: elegir(ns), selection_mode="single-row-required", alt="Hallazgos de la auditoría",
                column_order=["documento", "ubicacion", "tipo", "clausula", "veredicto", "confianza", "revision", "canal",
                              "familia", *(["salud"] if informe.salud else [])],
                column_config={
                    "documento": st.column_config.TextColumn("Documento", pinned=True), "ubicacion": "Ubicación",
                    "tipo": "Tipo", "clausula": "Cláusula", "veredicto": "Veredicto",
                    "confianza": st.column_config.NumberColumn("Confianza", format="percent"), "revision": "Revisión",
                    "canal": "Canal", "familia": "Familia", "salud": "Salud del documento"})
            with st.container(horizontal=True, vertical_alignment="center"):
                st.button("Anterior", icon=":material/arrow_back:", key="anterior", on_click=mover, args=(ns, -1))
                st.button("Siguiente", icon=":material/arrow_forward:", key="siguiente", on_click=mover, args=(ns, 1))
                st.caption(f"Hallazgo {posicion + 1} de {len(ns)} · {len(hallazgos)} en total · Para ver otro, márcalo en la primera columna.")

            h, fila, decision = hallazgos[n], visibles[posicion], decisiones.get(datos.claves[n])
            st.subheader(md(f"{fila['documento']} · {fila['ubicacion']}"))
            st.markdown(" ".join([
                insignia(fila["veredicto"], COLOR[fila["veredicto"]]), insignia(fila["tipo"]), insignia(fila["clausula"], "blue"),
                insignia(f"canal: {fila['canal']}"), insignia(f"origen: {h.origen}"), insignia(f"confianza {h.confianza:.0%}"),
                insignia(fila["revision"], COLOR[fila["revision"]])]))
            if (s := datos.salud.get(fila["documento"])) and s.estado != "verde":
                aviso = st.error if s.estado == "rojo" else st.warning
                aviso(md(f"Salud del documento: {SEMAFORO[s.estado]}. {'; '.join(s.motivos) or 'Sin motivo indicado.'}"),
                      icon=":material/traffic:")
            evidencia, revision = st.columns([3, 2], gap="large")

            with evidencia:
                st.markdown(f"**Qué falla.** {md(h.justificacion)}")
                requisitos = requisitos_de(h, indice)
                for r in requisitos:
                    pagina = f" · página {r.pagina}" if r.pagina else ""
                    st.caption(md(f"{r.documento or fila['documento']} · {r.ubicacion or r.id}{pagina}"))
                    texto = resaltar(r.texto, fragmentos(h))
                    st.html(f"<p>{texto.replace(' · ', '<br>') if r.canal == 'tabla' else texto}</p>")
                    for figura in r.figuras:
                        st.markdown(f"**Figura.** {md(figura)}")
                if not requisitos:
                    st.caption("El texto de esta ubicación no está entre los requisitos extraídos: mira las citas.")
                for c in h.citas:
                    sello = insignia("verificada", "green") if c.verificada else insignia("sin verificar", "orange")
                    st.markdown(f"**{md(c.clausula_id)}** {insignia(c.tipo.value)} {sello}")
                    st.html(f"<p>«{resaltar(c.texto_literal, [])}»</p>")
                if not h.citas:
                    st.caption("Sin citas: por eso requiere revisión.")
                if h.documentos:
                    st.markdown(f"**Otros documentos implicados.** {md(', '.join(h.documentos))}")
                if h.recomendacion:
                    st.markdown(f"**Recomendación.** {md(h.recomendacion)}")
                if h.traza:
                    with st.expander("Pasos de los agentes", icon=":material/timeline:"):
                        st.markdown("\n".join(f"1. {md(paso)}" for paso in h.traza))

            with revision:
                if decision:
                    st.caption(md(f"{decision.estado.capitalize()} por {decision.revisor} el "
                                  f"{decision.fecha[:16].replace('T', ' a las ')}"))
                gemelos = sum(k == datos.claves[n] for k in datos.claves)
                if gemelos > 1:
                    st.caption(f"{gemelos} hallazgos con el mismo documento, ubicación y tipo: la decisión vale para todos.")
                if error := st.session_state.pop("error_decision", None):
                    st.error(md(error), icon=":material/error:")
                actuales = valores(h, indice)
                bloqueado = not st.session_state.revisor.strip() or bool(revision_rota)
                with st.form(f"decision-{n}", enter_to_submit=False):
                    st.text_area("Comentario", h.comentario_revisor or "", key=f"comentario-{n}", height=80)
                    with st.expander("Corregir la fila del CSV", icon=":material/edit:"):
                        st.selectbox("Veredicto", VEREDICTOS, VEREDICTOS.index(actuales["veredicto"]), key=f"veredicto-{n}",
                                     help="Solo los «No cumple» salen en el CSV.")
                        st.selectbox("Tipo", TIPOS, TIPOS.index(actuales["tipo"]), key=f"tipo-{n}")
                        st.text_input("Ubicación", actuales["ubicacion"], key=f"ubicacion-{n}")
                        st.text_input("Cláusula", actuales["clausula"], key=f"clausula-{n}", help="IS.I.OR.2xx, o «—» en una referencia rota.")
                        st.text_area("Justificación", actuales["justificacion"], key=f"justificacion-{n}")
                        st.caption("Aprobar con algún cambio lo guarda como «corregido».")
                    with st.container(horizontal=True):
                        for etiqueta, estado, icono in (("Aprobar", "aprobado", "check"), ("Rechazar", "rechazado", "close"),
                                                        ("Dejar pendiente", "pendiente", "schedule")):
                            st.form_submit_button(etiqueta, icon=f":material/{icono}:", disabled=bloqueado, on_click=decidir_hallazgo,
                                                  args=(n, estado), key=f"{estado}-{n}",
                                                  type="primary" if estado == "aprobado" else "secondary")
                if not st.session_state.revisor.strip():
                    st.caption("Escribe tu nombre en «Revisor» (barra lateral) para decidir.")
                if fila["veredicto"] == Veredicto.REVISAR.value:
                    st.caption("Así no sale en el CSV. Si es un defecto, cambia el veredicto a «No cumple» y aprueba.")

# ---------------------------------------------------------------- Documentos

if tab_documentos.open:
    with tab_documentos:
        defectos = Counter(f["documento"] for f in filas
                           if f["veredicto"] == Veredicto.NO_CUMPLE.value and f["revision"] != "rechazado")
        documentos = [
            {"documento": c, "familia": datos.familias.get(c, SIN_FAMILIA), "salud": salud_de(c),
             "motivos": " · ".join(s.motivos) if (s := datos.salud.get(c)) else "",
             "no_cumple": defectos[c], "auditado": c not in sin_auditar}
            for c in sorted(set(codigos) | set(datos.salud))]
        vistos = [d for d in documentos if (not f_familia or d["familia"] in f_familia)
                  and (not f_documento or d["documento"] in f_documento) and (not f_salud or d["salud"] in f_salud)]
        if informe.salud:
            cuenta_salud = Counter(d["salud"] for d in documentos)
            st.caption(" · ".join(f"{SEMAFORO[e]}: {cuenta_salud[e]}" for e in SEMAFORO if cuenta_salud[e])
                       + " · El semáforo no son defectos ni sale en el CSV.")
        else:
            st.caption("Esta ejecución no trae semáforo de salud por documento.")
        if not vistos:
            st.info("Ningún documento con estos filtros.")
        else:
            lista = pd.DataFrame(vistos)
            lista["salud"] = lista["salud"].map(SEMAFORO.get)
            st.dataframe(
                lista, key="tabla_documentos", hide_index=True, alt="Documentos auditados y su salud",
                column_order=["documento", "salud", "familia", "no_cumple", "auditado", "motivos"],
                column_config={"documento": st.column_config.TextColumn("Documento", pinned=True),
                               "salud": "Salud", "familia": "Familia",
                               "no_cumple": st.column_config.NumberColumn("«No cumple»"),
                               "auditado": st.column_config.CheckboxColumn("Auditado"),
                               "motivos": st.column_config.TextColumn("Motivos", width="large")})

# ---------------------------------------------------------------- Entrega

if tab_entrega.open:
    with tab_entrega:
        modo = st.segmented_control("Qué sale en respuestas.csv", [TODO, APROBADO], default=TODO, required=True, key="modo",
                                    help="En lote salen todos los «No cumple». Lo rechazado no sale en ninguno de los dos.")
        errores: list[str] = []
        salen = a_filas(hallazgos, informe.requisitos, errores, solo_aprobado=modo == APROBADO)
        cuantas = Counter(h.revision_humana for h in hallazgos if h.veredicto == Veredicto.NO_CUMPLE)
        st.caption(f"{n_filas(len(salen))} · «No cumple»: " + ", ".join(f"{cuantas[e]} {e}" for e in ESTADOS)
                   + f" · {cuenta[Veredicto.REVISAR.value]} «Requiere revisión» no salen")
        for error in errores:
            st.warning(md(error))
        if salen:
            st.dataframe(pd.DataFrame([f.model_dump(mode="json") for f in salen]), hide_index=True, height=300,
                         alt="Filas que saldrán en el CSV")
        if st.button("Regenerar respuestas.csv", type="primary", icon=":material/refresh:", key="regenerar",
                     disabled=modo == APROBADO and not salen, help="Sustituye la entrega que haya en salidas/."):
            try:
                escrito = escribir_csv(salen, SALIDAS / "respuestas.csv")
            except OSError as e:
                st.error(md(f"No se puede escribir: {e}"))
            else:
                if problemas := validar_csv(escrito):
                    st.error(md(f"{escrito.name}: formato con problemas"))
                    st.markdown("\n".join(f"- {md(p)}" for p in problemas))
                elif escrito.name != "respuestas.csv":
                    st.warning(md(f"respuestas.csv está abierto en otro programa: la entrega es {escrito.name} ({n_filas(len(salen))}, formato OK)"))
                else:
                    st.success(md(f"respuestas.csv regenerado: {n_filas(len(salen))}, formato OK"))
        if modo == APROBADO and not salen:
            st.caption("No hay ningún «No cumple» aprobado o corregido: no se regenera para no dejar la entrega vacía.")

        ruta_csv = SALIDAS / "respuestas.csv"
        with st.container(horizontal=True):
            if ruta_csv.exists():
                st.download_button("Descargar respuestas.csv", ruta_csv.read_bytes(), "respuestas.csv", "text/csv",
                                   icon=":material/download:", key="descargar_csv")
            st.download_button("Informe (HTML)", lambda: a_html(informe.model_copy(update={"hallazgos": hallazgos}), datos.documentos),
                               "informe_auditoria.html", "text/html", icon=":material/description:", key="descargar_html")
        if ruta_csv.exists():
            with open(ruta_csv, encoding="utf-8-sig", newline="") as f:
                en_disco = sum(1 for _ in csv.DictReader(f))
            estado_csv = "formato OK" if not validar_csv(ruta_csv) else "formato con problemas"
            st.caption(f"En disco: {n_filas(en_disco)}, {estado_csv}, escrito el "
                       f"{datetime.fromtimestamp(ruta_csv.stat().st_mtime):%d/%m a las %H:%M:%S}.")
        if sueltas := set(decisiones) - set(datos.claves):
            st.caption(f"{len(sueltas)} decisiones guardadas no corresponden a ningún hallazgo de esta ejecución: se conservan.")
