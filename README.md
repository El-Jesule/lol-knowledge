# LoL-Knowledge

Base de conocimiento verificable de League of Legends: datos oficiales de Riot (Data Dragon), análisis con fuente declarada y una CLI en Python que ingesta, valida y calcula de forma reproducible.

Estado actual: **Motor v1.7 (`1.7.0`, parche `16.23.1`)**. Existen la ingesta, el validador de integridad, **los 173 campeones del plantel con kit calculable** (`lol-knowledge/champions/<Id>/kit.json`, 100 % de `CH-01`, incluidos **22 campeones prioritarios** con banderas declarativas de impacto/crítico/canalización verificadas en cliente `16.23`), **134/173 pasivas automatizadas**, **135/173 campeones con habilidades defensivas, curaciones, purgas/inmunidades y esteroides activos (`309` efectos)**, **112/173 campeones con bloqueos por control de masas (`154` `cc_effects`)**, **218/218 objetos comprables de la Grieta** con revisión completa (`effect_review: complete`), **62/62 runas y 9/9 fragmentos**, **9/9 hechizos de invocador**, los **3 elixires de la Grieta** y la **mejora de obra maestra de Ornn** (`OrnnP.DataValues` `16.23`). El motor expone `stats`, `ability` (con reducciones planas/porcentuales del objetivo), `rotation` (con `--timeline`, `--window` y `--crit-mode explicit|expected`), `survive`, `duel` (simulador 1v1 acoplado determinista con CC, tenacidad, purgas, interrupción de canalizaciones y estasis de *Zhonya*/*GA*), `optimize` (con `crit_mode="expected"` por defecto, `--purchase-curve`, `--gold-checkpoints`, rotación automática, `--ornn-upgrade`, `--profile`, `--min-stat`/`--max-stat`, `--secondary-objective`/`--pareto-with-identity`, `--jobs` y, desde `1.5.0`, `--threshold`, `--optimize-curve`, `--min-cycles`, `--scenario`, `--miss-slots`/`--skillshot-reliability`), `doctor` (auditor de una build existente con *1-swap* exacto), `--buff` (`MEC-32`) en `stats`, `ability`, `rotation`, `survive`, `duel` y `optimize`, `--display-rounding exact|game` (`MEC-12`) en la salida de texto, caché en memoria segura (`cache.py`), contrato JSON `lol-knowledge-contract/1` (`contract`) y servidor MCP local sobre `stdio` (`mcp`).

## Novedades de la v1.7 respecto a la v1.6

La versión **v1.7 (`1.7.0`)** cierra la serie **`1.x`** ([`odd/tasks/v1-7-verification-and-v1-closure.md`](odd/tasks/v1-7-verification-and-v1-closure.md)) con la verificación empírica en la Herramienta de Práctica (`QA-01`), el cierre de condiciones de uso (`OP-05`) y la auditoría integral de cierre, manteniendo **aritmética exacta `Fraction`**, `crit_mode="expected"` por defecto en `optimize` y **cero dependencias externas en runtime**:

- **Protocolo y mediciones en partida (`QA-01`):** [`odd/procedures/practice-tool-verification.md`](odd/procedures/practice-tool-verification.md) fija `12` experimentos reproducibles y [`tests/fixtures/in_game_measurements.json`](tests/fixtures/in_game_measurements.json) registra cada escenario como `verified`, `observed_partial` o `pending_measurement`, con el valor observado en cliente y el valor exacto del motor. [`tests/test_in_game_golden.py`](tests/test_in_game_golden.py) los contrasta.
- **Verificado en cliente `16.23.1` (`2026-11-29`):** `RUN-03a`/`RUN-03b` (el empate `0 == 0` de la fuerza adaptable va al stat por defecto/más alto del campeón), `OBJ-10` (*El final* empieza con el golpe luminoso), `OBJ-11b` (*Verdugo de gigantes* llega al `+15 %` con `1500` de vida adicional), `MEC-12` (`211,6` exactos se muestran como `212`) y `OBS-3153` (*Espada del rey arruinado* aporta exactamente `225` de daño al impactar sobre `2500` de vida). El motor cita el fixture: `RUN-03`, `OBJ-10` y `MEC-12` pasan de `Pendiente de verificación` a `Derivado`; `OBJ-11b` y `OBS-3153` quedan confirmados numéricamente sobre reglas que ya derivaban del cliente.
- **Sigue `Pendiente de verificación`:** `MEC-15` (curación con *overkill*), `MEC-16` (robo de vida + omnivampirismo en la misma parte), `MEC-19` (recálculo del temporizador de ataque a mitad de animación), `MEC-20` (si el impacto que activa un efecto temporal recibe su bono) y `OBJ-11a` (renovación de acumulaciones de *Verdugo de krakens*). `MEC-14` quedó en `observed_partial`: se observaron `199`/`344` de daño, pero falta campeón, nivel y daño plano adicional para reproducir el `199` exacto.
- **Redondeo visual del cliente (`MEC-12`):** `--display-rounding exact|game` (por defecto `exact`) redondea solo el texto al entero más cercano; los `Fraction` internos y el JSON no cambian. Disponible en la CLI (`damage`, `stats`, `ability`, `rotation`, `survive`, `duel`, `optimize` y `doctor`) y ausente del contrato/MCP, que siguen publicando valores exactos.
- **Condiciones de uso (`OP-05`):** [`research/evidence/usage-conditions.md`](research/evidence/usage-conditions.md) cierra las cuatro cuestiones abiertas (dato numérico factual frente a texto CC BY-SA 3.0, atribución de CommunityDragon y Wiki, aviso de no afiliación y política de fixtures sin binarios); [`tests/test_legal_and_fixtures.py`](tests/test_legal_and_fixtures.py) verifica el aviso y la ausencia de binarios del cliente.
- **Auditoría integral de cierre:** [`tests/test_v1_7_closure.py`](tests/test_v1_7_closure.py) recorre los `173` campeones en `stats`, `rotation`, `duel`, `optimize` y `doctor` — `865` ejecuciones, `0` excepciones inesperadas y `0` resultados `ok: false` — y fija los tiempos de referencia en caliente.


## Novedades de la v1.6 respecto a la v1.5

La versión **v1.6 (`1.6.0`)** cierra la cobertura del plantel y el contexto de mapa ([`odd/tasks/v1-6-roster-and-map-context.md`](odd/tasks/v1-6-roster-and-map-context.md)), manteniendo **aritmética exacta `Fraction`**, `crit_mode="expected"` por defecto en `optimize` y **cero dependencias externas en runtime**:

- **Senna desbloqueada (`DAT-04`):** su DA base oficial (`50`) y su crecimiento por nivel quedan disponibles en `stats`, `ability`, `rotation`, `duel` y `optimize`; las almas de *Absolución* se declaran con `--input mist_stacks=<N>` y, sin ellas, el motor aplica `mist_stacks=0` con nota explícita.
- **Mixto, maná y regeneraciones del cliente (`DAT-03`):** [`lol-knowledge/derived/champion-records.json`](lol-knowledge/derived/champion-records.json) incorpora `mp`, `mpperlevel`, `hpregen` y `mpregen` de los `173` campeones del cliente `16.23`, convertidos de `/s` a `/5 s`, con contraste frente a Data Dragon `16.23.1`.
- **Semántica de área completa (`MEC-17`):** el `100 %` de los casos de habilidad de los `173` `kit.json` declara `aoe` (`true` o `false`) y `max_targets`/`secondary_damage_ratio` cuando aplica; `--target-count 3..5` ya no degrada por falta de metadato.
- **Mascotas, invocaciones de DPS y reactivaciones:** golpes periódicos declarativos (soldados de `Azir W`, torretas de `Heimerdinger Q`, plantas de `Zyra`, entes de `Malzahar W`, caminantes de `Yorick`, `Tibbers`, `Daisy`, cajas de `Shaco W`, manada de `Naafiri`) con `--timeline`, más las reactivaciones de `Ahri R` con `--input champion_takedowns`.
- **Buffs neutrales de la Grieta (`MEC-32`):** [`src/lol_knowledge/map_buffs.py`](src/lol_knowledge/map_buffs.py) define `16` buffs (acumulaciones elementales, almas, Anciano, Barón y mejoras azul/roja) con validación de stacks, expuestos como `--buff <id>[=<stacks>]` en los seis subcomandos de cálculo, como `buffs` en el contrato y como `buffs` en las herramientas MCP. **Limitación declarada:** los amplificadores del parche 16.23 siguen `Pendiente de verificación` en el repositorio, así que el buff se valida y se reporta con `applied: false`; no se aplica ningún bonus ([Buffs neutrales de la Grieta](lol-knowledge/mechanics/map-buffs.md)).
- **Barrido del plantel (`173/173`):** `stats`, `rotation`, `duel` y `optimize` se ejecutan para los `173` campeones (incluida Senna) a nivel `11` y `16` — `1.384` ejecuciones — sin excepciones inesperadas y sin ninguna estadística de combate bloqueada.

## Novedades de la v1.5 respecto a la v1.4

La versión **v1.5 (`1.5.0`)** cierra la fase de inteligencia analítica del motor ([`odd/tasks/v1-5-analytical-intelligence.md`](odd/tasks/v1-5-analytical-intelligence.md)), manteniendo **aritmética exacta `Fraction`**, `crit_mode="expected"` por defecto en `optimize` y **cero dependencias externas en runtime**:

- **Optimización por umbral (`INT-01`):** [`src/lol_knowledge/optimizer/thresholds.py`](src/lol_knowledge/optimizer/thresholds.py) implementa `oneshot`, `reset_kill`, `survive_burst` y `frontline_hold`. El umbral es un requisito, no un objetivo: una vez cruzado, los huecos restantes se ordenan por el objetivo secundario. El retraso por CC enemigo es exacto y respeta la tenacidad (`airborne`/`suppression` no se reducen). Se expone con `--threshold <arquetipo>` y `threshold` en el contrato/MCP.
- **Curva de poder `1→2→3` y suavidad de *back* (`INT-02`):** [`optimizer/curve.py`](src/lol_knowledge/optimizer/curve.py) puntúa los prefijos ordenados con una media ponderada exacta (`--optimize-curve`, `--curve-weights`) y mide `max_recipe_gap`/`average_component_step` desde las recetas oficiales de `data/current/items.json`.
- **Autonomía de maná (`INT-03`):** [`optimizer/resources.py`](src/lol_knowledge/optimizer/resources.py) calcula ciclos sostenidos y `combat_seconds_until_oom` exactos; `--min-cycles <N>` exige esa autonomía y **nunca penaliza** a campeones sin maná (los reporta con `applicable: false`).
- **Escenarios y fiabilidad (`INT-04`):** [`optimizer/scenarios.py`](src/lol_knowledge/optimizer/scenarios.py) evalúa las ramas `ahead`/`even`/`behind` (delta de nivel y oro declarados) y compara la rotación ideal con el fallo explícito de `--miss-slots` a una `--skillshot-reliability` exacta.
- **Doctor de builds (`INT-05`):** [`optimizer/doctor.py`](src/lol_knowledge/optimizer/doctor.py) audita una build existente: *overkill*/déficit exacto, cruce penetración porcentual vs plana, cuello de botella de maná/supervivencia y los 3 mejores cambios de **un solo objeto**, con `delta_score` exacto y los swaps pendientes separados de los verificados.
- **Paridad IA (`Microtarea F`):** CLI (`doctor` y las nuevas banderas de `optimize`), contrato `lol-knowledge-contract/1` (operación `"doctor"` y los 7 parámetros nuevos de `"optimize"`) y MCP (`lol_doctor` + `lol_optimize` ampliado) exponen las mismas capacidades, con serialización exacta `Fraction` (`*_exact`).


## Novedades de la v1.4 respecto a la v1.3

La versión **v1.4 (`1.4.0`)** cierra la fase de optimizador inteligente ([`odd/tasks/v1-4-smart-optimizer.md`](odd/tasks/v1-4-smart-optimizer.md)), manteniendo **aritmética exacta `Fraction`**, `crit_mode="expected"` por defecto en `optimize` y **cero dependencias externas en runtime**:

- **Identidad de combate (`OPT-06`):** [`src/lol_knowledge/optimizer/identity.py`](src/lol_knowledge/optimizer/identity.py) clasifica el campeón en 6 perfiles (`marksman_dps`, `burst_combo`, `sustained_caster`, `bruiser_duelist`, `tank_frontline`, `enchanter_support`) usando solo `kit.json` + `champion-records.json`, con sobreescritura explícita por `--profile`.
- **Umbrales y objetivos de estadística (`OPT-07`):** `--min-stat`/`--max-stat` rechazan builds completas fuera de rango (las profundidades intermedias solo se ordenan por distancia al umbral) y `OBJECTIVES` añade `move_speed`, `ability_haste` y `shield_and_heal_output`.
- **Frontera de Pareto (`OPT-08`, `OPT-09`):** `--secondary-objective` / `--pareto-with-identity` devuelven `pareto_builds`, `verified_pareto` y `pending_pareto` sin builds dominadas, con arquetipos `role_optimum`, `knee_balanced` y `theme_maximum`, y subpool por familias sinérgicas.
- **Paralelismo determinista (`PERF-07`, `PERF-08`):** `--jobs auto|<N>` con equivalencia bit a bit `jobs=1 == jobs=N` (mismos `Fraction`, notas, etiquetas y `states_evaluated`); el camino multi-proceso todavía no supera a `jobs=1` en Windows (métricas declaradas en la fase).
- **Paridad IA (`Paso 6`):** CLI, contrato `lol-knowledge-contract/1`, MCP `lol_optimize` y [`lol-knowledge/ai-layer.md`](lol-knowledge/ai-layer.md) exponen los mismos seis parámetros nuevos.

## Novedades de la v1.3 respecto a la v1.2

La versión **v1.3 (`1.3.0`)** cierra la fase de fidelidad de combate y optimización de duelos ([`odd/tasks/v1-3-combat-fidelity.md`](odd/tasks/v1-3-combat-fidelity.md)), manteniendo **aritmética exacta `Fraction`**, `crit_mode="explicit"` por defecto en `rotation`/`duel` y **cero dependencias externas en runtime**:

- **Valor esperado de crítico (`--crit-mode expected`):** evalúa exactamente $(1 - p) \cdot D_{\text{no\_crit}} + p \cdot D_{\text{crit}}$ para ataques y habilidades con `can_crit=True`, aplicando reducciones anti-crítico (*Randuin* `3143`) y penetración condicionada (`Yasuo R`) solo sobre la porción crítica, reembolso esperado `1 + p` en *Yun Tal* (`3032`) e invariante determinista de Ashe. Es opt-in en `rotation`/`duel` y el **modo por defecto en `optimize`**.
- **Habilidades `on-hit`, *Hoja encantada*, crítico y canalizaciones (`MEC-24`, `MEC-25`, `MEC-18`):** esquema ampliado en `kit/model.py` y `kitgen.py` (`applies_on_hit`, `on_hit_effectiveness`, `triggers_spellblade`, `can_crit`, `crit_bonus_multiplier`, `casts_at_attack_speed`, `channel_duration`) con **22 campeones curados y recompilados desde `.bin` del cliente `16.23`** (`Zeri`, `Ezreal`, `Gangplank`, `Yasuo`, `Yone`, `Irelia`, `Garen`, `Samira`, `MissFortune`, `Fiora`, `Warwick`, `Smolder`, `Fizz`, `Ekko`, `Senna`, `Viego`, `Belveth`, `Katarina`, `MasterYi`, `Malzahar`, `Janna`, `Fiddlesticks`), más interrupción de canalizaciones ofensivas y defensivas por Hard CC / silencio en `duel`.
- **Mitigación, velocidad de ataque y aceleraciones (`MEC-10`, `MEC-11`, `MEC-22`, `MEC-29`, `OBJ-09`):** `--target-flat-reduction` y `--target-percent-reduction` en `ability`; `bonus_armor_penetration_percent` en `damage/` (`Yasuo R` `+60 %` pen. armadura adicional en críticos); suelo de VA `0,2`, reducciones multiplicativas y aura de *Corazón de hielo* (`3110`); y `summoner_spell_haste` / `item_haste` en todas las activas (*Zhonya*, *Randuin*, *QSS*, *Redención*, *Solari*, *Protoplasma*).
- **Objetos tácticos (`OBJ-02`, `OBJ-03`, `OBJ-04`, `OBJ-07`):** *Puñal de Statikk* (`3087`) evaluable con recarga opcional `--input energized_move_units_per_sec`, decaimiento lineal continuo de `4,5 s` del escudo de *Sterak* (`3053`) en `--timeline`, estasis de `2,5 s` de *Reloj de arena de Zhonya* (`3157`) en `survive` y `duel`, y bono de VM al impactar de *Fuerza de trinidad* (`3078`) en `--timeline`.
- **Optimización de duelos y rutas calientes (`PERF-05`, `PERF-06`):** caché invalidada de `DefenseState`, cortocircuito `O(1)` en `accrue_continuous`, sincronización perezosa en `_accrue_both`, comprobaciones rápidas de tipos concretos y constantes `Fraction` compartidas (`duel_1v1` warm en `9,85 ms` y `optimize_duel` `126` estados en `2,04 s`).

## Novedades de la v1.2 respecto a la v1.1

La versión **v1.2 (`1.2.0`)** cierra la fase de rendimiento del núcleo, caché en RAM y pruebas de mutación ([`odd/tasks/v1-2-engine-performance.md`](odd/tasks/v1-2-engine-performance.md)), conservando **equivalencia exacta** (`Fraction`, etiquetas, notas y rankings) y **cero dependencias externas en runtime**:

- **Memoización caliente en motor (`PERF-01`):** [`StatValue`](src/lol_knowledge/stats/sheet.py), `StatSheet.cached_sheet_stats()`, caché de hojas base, [`Part`](src/lol_knowledge/rotation/models.py) precalculado, evaluación perezosa en [`passives.py`](src/lol_knowledge/passives.py) y reutilización de hojas en momentos idénticos del cronograma (`rotation/session.py`, `rotation/timeline.py`), sin modificar la aritmética en `Fraction`.
- **I/O rápido y caché en memoria (`PERF-02`):** nuevo módulo [`src/lol_knowledge/cache.py`](src/lol_knowledge/cache.py) (`RepositoryCache`, `DEFAULT_CACHE`) indexado por ruta resuelta y firmas `(st_mtime_ns, st_size)` más vía rápida `load_model_data(..., validate=False)` en [`objects/catalog.py`](src/lol_knowledge/objects/catalog.py), integrados en cargadores, `loadout.py`, `contract.py` y `mcp_server.py`.
- **Compilación de fórmulas y podas exactas en `optimize` (`PERF-03`, `PERF-04`):** árbol compilado con `__slots__` y caché acotada en [`formula/core.py`](src/lol_knowledge/formula/core.py), deduplicación exacta de mejoras de Ornn y resolución directa de fuerza adaptable en [`optimizer/search.py`](src/lol_knowledge/optimizer/search.py), además de rutas rápidas en [`damage/mitigation.py`](src/lol_knowledge/damage/mitigation.py).
- **Pruebas de mutación deterministas (`QA-02`):** herramienta [`research/tools/mutation_check.py`](research/tools/mutation_check.py) con `ast` de la biblioteca estándar y procedimiento en [`odd/procedures/mutation-testing.md`](odd/procedures/mutation-testing.md), alcanzando `100 %` de mutantes no equivalentes cazados en `damage`, `survival`, `stats/sheet.py` y el muestreo `--ci-sample` (`24/24`).

## Novedades de la v1.1 respecto a la v1.0

La versión **v1.1 (`1.1.0`)** cierra la fase de modularización arquitectónica e higiene post-`v1.0` ([`odd/tasks/v1-1-engine-modularization.md`](odd/tasks/v1-1-engine-modularization.md)), manteniendo **equivalencia exacta** (`Fraction`, etiquetas, notas y rankings) con la `v1.0`:

- **Modularización del motor de rotaciones (`QA-03`):** el monolito `src/lol_knowledge/rotation.py` (`5.202` líneas) pasa a ser el paquete [`src/lol_knowledge/rotation/`](src/lol_knowledge/rotation/) (`models.py`, `effects.py`, `timeline.py`, `combat_steps.py`, `runner.py`, `session.py` y `__init__.py`), con todos los módulos por debajo de `1.203` líneas y compatibilidad total de la API pública.
- **Modularización del motor defensivo (`QA-03`):** el monolito `src/lol_knowledge/defense.py` (`4.095` líneas) pasa a ser el paquete [`src/lol_knowledge/defense/`](src/lol_knowledge/defense/) (`models.py`, `cc_negations.py`, `shields_heals.py`, `session.py` y `__init__.py`), con todos los módulos por debajo de `1.335` líneas y compatibilidad total de la API pública.
- **Ensamblaje unificado de escenarios ([`src/lol_knowledge/loadout.py`](src/lol_knowledge/loadout.py)):** extrae en un único módulo la construcción validada de `StatSheet` (objetos, legalidad, pasivas de hoja, runas/fragmentos, hechizos de invocador, elixir y mejora de Ornn) compartida por [`cli.py`](src/lol_knowledge/cli.py) y [`contract.py`](src/lol_knowledge/contract.py), evitando divergencias entre CLI, contrato JSON y MCP.
- **Habilidades de control de masas puro (`FIX-01`):** `rotation` y `duel` (incluido el bucle de prioridad) permiten lanzar habilidades aprendidas con `cc_effects` aunque no tengan `cases` de daño ni `active_effects` (como `Elise E`, `Renata R`, `Veigar E` y `Viktor W`), descontando coste oficial, aplicando enfriamiento en `--timeline`, cargando *Hoja encantada*, disparando pasivas `after_ability` y aplicando el bloqueo de CC en `duel`.
- **Arnés de equivalencia y línea base de rendimiento:** se incorporan [`tests/test_performance_equivalence.py`](tests/test_performance_equivalence.py) (instantáneas doradas exactas para proteger futuras optimizaciones) y [`research/tools/benchmark_engine.py`](research/tools/benchmark_engine.py) (medición `wall_ms`, `states` y `ms/state` en frío y caliente).
- **Higiene documental y hoja de ruta (`DOC-08`):** actualización de [`lol-knowledge/objects/README.md`](lol-knowledge/objects/README.md) (`catalog_version: 28`, 218 objetos), [`lol-knowledge/mechanics/passives.md`](lol-knowledge/mechanics/passives.md) (`CH-04`), enlaces internos hacia `rotation/` y `defense/`, y planificación `v1.1`–`v2.0` en [`odd/roadmap-v2.md`](odd/roadmap-v2.md).

## Requisitos

- Python 3.14
- Git

## Puesta en marcha

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m lol_knowledge version
```

## Validaciones

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m lol_knowledge validate
```

La suite incluye pruebas de integración que ejecutan `python -m lol_knowledge` en un subproceso. La CLI escribe siempre en UTF-8, aunque la consola use otra codificación (en Windows, cp1252 cuando la salida va a una tubería); hay pruebas que fuerzan cp1252 para comprobarlo. Requieren el paquete instalado en modo editable (`pip install -e .`); si falta esa instalación, fallan de forma visible y no se saltan en silencio.

El flujo de GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) ejecuta estas cuatro validaciones junto con `pytest research/tests -q` en Linux y Windows con Python 3.14.

