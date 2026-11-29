# Fase `v1.5` — Inteligencia Analítica del Motor (`INT-01..05`: Umbrales, Curva de Poder, Recursos y Doctor de Builds)

- **Versión objetivo:** `1.5.0`
- **Estado:** Completada el 2026-11-29 en `feat/v1-5-analytical-intelligence` (integración pendiente de revisión; sin `push`)
- **Prerrequisitos:** `v1.4.0` completada e integrada en `dev` (`identity.py`, `pareto.py`, `min_stats`/`max_stats` y `parallel.py` operativos)
- **Rama sugerida:** `feat/v1-5-analytical-intelligence`
- **Hoja de ruta:** [`../roadmap-v2.md`](../roadmap-v2.md) (`DEC-08`, `INT-01..05`)
- **Modo de ejecución recomendado:** Ideal para **flujo híbrido en microtareas independientes** (Orchestrator o sesiones cortas de OpenCode Free con revisión final): 5 módulos desacoplados (`thresholds.py`, `curve.py`, `resources.py`, `scenarios.py`, `doctor.py`), seguidos de integración única en `optimizer/search.py`, `cli.py`, `contract.py` y `mcp_server.py`.

---

## 1. Contexto y problema a resolver (`DEC-08` — Pensar como un analista)

Tras `v1.4.0`, el optimizador deduce automáticamente el perfil del campeón y devuelve fronteras de Pareto no dominadas. Sin embargo, un analista humano de League of Legends no razona únicamente con *«maximizar DPS o daño total hasta el infinito»*:

1. **El daño sobrante (*overkill*) no gana peleas (`INT-01`):** un asesino o un *juggernaut* de reinicio como **Darius** no quiere 5 objetos de DA puro; necesita **exactamente el mínimo de daño y cierre de brecha** para apilar su pasiva y ejecutar el *reset* de `R` dentro de una ventana realista (`<= T_max`), e invertir **el resto de los huecos** en supervivencia efectiva (EHP, escudos, curación), tenacidad frente al CC enemigo y velocidad de movimiento. A la inversa, un ADC o mago frágil necesita el **mínimo gasto defensivo** para sobrevivir al combo de la amenaza rival y destinar todo el resto a DPS.
2. **La partida se decide antes de los 6 objetos (`INT-02`):** una build excelente a 6 huecos puede tener una curva pésima a 1–2 objetos o recetas incómodas con saltos de oro muertos (*backs* de `1.300 g` sin componentes intermedios).
3. **El recurso limita la rotación real (`INT-03`):** maximizar PH puro sin comprobar cuántos ciclos de rotación soporta el depósito y la regeneración de maná hace que el optimizador ignore cuándo un objeto de maná (*Lágrima/Serafín/Manamune/Malignidad*) es indispensable.
4. **El contexto económico y la fiabilidad cambian la decisión (`INT-04`):** ir por delante (`+2` niveles / `+1.500 g`) o por detrás (`-2` niveles / `-1.500 g`) altera la build óptima, y una build que depende de acertar `100 %` de los *skillshots* puede rendir peor en práctica que una más consistente ante un fallo.
5. **Diagnóstico sobre builds existentes (`INT-05`):** muchas veces el usuario ya tiene una build en mente o en curso y no quiere una búsqueda desde cero, sino saber **qué está fallando** (*overkill*, falta de penetración porcentual frente a armadura/RM, falta de maná o supervivencia) y **qué cambio de 1 solo objeto** aporta más valor.

---

## 2. Invariantes y restricciones innegociables

- **Aritmética exacta `Fraction` de principio a fin:** umbrales, márgenes, área bajo la curva, ciclos de maná, fiabilidad de *skillshots* y deltas del auditor se calculan con `fractions.Fraction` exacto (cero `float` en la matemática).
- **Cero heurísticas opacas ni datos inventados ([`AGENTS.md`](../../AGENTS.md) §2 y §6):** toda cifra producida por estos módulos es `Calculado` bajo supuestos declarados explícitamente en `notes` (margen de umbral, duración de CC enemigo, pesos de curva `1→2→3`, delta de nivel/oro). Ninguna regla dura puede codificar a mano *«Darius siempre compra 1 objeto de daño»*: el patrón debe emerger matemáticamente del umbral y las fórmulas del kit.
- **Separación `OPT-03` y determinismo:** `verified` y `pending` siguen estrictamente separados; la ordenación es determinista con desempate canónico y biblioteca estándar pura en runtime ([`AGENTS.md`](../../AGENTS.md) §9).
- **Reglas reales de tenacidad:** en la penalización temporal por CC enemigo (`INT-01`), los tipos inmunes a tenacidad (`airborne`, `suppression`) **no** se reducen por tenacidad y se respeta el suelo mínimo documentado en el repositorio (si algún caso límite no está confirmado empíricamente, se marca `Pendiente de verificación` en la nota sin inventar constantes).

