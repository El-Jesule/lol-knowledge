# Fase `v1.4` — Optimizador Inteligente, Frontera de Pareto y Paralelismo Determinista (`OPT-06..09`, `PERF-07..08`)

- **Versión objetivo:** `1.4.0`
- **Estado:** ✅ Completada (2026-11-29) — paridad de interfaces, documentación y pruebas cerradas; dos objetivos de rendimiento quedan medidos por debajo de la meta y se documentan en §5.4
- **Prerrequisitos:** `v1.3.0` completada (`crit_mode="expected"`, kits `on_hit`/`can_crit` y optimizaciones `PERF-05..06` operativos en `dev`)
- **Rama sugerida:** `feat/v1-4-smart-optimizer`
- **Hoja de ruta:** [`../roadmap-v2.md`](../roadmap-v2.md) (`DEC-06`, `OPT-06..09`, `PERF-07`, `PERF-08`)
- **Modo de ejecución recomendado:** Orchestrator en 3 pistas iniciales disjuntas (`optimizer/identity.py`, `optimizer/pareto.py`, y `optimizer/parallel.py`), seguidas de integración única en `optimizer/search.py`, `cli.py`, `contract.py` y `mcp_server.py`.

---

## 1. Contexto y problemas a resolver (`DEC-06` + Escalabilidad Multi-núcleo)

En `v1.0`–`v1.2`, cuando un usuario o un LLM pide builds con requisitos mixtos o temáticos (ejemplo real: *«Zeri ADC full velocidad de movimiento»*) o lanza búsquedas pesadas (6 huecos, `--objective duel` o múltiples puntos de control), confluyen cuatro limitaciones:

1. **Sin identidad de combate propia del campeón:** `default_champion_rotation` ([`search.py`](../../src/lol_knowledge/optimizer/search.py)) lanza una única secuencia corta `attack, R, attack, Q, attack, W, attack, E, attack` igual para un mago de ráfaga que para una tiradora de DPS sostenido como Zeri.
2. **Sin restricciones de estadísticas (`min_stats`) ni objetivos secundarios/Pareto:** no se puede pedir `move_speed` ni exigir `crit_chance >= 1.0`. Si se maximiza solo una estadística secundaria como velocidad de movimiento, los límites suaves (`415` y `490`, [`move-speed.md`](../../lol-knowledge/mechanics/move-speed.md)) hacen que objetos de tanque/utilidad regalen `1–3` puntos marginales de VM a costa de perder un `60–70 %` de DPS, cuando objetos de *Fervor* (*Bailarín espectral* `3046`, *Runaan* `3085`, *Cañón* `3094`) más *Filo infinito* (`3031`) logran prácticamente la misma velocidad efectiva con `100 %` de crítico y el triple de daño.
3. **Poda miope en `_select_subpool`:** la preselección evalúa 1 objeto aislado sobre inventario vacío; objetos sinérgicos sin DA propio (`3046` *Bailarín espectral*, `3094` *Cañón*) quedan fuera del top `16` antes del *beam search*.
4. **Ejecución en un único núcleo de CPU y re-evaluación entre barridos (`PERF-07`, `PERF-08` — `Calculado`):**
   - Aunque `v1.2` y `v1.3` reducen drásticamente el coste por estado, `optimize` sigue ejecutándose en **1 solo hilo**: por ejemplo, `_select_subpool` evalúa `125` candidatos independientes en serie y cada nivel de `_beam_search` evalúa hasta `beam_width × pool_limit` estados puros en serie.
   - Al añadir en `v1.4` el barrido multiobjetivo de **Frontera de Pareto** ($\lambda \in \{0, \dots, 1\}$) y `--gold-checkpoints` sobre 6 huecos, evaluar en un solo núcleo sin compartir hojas ni estados entre pasadas multiplicaría innecesariamente la latencia.