## Estructura

| Ruta | Contenido |
|---|---|
| `lol-knowledge/` | Base de conocimiento: índices, campeones, objetos, reglas (`mechanics/`) y datos derivados del cliente (`derived/`) |
| `data/current/` | Snapshot oficial generado desde Data Dragon (no editar a mano) |
| `src/lol_knowledge/` | CLI, caché en RAM (`cache.py`), ensamblaje de escenario (`loadout.py`), hoja de estadísticas (`stats/`), kits (`kit/`), fórmulas (`formula/`), daño (`damage/`), objetos (`objects/`), rotaciones (`rotation/`), supervivencia (`defense/`), duelo 1v1 (`duel.py`), elixires/Ornn (`upgrades.py`), buffs neutrales (`map_buffs.py`), optimizador (`optimizer/`), contrato JSON (`contract.py`) y servidor MCP (`mcp_server.py`) |
| `research/` | Extractor de cálculos, auditoría y prototipos aislados |
| `tests/` | Pruebas sin acceso a red |
| `odd/tasks/` | Documentos de tarea por fase |
| `AGENTS.md` | Reglas persistentes del proyecto |

## Comandos disponibles

| Comando | Estado |
|---|---|
| `python -m lol_knowledge version` | Disponible |
| `python -m lol_knowledge update` | Disponible |
| `python -m lol_knowledge validate` | Disponible |
| `python -m lol_knowledge.objects` | Disponible (modelo de objetos) |
| `python -m lol_knowledge damage` | Disponible (mitigación de una instancia de daño) |
| `python -m lol_knowledge stats` | Disponible (hoja de estadísticas, vida efectiva, enfriamientos, reserva de recurso y costes oficiales) |
| `python -m lol_knowledge ability` | Disponible (daño de una habilidad contra un objetivo; campeones con kit) |
| `python -m lol_knowledge rotation` | Disponible (secuencia de ataques, habilidades y hechizos con tiempo, ventanas `--window`, recursos, supervivencia y efectos de objeto) |
| `python -m lol_knowledge survive` | Disponible (simulación defensiva inversa: daño recibido, escudos reactivos, reducción plana y tiempo hasta morir) |
| `python -m lol_knowledge duel` | Disponible (simulador determinista de duelo 1v1 acoplado con CC, tenacidad, purgas, defensivos, hechizos y estasis) |
| `python -m lol_knowledge optimize` | Disponible (optimizador determinista de builds legales con curva de compra `--purchase-curve`, `--gold-checkpoints`, rotación automática, `--ornn-upgrade`, umbral `--threshold`, curva `--optimize-curve`, maná `--min-cycles`, escenarios `--scenario` y fiabilidad `--miss-slots`) |
| `python -m lol_knowledge doctor` | Disponible (auditor de una build existente: *overkill*/déficit, penetración, maná/supervivencia y *1-swaps* exactos) |
| `python -m lol_knowledge contract` | Disponible (contrato JSON único `lol-knowledge-contract/1` para capa de IA) |
| `python -m lol_knowledge mcp` | Disponible (servidor MCP local JSON-RPC 2.0 sobre `stdio`) |