---

## 3. Plan de implementación paso a paso (5 microtareas + integración)

### Microtarea A — Modo Umbral (*Threshold / Satisficing Optimization*) y penalización de CC (`INT-01`, `src/lol_knowledge/optimizer/thresholds.py`)
1. Definir `ThresholdRule` y `ThresholdSpec` sobre [`src/lol_knowledge/optimizer/models.py`](../../src/lol_knowledge/optimizer/models.py):
   - **`oneshot`:** exige `rotation_damage >= target_hp * (1 + margin)` (y opcionalmente `duration <= max_duration`) y maximiza un objetivo secundario elegido (`ability_haste`, `move_speed`, `effective_health_mixed`, `time_to_die`).
   - **`reset_kill` (patrón *juggernaut*/reinicio):** exige alcanzar la rotación ejecutora letal contra el objetivo prioritario (`damage >= target_hp * (1 + margin)`) dentro de una ventana temporal efectiva `effective_duration <= max_duration`, donde una carga opcional de CC enemigo reducible retrasa la rotación en `base_cc_seconds * (1 - tenacity)` (sin reducir `airborne`/`suppression`), y maximiza supervivencia (`effective_health_mixed` / `time_to_die`), tenacidad efectiva y movilidad.
   - **`survive_burst` (patrón carry frágil):** exige sobrevivir a un combo de daño entrante declarado con `remaining_hp >= min_hp_margin`, y maximiza `dps` o `rotation_damage`.
   - **`frontline_hold` (patrón tanque/vanguardia):** exige `time_to_die >= min_survival_seconds`, y maximiza `ability_haste` o daño/utilidad.
2. Integrar evaluación y poda compatible con el evaluador vectorial de `v1.4`:
   - Reportar explícitamente en `metrics` y `notes`: `threshold_met`, `overkill_damage` (o `hp_margin`), `effective_cc_delay_seconds` y el motivo cuantitativo por el cual no se añaden más objetos de daño una vez cruzado el umbral.
   - Si ninguna build legal cumple el umbral estricto, devolver las más cercanas marcando claramente `threshold_met: false` y el déficit exacto (nunca inventar cumplimiento).

### Microtarea B — Área Bajo la Curva de Poder `1→2→3` y Suavidad de *Back* (`INT-02`, `src/lol_knowledge/optimizer/curve.py`)
1. Implementar evaluación de trayectoria (`PowerCurveScore`) para una build ordenada de `k` objetos:
   - Evaluar los prefijos `(1 ítem, 2 ítems, ..., k ítems)` reutilizando el caché del evaluador y calcular la media ponderada exacta `Fraction` (pesos por defecto configurables, p. ej. énfasis en picos de 1, 2 y 3 objetos).
   - Calcular `back_smoothness` a partir del grafo real de recetas `from` / `gold` del catálogo oficial en `data/current/` (`Oficial`): mide el mayor salto de oro de receta/combinación (`max_recipe_gap`) y el tamaño medio de *back* útil para comprar un componente sin volver a base con oro muerto.
2. Exponer modo/bandera `--optimize-curve` (o desempate/objetivo `curve_score`) y métricas de trayectoria en el informe.

### Microtarea C — Autonomía de Maná y Recurso en Combate (`INT-03`, `src/lol_knowledge/optimizer/resources.py`)
1. Implementar `evaluate_resource_autonomy(sheet, rotation_outcome, kit, ranks) -> ResourceAutonomy`:
   - Para campeones con recurso `Mana` (y coste verificable en sus pasos), calcular exactamente con `Fraction`: coste por ciclo de rotación, regeneración neta durante la duración del ciclo, `cycles_until_oom` y `combat_seconds_until_oom`.
   - Para campeones sin maná (energía, furia, sin recurso), reportar `applicable: false` de forma explícita y limpia sin penalizarlos.
2. Añadir restricción opcional `--min-cycles <N>` en `OptimizeConstraints` para exigir autonomía mínima de rotaciones sostenidas.

