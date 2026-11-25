# Fichas por puesto

Cada ficha dice a tu Claude Code qué es tuyo, qué recibes, qué entregas y cómo se comprueba.

**Una sola vez, al clonar**, crea en la raíz del repo un `CLAUDE.local.md` (está en `.gitignore`, no se sube) con una línea:

```
@docs/puestos/puesto-3.md
```

(cambia el 3 por tu puesto). Claude Code lo carga junto a `CLAUDE.md` en cada sesión. Si tu ficha cambia, basta con `git pull`.

Para comprobarlo, abre Claude Code y pregúntale "¿qué puesto soy y qué archivos son míos?".