## Actualización de datos

Bajo demanda, sin tareas programadas:

```powershell
.\.venv\Scripts\python.exe -m lol_knowledge update
.\.venv\Scripts\python.exe -m lol_knowledge update --patch 16.23.1
```

El procedimiento completo para pasar a un parche nuevo (snapshot, datos del cliente, catálogo, kits y pruebas) está en [`odd/procedures/patch-update.md`](odd/procedures/patch-update.md), con el guion `research/tools/refresh_patch.py`.

Escribe `data/current/` con `manifest.json`, `champion-index.json`, `champions/<Id>.json` por campeón, `items.json` y `runes.json`. El manifiesto registra parche, locale, origen, fecha UTC y el `sha256` de cada archivo. Con el mismo parche ya aplicado informa «sin cambios» y no reescribe nada.

La descarga se valida antes de publicarse y se escribe primero en un directorio de staging; el snapshot anterior solo se sustituye cuando el nuevo está completo, y se restaura si el renombrado falla.

Códigos de salida: `0` éxito (con o sin cambios), `1` datos de origen inválidos, `2` problema de red, entorno o escritura. Sin claves de API y sin Riot API.

## Motor de daño

Calcula el daño de una instancia tras la resistencia del objetivo. Es independiente de los datos del juego: recibe números y aplica las reglas de [`lol-knowledge/mechanics/damage-mitigation.md`](lol-knowledge/mechanics/damage-mitigation.md); no sabe nada de campeones, objetos ni parches.

