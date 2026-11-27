# Tests

```
python -m pytest -q                                    # toda la suite, sin red
python -m pytest -q tests/test_web.py                  # un solo archivo
```

## Tests de navegador (`tests/test_web_navegador.py`)

Abren Veld en un navegador de verdad con Playwright: cargan la página, aprueban un aviso y deshacen la decisión. Cada test trabaja sobre su propia copia de `fixtures/veld/salida_demo`, así que no tocan `datos/` ni `salidas/`.

- **Sin Playwright instalado**, se saltan solos y la suite sigue en verde.
- **Si el navegador no está instalado** (Chromium sin descargar o Edge ausente), también se saltan, y el motivo dice qué falta y cómo arreglarlo. Para ver ese motivo, añade `-rs`.
- **Si el navegador está instalado pero no arranca** por otro motivo, los tests fallan con el mensaje original de Playwright: no se esconde detrás de un skip.

Para ejecutarlos, instala Playwright y elige navegador:

```
pip install playwright
python -m playwright install chromium     # Chromium de Playwright (la descarga ocupa unos 750 MB)
python -m pytest -q -rs tests/test_web_navegador.py
```

Si no quieres descargar nada, usa el Edge instalado en el equipo:

```
VELD_NAVEGADOR=msedge python -m pytest -q -rs tests/test_web_navegador.py          # Git Bash
$env:VELD_NAVEGADOR="msedge"; python -m pytest -q -rs tests/test_web_navegador.py  # PowerShell
```

`VELD_NAVEGADOR` también acepta `chrome` (el Chrome instalado), y `firefox` o `webkit` (estos dos piden antes `python -m playwright install firefox` o `webkit`).

Antes de pulsar un aviso, el test comprueba que su justificación sale una sola vez en la lista. Si sale repetida, falla con el mensaje `La justificación "…" sale N veces en la lista`, en lugar del error de modo estricto de Playwright. En los datos reales hay justificaciones repetidas y `data-clave` tampoco es única, así que el aviso de la fixture tiene que tener una justificación única.
