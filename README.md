# Reto Airbus · IndesIAhack 2026

Auditoría automática de cumplimiento normativo de documentos técnicos mediante IA agéntica. Un grafo de agentes en LangGraph audita cada requisito frente a la Part-IS de la EASA, lo enlaza a su cláusula con cita verificada, detecta inconsistencias y genera un informe con revisión humana.

## Puesta en marcha (5 minutos)

```bash
git clone <repo> && cd <repo>
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # rellenar el miércoles con las claves del PDF de accesos

python -m pytest -q                # todos los tests en verde
python -m src.grafo --demo         # grafo de principio a fin con datos de ejemplo
streamlit run app.py               # panel en http://localhost:8501
```

Si todo eso funciona en tu portátil, estás listo para el miércoles.

## Datos del reto (no se suben)

Del Drive del hackathon ("Dataset-airbus-NUEVA") copia a `datos/` (ignorado por git):

```
datos/corpus/   ← contenido de 03_corpus_trabajo_NIMBUS (75 PDF en 00_nucleo … 10_cumplimiento_normativo)
datos/kit/      ← puntuar.py y clave_desarrollo.csv de 06_kit_desarrollo_equipos
datos/normativa.json  (python -m src.normativa.cargar datos/<xml de las Easy Access Rules>)
```

Auditoría: `python -m src.grafo datos/corpus` → `salidas/respuestas.csv`.
Nota: `python -m evaluacion.evaluar --sin-nucleo` (puntuador oficial).

## Qué hay ya y qué falta

| Pieza | Estado | Dónde |
| --- | --- | --- |
| Contrato de datos (`Requisito`, `Clausula`, `Hallazgo`) | Hecho | `src/esquemas.py` |
| Grafo LangGraph: supervisor, 4 agentes, reflexión, `interrupt` | Funciona con datos de ejemplo | `src/grafo.py` |
| Verificación de citas y cobertura | Hecho (código determinista) | `src/agentes/trazabilidad.py` |
| Extractor, Auditor, Crítico reales (Azure) | Se programan en el hackathon | `src/agentes/*.py` (ver docstrings) |
| Normativa: XML de la EASA → índice de Azure AI Search | Se programa en el hackathon | `src/normativa/` |
| Evaluación con el puntuador oficial + lista de fallos | Hecho (necesita `datos/kit/`) | `evaluacion/evaluar.py` |
| Reglas en código (recomendación, ID duplicado, referencia rota, P × I, residual) | Hechas; faltan las de registros | `src/agentes/reglas.py` |
| CSV de entrega oficial | Hecho | `salidas/respuestas.csv` (`src/informe`) |
| Panel (totales, filtros, resaltado, citas, revisión, exportar) | Base hecha | `app.py` |
| Memoria | Plantilla | `docs/memoria.md` |

Los datos de `fixtures/` son de ejemplo: el texto de las cláusulas **no es la norma real**.

## Cómo trabajamos

- `CLAUDE.md`: contexto común que carga Claude Code. Cada uno crea su `CLAUDE.local.md` con su puesto (ver `docs/puestos/README.md`). Reglas por carpeta en `.claude/rules/`.
- Skills del equipo: `/empezar <issue>`, `/terminar`, `/evaluar`, `/integrar`. Agente `revisor` para revisar antes del merge.
- Antes de terminar un turno, Claude Code ejecuta los tests (hook en `.claude/settings.json`) y no puede leer `.env`.
- Dueños de cada carpeta: `docs/equipo.md`. Decisiones: `docs/decisiones.md`. Estado de cada módulo: su `NOTAS.md`.

## Paso a GitLab (miércoles, una sola persona)

```bash
git clone git@gitlab-dataton.indesia.org:hack/hack-enXX.git
cd hack-enXX
git remote -v                                   # debe apuntar a hack-enXX, no a la plantilla
git remote add prep git@github.com:<usuario>/reto-airbus.git
git fetch prep
git merge prep/main --allow-unrelated-histories # si choca el README, quedarse con este
git push origin main
```

Después todos clonan desde GitLab y se trabaja solo allí.