```powershell
# 450 de daño físico contra 100 de armadura, con 30 % de penetración y 18 de letalidad
.\.venv\Scripts\python.exe -m lol_knowledge damage --raw 450 --type physical `
  --resistance 100 --percent-penetration 0.3 --flat-penetration 18

# Varias fuentes: se repite la opción. Informe en JSON
.\.venv\Scripts\python.exe -m lol_knowledge damage --raw 300 --type magic --resistance 80 `
  --flat-reduction 15 --percent-penetration 0.4 --percent-penetration 0.1 --json

# Daño verdadero: no admite resistencia
.\.venv\Scripts\python.exe -m lol_knowledge damage --raw 275 --type true
```

- Los porcentajes se escriben como fracción (`0.3` = 30 %). Cada repetición de una opción es una fuente independiente.
- Orden aplicado: reducción plana → reducción porcentual → penetración porcentual → penetración plana. El informe muestra la resistencia tras cada paso.
- La aritmética es exacta (fracciones), sin redondeo; el JSON incluye además el resultado como fracción en `exact`. `--display-rounding game` (opcional, por defecto `exact`) redondea solo el texto al entero más cercano a partir de la medición `MEC-12`, sin tocar los valores exactos ([regla](lol-knowledge/mechanics/damage-mitigation.md)).
- Todo resultado es `Calculado` y declara sus supuestos.

Códigos de salida: `0` cálculo hecho, `2` entrada inválida o incoherente (por ejemplo, daño verdadero con resistencia, o un porcentaje fuera de 0–1).

## Hoja de estadísticas

Resuelve las estadísticas de un campeón a un nivel, con objetos del catálogo curado, y calcula métricas a partir de ellas: vida efectiva frente a cada tipo de daño y enfriamientos de Q, W, E y R tras la aceleración de habilidades.

```powershell
# Zaahen a nivel 11 con Gema avivadora y Botas blindadas
.\.venv\Scripts\python.exe -m lol_knowledge stats --champion Zaahen --level 11 --item 3067 --item 3047

# El DA queda bloqueado por un defecto de Data Dragon; se puede suponer el crecimiento
.\.venv\Scripts\python.exe -m lol_knowledge stats --champion Zaahen --level 11 `
  --assume attackdamageperlevel=4 --json
