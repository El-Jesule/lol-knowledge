# Capa de IA, contrato JSON y servidor MCP local (`IA-01`–`IA-04`)

- **Parche:** `16.23.1` (`data/current/manifest.json`)
- **Esquema de contrato:** `lol-knowledge-contract/1` (`Oficial` / `Derivado` según entradas; resultados `Calculado`)
- **Código:** [`src/lol_knowledge/contract.py`](../src/lol_knowledge/contract.py) y [`src/lol_knowledge/mcp_server.py`](../src/lol_knowledge/mcp_server.py)
- **Fecha de actualización:** 2026-11-30
- **Limitación:** el servidor MCP es estrictamente local sobre `stdio` (sin exposición en red, sin estado compartido y sin dependencias externas en runtime; aprobado en `DEC-02`).

## 1. Contrato versionado `lol-knowledge-contract/1` (`IA-01`)

Toda petición estructurada al motor sigue una única forma JSON:

```json
{
  "schema": "lol-knowledge-contract/1",
  "operation": "lookup | stats | ability | rotation | survive | duel | optimize | doctor",
  "params": {}
}
```

Toda respuesta (tanto correcta como de error) devuelve un sobre uniforme:

```json
{
  "schema": "lol-knowledge-contract/1",
  "ok": true,
  "operation": "rotation",
  "patch": "16.23.1",
  "result_label": "Calculado",
  "weakest_input_label": "Derivado",
  "inputs": {},
  "assumptions": [],
  "not_modelled": [],
  "buffs": [],
  "result": {},
  "explanation_contract": {
    "must_cite_labels": true,
    "must_report_not_modelled": true,
    "never_invent_or_round_away_uncertainty": true
  }
}
```

Cuando faltan parámetros obligatorios o una build/página de runas es ilegal, `ok` es `false` y `error` indica `code` (`missing_input`, `invalid_input`, `not_found` o `illegal_build`), `message` y, si aplica, `missing_fields`.

### Parámetros nuevos de `optimize` (v1.4.0, `OPT-07`)

| Parámetro | Tipo | Efecto |
|---|---|---|
| `profile` | `auto` (por defecto) o perfil de combate | Fija el perfil usado por la inferencia de identidad en vez de deducirlo del kit. |
| `min_stats` / `max_stats` | objeto `{"estadistica": número}` | Rechaza builds **completas** que bajen del mínimo o superen el máximo; las profundidades intermedias solo se ordenan por distancia al umbral. |
| `secondary_objective` | igual que `objective` | Segundo eje de la frontera de Pareto. |
| `pareto_with_identity` | booleano | Si no se indica `secondary_objective`, lo infiere del perfil del campeón. |
| `jobs` | `auto` (por defecto) o entero `>= 1` | Procesos del buscador; `jobs=1` y `jobs=N` devuelven resultados bit idénticos. |

La respuesta añade `result.pareto_builds`, `result.verified_pareto` y `result.pending_pareto` (serialización exacta, misma forma que `verified_builds`), y `result.constraints` refleja los cinco parámetros anteriores. Ejemplo con Zeri ADC (movimiento + Pareto contra DPS):

```json
{
  "schema": "lol-knowledge-contract/1",
  "operation": "optimize",
  "params": {
    "champion": "Zeri",
    "level": 16,
    "objective": "move_speed",
    "secondary_objective": "dps",
    "slots": 6,
    "budget": 18000,
    "min_stats": { "crit_chance": 0.5 },
    "jobs": 1
  }
}
```

Uso equivalente desde CLI:

```powershell
.\.venv\Scripts\python.exe -m lol_knowledge optimize --champion Zeri --level 16 --objective move_speed --secondary-objective dps --slots 6 --budget 18000 --min-stat crit_chance=0.5 --jobs 1 --json
```

### Parámetros nuevos de `optimize` (v1.5.0, `INT-01`–`INT-04`)