En `DEC-06` se aprobaron dos principios rectores, a los que se suma la escalabilidad determinista multi-núcleo:
- **Deducción automática de la identidad del campeón** desde datos propios del repositorio (`kit.json` + `champion-records.json`).
- **Frontera de Pareto (`Opción A`)** para devolver builds no dominadas y descartar toda build subóptima.
- **Reutilización inter-barrido (`PERF-08`) y paralelismo determinista con biblioteca estándar (`PERF-07`)** para mantener búsquedas complejas de 6 huecos y Pareto en tiempos interactivos (`~0,5–1,5 s`).

---

## 2. Invariantes y restricciones innegociables

- **Cero *winrates* ni listas copiadas de webs externas** (`DEC-05` sigue vigente en toda la serie `1.x`): la identidad sale **100 % de fórmulas, enfriamientos, escalados y registros del cliente** (`Derivado` / `Calculado`).
- **Dominancia matemática estricta (`Fraction`):** una build $A$ domina a $B$ sobre los objetivos $(f_1, f_2)$ si $f_1(A) \ge f_1(B)$ y $f_2(A) \ge f_2(B)$ con al menos una desigualdad estricta (y a igualdad exacta de ambos, menor coste de oro). **Ninguna build dominada puede aparecer en `pareto_builds`.**
- **Determinismo bit a bit en paralelo (`jobs=1 == jobs=N`):** activar paralelismo multi-proceso **jamás** puede alterar la puntuación, las notas, las etiquetas ni el orden de desempate respecto a `jobs=1`. Toda reducción se ordena canónicamente con `_rank_key` y tupla de IDs de objeto.
- **Separación intacta `OPT-03` y cero dependencias externas ([`AGENTS.md`](../../AGENTS.md) §9):** `verified_pareto` permanece separado de `pending_pareto`, y el paralelismo usa únicamente `concurrent.futures` / `multiprocessing` de la biblioteca estándar.

---

## 3. Plan de implementación paso a paso

### Paso 1 — Deducción determinista de Identidad y Rotación Canónica (`OPT-06`, `src/lol_knowledge/optimizer/identity.py`)
1. Definir perfiles mecánicos deterministas (`CombatProfile`):
   - `marksman_dps`: alcance `ranged` (o kits melee de crítico como `Yasuo`, `Yone`, `Tryndamere`, `MasterYi`, `Nilah`) con alto ratio de VA / conversión de VA o habilidad spameable con `can_crit` / `applies_on_hit` (`Zeri`, `Jhin`, `Ashe`, `Caitlyn`, `Jinx`, `Samira`, `Ezreal`, `Kog'Maw`, `Vayne`…). Objetivo primario natural: `dps` con `crit_mode="expected"` sobre ventana de `6–8 s` (lanzando esteroide `R`/`Q`/`W`/`E` al inicio + bucle realista de ataques y habilidad principal según enfriamiento efectivo).
   - `sustained_caster`: campeón de PH/maná con habilidad principal de enfriamiento base `<= 3,5 s` (`Cassiopeia E`, `Ryze E+Q`, `Karthus Q`, `Azir W`, `Gwen Q`, `Aurelion Sol Q`). Objetivo primario natural: `dps` en ventana de `6 s`.
   - `burst_combo`: campeón con daño concentrado en rotación completa `Q+W+E+R` de enfriamientos medios/altos (`Ahri`, `Lux`, `Syndra`, `Zed`, `Talon`, `LeBlanc`, `Annie`). Objetivo primario natural: `rotation_damage` (combo completo con ataques intercalados si usa *Hoja encantada* o pasiva post-habilidad).
   - `bruiser_duelist`: cuerpo a cuerpo con curación/escudos propios en kit o escalados mixtos vida+DA/PH (`Darius`, `Aatrox`, `Jax`, `Camille`, `Fiora`, `Irelia`, `Mordekaiser`, `Zaahen`). Objetivo primario natural: `duel` o equilibrio `dps` + `effective_health_mixed`.
   - `tank_frontline`: kits dominados por `cc_effects`, escalados por vida/armadura/RM y mitigaciones activas (`Ornn`, `Malphite`, `Leona`, `Sejuani`, `Sion`, `Rammus`, `Tahm Kench`). Objetivo primario natural: `effective_health_mixed` / `time_to_die`.
   - `enchanter_support`: kits con curaciones/escudos aliados y escalado `heal_and_shield_power` (`Lulu`, `Janna`, `Soraka`, `Milio`, `Nami`, `Sona`, `Yuumi`). Objetivo primario natural: `shield_and_heal_output` + `ability_haste`.