```

- **Cada estadística es una lista de aportes** (campeón, crecimiento por nivel, objetos, supuestos), cada uno con su fuente y su etiqueta. La etiqueta de un total es la más débil de sus aportes.
- **Registro compartido** (`src/lol_knowledge/stats/registry.py`): declara cada estadística, cómo se apilan sus fuentes y si tiene regla documentada. Hoy todas tienen regla; una estadística nueva sin regla se listaría con sus aportes, pero sin total. La velocidad de ataque se calcula como base + ratio del cliente × velocidad adicional (crecimiento y objetos), con tope de 3 ([regla](lol-knowledge/mechanics/attack-speed.md)). Robo de vida y omnivampirismo son fracciones que se suman entre sí ([regla](lol-knowledge/mechanics/life-steal-and-omnivamp.md)). La probabilidad de crítico se suma con tope de 100 % y conserva el exceso aparte ([regla](lol-knowledge/mechanics/critical-strike.md)). La tenacidad de los objetos se multiplica ([regla](lol-knowledge/mechanics/tenacity.md)). La regeneración va por cada 5 s: base del nivel × (1 + porcentajes) + aportes planos ([regla](lol-knowledge/mechanics/regeneration.md)); el `FlatHPRegenMod` de los objetos, que Data Dragon da por segundo, se multiplica por 5. La velocidad de movimiento es (base + planos) × (1 + porcentajes) con límites suaves por encima de 415 y 490 ([regla](lol-knowledge/mechanics/move-speed.md)).
- **Porcentajes:** el informe de texto muestra en porcentaje las estadísticas que son fracciones (`crit_chance: 25%`); el JSON conserva la fracción (`0.25`) y su valor exacto.
- **Defectos de datos** ([`lol-knowledge/data-issues.json`](lol-knowledge/data-issues.json)): un campo oficial que se sabe incorrecto no se usa. Se sustituye por el registro del cliente ([`lol-knowledge/derived/champion-records.json`](lol-knowledge/derived/champion-records.json)), `Derivado` si el parche coincide con el snapshot y `Pendiente de verificación` si no. Sin registro, la estadística queda bloqueada. `--assume` tiene prioridad y siempre es `Pendiente de verificación`.
- **Solo objetos curados:** Data Dragon no publica todas las estadísticas de los objetos (letalidad, aceleración, penetración van en la descripción), así que un objeto fuera del catálogo se rechaza.
- Reglas: [crecimiento](lol-knowledge/mechanics/stat-growth.md), [aceleración](lol-knowledge/mechanics/ability-haste.md), [vida efectiva](lol-knowledge/mechanics/effective-health.md), [defectos conocidos](lol-knowledge/mechanics/known-data-issues.md), [impacto crítico](lol-knowledge/mechanics/critical-strike.md).

Códigos de salida: `0` hoja calculada (aunque alguna estadística esté bloqueada; el informe lo dice), `2` petición inválida o datos ausentes.

## Legalidad de la build

`stats`, `ability`, `rotation`, `survive`, `duel` y `optimize` comprueban que los objetos del atacante y, si lo hay, del campeón objetivo quepan en un inventario: 6 huecos más el del abalorio, un objeto legendario de cada, un par de botas, los grupos exclusivos del cliente (Últimas palabras, Salvavidas, Lágrima, Hidras, Hoja encantada…), máximo 1 elixir activo (`--elixir`, 0 huecos) y máximo 1 objeto completado no-botas mejorado por Ornn (`--ornn-item` / `--ornn-upgrade`, `DEC-03`). Los límites salen del cliente ([`lol-knowledge/derived/item-groups.json`](lol-knowledge/derived/item-groups.json), `Derivado`) y la regla está en [`lol-knowledge/mechanics/build-legality.md`](lol-knowledge/mechanics/build-legality.md).

- Una build ilegal sale con código `2` y la lista de violaciones. `--allow-illegal-build` calcula igualmente y las escribe como aviso en la salida de errores.
- Las notas (un objeto sin `maxStack` en el bin, datos de otro parche, un objeto de campeón sin saber quién lo lleva) también van a la salida de errores.

## Runas y fragmentos

`stats`, `ability`, `rotation`, `survive`, `duel` y `optimize` aceptan una página completa: `--rune` seis veces (piedra angular, tres runas del árbol principal y dos del secundario) y `--shard` tres veces (ataque, flexible, defensa), además de `--target-rune` / `--target-shard` para el campeón objetivo o defensor. Los datos salen del cliente ([`lol-knowledge/derived/runes.json`](lol-knowledge/derived/runes.json), `Derivado`, comprobado contra Data Dragon) y la regla está en [`lol-knowledge/mechanics/runes.md`](lol-knowledge/mechanics/runes.md).

```powershell
# Ahri con Electrocutar / Brujería y dos fragmentos adaptables
.\.venv\Scripts\python.exe -m lol_knowledge stats --champion Ahri --level 11 --item 3089 `
  --rune 8112 --rune 8143 --rune 8137 --rune 8106 --rune 8226 --rune 8210 `
  --shard 5008 --shard 5008 --shard 5001
```

- La página debe ser legal (código 2 si no; `--allow-illegal-build` la calcula con aviso).
- **62 de 62 runas y 9 de 9 fragmentos modelados:** los fragmentos y runas menores de estadísticas se aplican en la hoja (la fuerza adaptable elige DA o PH según los objetos; en un empate decide el stat por defecto/más alto del campeón, `Derivado` y confirmado en partida el `2026-11-29`); las piedras angulares y runas menores de combate, supervivencia y recursos se evalúan en `rotation`, `survive` y `duel` (incluida *Inquebrantable* `8242` bajo CC en duelos); y las runas estrictamente de visión, oro, abalorios o utilidad fuera de combate se anotan sin debilitar el cálculo.

## Kits de campeón

Los **173 campeones** del snapshot `16.23.1` tienen kit calculable (`lol-knowledge/champions/<Id>/kit.json`, esquema `lol-champion-kit/1`). Cada kit describe el daño de cada habilidad como *casos* alternativos con *partes* de daño (fórmula, tipo, etiqueta y fuente), estadísticas pasivas, efectos activos defensivos/esteroides (`active_effects`) y controles de masas (`cc_effects`). Las fórmulas usan el evaluador compartido con `by_rank` (valor por rango), `by_level` e `input` (dato del escenario, nunca 0 por defecto salvo que el campo declare `default: 0`).

```python
from lol_knowledge.kit import ability_damage, load_kit, passive_contributions

kit = load_kit(root, "Zaahen")
extras = passive_contributions(kit, {"R": 3})  # penetración de la R en la hoja
sheet = build_stat_sheet(..., extras=extras)
parts = ability_damage(kit, "E", 5, sheet, case="edge", target={"max_health": 2500})
```

- El borrador de la especificación se genera automáticamente con `python -m binmodel.specdraft` (detecta tipos de daño dobles, reactivaciones, escalados sin `mStat`, curaciones y costes de vida) y se compila con `python -m binmodel.kitgen` desde los árboles del bin y el marcado de los tooltips; la estructura final de casos se cura en `research/kits/<Id>.spec.json`.
- Las pasivas de campeón (`abilities.P.passive_effects` en `kit.json`) se aplican automáticamente en `stats`, `ability` y `rotation` ([regla](lol-knowledge/mechanics/passives.md)): por ejemplo, Determinación de Zaahen (`--input determination_stacks` en hoja o acumulación paso a paso en rotación) y Robo de esencias de Ahri.
- `validate` comprueba el esquema, el campeón y que el número de rangos coincida con Data Dragon.
- Hay **173 kits publicados** (100 % del plantel del snapshot `16.23.1`, completados en `CH-01` y `CH-04` con `EffectValue`, tramos `level1=0`, escalados por maná/crítico/letalidad/velocidad de movimiento/velocidad de ataque, acumuladores `--input` con `default: 0`, casos multiforma y las reglas especiales de hoja y rotación de Bel'Veth, Zeri, Jhin, Graves, Sion, Ashe y Cassiopeia).

## Daño de una habilidad contra un objetivo

`ability` resuelve la hoja del atacante (nivel, objetos y estadísticas pasivas de las habilidades aprendidas), evalúa la habilidad con el kit del campeón y mitiga cada parte del daño con la resistencia que le corresponde y las penetraciones del atacante.

```powershell
# R de Zaahen rango 3 contra un objetivo con 150 de armadura y 50 de RM
.\.venv\Scripts\python.exe -m lol_knowledge ability --champion Zaahen --level 16 `
  --ability R --rank 3 --item 3036 --target-armor 150 --target-mr 50

# Borde de la E contra Ahri nivel 16 con Botas blindadas; la R aprendida aporta su penetración
.\.venv\Scripts\python.exe -m lol_knowledge ability --champion Zaahen --level 16 `
  --ability E --rank 5 --case edge --learned R=3 --item 3036 `
  --target-champion Ahri --target-level 16 --target-item 3047 --json
```

- **Objetivo:** a mano (`--target-armor`, `--target-mr` y, si una fórmula lo pide, `--target-max-health`) o como campeón (`--target-champion`, `--target-level`, `--target-item`), resuelto con la misma hoja de estadísticas. No se pueden mezclar.
- **Penetración:** el daño físico usa la penetración de armadura y la letalidad del atacante; el mágico, la penetración mágica porcentual y plana; el verdadero no se mitiga.
- **Pasivas de habilidad:** `--learned SLOT=RANK` declara otras habilidades aprendidas (la R de Zaahen da penetración aunque se lance la E). La habilidad lanzada cuenta como aprendida a su rango.
- **Casos:** sin `--case` se muestran todos (por ejemplo, tajo y borde de la E); el total es por caso.
- La etiqueta final es la más débil de las entradas; el informe lista lo que el kit no modela.