| Parámetro | Tipo | Efecto |
|---|---|---|
| `threshold` | objeto `{archetype, target_hp?, margin?, max_duration?, secondary_objective?, min_hp_margin?, min_survival_seconds?, incoming?, cc?}` | Modo umbral (*satisficing*): el arquetipo (`oneshot`, `reset_kill`, `survive_burst` o `frontline_hold`) es un requisito y el resto de huecos se ordenan por `secondary_objective`. `target_hp` toma por defecto la vida máxima del objetivo declarado. `cc` es una lista de `{kind, seconds, source?}`; `airborne`/`suppression` no se reducen por tenacidad. |
| `optimize_curve` | booleano | Ordena las builds devueltas por la media ponderada exacta de sus prefijos `1..k`. |
| `curve_weights` | lista de números | Pesos exactos por prefijo (por defecto `3,3,2,1,1,1`). |
| `min_cycles` | número | Exige esa autonomía de rotaciones sostenidas; un campeón sin maná nunca se penaliza y una autonomía no certificable falla en cerrado. |
| `scenario` | `ahead` / `even` / `behind` | Evalúa las tres ramas (delta de nivel y oro declarado, `+2`/`+1500 g` y `-2`/`-1500 g` por defecto) y devuelve el pivote de la rama elegida; requiere `budget` explícito. |
| `miss_slots` | lista de ranuras `Q`/`W`/`E`/`R` | Ranuras que fallan explícitamente en el escenario de fiabilidad (solo objetivos de rotación). |
| `skillshot_reliability` | número en `[0, 1]` | Probabilidad exacta de acertar las ranuras declaradas; omitirla representa el fallo total. |

La respuesta añade `result.threshold` (requisito, `threshold_met`, déficit más cercano y sobreconsumo evitado), `result.curve_metrics` (prefijos, pesos y `curve_score` exactos), `result.back_smoothness` (`max_recipe_gap` y media exacta de componentes desde `data/current/items.json`), `result.reliability` (puntuación ideal, de fallo y esperada con `drop_ratio` exacto) y `result.game_state` (las tres ramas con su diferencia de objetos). `result.constraints` refleja los parámetros nuevos y conserva la forma exacta (`min_cycles_exact`, `curve_weights`, `skillshot_reliability_exact`). Cada métrica exacta se publica como cadena `str(Fraction)` junto a su espejo `float`.

Ejemplo de umbral (patrón *juggernaut*/reinicio) desde el contrato:

```json
{
  "schema": "lol-knowledge-contract/1",
  "operation": "optimize",
  "params": {
    "champion": "Darius",
    "level": 16,
    "objective": "rotation_damage",
    "slots": 4,
    "timeline": true,
    "learned": { "Q": 5, "W": 5, "E": 5, "R": 3 },
    "target": { "champion": "Ahri", "level": 14 },
    "threshold": {
      "archetype": "reset_kill",
      "target_hp": 1800,
      "max_duration": 8,
      "cc": [{ "kind": "stun", "seconds": "3/2" }]
    }
  }
}
```

### Operación `doctor` (v1.5.0, `INT-05`)

`doctor` audita una build declarada en vez de buscar otra:

```json
{
  "schema": "lol-knowledge-contract/1",
  "operation": "doctor",
  "params": {
    "champion": "Jinx",
    "level": 16,
    "items": ["3031", "3072", "6670"],
    "objective": "rotation_damage",
    "target": { "armor": 100, "mr": 100, "max_health": 2500 }
  }
}
```

Los parámetros admitidos son `champion`, `level`, `items`, `objective` (por defecto `rotation_damage`; los objetivos de rotación exigen `target`), `target`, `threshold` (misma forma que en `optimize`), `budget`, `slots`, `required_items`, `forbidden_items`, `require_boots`, `tier`, `only_verified`, `learned`, `attacker_range`, `steps`, `timeline`, `inputs`, `assume` y `allow_illegal_build`. El resultado devuelve `score`, `overkill`, `penetration`, `resource` y `swaps` (hasta 3), cada magnitud exacta junto a su `*_exact`. **Limitación declarada:** el auditor no aplica runas ni hechizos de invocador; mide la build con el kit, el nivel, los objetos y el objetivo declarados, y los objetivos `time_to_die`/`duel` se rechazan porque exigen una secuencia entrante o un rival que el auditor no declara.

Uso equivalente desde CLI:

```powershell
.\.venv\Scripts\python.exe -m lol_knowledge doctor --champion Jinx --level 16 --items 3031,3072,6670 --target-armor 100 --target-mr 100 --target-max-health 2500 --json
```

