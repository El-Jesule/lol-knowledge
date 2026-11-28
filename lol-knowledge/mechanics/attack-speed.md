# Velocidad de ataque

- **Ámbito:** regla general para la velocidad de ataque total de un campeón: base, ratio, crecimiento por nivel, aportes adicionales y tope. La usa la hoja de estadísticas (`python -m lol_knowledge stats`).
- **Parche de referencia:** Data Dragon 16.23.1 y cliente 16.23 (actualizado 2026-11-28). El tope es 3,0 desde el parche 25.S1.3 y el suelo es 0,2 (`MEC-22`).
- **Fecha de consulta:** 2026-11-15 (reducciones multiplicativas y aura de Corazón de hielo `MEC-22`: 2026-11-28)

## Fuentes

| Id | Fuente | Qué cubre | Naturaleza |
|---|---|---|---|
| V1 | Notas oficiales del parche 25.S1.3 (`leagueoflegends.com/en-ph/news/game-updates/patch-2025-s1-3-notes/`), consultadas el 2026-11-15 | «Baseline Attack Speed Cap: 2.5 ⇒ 3.0» | Oficial de Riot |
| V2 | Notas oficiales del parche 26.1 (`leagueoflegends.com/en-sg/news/game-updates/patch-26-1-notes/`), consultadas el 2026-11-15 | Corrigen que Zeri «could reach over the attack speed cap»: el tope sigue existiendo en 2026 (no da el valor) | Oficial de Riot |
| V3 | LoL Fandom Wiki, `Attack_speed`, última edición indicada «August 14th, 2024 – V14.16», consultada el 2026-11-15 (CC BY-SA) | Fórmula `base + ratio × adicional`; el crecimiento usa la fórmula general; los aportes adicionales se suman; suelo 0,2; reducciones multiplicativas; campeones que cambian el tope | Fuente comunitaria secundaria. **Desfasada en el tope:** aún dice 2,5 |
| V4 | Cliente local 16.22: `Characters/<Id>/CharacterRecords/Root.attackSpeedModifiable`, `attackSpeedPerLevelModifiable` y `attackSpeedRatioModifiable`, extraídos con `research/binmodel/records.py` y publicados en [`../derived/champion-records.json`](../derived/champion-records.json) | Base, crecimiento y ratio de cada campeón | `Derivado` del cliente |
| V5 | Data Dragon 16.22.1, `stats.attackspeed` y `stats.attackspeedperlevel` de cada campeón en `data/current/champions/` | Base y crecimiento (en puntos porcentuales) | Oficial de Riot; no publica el ratio |
| V6 | LoL Wiki, `List_of_champions/Attack_speed`, solo el extracto del buscador (la página no se pudo abrir), consultado el 2026-11-15 | Habla de un tope de 3 (1,5 para Zeri) | Fuente comunitaria secundaria; corrobora V1 |

**Contraste de datos (`Derivado`, comprobado el 2026-11-15):** en los 173 campeones, la base y el crecimiento del cliente (V4) coinciden con Data Dragon (V5). Bel'Veth y Jhin no traen el crecimiento en el cliente y Data Dragon publica `0` para ambos. El ratio es distinto de la base en 60 campeones; Jhin tiene ratio 0.

## Fórmula (`Derivado`, V3 + V4; tope `Oficial`, V1)

```text
adicional(n) = crecimiento(n) + Σ aportes_i
crecimiento(n) = (g / 100) × (n − 1) × (0,7025 + 0,0175 × (n − 1))
velocidad(n) = min(base + ratio × adicional(n), 3,0)
```

- `base`: `attackspeed` de Data Dragon, en ataques por segundo (`Oficial`). A nivel 1 y sin aportes, la velocidad es exactamente la base.
- `g`: `attackspeedperlevel` de Data Dragon, en puntos porcentuales (2,5 = 2,5 %). Usa la misma fórmula de crecimiento que el resto de estadísticas ([Crecimiento de estadísticas](stat-growth.md)), pero el resultado es **velocidad de ataque adicional**, no una cantidad que se sume a la base (V3).
- `aportes_i`: velocidad de ataque adicional de objetos, runas y efectos, como fracción (25 % = 0,25). Se **suman** entre sí (V3).
- `ratio`: `attackspeedratio` del cliente (V4). Data Dragon no lo publica. Multiplica toda la velocidad adicional, incluido el crecimiento.
- **Tope:** 3,0 ataques por segundo desde el parche 25.S1.3 (V1). V2 confirma que sigue habiendo tope en 2026 y V6 da el mismo valor.

