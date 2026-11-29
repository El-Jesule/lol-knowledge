# Buffs Neutrales de la Grieta (MEC-32)

Parche objetivo: 16.23. Fuente: cliente 16.23 (Derivado) + Data Dragon 16.23.1 (Oficial). Fecha de consulta: 2026-11-29.

Limitación: los amplificadores numéricos de acumulaciones de dragones, almas, Anciano, Barón y mejoras roja/azul **no están confirmados en el repositorio** y siguen marcados como `Pendiente de verificación`. El motor valida y declara el buff, pero **no lo aplica**: cada declaración se serializa con `applied: false` y `effect_status: "not_applied"`, y la limitación se escribe en `not_modelled` (contrato) o en `stderr` (CLI). No se inventa ningún bonus.

## Etiquetas

- Acumulaciones de dragones elementales: `Pendiente de verificación`.
- Almas de dragón: `Pendiente de verificación`.
- Aspecto del Dragón (Anciano): `Pendiente de verificación`.
- Mano del Barón: `Pendiente de verificación`.
- Emblema de Perspicacia (azul): `Pendiente de verificación`.
- Emblema de Ceniza (roja): `Pendiente de verificación`.

## IDs soportados

`infernal`, `mountain`, `ocean`, `cloud`, `hextech`, `chemtech`, `infernal_soul`, `mountain_soul`, `ocean_soul`, `cloud_soul`, `hextech_soul`, `chemtech_soul`, `elder`, `baron`, `blue_buff`, `red_buff`.

Acumulaciones elementales: `0..4` stacks. Almas, Anciano, Barón y mejoras: `0..1`.

## Interfaces (paridad `1.6.0`)

- **CLI:** `--buff <id>[=<stacks>]` repetible en `stats`, `ability`, `rotation`, `survive`, `duel` y `optimize`. En `duel` es una declaración de equipo compartida por ambos luchadores. El informe JSON añade `"buffs"` y las notas se escriben en `stderr` con prefijo `note:`.
- **Contrato `lol-knowledge-contract/1`:** parámetro `buffs` como lista de cadenas `"id[=stacks]"` o de objetos `{"id": ..., "stacks": ...}`. El sobre devuelve siempre `"buffs"` (vacío si no se declara) y añade las notas a `not_modelled`. Una entrada no válida (ID desconocido, stacks fuera de rango o tipo incorrecto) devuelve `ok: false` con `error.code: "invalid_input"`.
- **MCP:** las herramientas `lol_stats`, `lol_ability`, `lol_rotation`, `lol_survive`, `lol_duel` y `lol_optimize` aceptan `buffs` con el mismo esquema; `SERVER_INSTRUCTIONS` exige reportar `applied=false` y `Pendiente de verificación` en lugar de un bonus.

## Parser

Especificaciones `<id>[=<stacks>]`. Stacks validados por rango por buff. IDs desconocidos o stacks fuera de rango lanzan `StatsError`, que la CLI convierte en `error:` con código de salida `2` y el contrato en `invalid_input`.

Código: [`src/lol_knowledge/map_buffs.py`](../../src/lol_knowledge/map_buffs.py). Pruebas: [`tests/test_map_buffs.py`](../../tests/test_map_buffs.py) y [`tests/test_v1_6_roster_and_parity.py`](../../tests/test_v1_6_roster_and_parity.py).