Códigos de salida: `0` cálculo hecho, `2` petición inválida, dato ausente o campeón sin kit.

## Rotaciones

`rotation` evalúa pasos en orden contra un objetivo: ataques básicos (`attack`, `attack:crit`) con el daño al impactar de los objetos del atacante, y casos de habilidad (`Q`, `E.edge`…). Cada parte se mitiga y después se multiplica por los aumentos de daño del atacante (Verdugo de gigantes) y las reducciones de los objetos del objetivo (Placas, Adaptabilidad). La vida actual del objetivo baja paso a paso, así que Filo de la niebla lee la vida que dejaron los pasos anteriores.

```powershell
# Zaahen nivel 16 con Hoja del rey arruinado, lord Dominik y Filo infinito contra Ahri
.\.venv\Scripts\python.exe -m lol_knowledge rotation --champion Zaahen --level 16 `
  --learned Q=5 --learned W=3 --learned E=5 --learned R=3 `
  --item 3153 --item 3036 --item 3031 --attacker-range melee `
  --steps "attack, Q.first_hit, attack:crit, E.edge, R" `
  --target-champion Ahri --target-level 16 --target-item 3047 --target-item 3143
```

- **Pasos:** `attack`, `attack:crit`, `attack:nospellblade` (también `attack:crit:nospellblade`), `SLOT`, `SLOT.caso` o `SLOT.caso@<N>` (número de objetivos para ese paso), separados por comas o espacios. Con `--target-count <N>`, cada caso de habilidad golpea hasta `max_targets` objetivos (o todos los `N` si declara `aoe: true` sin tope, con `secondary_damage_ratio` sobre los `targets_hit - 1` secundarios), mientras la vida, el escudo y las ejecuciones siguen el daño recibido por el objetivo principal (`primary_total`). Con un objeto de Hoja encantada, el primer ataque tras una habilidad se potencia solo ([regla](lol-knowledge/mechanics/spellblade.md)); `nospellblade` lo evita.
- **Línea de tiempo (`--timeline`):** cada paso recibe un momento; los ataques se separan por 1 / velocidad de ataque, las habilidades son instantáneas, lanzar una en enfriamiento es un error y `wait:<segundos>` avanza el reloj. Las quemaduras hacen su daño a lo largo del tiempo y se reinician al volver a aplicarlas; los efectos con duración (marca de Tonada sanguina, letalidad de la Ciclovoltaica, Fuego negro, reducción de resistencia mágica de Malignidad) solo se aplican aquí, igual que la Ráfaga de Yun Tal, la caducidad de las acumulaciones de Kraken y Rompecascos y la ventana de 10 s de Hoja encantada. El informe añade la duración y el daño por segundo ([regla](lol-knowledge/mechanics/timeline.md)). Una habilidad con varios casos exige elegir uno, y su rango sale de `--learned`.
- **Acumulaciones de combate:** las temporales (Guinsoo, El final, Liandry, Disfraz encantado) empiezan en 0 y se calculan paso a paso; con `--timeline` caducan y crecen por segundos. Solo las permanentes (crítico de Yun Tal) se toman al máximo ([regla](lol-knowledge/mechanics/combat-stacks.md)).
- **Crítico:** multiplicador base del registro del cliente (`critdamagemultiplier`, 2,0 desde el parche 26.1) más el daño crítico adicional de los objetos. Por defecto en `rotation` y `duel` el modo es `explicit` (cada paso dice si critica); con `--crit-mode expected` (por defecto en `optimize`), el motor calcula exactamente el valor esperado $(1 - p) \cdot D_{\text{no\_crit}} + p \cdot D_{\text{crit}}$ para ataques y habilidades con `can_crit=True`.
- **Datos que no se adivinan:** cuerpo a cuerpo o a distancia (`--attacker-range`, lo pide Filo de la niebla), el tipo de un objetivo manual (`--target-kind`) y su vida adicional (`--target-bonus-health`, lo pide Verdugo de gigantes). La rotación exige la vida del objetivo.
- **Lo no aplicado se lista:** cualquier efecto `excluded` o `partially_evaluable` de un objeto o mecánica no modelada del kit se reporta explícitamente; si puede afectar al daño, el resultado queda marcado como `Pendiente de verificación`.
- **Curación:** con robo de vida u omnivampirismo, cada parte informa la curación que da su daño final (`heal:`), y cada paso y el total la suman (`step heal`, `total heal`; en JSON, `healing` con su etiqueta). El robo de vida cura con los ataques y con el daño al impactar que el catálogo declara (`applies_life_steal`); el omnivampirismo, con todo. Es la curación que genera el daño: no se limita a la vida que le falta al atacante. Una habilidad con omnivampirismo pide `--target-kind`.
- **Recursos y costes:** cada habilidad descuenta su coste oficial de Data Dragon (maná o energía) o el declarado en `kit.json` (incluido coste de vida con suelo en 1 de vida); las reactivaciones no vuelven a pagar coste. Lanzar sin recurso suficiente es un error (`--allow-insufficient-resource` calcula con tope en 0 y etiqueta `Pendiente de verificación`). La reserva inicial se ajusta con `--attacker-resource` o `--input attacker_resource_percent`; en `--timeline` se acumula la regeneración pasiva y los tics de 5 s de Banda de maná, y en cualquier rotación se aplican Segador de esencia (`3508`) y Claridad mental (`8009`) ([regla](lol-knowledge/mechanics/resources.md)).
- **Elixires y mejoras de Ornn (`OBJ-12`):** `stats`, `ability`, `rotation`, `survive` y `duel` aceptan `--elixir <2138|2139|2140>` (0 huecos, máximo 1) y `--ornn-item <id>` (mejora exacta de obra maestra de `1000 g` sobre un único objeto completado no-botas, `OrnnP.DataValues` `16.23`). En `optimize`, `--ornn-upgrade` selecciona automáticamente el único objeto de cada build cuya mejora maximiza el objetivo.
- **Ventanas de tiempo (`--window`):** en `rotation --timeline`, `--window <segundos>` (repetible) informa el daño exacto acumulado (`primary`/`secondary`), DPS, curación y vida restante en `[0, W]` s, prorrateando quemaduras continuas.
- **Duelo 1v1 (`duel`) y optimizador (`optimize`):** `duel` ejecuta un combate 1v1 acoplado sobre reloj exacto `Fraction` con bloqueos de CC, tenacidad (suelo `0,3 s`), purgas, inmunidades, defensivos y estasis ([`duel.md`](lol-knowledge/mechanics/duel.md)); `optimize` busca builds legales deterministas por daño, DPS, vida efectiva, supervivencia, curación o duelo 1v1, con rotación automática si se omite `--steps`, curva de compra paso a paso (`--purchase-curve`) y puntos de control de oro (`--gold-checkpoints`) ([`engine-v1.md`](odd/tasks/engine-v1.md)).
- Reglas: [ataques y daño al impactar](lol-knowledge/mechanics/basic-attacks-and-on-hit.md), [impacto crítico](lol-knowledge/mechanics/critical-strike.md), [modificadores de daño](lol-knowledge/mechanics/damage-modifiers.md), [robo de vida y omnivampirismo](lol-knowledge/mechanics/life-steal-and-omnivamp.md), [supervivencia](lol-knowledge/mechanics/survival.md), [recursos y costes](lol-knowledge/mechanics/resources.md), [duelo 1v1](lol-knowledge/mechanics/duel.md).

Códigos de salida: `0` cálculo hecho, `2` petición inválida, dato ausente o campeón sin kit.

## Supervivencia (`survive`)

