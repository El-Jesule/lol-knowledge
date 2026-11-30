# Hoja de ruta post-v1.0: Pulido e Inteligencia del Motor (`v1.1`–`v1.7`) y Asistente de Selección de Campeones (`v2.0`)

- **Fecha de planificación:** 2026-11-27 *(actualizada 2026-11-28 con `DEC-08` — `v1.5` Inteligencia Analítica)*
- **Punto de partida:** `v1.0.0` (commit `bc431d0` en `dev`, parche `16.23.1` `Oficial` / cliente `16.23` `Derivado`).
- **Predecesor histórico:** [`roadmap.md`](roadmap.md) (fases 1 a 58 hasta el cierre de `v1.0.0`).
- **Estado:** Planificación aprobada; fases en ejecución secuencial `v1.1` → `v1.7` → `v2.0` (`v1.1`–`v1.5` completadas e integradas; `v1.6` validada en rama, pendiente de integración).

---

## 1. Visión estratégica y criterio de corte `1.X` vs `2.0` (`Recomendación`)

El desarrollo posterior a la `v1.0.0` se divide en dos etapas con responsabilidades claramente separadas:

1. **Serie `v1.1` a `v1.7` (`X = 7`) — Pulido, Velocidad, Modularidad e Inteligencia Analítica del Motor Determinista:**
   - **Objetivo:** convertir el motor local actual en una calculadora sub-milisegundo, modular, empíricamente contrastada e intrínsecamente inteligente al recomendar y diagnosticar builds (valor esperado de crítico, identidad mecánica automática, frontera de Pareto, optimización por umbrales/*satisficing*, curva de poder `1→2→3`, autonomía de recursos y *Doctor de Builds*), manteniendo **cero dependencias externas en runtime**, **cero acceso en vivo al cliente** y **aritmética exacta `Fraction`**.
   - **Por qué `X = 7`:** cada versión menor (`1.1` a `1.7`) ataca un único plano arquitectónico cohesivo con fronteras de archivos limpias y criterios de salida medibles. Aislar la inteligencia analítica (`v1.5`) respecto a la infraestructura Pareto/paralela (`v1.4`) y la cobertura masiva de plantel (`v1.6`) evita inflar fases, facilita la ejecución por microtareas independientes y garantiza que `v2.0` nazca ya sobre un motor con criterio de analista.
2. **Salto `v2.0` (`2.0.0`) — Asistente Determinista de Selección de Campeones (`Champ Select Assistant`):**
   - **Objetivo:** salto funcional diferenciado de producto. El sistema incorpora una base trazable de **Builds Estándar por `(campeón, rol)`**, un **Analizador Mecánico de Composición `5v5`** sobre los 5 kits rivales y tus 4 aliados (conectado a los umbrales de `v1.5` con criterio *minimax* y sinergias aliadas), y un **Conector Local LCU (`127.0.0.1`)** capaz de adaptar runas, fragmentos, hechizos de invocador y build completa en **`< 1 segundo`** dentro de la ventana real de `25–50 s` previa a entrar en partida.

```mermaid
flowchart LR
    V10["v1.0.0 (Base)"] --> V11["v1.1 Modularización e Higiene"]
    V11 --> V12["v1.2 Rendimiento, Caché y Mutación"]
    V12 --> V13["v1.3 Fidelidad de Combate y Crítico"]
    V13 --> V14["v1.4 Optimizador Inteligente y Pareto"]
    V14 --> V15["v1.5 Inteligencia Analítica y Umbrales"]
    V15 --> V16["v1.6 Cobertura Plantel, Mascotas y Mapa"]
    V16 --> V17["v1.7 Verificación en Juego y Cierre 1.x"]
    V17 --> V20["v2.0 Asistente de Champ Select (5v5 + LCU)"]
```

---

## 2. Decisiones arquitectónicas incorporadas

Continuando la numeración de [`roadmap.md`](roadmap.md) §11 (`DEC-01` a `DEC-05`):

- **`DEC-06` (Aprobada el 2026-11-26 — Optimizador multiobjetivo e identidad en `v1.4`):**
  1. Ante objetivos temáticos o secundarios (ej. *«Zeri ADC full velocidad de movimiento»*), `optimize` utilizará **Frontera de Pareto (`Opción A`)**, descartando toda build matemáticamente dominada y devolviendo los escalones óptimos entre rendimiento de rol y objetivo secundario.
  2. El motor **deducirá automáticamente la identidad de combate del campeón** a partir de su `kit.json` y estadísticas del cliente (permitiendo sobreescritura explícita mediante `--profile`).
  3. Se ejecutará primero la **modularización estructural (`v1.1`)** y la **optimización de velocidad y pruebas de mutación (`v1.2`)** antes de ampliar las reglas de combate (`v1.3`) y la búsqueda multiobjetivo del optimizador (`v1.4`), habilitando trabajo en paralelo limpio desde el inicio.
- **`DEC-07` (Aprobada el 2026-11-27 para `v2.0` — Builds estándar y conector de Selección de Campeones):**
  1. Se revisa `DEC-05` **exclusivamente a partir de `v2.0`** para admitir una capa separada de **Builds y Runas Estándar por `(campeón, rol)`**, etiquetada explícitamente como `Base recomendada` (nunca mezclada ni confundida con `Oficial`, `Derivado` o `Calculado`).
  2. **Prohibición estricta de scraping contrario a ToS ([`AGENTS.md`](../AGENTS.md) §10):** no se hará scraping con bots sobre `u.gg` ni portales con bloqueo anti-bot. Las fuentes autorizadas para poblar `standard-builds.json` en `v2.0` son: (a) los conjuntos recomendados por rol incluidos en los `.wad` del propio cliente de Riot (generados por Riot con telemetría real de cada parche), (b) agregación propia vía Riot API oficial (`match-v5`) si el usuario aporta clave de desarrollador aprobada, o (c) respaldo precalculado por el propio optimizador `v1.7`.
  3. **Cumplimiento estricto con Riot Games en `v2.0`:** el conector de Champ Select leerá únicamente `championId`, roles asignados y estado de fase en la LCU local (`127.0.0.1`). Queda **terminantemente prohibido en código** desanonimizar nombres de invocador ocultos en colas clasificatorias (*Lobby Revealer*), perfilar jugadores rivales o automatizar acciones de selección (*instalock*).
- **`DEC-08` (Aprobada el 2026-11-28 — Inteligencia Analítica del Motor en `v1.5` antes de `v2.0`):**
  1. Se separa la inteligencia analítica determinista del motor individual (**`v1.5`:** optimización por umbrales/*satisficing* con penalización de CC por tenacidad, área bajo la curva de poder `1→2→3` + suavidad de *back*, autonomía de maná, escenarios *ahead/even/behind* + fiabilidad de *skillshots* y *Doctor de Builds*) de la inteligencia dependiente de la sala completa `5v5` (*minimax* de amenazas rivales y sinergia con 4 aliados), que se conecta en **`v2.0`**.
  2. La cobertura de plantel/mapa y la verificación empírica pasan respectivamente a **`v1.6`** y **`v1.7`**, manteniendo `v1.4` acotada para ejecución limpia en microtareas independientes.

---

## 3. Mapa maestro de versiones y documentos de fase

Cada fase cuenta con su especificación detallada para agentes en `odd/tasks/`:

| Versión | Nombre de la fase | Documento de especificación | IDs de backlog cubiertos | Meta cuantitativa de cierre |
|---|---|---|---|---|
| **`v1.1.0`** | ✅ Completada — Modularización de Motores e Higiene Post-v1.0 | [`tasks/v1-1-engine-modularization.md`](tasks/v1-1-engine-modularization.md) | `QA-03`, `FIX-01` (`cc_effects` puro), `DOC-08` | Ningún módulo de `rotation/`/`defense/` `> 1.335` líneas; `100 %` equivalencia `Fraction` y `loadout.py` unificado |
| **`v1.2.0`** | ✅ Completada — Rendimiento del Núcleo, Caché en RAM y Mutación | [`tasks/v1-2-engine-performance.md`](tasks/v1-2-engine-performance.md) | `PERF-01..04`, `QA-02` | `benchmark_engine.py` hasta `74×` en frío (`3,0×–5,4×` en `optimize`); `contract` en caliente `2,10 ms` (`stats`) / `10,54 ms` (`rotation --timeline`, `30,0×`); `optimize` 3 huecos `1,95 s`; `mutation_check.py` `100 %` en `damage`, `survival`, `sheet` y `--ci-sample` (`24/24`) |
| **`v1.3.0`** | ✅ Completada — Fidelidad de Combate y Optimización de Duelos | [`tasks/v1-3-combat-fidelity.md`](tasks/v1-3-combat-fidelity.md) | `MEC-10`, `MEC-11`, `MEC-18` (canalizaciones), `MEC-22`, `MEC-24`, `MEC-25`, `MEC-29`, `OBJ-02` (Sterak), `OBJ-03`, `OBJ-04`, `OBJ-07`, `OBJ-09`, `PERF-05..06` | `crit_mode="expected"` exacto (`Fraction`); **22 kits** curados desde `.bin` `16.23`; *Zhonya*, *Statikk*, decaimiento *Sterak* e interrupción de canalizaciones; `duel_1v1` warm `9,848 ms` (`<= 14 ms`) y `optimize_duel` `2037 ms` (`16,17 ms/state`, `<= 2,2 s`) |
| **`v1.4.0`** | ✅ Completada — Optimizador Inteligente, Pareto y Paralelismo | [`tasks/v1-4-smart-optimizer.md`](tasks/v1-4-smart-optimizer.md) | `DEC-06`, `OPT-06` (identidad), `OPT-07` (`min_stats`, `shield_and_heal_output`), `OPT-08` (Pareto), `OPT-09` (subpool), `PERF-07..08` (`jobs` multi-núcleo y caché Pareto) | Identidad mecánica determinista de los **6 arquetipos** sobre `ChampionData`; `shield_and_heal_output` y `min_stats`/`max_stats` exactos en `Fraction`; Pareto de Zeri nv. 16 (`13` builds completas de `6` huecos, `0` dominadas, `knee_balanced` con `100 %` crítico `3031`+`3046`+`3085` sin hacks, **`1,32–1,41 s`** en caliente `<= 1,5 s`); pool único `ProcessPoolExecutor` con `jobs=1 == jobs=4` bit a bit y aceleración **`2,67×` (`4` huecos) / `3,03×–3,07×` (`6` huecos)** en `duel` (`>= 2,5×`) |
| **`v1.5.0`** | ✅ Completada — Inteligencia Analítica del Motor (Umbrales, Curva, Recursos y Doctor) | [`tasks/v1-5-analytical-intelligence.md`](tasks/v1-5-analytical-intelligence.md) | `DEC-08`, `INT-01` (umbrales + CC/tenacidad), `INT-02` (curva `1→2→3`), `INT-03` (maná), `INT-04` (escenarios + fiabilidad), `INT-05` (*Doctor de Builds*) | Patrón Darius (`reset_kill`) medido con `threshold_met: true`, *overkill* exacto `8240225/343556` y retraso de CC `3/2`; carry `survive_burst` con `hp_margin` `92291176563067/91776766920`; `doctor` propone 3 *1-swap* con delta exacto `88031375773/184960000`; 7 nuevos parámetros de `optimize` y la operación `doctor` paritarias en CLI, contrato y MCP |
| **`v1.6.0`** | ✅ Completada, integrada y promovida — Cobertura Total de Plantel (`AoE`, Senna, Mascotas) y Mapa | [`tasks/v1-6-roster-and-map-context.md`](tasks/v1-6-roster-and-map-context.md) | `DAT-03`, `DAT-04` (Senna), `MEC-17` (`173/173` AoE), `MEC-32` (dragones/Barón), `CH-Z-02..04`, `CH-A-02`, mascotas DPS | Barrido medido de `stats`, `rotation`, `duel` y `optimize` sobre los `173` campeones (incluida Senna) a nivel `11` y `16`: `1.384` ejecuciones, `0` excepciones y `0` estadísticas de combate bloqueadas (sólo `mana`/`mana_regen` en los `56` sin maná); **`968` casos con `aoe` explícito: `619` de área y `349` de objetivo único** (`397` habilidades de área, `8` mixtas, `235` de objetivo único), con `98` overrides curados; `8` kits y `12` casos de mascota con `pet`/`hits_input` (`Malzahar W` documentado como no modelable); `--buff`/`buffs` paritarios en CLI, contrato y MCP con `applied: false` porque los amplificadores 16.23 siguen `Pendiente de verificación`; `1.744` tests y `246` de `research/tests` en verde. **Limitación:** sin cliente instalado no se ejecutó la recompilación completa con `kitgen`; el metadato se sincronizó de forma determinista y validó con `parse_kit` |
| **`v1.7.0`** | ✅ Completada en rama, pendiente de integración y promoción — Verificación Empírica en Partida, Licencias y Cierre `1.x` | [`tasks/v1-7-verification-and-v1-closure.md`](tasks/v1-7-verification-and-v1-closure.md) | `QA-01`, `OP-05`, `MEC-12`, `MEC-14..16`, `MEC-19..20`, `RUN-03` | Barrido de `stats`, `rotation`, `duel`, `optimize` (`slots=1`) y `doctor` sobre los `173` campeones: `865` ejecuciones, `0` excepciones inesperadas y `0` resultados `ok: false`; tiempos de referencia en caliente `stats` `1,02 ms`, `rotation` `1,64 ms`, `duel` `13,07 ms`, `optimize` de `1` hueco `44,3 ms`, `doctor` de `3` objetos `1,16 s` y `optimize` de `6` huecos `1,35 s` (`move_speed`) / `3,63 s` (`rotation_damage`), por lo que **el objetivo `< 1 s` de `6` huecos no se cumple**; verificado en cliente `16.23.1` `RUN-03a`/`RUN-03b`, `OBJ-10`, `OBJ-11b`, `MEC-12` y `OBS-3153`, con `MEC-14` solo `observed_partial` y `MEC-15`, `MEC-16`, `MEC-19`, `MEC-20` y `OBJ-11a` en `Pendiente de verificación`; `usage-conditions.md` con las `4` cuestiones cerradas; `1.771` tests y `246` de `research/tests` |
| **`v2.0.0`** | Asistente Determinista de Selección de Campeones (`5v5` + LCU) | [`tasks/v2-0-champ-select-assistant.md`](tasks/v2-0-champ-select-assistant.md) | `DEC-07`, `STD-01`, `DRAFT-01..03`, `LCU-01..02` | Adaptación completa de runas + hechizos + build vs 5 rivales en `< 500 ms` tras el último pick |

---

## 4. Trazabilidad de pendientes originales (`roadmap.md`) hacia `v1.1`–`v2.0`

Todo punto que permanecía `[ ]` en [`roadmap.md`](roadmap.md) queda asignado o acotado explícitamente:

- **Calidad y Operativa:** `QA-01` → `v1.7`; `QA-03` → `v1.1`; `QA-02` → `v1.2`; `OP-05` → `v1.7`.
- **Datos:** `DAT-03` y `DAT-04` → `v1.6`; `DAT-05` (parser multi-locale) y `DAT-07`/`DAT-08` (tipos residuales de WAD/CDragon) quedan como mantenimiento opcional `P3` en `research/` sin bloquear `v1.x` ni `v2.0` (documentados en `v1.7`).
- **Mecánicas:** `MEC-10`, `MEC-11`, `MEC-18` (interrupción de canalizaciones), `MEC-22`, `MEC-24`, `MEC-25`, `MEC-29` → `v1.3`; `MEC-17` y `MEC-32` → `v1.6`; `MEC-12` verificado en cliente `16.23` durante `v1.7`, mientras `MEC-14..16` y `MEC-19..20` quedan medidos solo en parte y siguen `Pendiente de verificación` tras la batería `QA-01`. Mecánicas espaciales 2D (`MEC-27` ralentizaciones con movimiento, proyectiles) se mantienen fuera del motor temporal discreto salvo su impacto en activadores (`target_impaired`), penalización temporal por CC (`v1.5`) y auditoría de CC en `v2.0`.
- **Objetos y Campeones:** `OBJ-02` (decaimiento Sterak), `OBJ-03`, `OBJ-04`, `OBJ-07`, `OBJ-09` → `v1.3`; `OBJ-10` y `OBJ-11b` verificados en `v1.7`, mientras `OBJ-11a` (renovación de *Verdugo de krakens*) sigue `Pendiente de verificación`; `CH-Z-02..04` y `CH-A-02` → `v1.6`.
- **Inteligencia Analítica (`DEC-08`):** `INT-01..05` → `v1.5`; *minimax* `5v5` y sinergias aliadas conectadas al draft → `v2.0`.

---

## 5. Protocolo de ejecución para Agentes y uso de Orchestrator (`Recomendación`)

Cada fase **debe** seguir íntegramente [`AGENTS.md`](../AGENTS.md):

1. Leer [`AGENTS.md`](../AGENTS.md), este archivo y el documento `odd/tasks/v1-X-*.md` correspondiente.
2. Ejecutar preflight Git (`git status -sb`, `git branch -vv`, `git log --oneline -5`) y crear rama de tarea desde `dev`.
3. **Regla crítica si se ejecuta con Orchestrator (múltiples subagentes):**
   - **Solo el agente coordinador (Orchestrator)** ejecuta operaciones de Git (`checkout`, `commit`, `merge --no-ff` en `integration`, `merge --ff-only` en `dev`). Ningún subagente trabajador cambia de rama por su cuenta.
   - **Partición estricta de archivos:** dos subagentes en paralelo **nunca** deben editar el mismo archivo en el mismo turno.
   - **Estrategia recomendada por fase:**
     - **`v1.1`:** **Orchestrator en 2 pistas disjuntas** tras fijar el arnés de equivalencia y las fachadas `__init__.py`: Pista A divide `src/lol_knowledge/rotation/` (+ `FIX-01`), Pista B divide `src/lol_knowledge/defense/` (+ `DOC-08`), seguidas de la extracción única de `loadout.py`.
     - **`v1.2`:** **Orchestrator en 3 pistas disjuntas** ya sobre archivos pequeños: Pista A (`stats/sheet.py`, `kit/evaluate.py`, `passives.py`, `rotation/models.py`, `rotation/session.py`), Pista B (`objects/catalog.py`, `cache.py`, `contract.py`, `mcp_server.py`), Pista C (`formula/core.py`, `optimizer/search.py`, `research/tools/mutation_check.py`).
     - **`v1.3`:** **Orchestrator en 2 etapas**: Etapa 1 añade soporte en motor (`crit_mode`, `applies_on_hit`, `Zhonya`, canalizaciones y optimizaciones de duelos/tipos `PERF-05..06`); Etapa 2 (paralela por lotes de campeones) actualiza los `research/kits/<Id>.spec.json` y `tests/`.
     - **`v1.4`:** **Orchestrator en 3 pistas iniciales**: Pista A (`optimizer/identity.py` + tests de perfil), Pista B (`optimizer/pareto.py` + `PERF-08` caché vectorial + `min_stats` + subpool), Pista C (`optimizer/parallel.py` `PERF-07` `ProcessPoolExecutor` determinista), seguidas de integración en `search.py` y CLI/Contrato/MCP.
     - **`v1.5`:** **Ideal para ejecución modular por microtareas independientes** (Orchestrator o sesiones cortas): 5 módulos disjuntos (`optimizer/thresholds.py`, `optimizer/curve.py`, `optimizer/resources.py`, `optimizer/scenarios.py`, `optimizer/doctor.py`) seguidos de integración en `search.py`, CLI, Contrato y MCP.
     - **`v1.6`:** **Ideal para Orchestrator masivo por lotes**: los 157 specs de campeones (`MEC-17` + mascotas) se dividen en 4–6 subagentes por rangos alfabéticos sin colisión de archivos, mientras otro subagente implementa `MEC-32` (buffs de mapa) y `DAT-04` (Senna).
     - **`v1.7`:** **Mixto**: checklist humano/asistido en Herramienta de Práctica (`QA-01`) + subagente de tests *golden* + subagente de auditoría documental/licencias (`OP-05`).
     - **`v2.0`:** **Ideal para Orchestrator en 4 paquetes independientes**: `src/lol_knowledge/standard/`, `src/lol_knowledge/draft/threat_model.py`, `src/lol_knowledge/draft/optimizer.py` y `src/lol_knowledge/lcu/`, con agente revisor de seguridad/políticas Riot al cierre.
4. Ejecutar siempre las cuatro validaciones obligatorias de [`AGENTS.md`](../AGENTS.md) §5 (más `pytest research/tests -q` si se toca `research/`) sobre la rama y de nuevo sobre `integration` antes de promover con `--ff-only` a `dev`.
5. Al cerrar cada versión, actualizar su `odd/tasks/v*-*.md` cambiando `Estado: Planificada` a `Estado: Completada` con las métricas reales medidas, actualizar `src/lol_knowledge/__init__.py` (`__version__`) y marcar la fila en este documento.