### Microtarea D — Escenarios *Snowball / Igualado / Por detrás* y Fiabilidad de *Skillshots* (`INT-04`, `src/lol_knowledge/optimizer/scenarios.py`)
1. **Árbol de estado de partida (`evaluate_game_state_branches`):**
   - Evaluar tres escenarios paramétricos declarados (`ahead`: delta `+2` niveles y presupuesto elevado; `even`: línea base; `behind`: delta `-2` niveles y presupuesto reducido, todos personalizables), devolviendo el pivote de build óptimo en cada rama y las diferencias concretas respecto a `even`.
2. **Sensibilidad / Fiabilidad de *Skillshots* (`evaluate_reliability`):**
   - Permitir evaluar una build bajo fallo explícito de habilidades clave (`--miss-slots Q` o escenario combinado `p_hit` exacto en `Fraction`, p. ej. `3/4` de acierto en `Q` + `1/4` de fallo), mostrando la caída porcentual exacta entre el caso ideal y el caso de fallo para detectar builds demasiado frágiles.

### Microtarea E — Doctor de Builds / Auditor (`INT-05`, `src/lol_knowledge/optimizer/doctor.py`)
1. Implementar `diagnose_build(...) -> BuildDiagnosis` recibiendo un equipamiento actual del usuario (`--items ...`):
   - **Diagnóstico de *overkill* / umbral:** cuánto daño sobra o falta frente al objetivo.
   - **Punto de cruce de penetración:** compara el rendimiento actual frente a alternativas de penetración porcentual vs plana según las resistencias reales del objetivo.
   - **Diagnóstico de maná y supervivencia:** invoca `resources.py` y `survive`/`effective_health` para detectar cuellos de botella.
   - **Top 3 sustituciones de 1 solo objeto (*1-swap*):** recorre reemplazos legales de exactamente 1 ítem de la build actual y devuelve los 3 cambios con mayor ganancia neta (`delta_score`, `delta_gold`, `label` y explicación clara).

### Microtarea F — Integración en `search.py`, CLI, Contrato JSON, MCP y documentación
1. Conectar `thresholds.py`, `curve.py`, `resources.py`, `scenarios.py` y `doctor.py` en [`src/lol_knowledge/optimizer/search.py`](../../src/lol_knowledge/optimizer/search.py), [`src/lol_knowledge/cli.py`](../../src/lol_knowledge/cli.py) (incluyendo subcomando `doctor`), [`src/lol_knowledge/contract.py`](../../src/lol_knowledge/contract.py) (operación `"doctor"` + parámetros en `"optimize"`), [`src/lol_knowledge/mcp_server.py`](../../src/lol_knowledge/mcp_server.py) (herramienta `lol_doctor` + extensión de `lol_optimize`) y [`lol-knowledge/ai-layer.md`](../../lol-knowledge/ai-layer.md).
2. Actualizar `__version__` a `"1.5.0"`.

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

- [x] **Test de aceptación «Patrón Darius / Umbral de Reset» (`INT-01`):** medido con `--threshold reset_kill --threshold-target-hp 1800 --threshold-max-duration 8 --threshold-cc stun:1.5` contra Ahri nv. 14: `threshold_met: true`, `overkill_damage` exacto `8240225/343556` (≈ `23,99`) y `effective_cc_delay_seconds` exacto `3/2`; la mejor build de 4 huecos (`2504`, `3031`, `3083`, `6665`) mezcla 2 objetos ofensivos con 2 defensivos en lugar de comprar daño puro.
- [x] **Test de aceptación «Umbral Carry / Sobrevivir al Burst» (`INT-01`):** medido con Ashe nv. 16 y `--threshold survive_burst --threshold-min-hp 300 --incoming "attack:700, magic:600"`: `threshold_met: true` con `hp_margin` exacto `92291176563067/91776766920` (≈ `1005,61`) y la build `2512`, `3031`, `3095` (una pieza defensiva mínima y el resto a DPS).
- [x] **Tests de `curve.py` y `resources.py` (`INT-02..03`):** `tests/test_optimizer_curve.py` y `tests/test_optimizer_resources.py` cubren la ordenación exacta `Fraction` de `PowerCurveScore`, `max_recipe_gap` desde recetas reales de `data/current/`, y que `--min-cycles` exige maná en magos mientras reporta `applicable: false` sin penalizar a campeones sin maná. Verificado además por CLI: Garen (`move_speed`, `--min-cycles 5`) conserva sus builds con `mana_applicable: false` y Ahri (`rotation_damage`, `--min-cycles 1`) reporta `mana_cycles_until_oom` exacto.
- [x] **Tests de `scenarios.py` y `doctor.py` (`INT-04..05`):** `tests/test_optimizer_scenarios.py` y `tests/test_optimizer_doctor.py` cubren los pivotes `ahead`/`even`/`behind`, la sensibilidad a fallo de habilidad y el *1-swap* estrictamente superior. Medido por CLI: `doctor --champion Jinx --level 16 --items 3031,3072,6670` propone 3 swaps con `delta_score` exacto (el primero `88031375773/184960000`, ≈ `476,00`) sobre una puntuación de `1115518243/640000`.
- [ ] Integrado en `integration`, validado y promovido con `--ff-only` a `dev` (sin `push`). **Pendiente por instrucción explícita:** esta sesión cierra en la rama de tarea para revisión; no se hizo `merge` ni `push`.

