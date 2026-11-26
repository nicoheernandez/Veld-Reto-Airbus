# Plazos de la tabla de actividades: hallazgos nuevos (issue-18)

Medido el 26/11 con `src.grafo` (semilla 0) y `evaluacion.evaluar --sin-nucleo`, en main `97ac0d8` (antes) y en la rama
`issue-18-plazos-tabla` (después). Corpus completo: los 75 PDF de `datos/corpus`.

## Métricas (sin núcleo, 171 defectos)

| Corpus | Antes: F1 · P · R · aciertos | Después | Filas del CSV | Filas nuevas | Filas quitadas |
| --- | --- | --- | --- | --- | --- |
| Limpio | 0,991 · 0,994 · 0,988 · 169 | igual | 534 → 537 | 3 | 0 |
| n1 | 0,961 · 0,994 · 0,930 · 159 | igual | 524 → 527 | 3 (las mismas) | 0 |
| n2 | 0,952 · 0,981 · 0,924 · 158 | igual | 525 → 528 | 3 (las mismas) | 0 |
| n3 | 0,863 · 0,860 · 0,865 · 148 | igual | 536 → 539 | 3 (las mismas) | 0 |
| n4 | 0,322 · 0,850 · 0,199 · 34 | igual | 403 → 406 | 3 (las mismas) | 0 |

Las 3 filas nuevas son de procedimientos (PR-SEC-021, 024 y 027), que no están en la clave de desarrollo: no mueven el
F1 de desarrollo y en n1–n4 no hay ningún falso positivo nuevo (los escaneados degradados son los 14 documentos de la
clave, y ninguno tiene tabla de actividades).

## Hallazgos nuevos en el corpus completo

| Documento | Ubicación | Tipo · cláusula | Celda de la tabla | Texto del apartado |
| --- | --- | --- | --- | --- |
| PR-SEC-021 | §7.9 ↔ Tabla 4, «Revisión de cambios de emergencia» | Inconsistencia · IS.I.OR.255 | «Plazo: 30 días» | «Los cambios de emergencia se registran siempre y se revisan retrospectivamente en un máximo de 5 días laborables» (5 laborables = 5–7 naturales) |
| PR-SEC-024 | §7.6 ↔ Tabla 4, «Renovación por compromiso» | Inconsistencia · IS.I.OR.210 | «Plazo: 30 días» | «Ante sospecha de compromiso la clave se revoca y se renueva en un máximo de 24 horas, y se abre un incidente» |
| PR-SEC-027 | §7.5 ↔ Tabla 4, «Reevaluación periódica» | Inconsistencia · IS.I.OR.235 | «Plazo: Cada 36 meses» | «La seguridad del proveedor se reevalúa con la periodicidad indicada (cada 12 meses)» |

Son los tres esperados. Las dos citas de cada hallazgo están comprobadas en código contra el texto extraído
(`trazabilidad.verificar_en_documento`). La cláusula es la del documento (la de su fila de referencias al Reglamento
2023/203).

**Celda ↔ STD-SEC-001 (No cumple): 0 hallazgos nuevos en el corpus de desarrollo.** Las celdas más laxas que el
estándar ya tienen su defecto en el apartado. PR-SEC-022 §7.6, PR-SEC-023 §7.5, PR-SEC-025 §7.9, PR-SEC-027 §7.4 y
PR-SEC-028 §7.5 los saca `valor_prosa_vs_estandar`, y el antiduplicado no los repite en la fila. PR-SEC-021 n.º 9 ya
tiene su Inconsistencia.

### Lo que no sale, y por qué

- **PR-SEC-031, Plan de acciones correctivas** («En un máximo de 12 meses» frente a «se elabora en el plazo acordado
  con la autoridad»): no hay cruce porque el apartado no da un plazo numérico. Tampoco se compara con el estándar,
  porque el apartado remite el plazo a otro («plazo acordado»). Antes de esa salvaguarda salía un No cumple contra
  «Plazo de acciones correctivas: Mayor: 30 días», que es un tema equivocado (acciones de auditoría interna).
- PR-SEC-022 n.º 6 y PR-SEC-030 n.º 7 («90 / 180 / 365 días», «12 meses (mayor) / 24 meses (menor)»): son
  enumeraciones, así que no se comparan.
- PR-SEC-029 n.º 4 («24 meses» frente a «24 meses… hasta 3 años después de la baja»): los dos plazos comparables del
  apartado son distintos entre sí, así que la unión es ambigua y no se emite nada.

## Corpus oculto (sin clave; solo para ver cómo generaliza)

Mismo código sobre `oculto/04_corpus_oculto_NIMBUS`, con las reglas como `previos`. Ningún hallazgo celda ↔ estándar.

| Documento | Ubicación | Celda | Apartado |
| --- | --- | --- | --- |
| PR-SEC-025 | §7.5 ↔ Tabla 4, «Definición del tratamiento» | «12 meses para riesgos altos» | «30 días para riesgos altos» |
| PR-SEC-026 | §7.2 ↔ Tabla 4, «Notificación inicial» | «Máximo 10 días» | «máximo 72 horas desde el conocimiento» |
| PR-SEC-027 | §7.5 ↔ Tabla 4, «Reevaluación periódica» | «Cada 36 meses» | «cada 12 meses» |
| PR-SEC-029 | §7.4 ↔ Tabla 4, «Conservación» | «Al menos 12 meses» | «al menos 5 años» (no cuenta «hasta 3 años después de la baja»: otra forma y otro evento) |

Descartados al probar en el oculto, por tema equivocado (de ahí la regla de «tema claro»):

- «Notificación al titular del diseño · 72 horas» frente a «Notificación de incidentes por el proveedor: 24 horas».
- «Conservación · al menos 12 meses» frente a «registros técnicos de auditoría: al menos 24 meses». Ahora sale como
  cruce con su §7.4.