Comprobación con el ejemplo de V3: Twisted Fate (base 0,625 y ratio 0,651 en el cliente 16.22) con 97,35 % adicional → 0,625 + 0,651 × 0,9735 ≈ 1,2587485, el mismo resultado que da V3. Con `g` = 2,5, el crecimiento a nivel 10 es 2,5 % × 9 × (0,7025 + 0,0175 × 9) = 19,35 %. Ambos ejemplos están en las pruebas.

## Etiquetas

- La base es `Oficial`. El crecimiento es `Derivado` (fórmula de fuentes secundarias). El aporte escalado por el ratio es `Derivado` si el cliente y el snapshot son del mismo parche, y `Pendiente de verificación` si no.
- Sin registro del cliente para el campeón, la velocidad solo se calcula cuando no hay nada adicional (nivel 1 sin aportes). En los demás casos queda bloqueada con el motivo.
- **Campeones cuyo kit modifica el tope o el ratio (`Derivado`, cliente `16.23`):**
  - **Bel'Veth (`BelvethPassive`):** no tiene tope de velocidad de ataque (`cap = None`) y gana `0,1 %..1,8 %` de velocidad de ataque adicional permanente por acumulación de lavanda (`--input lavender_stacks`).
  - **Zeri (`ZeriQ`):** tiene un tope de `1,5` ataques por segundo (`AttackSpeedCap = 1.5`) y convierte el exceso de velocidad de ataque adicional (`> 134,72 %`) en daño de ataque adicional a razón de `0,6` DA por cada `1 %` de exceso (`ExcessAttackSpeedToADMult = 0.6`).
  - **Jhin (`JhinPassive`):** tiene velocidad de ataque fija por nivel (`0,625 × (1 + 0,03 × growth_multiplier(n))`, de `0,625` a `0,94375`, con `attackspeedratio = 0`), y convierte su probabilidad de crítico y velocidad de ataque adicional externa en un amplificador del daño de ataque total (`TotalADPercent = [4..44] % por nivel + 35 % de crit_chance + 30 % de attack_speed_bonus`).
  - **Sion y Graves:** Sion usa el tope normal de `3,0` mientras está vivo; Graves calcula su cadencia entre los 2 cartuchos (`0,475 + 0,490 × attack_speed_bonus`) y añade una nota informativa sobre su recarga.

## Implementación (`Calculado`)

- `src/lol_knowledge/stats/registry.py` declara dos estadísticas: `attack_speed_bonus` (fracción aditiva: crecimiento, objetos y efectos) y `attack_speed` (ataques por segundo, con `cap` 3). Los objetos declaran `attack_speed` en porcentaje, que es velocidad adicional: la hoja lo suma a `attack_speed_bonus` con la nota `declared as attack_speed`.
- `src/lol_knowledge/stats/sheet.py` añade a `attack_speed` la base de Data Dragon y un aporte `ratio × attack_speed_bonus`. El total respeta el tope; `base` y `bonus` no. El informe JSON trae `cap` y `capped`, y el texto añade `(capped at 3)`.
- Pruebas: `tests/test_stats_attack_speed.py` y `tests/test_cli_stats.py`.

## Reducciones de velocidad de ataque y suelo mínimo (`MEC-22`, `Derivado` V3 + cliente `16.23` + `Calculado`)

- **Suelo mínimo:** tras aplicar cualquier reducción multiplicativa de velocidad de ataque (`Π(1 − slow_i)`), la velocidad de ataque final nunca baja de `0,2` ataques por segundo (`Fraction(1, 5)`, `floor = Fraction(1, 5)` en `src/lol_knowledge/stats/registry.py` y `sheet.py`).
- **Entrada manual y aura enemiga:** el motor acepta `--input attack_speed_slow=<0..1>` en la hoja y aplica automáticamente el aura de *Corazón de hielo* (`data:item:3110`, `-20 %` de velocidad de ataque total) cuando el objetivo o rival equipa `3110` en `rotation --timeline`, `survive --enemy-champion` y `duel`.

## Fuera de alcance

- Modos con otro tope (por ejemplo, ARURF: 10,0 en V1).
- Tiempos de animación (*windup*) y cancelaciones de ataque.