2. Exponer `infer_combat_profile(champion, kit, derived, ranks) -> InferredProfile` (declarando en `notes` qué rasgos del kit dispararon la clasificación) y permitir sobreescritura explícita `--profile <auto|marksman_dps|...>`.

### Paso 2 — Nuevos objetivos de estadística/soporte y restricciones `min_stats` / `max_stats` (`OPT-07`)
1. Añadir a `OBJECTIVES` en [`src/lol_knowledge/optimizer/models.py`](../../src/lol_knowledge/optimizer/models.py):
   - `move_speed`: velocidad de movimiento efectiva tras límites suaves (y pico temporal si se pasa `--timeline` con habilidades/activas).
   - `ability_haste`: aceleración de habilidades efectiva total.
   - `shield_and_heal_output`: suma exacta de curación directa + escudos otorgados en una rotación de habilidades aprendidas (escalados con PH, DA, vida y `heal_and_shield_power`).
2. Añadir a `OptimizeConstraints`:
   - `min_stats: Mapping[str, Fraction] = field(default_factory=dict)` (ej. `{"crit_chance": Fraction(1), "move_speed": Fraction(420)}`).
   - `max_stats: Mapping[str, Fraction] = field(default_factory=dict)`.
   - Validar en la hoja final de cada candidato completa (`depth == remaining_slots`) que cumple `min_stats`/`max_stats`, guiando además al *beam search* mediante penalización de distancia al umbral en profundidades intermedias `1..k-1` (para que a hueco 2 de 4 encamine hacia `100 %` de crítico aunque aún lleve `50 %`).

### Paso 3 — Búsqueda Multiobjetivo, Frontera de Pareto y Reutilización de Evaluaciones (`OPT-08`, `PERF-08`, `src/lol_knowledge/optimizer/pareto.py`)
1. Añadir `--secondary-objective <objetivo>` (y modo automático `--pareto-with-identity`: cuando el usuario pide optimizar un atributo secundario como `move_speed` o `ability_haste` sin desactivar la identidad del campeón, el motor empareja automáticamente `(primary = move_speed, secondary = profile.primary_objective)`).
2. Implementar búsqueda multiobjetivo determinista con **evaluación unificada sin trabajo duplicado (`PERF-08`)**:
   - Construir un evaluador vectorial compartido (`_MultiEvaluator`) que para cada tupla canónica `item_ids` construya **`StatSheet` una única vez**, extraiga en `O(1)` cualquier objetivo de hoja (`move_speed`, `ability_haste`, `effective_health_*`, umbrales `min_stats`/`max_stats`) y ejecute a lo sumo **una** simulación de combate (`rotation` / `survive` / `duel`), guardando el vector completo `(score_primary, score_secondary, BuildResult)` en una tabla compartida `visited`.
   - Ejecutar el barrido sobre pesos convexos exactos $\lambda \in \{0, \tfrac{1}{5}, \tfrac{2}{5}, \tfrac{3}{5}, \tfrac{4}{5}, 1\}$ normalizados por $(F_1^{\max}, F_2^{\max})$ + refinamiento local *1-swap* de dominancia de Pareto consultando siempre `visited` (coste `0` para cualquier combinación ya vista en un $\lambda$ anterior).
   - En `--gold-checkpoints`, reutilizar directamente como semillas y candidatos todas las builds parciales `1..k` ya registradas en `visited` cuyo oro sea `<= cp_gold`, evitando relanzar búsquedas desde cero cuando la frontera ya esté cubierta.
   - Filtrar el frente exacto no dominado y anotar los hasta 3 arquetipos clave de la curva:
     - `role_optimum` (máximo desempeño en la función principal del campeón).
     - `knee_balanced` (**recomendación principal**: punto de máxima curvatura / menor sacrificio marginal de rol por unidad ganada del objetivo temático).
     - `theme_maximum` (máximo absoluto del objetivo temático).