`survive` realiza simulaciones defensivas inversas contra golpes manuales (`--incoming`) o contra una rotación enemiga (`--enemy-champion` + `--steps`), calculando supervivencia, paso letal, `time_to_die`, `damage_taken_per_second`, habilidades defensivas activas (`--defender-cast`), escudos reactivos (Sterak, Fauces, Rookern), reducción plana posmitigación (`8473` Revestimiento de huesos) y reflejo de *Malla de espinas* (`3075`) ([regla](lol-knowledge/mechanics/survival.md)).

```powershell
# Darius nivel 11 con Calibrador de Sterak frente a una rotación de Ahri
.\.venv\Scripts\python.exe -m lol_knowledge survive --champion Darius --level 11 `
  --item 3053 --enemy-champion Ahri --enemy-level 11 --enemy-item 3089 `
  --enemy-learned Q=5 --enemy-learned W=3 --enemy-learned E=1 --enemy-learned R=2 `
  --steps "E, Q.both, W, R.dash" --timeline
```

## Simulador de duelo 1v1 (`duel`)

`duel` ejecuta un combate 1v1 acoplado y determinista sobre reloj exacto `Fraction`, reutilizando `rotation/` y `defense/` sin doble conteo ([regla](lol-knowledge/mechanics/duel.md)). Modela ataques, habilidades ofensivas y defensivas (`135/173` campeones), bloqueos por control de masas (`112/173` campeones, `154` `cc_effects`), tenacidad con suelo de `0,3 s` (`airborne`/`suppression` inmunes), purgas (*Limpiar*, QSS, campeones), inmunidades a CC, escudo de hechizos, hechizos de invocador, quemaduras, reflejo de *Malla de espinas* y estasis de *Ángel de la guarda*. También permite lanzar habilidades de CC puro sin daño ni `active_effects` (p. ej. `Veigar E`, `Elise E`, `Viktor W`, `Renata R`).

```powershell
# Duelo 1v1 Darius vs Garen a nivel 11
.\.venv\Scripts\python.exe -m lol_knowledge duel `
  --a-champion Darius --a-level 11 --a-item 3078 --a-range melee `
  --a-learned Q=5 --a-learned W=1 --a-learned E=3 --a-learned R=2 --a-steps "attack, W, Q.blade, R.base" `
  --b-champion Garen --b-level 11 --b-item 3078 --b-range melee `
  --b-learned Q=5 --b-learned W=1 --b-learned E=3 --b-learned R=2 --b-steps "Q, E.tick, R"
```

## Optimizador de builds (`optimize`)

`optimize` busca builds legales deterministas (relevancia marginal + *beam search* + refinamiento *1-swap*) separando estrictamente `verified_builds` (`Oficial`/`Derivado`) de `pending_builds` (`Pendiente de verificación`). Admite los objetivos medibles de `OBJECTIVES` (`rotation_damage`, `dps`, `effective_health_physical`, `effective_health_magic`, `effective_health_mixed`, `time_to_die`, `healing`, `duel`, `move_speed`, `ability_haste` y `shield_and_heal_output`), rotación automática si se omite `--steps` (`OPT-05`), curva de compra paso a paso (`--purchase-curve`), puntos de control de oro (`--gold-checkpoints`), elixires (`--elixir`) y selección automática del mejor objeto para la mejora de obra maestra de Ornn (`--ornn-upgrade`, `DEC-03`) ([`engine-v1.md`](odd/tasks/engine-v1.md)).

Desde `1.5.0` añade los modos analíticos de `INT-01..05`:

- `--threshold <oneshot|reset_kill|survive_burst|frontline_hold>` con `--threshold-target-hp`, `--threshold-margin`, `--threshold-max-duration`, `--threshold-min-hp`, `--threshold-min-survival`, `--threshold-secondary` y `--threshold-cc KIND:SECONDS`. El informe incluye `threshold_met` y el *overkill* o déficit exacto.
- `--optimize-curve` (con `--curve-weights W1,W2,...`) ordena las builds devueltas por la curva de poder exacta y publica `curve_metrics` y `back_smoothness`.
- `--min-cycles N` exige autonomía exacta de maná; los campeones sin maná se reportan con `mana_applicable: false` y no se penalizan.
- `--scenario <ahead|even|behind>` (requiere `--budget`) publica `game_state` con las tres ramas y su diferencia de objetos.
- `--miss-slots Q[,E]` y `--skillshot-reliability <probabilidad>` publican `reliability` con la caída porcentual exacta.

```powershell
# Mejor build de 3 objetos para Ahri con curva de compra, checkpoints de oro y mejora de Ornn
.\.venv\Scripts\python.exe -m lol_knowledge optimize --champion Ahri --level 11 `
  --objective rotation_damage --slots 3 --attacker-range ranged `
  --learned Q=5 --learned W=3 --learned E=1 --learned R=2 `
  --target-armor 60 --target-mr 45 --target-max-health 1800 --target-kind champion `
  --ornn-upgrade --purchase-curve --gold-checkpoints 3500,7000

# Patrón Darius: matar dentro de una ventana con CC enemigo y no comprar overkill
.\.venv\Scripts\python.exe -m lol_knowledge optimize --champion Darius --level 16 `
  --objective rotation_damage --slots 4 --timeline `
  --learned Q=5 --learned W=5 --learned E=5 --learned R=3 `
  --target-champion Ahri --target-level 14 `
  --threshold reset_kill --threshold-target-hp 1800 --threshold-max-duration 8 `
  --threshold-cc stun:1.5
```

## Doctor de builds (`doctor`)

`doctor` audita una build que ya existe en vez de buscar otra: compara el daño de la rotación con la vida del objetivo o con el umbral declarado, decide si la penetración porcentual supera a la plana con las resistencias reales, invoca la autonomía de maná y la vida efectiva, y devuelve los **3 mejores cambios de un solo objeto** con `delta_score` exacto. Los swaps pendientes (`Pendiente de verificación`) nunca se ordenan por encima de los verificados y una build ilegal se reporta como tal, sin repararla.

```powershell
.\.venv\Scripts\python.exe -m lol_knowledge doctor --champion Jinx --level 16 `
  --items 3031,3072,6670 --target-armor 100 --target-mr 100 --target-max-health 2500
```

## Buffs neutrales de la Grieta (`--buff`)

Los seis subcomandos de cálculo (`stats`, `ability`, `rotation`, `survive`, `duel` y `optimize`) aceptan `--buff <id>[=<stacks>]` repetible: `infernal`, `mountain`, `ocean`, `cloud`, `hextech`, `chemtech` (`0..4` stacks), sus almas, `elder`, `baron`, `blue_buff` y `red_buff` (`0..1`). En `duel` la declaración es de equipo y se comparte entre ambos luchadores. El JSON añade `buffs` y el `stderr` explica la declaración ([regla](lol-knowledge/mechanics/map-buffs.md)).

**Limitación:** los amplificadores del parche 16.23 no están confirmados en el repositorio. El buff se valida y se reporta con `label: "Pendiente de verificación"`, `applied: false` y `effect_status: "not_applied"`; no se aplica ningún bonus.

```powershell
# Declarar dos acumulaciones infernales y la mejora azul sin inventar el bonus
.\.venv\Scripts\python.exe -m lol_knowledge stats --champion Senna --level 11 `
  --buff infernal=2 --buff blue_buff
```

## Contrato JSON y servidor MCP local (`contract` / `mcp`)

Para conectar asistentes de IA sin cálculo mental, el proyecto expone un contrato JSON único versionado (`lol-knowledge-contract/1` vía `python -m lol_knowledge contract`) y un servidor **MCP local JSON-RPC 2.0 sobre `stdio`** sin dependencias externas (`python -m lol_knowledge mcp`) con 8 herramientas (`lol_lookup`, `lol_stats`, `lol_ability`, `lol_rotation`, `lol_survive`, `lol_duel`, `lol_optimize`, `lol_doctor`), 2 prompts y 2 recursos ([`lol-knowledge/ai-layer.md`](lol-knowledge/ai-layer.md)).