### Buffs neutrales de la Grieta (v1.6.0, `MEC-32`)

`stats`, `ability`, `rotation`, `survive`, `duel` y `optimize` aceptan un parámetro opcional `buffs`: una lista de cadenas `"<id>[=<stacks>]"` o de objetos `{"id": "<id>", "stacks": <entero>}`.

| Buff | Stacks | Etiqueta |
|---|---|---|
| `infernal`, `mountain`, `ocean`, `cloud`, `hextech`, `chemtech` | `0..4` | `Pendiente de verificación` |
| `infernal_soul`, `mountain_soul`, `ocean_soul`, `cloud_soul`, `hextech_soul`, `chemtech_soul` | `0..1` | `Pendiente de verificación` |
| `elder`, `baron`, `blue_buff`, `red_buff` | `0..1` | `Pendiente de verificación` |

```json
{
  "schema": "lol-knowledge-contract/1",
  "operation": "stats",
  "params": { "champion": "Senna", "level": 11, "buffs": ["infernal=2", { "id": "blue_buff" }] }
}
```

El sobre devuelve siempre `"buffs"` (vacío si no se declara). Cada entrada incluye `id`, `name`, `stacks`, `label`, `effect_status: "not_applied"`, `applied: false` y el motivo, y las notas se añaden a `not_modelled`. **Limitación declarada:** los amplificadores del parche 16.23 no están confirmados en el repositorio, así que el buff se valida y se declara pero **no se aplica** a ningún cálculo; la IA debe reportarlo como `Pendiente de verificación` y nunca como un bonus. Un ID desconocido, stacks fuera de rango o un tipo incorrecto devuelven `ok: false` con `error.code: "invalid_input"`. En `duel` la declaración es de equipo y se comparte entre ambos luchadores. Detalle en [Buffs neutrales de la Grieta](mechanics/map-buffs.md).

### Verificación en partida y redondeo visual (v1.7.0, `QA-01`/`MEC-12`)

La superficie del contrato y del servidor MCP **no cambia** en `1.7.0`: siguen las `8` operaciones (`lookup`, `stats`, `ability`, `rotation`, `survive`, `duel`, `optimize`, `doctor`) y las `8` herramientas `lol_*` con sus parámetros y sobres exactos. La novedad es de trazabilidad y de formato:

- Las reglas confirmadas en la Herramienta de Práctica (`16.23.1`, `2026-11-29`) quedan citadas en [`tests/fixtures/in_game_measurements.json`](../tests/fixtures/in_game_measurements.json): `RUN-03a`/`RUN-03b` (empate de fuerza adaptable), `OBJ-10` (*El final* empieza luminoso), `OBJ-11b` (*Verdugo de gigantes* al `+15 %`), `MEC-12` (redondeo visual `211,6 → 212`) y `OBS-3153` (*Espada del rey arruinado* `225`). `RUN-03`, `OBJ-10` y `MEC-12` pasan de `Pendiente de verificación` a `Derivado`; `OBJ-11b` y `OBS-3153` confirman numéricamente reglas que ya derivaban del cliente.
- `MEC-15`, `MEC-16`, `MEC-19`, `MEC-20` y `OBJ-11a` siguen **`Pendiente de verificación`**; `MEC-14` solo quedó `observed_partial`. La IA debe seguir reportándolos como tales y nunca presentarlos como confirmados.
- `--display-rounding exact|game` (por defecto `exact`) es una opción **solo de la CLI** que redondea el texto al entero más cercano. El contrato y el MCP no la aceptan: sus respuestas conservan las cadenas exactas `Fraction` y los espejos `float`, de modo que una IA que consuma el contrato nunca pierde precisión.
- El fixture de mediciones es evidencia de pruebas, no una entrada del contrato; no se envía como parámetro ni se usa para inventar valores fuera de los escenarios medidos.

### Uso desde CLI

```powershell
.\.venv\Scripts\python.exe -m lol_knowledge contract --input-file request.json
```

## 2. Traducción de escenarios y explicación (`IA-02`, `IA-03`)

