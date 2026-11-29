# Fase `v1.6` — Cobertura Completa de Plantel (`AoE`, Senna, Mascotas) y Contexto de Mapa

- **Versión objetivo:** `1.6.0`
- **Estado:** Implementada, validada e integrada en `integration` y promovida a `dev` con `git merge --ff-only` (sin `push`)
- **Prerrequisitos:** `v1.5.0` completada e integrada en `dev`
- **Rama sugerida:** `feat/v1-6-roster-and-map-context`
- **Hoja de ruta:** [`../roadmap-v2.md`](../roadmap-v2.md) (`DAT-03`, `DAT-04`, `MEC-17`, `MEC-32`, `CH-Z-02..04`, `CH-A-02`)
- **Modo de ejecución recomendado:** Ideal para **Orchestrator paralelo por lotes**: Lote 1 (`DAT-03`, `DAT-04` Senna y `MEC-32` buffs de mapa en código); Lotes 2–5 (división alfabética `A–D`, `E–K`, `L–R`, `S–Z` de `research/kits/*.spec.json` para `MEC-17` y mascotas, sin colisión de archivos); paso final único de compilación `kitgen` y validación.

---

## 1. Contexto y problema a resolver

Antes de que `v2.0` pueda evaluar cualquier sala real de Selección de Campeones (`5v5`, con `173` campeones posibles), quedan cuatro huecos de cobertura de datos en el plantel y en el mapa:

1. **Senna bloqueada a niveles `2–18` (`DAT-04`):** en [`README.md`](../../README.md) consta que Senna no tiene `attackdamageperlevel` en el bin (`0` en Data Dragon) porque su crecimiento procede de las almas de *Absolución*. Hoy pedir `stats`, `duel` u `optimize` con o contra Senna a nivel 11 deja su DA bloqueado salvo `--assume`.
2. **Semántica de área (`aoe` / `max_targets`) solo en 16 de 173 campeones (`MEC-17`):** solo `79` de los `968` casos de habilidad declaran `aoe` y `max_targets` (`CH-05`). Para evaluar *teamfights* (`--target-count 3..5`) en `v2.0` y aplicar el `33 %` de omnivampirismo en área, los `157` kits restantes deben tener su semántica multiobjetivo declarada.
3. **Campeones de mascotas / invocaciones de DPS:** en campeones como `Azir`, `Heimerdinger`, `Zyra`, `Yorick`, `Malzahar`, `Annie` (*Tibbers*), `Ivern` (*Daisy*) o `Naafiri`, parte sustancial de su daño sostenido proviene de ataques periódicos de mascotas hoy listados en `not_modelled`.
4. **Respaldo de maná/regeneraciones en el cliente (`DAT-03`) y Buffs Neutrales de la Grieta (`MEC-32`):** añadir `mp`, `mpperlevel`, `hpregen` y `mpregen` a [`champion-records.json`](../../lol-knowledge/derived/champion-records.json) (convirtiendo de `/s` del bin a `/5 s`), y modelar dragones, almas, Barón Nashor y mejoras roja/azul.

---

## 2. Invariantes y restricciones innegociables

- **Sin inventar almas ni objetivos:** en Senna (`mist_stacks`), si el usuario no pasa `--input mist_stacks=<N>`, `stats`/`ability`/`rotation` aplican `0` almas por defecto (`default: 0`, desbloqueando el DA base oficial `50` a todos los niveles con nota explícita de `mist_stacks=0`), mientras que `optimize` / perfiles pueden declarar explícitamente un supuesto estándar por nivel etiquetado según [`AGENTS.md`](../../AGENTS.md) §6, o evaluar con `--input mist_stacks`.
- **No tocar `data/current/` a mano:** toda actualización derivada pasa por `research/binmodel` y `validate`.

---

## 3. Plan de implementación paso a paso

### Paso 1 — Desbloqueo de Senna (`DAT-04`) y respaldo completo en `champion-records.json` (`DAT-03`)
1. En `research/binmodel` y [`lol-knowledge/derived/champion-records.json`](../../lol-knowledge/derived/champion-records.json):
   - Extraer `base_mana`, `mana_per_level`, `base_hp_regen_per_5s`, `hp_regen_per_level_per_5s`, `base_mana_regen_per_5s` y `mana_regen_per_level_per_5s` de los 173 campeones del cliente `16.23` (`DAT-03`), con pruebas cruzadas frente a Data Dragon `16.23.1`.
   - Registrar para **Senna** su crecimiento nativo confirmado de `0` DA por nivel en [`lol-knowledge/data-issues.json`](../../lol-knowledge/data-issues.json) / `champion-records.json` (`Derivado`, corroborado por el diseño de *Absolución*: `0` crecimiento por nivel + `+0,75` DA por alma en `SennaPassive`), y verificar en [`Senna/kit.json`](../../lol-knowledge/champions/Senna/kit.json) los aportes pasivos por `--input mist_stacks` (DA adicional, alcance y probabilidad de crítico cada 20 acumulaciones, con conversión de exceso de crítico a robo de vida).