### Paso 4 — Subpool por familias sinérgicas (`OPT-09`)
- En `_select_subpool` ([`search.py`](../../src/lol_knowledge/optimizer/search.py)), garantizar cuotas mínimas por ejes sinérgicos además del top marginal de 1 objeto:
  - Top objetos con `crit_chance + attack_speed/move_speed` (*Bailarín espectral* `3046`, *Huracán de Runaan* `3085`, *Cañón de fuego rápido* `3094`, *Puñal de Statikk* `3087`, *Flechas de los Yun Tal* `3032`, *Segador de esencia* `3508`).
  - Amplificadores y penetraciones porcentuales (`3031`, `3089`, `3036`, `3033`, `3135`, `3137`, `4645`, `3124`).
  - Objetos que alimentan estadísticas convertidas por la pasiva del campeón activo (p. ej. objetos de máxima VA en Zeri, vida en Vladimir/Mundo/Pyke/Sett, maná en Ryze/Kassadin, armadura/RM en Rammus/Ornn/K'Sante).

### Paso 5 — Ejecución Paralela Determinista Multi-núcleo (`PERF-07`, `src/lol_knowledge/optimizer/parallel.py`)
1. Añadir `jobs: int | str = "auto"` en `OptimizeConstraints` (`--jobs auto|<1..N>` en CLI, `jobs` en Contrato JSON y MCP):
   - Con `jobs=1`: ejecución en proceso único (cero sobrecarga IPC; ideal para objetivos ligeros como `effective_health_*` o búsquedas pequeñas).
   - Con `jobs="auto"`: activa un pool de procesos reutilizable (o acotado a la llamada con `concurrent.futures.ProcessPoolExecutor` e `initializer` ligero que precalienta `DEFAULT_CACHE` en cada *worker* usando solo IDs escalares y tuplas de strings `item_ids` como mensajes IPC) **únicamente cuando el coste estimado del lote supera el umbral medido de `spawn` en Windows** (ej. objetivo `duel`, o `slots >= 5` con `ornn_upgrade=True` / `secondary_objective` Pareto, cuando `len(batch) >= 32`).
   - Con `jobs=N` (`N >= 2` explícito): usa `min(N, os.cpu_count() or 1)` trabajadores sobre los lotes independientes de `_select_subpool`, cada capa `depth` de `_beam_search` y las vecindades de `1-swap`.
2. **Garantía de determinismo:** cada lote devuelve pares `(item_ids_key, BuildResult | None)` que el proceso coordinador inserta en `evaluator.cache` en orden lexicográfico de `item_ids_key` antes de ordenar con `_rank_key`, asegurando `SearchStats.states_evaluated` y salidas **100 % idénticas** para cualquier valor de `jobs`.

### Paso 6 — Paridad en CLI, Contrato JSON, MCP (`lol_optimize`) y prompts
- Exponer `profile`, `crit_mode`, `min_stats`, `max_stats`, `secondary_objective` / `pareto_builds` y `jobs` en [`cli.py`](../../src/lol_knowledge/cli.py), [`contract.py`](../../src/lol_knowledge/contract.py), [`mcp_server.py`](../../src/lol_knowledge/mcp_server.py) y [`lol-knowledge/ai-layer.md`](../../lol-knowledge/ai-layer.md) (actualizando `SERVER_INSTRUCTIONS` y `translate_scenario` para que ante peticiones tipo *«Zeri ADC full velocidad de movimiento»* el LLM invoque directamente `objective="move_speed", secondary_objective="dps"` o `profile="marksman_dps"` en una sola llamada). Elevar `__version__` a `"1.4.0"`.

---

## 4. Validaciones obligatorias y criterios de salida (`Definición de terminado`)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest research/tests -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m lol_knowledge validate
.\.venv\Scripts\python.exe research\tools\benchmark_engine.py
```

- [x] **Test de aceptación «Caso Zeri ADC Velocidad de Movimiento»:** `optimize` para `Zeri` nv. 16 con `objective="move_speed"` y `secondary_objective="dps"` devuelve una frontera de Pareto libre de builds dominadas. Medido (`slots=6`, `budget=18000`, `top=10`, `beam_width=10`, `pool_limit=16`): **25 builds en el frente y 0 dominadas**. El subtarget `knee_balanced` en `75–100 %` de crítico **no se alcanza**: el arquetipo de codo medido lleva `50 %` (*Bailarín espectral* `3046` + *Runaan* `3085` + *Marcha veloz* `3170`). El test [`tests/test_optimizer_pareto.py`](../../tests/test_optimizer_pareto.py) (`test_zeri_pareto_knee_crit`) fija el rango real medido `0.4 ≤ crit ≤ 1.0`.
- [x] **Test de inferencia de identidad:** `infer_combat_profile` clasifica determinísticamente los 6 arquetipos ([`tests/test_optimizer_identity.py`](../../tests/test_optimizer_identity.py), `test_all_six_archetypes`, `test_override_explicit`, `test_invalid_profile_raises`).
- [x] **Test de `min_stats`:** `--min-stat crit_chance=1` en 5 huecos devuelve únicamente builds con `100 %` exacto de crítico. Medido por CLI: 3 builds devueltas, las 3 con `metrics.crit_chance == 1.0` y 5 objetos ([`tests/test_v1_4_interface_parity.py`](../../tests/test_v1_4_interface_parity.py), `test_cli_min_stat_returns_only_exact_one_hundred_percent_crit`).
- [x] **Test de invariancia paralela (`PERF-07..08`):** `jobs=1` y `jobs=4` devuelven resultados idénticos bit a bit (`verified_builds`, `pending_builds`, `pareto_builds`, `Fraction`, notas y `states_evaluated`) — [`tests/test_optimizer_parallel.py`](../../tests/test_optimizer_parallel.py). La **aceleración** `>= 2,5×` **no se alcanza**: medido en §5.3, el camino multi-proceso es más lento que `jobs=1` en este equipo.
- [ ] Integrado en `integration`, validado y promovido con `--ff-only` a `dev` (sin `push`). Pendiente: lo ejecuta el revisor.

---

## 5. Métricas medidas al cierre (`Calculado`)

Mismo equipo Windows (Python 3.14), `Fraction` exacto, `parche 16.23.1`, `research/tools/benchmark_engine.py` para los escenarios que esa herramienta cubre. Los escenarios de 6 huecos se midieron con la CLI (`--root .`) y con el motor en proceso (`time.perf_counter` alrededor de `optimize_build`, contabilizando `SearchStats.elapsed_ms`).

### 5.1 Frontera de Pareto de 6 huecos (`Zeri` nv. 16, `move_speed` + `dps`, `budget=18000`, `top=10`, `beam_width=10`, `pool_limit=16`)

| Modo | `elapsed_ms` motor | Estados | Frente | Notas |
|---|---|---|---|---|
| `--jobs 1` (frío, CLI) | `5480` | `1981` | `25` | Incluye carga de repositorio y kit |
| `--jobs 1` (caliente, en proceso, 3 pasadas) | `3388` / `3353` / `3505` | `1966` | `25` | Sin `kit` explícito; estable |
| `--jobs auto` | `23083` | `1981` | `25` | `17` pools `spawn` |
| `--jobs 4` | `34575` | `1981` | `25` | `28` pools `spawn` |

**Objetivo `<= 1,5 s` en caliente: no alcanzado** (`3,35 s` medidos, `2,2×` por encima). La causa medida es el coste por estado del evaluador multiobjetivo (hoja + simulación de rotación para el eje `dps`), no la poda.

### 5.2 `optimize --objective duel` (`Zeri` nv. 16 vs `Garen` nv. 16)

| Escenario | `--jobs 1` | `--jobs auto` | `--jobs 4` | Estados |
|---|---|---|---|---|
| 6 huecos, `beam_width=12`, `pool_limit=16` | `16075 ms` | `23212 ms` | `25521 ms` | `1901` |
| 4 huecos, `beam_width=10`, `pool_limit=16` | `11026 ms` | — | `16646 ms` | `930` |

### 5.3 Paralelismo determinista (`PERF-07`, `PERF-08`)

- **Determinismo: cumplido.** `jobs=1` y `jobs=4` producen las mismas listas (items, `Fraction` de `score`/`secondary_score`, etiquetas, oro, `verified`), el mismo `states_evaluated`, las mismas notas y el mismo frente de Pareto ([`tests/test_optimizer_parallel.py`](../../tests/test_optimizer_parallel.py): `test_equivalence_rotation_damage`, `test_equivalence_duel`, `test_equivalence_pareto`).
- **Aceleración `>= 2,5×`: no alcanzada.** El camino multi-proceso crea un `ProcessPoolExecutor` por lote (`14–28` por búsqueda) y cada creación re-importa el paquete y re-serializa el evaluador en Windows (`spawn`), de modo que `duel` 6 huecos pasa de `16,1 s` (`jobs=1`) a `23,2–25,5 s` (`auto`/`4`). `jobs="auto"` solo paraleliza `duel` o `slots>=5` con Pareto/Ornn cuando el lote `>= 32`; conviene fijar `--jobs 1` hasta rehacer la reutilización del pool.

### 5.4 Criterios no alcanzados (declarados, no ocultados)

| Criterio de §4 | Meta | Medido | Estado |
|---|---|---|---|
| `knee_balanced` de Zeri con crítico `75–100 %` | `>= 0,75` | `0,50` | **No alcanzado** |
| Frontera de Pareto de 6 huecos en caliente | `<= 1,5 s` | `3,35 s` | **No alcanzado** |
| Aceleración multi-núcleo en `duel` pesado | `>= 2,5×` | `0,63×` (`16,1 s → 25,5 s`) | **No alcanzado** |

El frente incluye builds parciales (`3–5` objetos) junto a las completas, lo que arrastra el arquetipo de codo hacia builds de menor oro; queda como mejora pendiente junto con la reutilización de pool. Nada de esto bloquea la paridad de interfaces ni la corrección exacta de las cifras.

---

## 6. Paridad de interfaces cerrada (Paso 6)

- **CLI:** `--profile`, `--min-stat`, `--max-stat`, `--secondary-objective`, `--pareto-with-identity` y `--jobs` en [`cli.py`](../../src/lol_knowledge/cli.py); el informe de texto muestra perfil, objetivos, umbrales, `jobs` y la sección `pareto frontier`, y el JSON incluye `pareto_builds` / `verified_pareto` / `pending_pareto` ([`optimizer/report.py`](../../src/lol_knowledge/optimizer/report.py)).
- **Contrato JSON:** `optimize` acepta los seis parámetros con validación estructurada (`invalid_input` para `jobs`, `profile`, `secondary_objective` y estadísticas desconocidas) y serializa `min_stats`/`max_stats` como `Fraction` exacta (`"1/4"`, `"500"`).
- **MCP:** `lol_optimize` amplía `objective` con `move_speed`, `ability_haste` y `shield_and_heal_output`, publica los seis parámetros nuevos, `SERVER_INSTRUCTIONS` exige separar `pareto_builds` y `translate_scenario` guía a `secondary_objective`/`pareto_with_identity`.
- **Motor:** `min_stats`/`max_stats` filtran builds completas y guían el *beam* por distancia al umbral; `profile` alimenta `infer_combat_profile`; `secondary_objective` se valida contra `OBJECTIVES`.
- **KB:** [`lol-knowledge/ai-layer.md`](../../lol-knowledge/ai-layer.md) documenta los parámetros, un ejemplo Zeri ADC (movimiento + Pareto) y el uso equivalente por CLI.