1. **Cero cálculo mental (`IA-02`):** la IA nunca estima daño, estadísticas, vida efectiva, supervivencia ni comparativas de builds por su cuenta; toda cifra debe salir de una invocación al motor (`lol_*`).
2. **Resolución sin adivinanzas (`IA-02`):** ante dudas sobre nombres de casos de habilidad (p. ej. `Q.both` frente a `Q.out`), IDs de objetos o IDs de runas, la IA consulta primero `lol_lookup`.
3. **Huecos explícitos (`IA-02`):** si la petición en lenguaje natural omite datos necesarios (nivel, resistencias/vida del objetivo, rangos aprendidos, pasos de la rotación o presupuesto), la IA pregunta al usuario o los declara explícitamente como supuestos antes de invocar la herramienta.
4. **Explicación trazable (`IA-03`):** la explicación al usuario debe citar `patch`, `result_label` (`Calculado`), `weakest_input_label` (`Oficial`, `Derivado` o `Pendiente de verificación`), los `assumptions` y todo `not_modelled`. En `optimize`, debe presentar `verified_builds` estrictamente separado de `pending_builds`, sin suavizar ni ocultar incertidumbres; si `pareto_builds` no está vacío, se presenta aparte indicando los dos ejes (`objective` + `secondary_objective`) y nunca se mezcla con los otros dos listados. Además, el array `items` de cada build está ordenado canónicamente por ID numérico de Data Dragon y **no** representa el orden de compra: para recomendar orden de compra, la IA debe activar `purchase_curve: true` (y/o `optimize_curve: true`) y leer la secuencia de `purchase_curve` / `curve_metrics`, ordenada de forma exacta por eficiencia de oro (`delta_score / item_gold`).

## 3. Servidor MCP local (`IA-04`, `DEC-02`)

El servidor implementa **Model Context Protocol (JSON-RPC 2.0 sobre `stdio`)** usando solo la biblioteca estándar de Python (`python -m lol_knowledge mcp --root <RUTA>`):

- **Herramientas (`tools/list`):** `lol_lookup`, `lol_stats`, `lol_ability`, `lol_rotation`, `lol_survive`, `lol_duel`, `lol_optimize`, `lol_doctor`.
  - Desde `1.0.0`, las operaciones de hoja/combate admiten `elixir` (`2138`/`2139`/`2140`) y `ornn_item`; `lol_rotation` admite `windows` (ventanas de tiempo exactas en segundos); y `lol_optimize` admite `elixir`, `ornn_upgrade`, `purchase_curve`, `gold_checkpoints` y rotación automática (`auto_steps`) cuando se omite `steps`.
  - Desde `1.4.0`, `lol_optimize` admite además `profile`, `min_stats`, `max_stats`, `secondary_objective`, `pareto_with_identity` y `jobs`, amplía `objective` con `move_speed`, `ability_haste` y `shield_and_heal_output`, y devuelve `pareto_builds` / `verified_pareto` / `pending_pareto`.
  - Desde `1.5.0`, `lol_optimize` admite `threshold`, `optimize_curve`, `curve_weights`, `min_cycles`, `scenario`, `miss_slots` y `skillshot_reliability`, y devuelve `threshold`, `curve_metrics`, `back_smoothness`, `reliability` y `game_state`; la nueva herramienta `lol_doctor` audita una build declarada con una sola llamada (`champion`, `level`, `items`, `target` y, opcionalmente, `threshold`).
  - Desde `1.6.0`, `lol_stats`, `lol_ability`, `lol_rotation`, `lol_survive`, `lol_duel` y `lol_optimize` admiten `buffs` (`MEC-32`) y devuelven el sobre con `buffs` y `applied: false` mientras el amplificador siga `Pendiente de verificación`.
- **Prompts (`prompts/list`):** `translate_scenario` (`IA-02`) y `explain_result` (`IA-03`).
- **Recursos (`resources/list`):** `lol-knowledge://index` y `lol-knowledge://ai-layer`.

### Ejemplo de configuración en cliente MCP (OpenCode / Antigravity / Claude Desktop)

```json
{
  "mcpServers": {
    "lol-knowledge": {
      "command": "C:\\Users\\Yisus\\Documents\\LoL-Knowledge\\.venv\\Scripts\\python.exe",
      "args": [
        "-m",
        "lol_knowledge",
        "mcp",
        "--root",
        "C:\\Users\\Yisus\\Documents\\LoL-Knowledge"
      ]
    }
  }
}
```