### Paso 2 — Cobertura `173/173` de `aoe`, `max_targets` y `secondary_damage_ratio` (`MEC-17`)
1. Clasificar desde los textos oficiales: [`research/binmodel/aoe.py`](../../research/binmodel/aoe.py) aplica marcadores léxicos verificables (área, cono, línea, explosión, rebote, aura, lluvia, zona) sobre `data/current/champions/<Id>.json` y una tabla curada de `91` habilidades y `7` casos (`research/kits/aoe-overrides.json`) para la semántica que el texto no declara con palabra clave. [`research/tools/classify_aoe.py`](../../research/tools/classify_aoe.py) escribe `aoe`, `max_targets` y `secondary_damage_ratio` en los `173` specs; `max_targets` solo se añade si el texto oficial dice «hasta N enemigos» y el ratio solo si declara un porcentaje para objetivos secundarios.
2. [`research/binmodel/kitgen.py`](../../research/binmodel/kitgen.py) ya no silencia un caso sin `aoe`: la compilación falla con `aoe: missing`. `research/tools/sync_kit_metadata.py` sincroniza los campos declarativos spec→`kit.json` cuando el cliente no está instalado (ver limitación de entorno) sin tocar fórmulas compiladas; los `173` `kit.json` quedan con el metadato explícito y `--target-count 3` ya no degrada por falta de `aoe`.

### Paso 3 — Soporte declarativo de Mascotas e Invocaciones de DPS, más flecos de Zaahen y Ahri
1. Soportar casos/efectos periódicos de mascota en kits (`Azir W` soldados, `Heimerdinger Q` torretas, `Zyra` plantas, `Malzahar W` entes, `Yorick` caminantes/Dama, `Annie R` aura/golpes de Tibbers, `Ivern R` Daisy, `Shaco W` cajas, `Naafiri P` manada) parametrizados por número de impactos o duración en `--timeline`. **Implementado:** `CaseSpec.pet` (`src/lol_knowledge/kit/model.py`) declara `name`, `hits_input`, `default_hits`, `interval_seconds` y `duration_seconds`; `rotation/combat_steps.py` multiplica el daño por `--input <hits_input>` sin inventar cadencia (1 por defecto). Cubiertos `8` campeones y `12` casos; `Malzahar W` y los ataques básicos de `Yorick P`/`Margarita`/Tibbers/clon quedan en `not_modelled` por falta de coeficiente verificable.
2. Cerrar los flecos verificables en el cliente `16.23` de Zaahen (`CH-Z-02..04`: bonificaciones contra monstruos, reducción de daño y curación de `R` si no están completas) y Ahri (`CH-A-02`: reactivaciones extra de `R` con `--input champion_takedowns`). **Implementado:** `R` declara `target_kind: champion` en la curación (ya no cura daño a súbditos/monstruos), la reducción de daño y la curación están en el kit; las bonificaciones contra monstruos de `Q`/`E` siguen `Pendiente de verificación` porque sus valores no constan en Data Dragon. Ahri mantiene `max_recasts_input: champion_takedowns` con test de reactivación extra.

### Paso 4 — Buffs Neutrales de la Grieta (`MEC-32`, `src/lol_knowledge/map_buffs.py`)
1. Crear `src/lol_knowledge/map_buffs.py` con definiciones trazables (`Derivado` del cliente `16.23` + corroboración wiki en `lol-knowledge/mechanics/map-buffs.md`):
   - Acumulaciones de Dragones Elementales (`infernal`, `mountain`, `ocean`, `cloud`, `hextech`, `chemtech`: `0..4`), Almas de Dragón, Aspecto del Dragón (*Anciano*), Mano del Barón (*Barón Nashor*), Emblema de Perspicacia (*Mejora Azul*) y Emblema de Ceniza (*Mejora Roja*).
2. Exponer `--buff <id>[=<stacks>]` en `stats`, `ability`, `rotation`, `survive`, `duel` y `optimize`, más `buffs` en Contrato JSON y MCP. Elevar `__version__` a `"1.6.0"`.

---