```json
{
  "mcpServers": {
    "lol-knowledge": {
      "command": "C:\\Users\\Yisus\\Documents\\LoL-Knowledge\\.venv\\Scripts\\python.exe",
      "args": ["-m", "lol_knowledge", "mcp", "--root", "C:\\Users\\Yisus\\Documents\\LoL-Knowledge"]
    }
  }
}
```

## Validación de integridad

```powershell
.\.venv\Scripts\python.exe -m lol_knowledge validate
```

Comprueba el snapshot y la estructura de la base de conocimiento:

- Forma del manifiesto, parche y fecha UTC válidos.
- Cada archivo listado existe, con el tamaño y el `sha256` registrados; ningún archivo sobrante.
- Índice de campeones coherente con los archivos: ids únicos y válidos, sin huérfanos, 4 habilidades y estadísticas numéricas.
- Objetos y runas con la forma esperada.
- Enlaces Markdown existentes y dentro del repositorio; directorios de campeón que correspondan a un id publicado.
- Referencias `data:item:<id>`, `data:rune:<id>` y `data:champion:<Id>` que existan en el snapshot.
- Catálogo de objetos: esquema y parche, ids y estadísticas canónicas, citas literales de la descripción, fórmulas, estados de modelo, procedencia y referencias de receta.
- Registro de defectos de datos (`lol-knowledge/data-issues.json`): esquema, campos de Data Dragon conocidos, ids de campeón y documentación existente.
- Registros derivados del cliente (`lol-knowledge/derived/champion-records.json`): esquema, etiqueta, versiones coherentes, campos conocidos con valores no negativos e ids de campeón del snapshot.
- Kits de campeón (`lol-knowledge/champions/<Id>/kit.json`): esquema, fórmulas, campeón del directorio y rangos máximos frente a Data Dragon.
- Runas del cliente (`lol-knowledge/derived/runes.json`): esquema, parche, referencias entre árboles, filas y runas, y árboles, filas e ids iguales a los de Data Dragon.
- Grupos de objetos del cliente (`lol-knowledge/derived/item-groups.json`): esquema, enlaces a grupos existentes, parche igual al del snapshot y cobertura de los objetos del catálogo.

Códigos de salida: `0` todo coherente, `1` violaciones (se listan con archivo y motivo), `2` problema de entorno. Si `lol-knowledge/` aún no existe, las comprobaciones de enlaces y referencias se informan como omitidas, no como superadas.

Los checksums dependen de los bytes exactos: `.gitattributes` fija `eol=lf` para que cualquier checkout use LF.

## Aviso legal

Este proyecto es una base de conocimiento no comercial. Incluye datos oficiales de Data Dragon y valores derivados de los datos del cliente, marcados `Derivado`: los de Zaahen, de los archivos del cliente 16.20 publicados por CommunityDragon; los de Ahri, los 171 kits de las oleadas 1 a 4 (`CH-01`), los registros de estadísticas de los 173 campeones ([`champion-records.json`](lol-knowledge/derived/champion-records.json)) y los efectos de los objetos ([`item-effects.json`](lol-knowledge/derived/item-effects.json)), del cliente instalado (16.22 para Ahri, 16.23 para las oleadas 1–4, los registros y los objetos), leído con `research/binmodel`. No se redistribuyen archivos originales del cliente.

> LoL-Knowledge isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot Games, Inc.

Condiciones de uso y cuestiones pendientes: [`research/evidence/usage-conditions.md`](research/evidence/usage-conditions.md).

## Limitaciones conocidas

- No hay integración con la Riot API ni claves de API.
- No hay estadísticas comunitarias (tasa de victorias, builds populares); están excluidas bajo cualquier condición (DEC-05). Los valores derivados del cliente se marcan `Derivado` y llevan atribución.
- Data Dragon (16.20.1, 16.22.1 y 16.23.1) publica `attackdamageperlevel = 0` para todos los campeones. Se sustituye por el crecimiento del cliente 16.23, `Derivado` porque cliente y snapshot coinciden. Senna no tiene el campo en el bin y su crecimiento nativo de DA por nivel es `0` (`Derivado`, corroborado por *Absolución*): su DA queda desbloqueado a todos los niveles con `mist_stacks=0` por defecto y las almas se declaran con `--input mist_stacks=<N>`.
- La hoja de estadísticas (`stats`) aplica los fragmentos, las runas menores de estadísticas, las pasivas de campeón de tipo estadística/acumulación (`--input`), los elixires (`--elixir`), la mejora de Ornn (`--ornn-item`) y los efectos de objeto permanentes (`always`) o con acumulaciones permanentes al máximo; las piedras angulares y efectos de combate se evalúan en `rotation`, `survive` y `duel`. Antes de calcular comprueba la legalidad de la build (ver «Legalidad de la build»).
- `ability` calcula un lanzamiento sin efectos de objeto ni tiempo; para críticos, efectos de objeto, costes, recursos, escudos, curación, ventanas `--window` y tiempo está `rotation`, y para combates acoplados con CC, tenacidad, purgas y defensivos está `duel`. No hay tiempos de lanzamiento, animaciones, geometría espacial ni viaje de proyectiles. Los 173 campeones tienen kit calculable (`CH-01` completo); sus huecos declarados figuran en cada `not_modelled`.
- El núcleo `damage` trata una instancia aislada (incluida penetración de armadura adicional `bonus_percent_penetration`); `rotation`, `survive` y `duel` añaden críticos, escudos, reducciones planas y modificadores porcentuales de daño. No se modela el redondeo visual del juego.
- Data Dragon no publica valores numéricos de las habilidades de Zaahen; los valores derivados están documentados y las discrepancias abiertas siguen como pendientes.
- El modelo de objetos cubre los **218 objetos comprables de la Grieta** con revisión completa (`effect_review: complete`), además de los 3 elixires y la mejora de obra maestra de Ornn. Las cifras que Data Dragon no publica solo se incorporan con una fuente citada: la wiki (`secondary`) y, cuando coinciden, los datos del cliente 16.23 (`corroborated`). Lo no verificado se marca como desconocido o parcial, no se inventa.
- Los amplificadores numéricos de dragones elementales, almas, Anciano, Barón y mejoras azul/roja no están confirmados en el repositorio: `--buff` y `buffs` validan, declaran y reportan el buff con `applied: false`, pero no lo aplican. Los `56` campeones sin maná reportan `mana`/`mana_regen` como `blocked` (`only mana is modelled`); no es una estadística de combate.
- **Mecánicas aún sin medición en partida (`v1.7.0`):** la curación con *overkill* (`MEC-15`), la suma de robo de vida + omnivampirismo en la misma parte (`MEC-16`), el recálculo del temporizador de ataque a mitad de animación (`MEC-19`), el bono del impacto que activa un efecto temporal (`MEC-20`) y la renovación de *Verdugo de krakens* (`OBJ-11a`) siguen `Pendiente de verificación` en el motor. `MEC-14` solo está `observed_partial`. La lista y el valor exacto de cada una están en [`tests/fixtures/in_game_measurements.json`](tests/fixtures/in_game_measurements.json).
- **Rendimiento de cierre (`v1.7.0`):** las consultas individuales en caliente quedan en `stats` `1,02 ms`, `rotation` `1,64 ms` y `duel` `13,07 ms`; `optimize` con `slots=1` tarda `44,3 ms` y `doctor` con `3` objetos `1,16 s`. El objetivo de `< 1 s` para una búsqueda completa de `6` huecos **no se cumple**: `1,35 s` con `move_speed` y presupuesto por defecto, y `3,63 s` con `rotation_damage`. Se declara como limitación real, no como validación superada.

## Flujo de trabajo

Las reglas de ramas, commits, pruebas y etiquetado de fuentes están en [`AGENTS.md`](AGENTS.md).

La hoja de ruta de `v1.1` a `v2.0` está en [`odd/roadmap-v2.md`](odd/roadmap-v2.md) (histórico hasta `v1.0` en [`odd/roadmap.md`](odd/roadmap.md)).