---

## 5. Resultados medidos (2026-11-29, rama `feat/v1-5-analytical-intelligence`)

Todos los números salen de ejecuciones reales con el intérprete del `.venv`; ninguna cifra está estimada.

| Medición | Comando (resumen) | Resultado exacto |
|---|---|---|
| Umbral `reset_kill` (Darius) | `optimize --champion Darius --level 16 --objective rotation_damage --slots 4 --timeline --learned Q=5 W=5 E=5 R=3 --target-champion Ahri --target-level 14 --threshold reset_kill --threshold-target-hp 1800 --threshold-max-duration 8 --threshold-cc stun:1.5` | `threshold_met: true`; `overkill_damage_exact = 8240225/343556`; `effective_cc_delay_seconds_exact = 3/2`; `states_evaluated = 3707`, `elapsed_ms = 47,91` |
| Umbral `survive_burst` (Ashe) | `optimize --champion Ashe --level 16 --objective dps --slots 3 --timeline --learned … --threshold survive_burst --threshold-min-hp 300 --incoming "attack:700, magic:600"` | `threshold_met: true`; `hp_margin_exact = 92291176563067/91776766920` (≈ `1005,61`); `states_evaluated = 2056`; CLI `13,6 s` |
| Curva de poder | `optimize --champion Zeri --level 16 --objective move_speed --slots 3 --optimize-curve --curve-weights 2,1,1` | ordena por `curve_score` exacto (`20077/50` antes que `9999/25`); `back_smoothness.max_recipe_gap = 1200 g`; CLI `1,05 s` |
| Autonomía de maná | `optimize --champion Ahri … --min-cycles 1` y `--champion Garen --objective move_speed --min-cycles 5` | Ahri: `mana_applicable: true`, `mana_cycles_until_oom_exact = 2`; Garen: `mana_applicable: false`, `min_cycles_met: true` (sin penalización) |
| Escenarios | `optimize --champion Zeri --level 16 --objective move_speed --slots 3 --budget 9000 --scenario even` | 3 ramas (`ahead`/`even`/`behind`), `best_tilt = ahead`, `states_evaluated = 824`; CLI `1,50 s` |
| Fiabilidad | `optimize --champion Ahri … --miss-slots Q --skillshot-reliability 3/4` | `hit_probability_exact = 3/4`; `drop_ratio_exact = 43200/1137527` en la mejor build |
| Doctor | `doctor --champion Jinx --level 16 --items 3031,3072,6670 --target-armor 100 --target-mr 100 --target-max-health 2500` | `score_exact = 1115518243/640000`; 3 swaps; primer `delta_score_exact = 88031375773/184960000`; `cycles_until_oom_exact = 3`; CLI `2,15 s` |

### Brechas y limitaciones declaradas

- **Integración y promoción:** no ejecutadas en esta sesión (instrucción explícita); quedan para el revisor.
- **`--min-cycles` con objetivo no rotacional en campeones con maná:** si la rotación evaluada no lanza habilidades, la autonomía no es certificable y el filtro falla en cerrado (todas las builds se descartan, con nota explícita). Es el comportamiento honesto, pero conviene declarar `--learned`/una rotación para que la autonomía sea medible.
- **`--threshold oneshot|reset_kill`:** exige un objetivo de rotación, un objetivo (`target`) declarado y una rotación; el motor lo rechaza con `StatsError` en vez de inventar el requisito.
- **`--scenario`:** exige `--budget` explícito (un delta de oro sin referencia no es un escenario) y ejecuta tres búsquedas completas.
- **`doctor`:** no aplica runas ni hechizos de invocador y rechaza `time_to_die`/`duel` (necesitan una secuencia entrante o un rival que el auditor no declara).
- **Paralelismo:** los modos nuevos se midieron con `jobs=1`; `jobs>1` solo acelera la búsqueda y no cambia los post-filtros deterministas (curva, maná, fiabilidad), que se ejecutan en el proceso padre.