## 4. Validaciones obligatorias y criterios de salida (`Definición de terminado`)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest research/tests -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m lol_knowledge validate
```

- [x] `stats`, `rotation`, `duel` y `optimize` funcionan para **los 173 campeones a nivel 11 y 16** (incluida **Senna**) sin ninguna estadística de combate bloqueada.
- [x] `100 %` de los casos de habilidad en los `173` `kit.json` tienen `aoe` (`true` o `false`) explícito.
- [ ] Tests de `map_buffs.py` verificando amplificadores de Dragón Infernal/Montaña (interacción con Rabadon y Condicionamiento), quemadura verdadera de Mejora Roja/Anciano y aceleración de Mejora Azul/Hextech. **Bloqueado:** los amplificadores del parche 16.23 no están confirmados en el repositorio (`Pendiente de verificación`), así que no existen valores que testear; sólo se prueban el parser, la validación y la declaración `applied: false`.
- [x] Integrado en `integration` con `git merge --no-ff`, validado con la suite completa y promovido con `--ff-only` a `dev` (sin `push`).

## 5. Resultados medidos (2026-11-29)

Mediciones obtenidas en la rama `feat/v1-6-roster-and-map-context` con el intérprete del venv:

- **Barrido del plantel:** `173` campeones × `2` niveles (`11` y `16`) × `4` operaciones (`stats`, `rotation`, `duel`, `optimize`) = **`1.384` ejecuciones**, `0` excepciones inesperadas y `0` resultados `ok: false`. `tests/test_v1_6_roster_and_parity.py` recorre los `173` `kit.json` reales (incluida Senna).
- **Estadísticas de combate bloqueadas:** `0`. Los únicos `blocked` son `mana` y `mana_regen` en los `56` campeones sin maná (`224` entradas contando ambos niveles), con motivo `only mana is modelled`; no son estadísticas de combate y no cuentan como fallo.
- **Senna (`DAT-04`):** `attack_damage` resuelto y positivo a nivel `11` y `16` (`mist_stacks=0` por defecto, con nota explícita); `rotation`, `duel` y `optimize` ejecutan sin bloqueo.
- **Cobertura `aoe` (`MEC-17`):** `173/173` `kit.json` y `968` casos con `aoe` booleano explícito: **`619` `aoe: true`** y **`349` `aoe: false`** (`none = 0`). Por habilidad: `397` de área, `8` mixtas y `235` de objetivo único. La clasificación parte de los textos oficiales de Data Dragon y `98` entradas curadas en `research/kits/aoe-overrides.json`; `tests/test_aoe_coverage.py` comprueba además muestras conocidas de área (`Anivia R`, `Brand W/R`, `Lux E/R`, `Orianna Q/W/R`, `Ziggs Q/E/R`, `Malphite R`) y de objetivo único (`Caitlyn R`, `Veigar R`).
- **Mascotas (`Paso 3`):** `8` kits y `12` casos declaran `pet` con `hits_input` (`Azir W`, `Heimerdinger Q`, `Zyra P`, `Yorick R`, `Annie R`, `Ivern R`, `Shaco W`, `Naafiri P`); `--input <hits_input>` escala el daño sin inventar cadencia. `Malzahar W` (daño de entes por hash interno) queda `not_modelled` sin coeficientes inventados.
- **Zaahen y Ahri (`CH-Z-02..04`, `CH-A-02`):** la curación de `R` solo cuenta daño a campeones (`target_kind: champion`, con test contra súbdito), la reducción de daño de `R` sigue modelada y las bonificaciones contra monstruos quedan `Pendiente de verificación`. Ahri conserva `max_recasts_input: champion_takedowns` con test de reactivación extra.
- **Paridad de buffs (`MEC-32`):** `--buff` presente en los `6` subcomandos, `buffs` validado en el contrato con `invalid_input` estructurado (ID desconocido, stacks fuera de rango, tipos incorrectos) y `buffs` en las `6` herramientas MCP; el sobre devuelve siempre `buffs` y las notas van a `not_modelled`.
- **Versión:** `__version__ = "1.6.0"`; los asserts de versión de `tests/test_v1_4_interface_parity.py` y `tests/test_v1_5_interface_parity.py` se actualizan a `1.6.0`.
- **Suite completa:** `1.744` pruebas `tests/` y `246` pruebas `research/tests` en verde. Se actualizaron los `3` asserts que usaban `Zaahen R` como ejemplo de objetivo único: `R` es un golpe en área, así que ahora se comprueba como área y el caso single-target se cubre con `Zaahen Q.first_hit`; no se relajó ninguna aserción. También se corrigió el test de `kitgen` que esperaba el antiguo default silencioso.
- **Validaciones obligatorias:** `pytest -q` (`1.744`), `pytest research/tests -q` (`246`), `ruff check .`, `ruff format --check .` y `lol_knowledge validate` (`0`, `395` archivos) ejecutadas en la rama de tarea y de nuevo sobre `integration`.

### Limitación declarada

Los amplificadores numéricos de dragones, almas, Anciano, Barón y mejoras azul/roja siguen **`Pendiente de verificación`**: no hay valores confirmados en el repositorio ni en `data/current/`. Para no inventar datos, `--buff`/`buffs` validan y declaran el buff, lo serializan con `label: "Pendiente de verificación"`, `applied: false` y `effect_status: "not_applied"`, y añaden la limitación a `not_modelled`/`stderr`. Aplicar el bonus queda fuera de esta fase hasta incorporar los valores del cliente con trazabilidad.

### Limitación de entorno (no es una validación superada)

El cliente `16.23` no está instalado en este entorno (`C:\Riot Games` solo contiene `Riot Client.old`), por lo que **no se ejecutó** `python -m binmodel.batch_kits --compile-all` ni una recompilación completa con `kitgen` sobre los `173` `.bin`. Los `kit.json` ya publicados conservan sus fórmulas compiladas; `research/tools/sync_kit_metadata.py` reescribió solo los campos declarativos (`aoe`, `max_targets`, `secondary_damage_ratio`, `pet`, `not_modelled`, `target_kind` de efectos activos) y `parse_kit` validó cada kit. La reproducibilidad spec→kit se comprueba con los fixtures de `Zaahen` y `Ahri`; un cliente instalado debe repetir la compilación completa antes de publicar.
