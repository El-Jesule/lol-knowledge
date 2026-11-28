# Ataques básicos, daño al impactar y vida del objetivo en una rotación

- **Ámbito:** cómo convierte el motor un paso `attack` o `attack:crit` en partes de daño y cómo lleva la vida del objetivo de un paso a otro. Lo usa `python -m lol_knowledge rotation`.
- **Parche de referencia:** cliente 16.23 y Data Dragon 16.23.1 (actualizado 2026-11-28).
- **Fecha de consulta:** 2026-11-15 (banderas declarativas de habilidades `MEC-24`/`MEC-25`: 2026-11-28)

## Fuentes

| Id | Fuente | Qué cubre | Naturaleza |
|---|---|---|---|
| A1 | LoL Wiki, `Attack_damage` (revisión 3959050), consultada el 2026-11-15 | El daño de ataque fija el daño físico sin modificar del ataque básico | Fuente comunitaria secundaria |
| A2 | LoL Wiki, `Blade_of_the_Ruined_King` (revisión 3688594), consultada el 2026-11-15 | El daño al impactar se aplica antes que el del ataque, así que Filo de la niebla usa la vida actual previa al ataque | Fuente comunitaria secundaria |
| A3 | LoL Wiki, artículo `Damage` (copia de `leagueoflegends.fandom.com`), consultada el 2026-11-15 | La mayoría de efectos al impactar no se ven afectados por el crítico | Fuente comunitaria secundaria |

## Partes de un paso de ataque (`Derivado`, fuente comunitaria)

1. **El ataque:** daño físico igual al daño de ataque total del atacante (A1). En `attack:crit`, multiplicado por el crítico ([`critical-strike.md`](critical-strike.md)).
2. **Daño al impactar de los objetos del atacante:** cada efecto `on_hit` evaluable del catálogo, con su tipo de daño. No se multiplica por el crítico (A3). Desde la versión 10 del catálogo hay seis (además del golpe de Hoja encantada de siete objetos, desde la 11): Filo de la niebla (Hoja del rey arruinado), Arco curvo, Final del ingenio, Diente de Nashor, Hoja de furia de Guinsoo y El final ([catálogo](../objects/README.md)).
3. **Hoja encantada:** si una habilidad cargó el ataque, se añade el golpe del objeto como otra parte al impactar ([`spellblade.md`](spellblade.md)). `attack:nospellblade` lo descarta.
4. **Cada N ataques y Vigor:** los efectos que cuentan ataques o salen con Vigor se añaden cuando toca ([`attack-counters.md`](attack-counters.md)).
5. **Ejecución:** con Recaudadora, si un campeón queda por debajo del 5 % tras el paso, se añade una parte `execute` con su vida restante ([`target-health.md`](target-health.md)).
6. **Quemaduras:** la primera habilidad que las inicia añade su daño completo como una parte `burn`, una vez por rotación ([`burns.md`](burns.md)).
7. Cada parte se mitiga por separado con la resistencia que le toca ([`damage-mitigation.md`](damage-mitigation.md)) y luego se le aplican los modificadores ([`damage-modifiers.md`](damage-modifiers.md)).

## Vida actual del objetivo

- La rotación empieza con la vida actual dada (por defecto, la máxima) y le resta el total de cada paso.
- Dentro de un paso, todas las partes leen la vida **del inicio del paso**. Para el daño al impactar coincide con A2: se calcula antes de que el ataque reste vida.
- La vida no baja de 0. El informe señala el primer paso que la deja en 0 y sigue sumando los pasos siguientes (daño sobrante).

## Datos que el motor nunca adivina

- **Cuerpo a cuerpo o a distancia:** Filo de la niebla cambia de 9 % a 6 % según el portador. Data Dragon no publica esa clasificación, así que se da con `--attacker-range melee|ranged`. Sin ella, el efecto se rechaza.
- **Tipo de objetivo:** el tope de 100 de Filo de la niebla solo vale contra súbditos y monstruos, y Verdugo de gigantes solo contra campeones. Un objetivo campeón (`--target-champion`) lo es; uno manual necesita `--target-kind`.
- **Vida adicional del objetivo:** Verdugo de gigantes la necesita. Con un objetivo manual se da con `--target-bonus-health`.
- **Objetos repetidos:** los efectos únicos de dos copias no están modelados; el motor rechaza la lista.

## Habilidades que aplican efectos al impactar, *Hoja encantada* y crítico (`MEC-24`, `MEC-25`, `Derivado` cliente `16.23` + `Calculado`)

Desde `v1.3.0`, el esquema `lol-champion-kit/1` (`CaseSpec` en `src/lol_knowledge/kit/model.py` y `research/binmodel/kitgen.py`) soporta banderas declarativas verificadas contra los `.bin` y tooltips extendidos del cliente `16.23`:

- `applies_on_hit: bool` y `on_hit_effectiveness: Fraction` (ej. `0,75` / `0,1875` en `MasterYi Q`, `0,25` en `Katarina R`, `0,12`/`0,24` en `Belveth E`): aplica las partes `on_hit` y contadores (*Kraken*, *Guinsoo*, *El final*) en el propio paso de habilidad sin requerir un paso artificial `attack`.
- `triggers_spellblade: bool`: carga y consume *Hoja encantada* (`data:item:3057`, `data:item:3078`, etc.) en el impacto de la habilidad (ej. `Zeri Q`, `Ezreal Q`, `Gangplank Q`, `Yasuo Q`, `Yone Q`, `Irelia Q`, `MissFortune Q`, `Fiora Q`, `Warwick Q`, `Smolder Q`, `Fizz Q/W`, `Ekko E`, `Senna Q`, `Belveth Q`, `Katarina E`).
- `can_crit: bool` y `crit_bonus_multiplier: Fraction | None` (también por parte individual en `Yasuo Q` y `Yone Q`): integra la habilidad en `--crit-mode expected` y `:crit`.
- `casts_at_attack_speed: bool`: gobierna el intervalo entre lanzamientos consecutivos en `--timeline` por `1 / attack_speed` (`Zeri Q.burst`).

Cobertura curada en `v1.3.0` (`Derivado`, cliente `16.23`): **22 campeones** (`Zeri`, `Ezreal`, `Gangplank`, `Yasuo`, `Yone`, `Irelia`, `Garen`, `Samira`, `MissFortune`, `Fiora`, `Warwick`, `Smolder`, `Fizz`, `Ekko`, `Senna`, `Viego`, `Belveth`, `Katarina`, `MasterYi`, `Malzahar`, `Janna`, `Fiddlesticks`).

## Fuera de alcance

- **Ataques potenciados aún no migrados** en campeones fuera del lote de `v1.3.0`: el kit sigue modelando el daño adicional de la habilidad y anotando el ataque aparte en `not_modelled`.
- **Efectos de objetos no evaluables o de otro tipo:** se listan en el informe como no aplicados. Si pueden cambiar el daño, el resultado queda `Pendiente de verificación`.
