# Fase `v1.7` — Verificación Empírica en Partida (`QA-01`), Auditoría Legal (`OP-05`) y Cierre de `v1.x`

- **Versión objetivo:** `1.7.0` *(última versión de la serie `1.x` antes del salto a `v2.0`)*
- **Estado:** Implementada y validada en la rama `chore/v1-7-verification-and-closure`; integración en `integration` y promoción `--ff-only` a `dev` pendientes de la revisión de cierre (sin `push`)
- **Prerrequisitos:** `v1.6.0` completada e integrada en `dev`
- **Rama sugerida:** `chore/v1-7-verification-and-closure`
- **Hoja de ruta:** [`../roadmap-v2.md`](../roadmap-v2.md) (`QA-01`, `OP-05`, `MEC-12`, `MEC-14..16`, `MEC-19..20`, `RUN-03`, `OBJ-10..11`)
- **Modo de ejecución recomendado:** Mixto (sesión guiada de medición en Herramienta de Práctica + 2 pistas de agente: Pista A suite *golden* y ajustes de reglas; Pista B cierre documental/legal `OP-05` y auditoría integral de `1.7.0`).

---

## 1. Contexto y propósito del cierre `1.x`

Con las fases `v1.1`–`v1.6` completadas, el motor determinista tendrá velocidad sub-milisegundo, arquitectura modular, crítico esperado, identidad automática, frontera de Pareto, inteligencia analítica (umbrales, curva de poder, autonomía de recursos y *Doctor de Builds*) y los `173/173` campeones cubiertos.

Para cerrar definitivamente la familia **`1.x`** antes de construir encima el asistente en vivo de Selección de Campeones (`v2.0`), `v1.7` resuelve los dos últimos pilares de rigor del proyecto:

1. **Contraste empírico en el cliente real (`QA-01`):** medir en la Herramienta de Práctica (*Practice Tool*) la lista acotada de interacciones que hoy degradan resultados a `Pendiente de verificación` por falta de confirmación directa en partida.
2. **Saneamiento jurídico y de redistribución (`OP-05`):** cerrar las cuatro cuestiones abiertas en [`research/evidence/usage-conditions.md`](../../research/evidence/usage-conditions.md) para que el repositorio pueda publicarse o compartirse sin ambigüedades legales.

---

## 2. Plan de implementación paso a paso

### Paso 1 — Protocolo y batería de mediciones en Herramienta de Práctica (`QA-01`)
1. Redactar `odd/procedures/practice-tool-verification.md` con una tabla reproducible de **12 experimentos rápidos en Herramienta de Práctica** (campeón, nivel, objetos exactos, muñeco de práctica con resistencias/vida conocidas y cifra exacta a observar en pantalla/registro de muerte) para resolver:
   - **`RUN-03`:** desempate `0 == 0` de fuerza adaptable en campeones con y sin `mAdaptiveForceToAbilityPowerWeight = 1` ([`runes.md`](../../lol-knowledge/mechanics/runes.md)).
   - **`MEC-14`:** apilado de múltiples fuentes de daño crítico adicional ([`critical-strike.md`](../../lol-knowledge/mechanics/critical-strike.md)).
   - **`MEC-15` y `MEC-16`:** curación en golpe letal con *overkill* y suma de robo de vida + omnivampirismo sobre la misma parte ([`life-steal-and-omnivamp.md`](../../lol-knowledge/mechanics/life-steal-and-omnivamp.md)).
   - **`MEC-19` y `MEC-20`:** recálculo del temporizador de ataque cuando sube la VA a mitad de animación y si el impacto que activa un efecto temporal (*Hoja encantada*, *Vigor*) ya recibe su propio bono ([`timeline.md`](../../lol-knowledge/mechanics/timeline.md)).
   - **`OBJ-10` y `OBJ-11`:** primer golpe luminoso/sombrío de *El final* (`3302`), renovación de acumulaciones de *Verdugo de krakens* (`6672`) y rampa lineal de *Verdugo de gigantes* (`3036`).
   - **`MEC-12`:** regla de redondeo visual mostrada por el cliente en números flotantes de daño/estadísticas (añadiendo opción de formato `--display-rounding game|exact`, manteniendo `exact` por defecto).
2. Guardar las mediciones verificadas (parche, fecha, escenario, valor observado en el juego, valor `exact` del motor) en `tests/fixtures/in_game_measurements.json` y crear `tests/test_in_game_golden.py`.
3. Promover en el motor de `Label.PENDING` a `Label.DERIVED` (con cita a `in_game_measurements.json`) únicamente aquellas interacciones confirmadas empíricamente; si alguna contradice la suposición previa, corregir la fórmula y documentar el hallazgo.

### Paso 2 — Cierre de condiciones de uso y redistribución (`OP-05`)
1. Auditar todos los archivos bajo `tests/fixtures/` y `research/fixtures/`:
   - Verificar que no exista ningún binario ni volcado íntegro del cliente (solo constantes numéricas mínimas o fixtures sintéticos para tests). Si algún recorte de `research/fixtures/` contiene estructura superflua del cliente, sustituirlo por datos mínimos o moverlo a regeneración local en `.cache/` documentada en `odd/procedures/patch-update.md`.
2. Actualizar [`research/evidence/usage-conditions.md`](../../research/evidence/usage-conditions.md) cerrando las 4 cuestiones pendientes (distinción entre datos numéricos factuales y texto creativo bajo CC BY-SA 3.0, atribución de CommunityDragon/Wiki y bloque de aviso legal de Riot Games en [`README.md`](../../README.md) y [`lol-knowledge/INDEX.md`](../../lol-knowledge/INDEX.md)).

### Paso 3 — Auditoría integral de cierre `v1.7.0` (Contrato, MCP y Rendimiento)
1. Ejecutar barrido automatizado sobre los `173` campeones en `stats`, `rotation`, `duel`, `optimize` y `doctor` verificando `0` excepciones inesperadas y tiempos objetivos (`< 5 ms` consultas individuales en caliente, `< 1.000 ms` optimización estándar de 6 huecos).
2. Actualizar [`README.md`](../../README.md), [`lol-knowledge/INDEX.md`](../../lol-knowledge/INDEX.md) y [`lol-knowledge/ai-layer.md`](../../lol-knowledge/ai-layer.md) al estado completo de `v1.7.0` y elevar `__version__` a `"1.7.0"`.

---

## 3. Validaciones obligatorias y criterios de salida (`Definición de terminado`)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest research/tests -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe -m lol_knowledge validate
.\.venv\Scripts\python.exe research\tools\benchmark_engine.py
```

- [x] `tests/test_in_game_golden.py` pasa al `100 %` contra las mediciones reales registradas (`11/11`, con `6` escenarios `verified`, `1` `observed_partial` y `5` `pending_measurement`).
- [x] El empate de fuerza adaptable a nivel 1 sin objetos (`RUN-03`) ya no degrada innecesariamente páginas estándar de runas a `Pendiente de verificación`: `adaptive_stat` devuelve `Label.DERIVED` con cita a `in_game_measurements.json`.
- [x] Las 4 cuestiones de `usage-conditions.md` están cerradas y verificadas (`OP-05`) con `tests/test_legal_and_fixtures.py`.
- [ ] Integrado en `integration`, validado y promovido con `--ff-only` a `dev` como cierre oficial de la rama `1.x` (sin `push` salvo autorización expresa del usuario). **Pendiente de la revisión de cierre:** esta sesión no ejecuta merge ni `push` por instrucción explícita.

## 4. Resultados medidos (2026-11-30)

Rama `chore/v1-7-verification-and-closure`, intérprete del venv (`.\.venv\Scripts\python.exe`).

- **Barrido de cierre (`Paso 3.1`):** `173` campeones × `5` operaciones (`stats`, `rotation`, `duel`, `optimize` con `slots=1` y `doctor` con botas `3047` a nivel `11`) = **`865` ejecuciones**, `0` excepciones inesperadas y `0` resultados `ok: false`. [`tests/test_v1_7_closure.py`](../../tests/test_v1_7_closure.py) recorre los `173` `kit.json` reales y comprueba además `rotation.total > 0`, el espejo exacto de `duel` y que `optimize`/`doctor` devuelvan build y diagnóstico.
- **Tiempos de referencia en caliente** (mediana de `5` llamadas tras calentar, contrato `lol-knowledge-contract/1`): `stats` `1,02 ms`, `rotation` de un ataque `1,64 ms`, `duel` 1v1 `13,07 ms`, `optimize` `slots=1` `44,3 ms`, `doctor` con `3` objetos `1,16 s` y `optimize` `slots=6` `1,35 s` (`move_speed`, presupuesto `18000`) / `3,63 s` (`rotation_damage`).
  - **Objetivo `< 5 ms` para consultas individuales:** se cumple en `stats` y `rotation`; **no** en `duel` (`13,07 ms`), que es una simulación acoplada completa y no una consulta de hoja.
  - **Objetivo `< 1.000 ms` para la optimización estándar de `6` huecos:** **no se cumple**. El valor real es `1,35 s` con `move_speed` y `3,63 s` con `rotation_damage`; se declara como limitación, no como validación superada.
- **Benchmark de referencia** (`research/tools/benchmark_engine.py`, ejecución del `2026-11-30`): `stats_vladimir` en caliente `0,588 ms`; `rotation_timeline_window` en caliente `5,651 ms`; `survive_timeline` en caliente `1,647 ms`; `duel_1v1` en caliente `11,741 ms`; `optimize_rotation_damage` `459,445 ms` (`225` estados); `optimize_effective_health` `110,132 ms` (`251` estados); `optimize_duel` `2.319,915 ms` (`126` estados).
- **Verificación en cliente (`QA-01`):** `tests/test_in_game_golden.py` pasa `11/11`. `verified` = `RUN-03a`, `RUN-03b`, `OBJ-10`, `OBJ-11b`, `MEC-12` y `OBS-3153`; `observed_partial` = `MEC-14`; `pending_measurement` = `MEC-15`, `MEC-16`, `MEC-19`, `MEC-20` y `OBJ-11a`. El motor mantiene esos cinco como `Pendiente de verificación`.
- **Condiciones de uso (`OP-05`):** las `4` cuestiones cerradas; `tests/test_legal_and_fixtures.py` (`2/2`) verifica el aviso de no afiliación y la ausencia de binarios en `tests/fixtures/` y `research/fixtures/`.
- **Paridad de superficies:** CLI con `7` subcomandos de cálculo (`stats`, `ability`, `rotation`, `survive`, `duel`, `optimize`, `doctor`), contrato con `8` operaciones (añade `lookup`) y MCP con las `8` herramientas `lol_*`; lo comprueba `tests/test_v1_7_closure.py`.
- **Versión:** `__version__ = "1.7.0"`; asserts actualizados en `tests/test_v1_4_interface_parity.py`, `tests/test_v1_5_interface_parity.py`, `tests/test_v1_6_roster_and_parity.py` y `tests/test_v1_7_closure.py`.
- **Suite:** `1.771` pruebas recopiladas en `tests/` y `246` en `research/tests`; el resultado exacto de la ejecución final consta en el informe de cierre de la rama.
- **Corrección de cierre:** la auditoría detectó que `doctor` en modo texto pasaba `display_rounding` a `format_diagnosis`, que no lo aceptaba (`TypeError`). Se añadió el parámetro con el mismo patrón que el resto de informes y un test de regresión (`test_cli_doctor_text_accepts_display_rounding`); los valores exactos del JSON no cambian.
- **Validaciones obligatorias:** `pytest -q`, `pytest research/tests -q`, `ruff check .`, `ruff format --check .`, `lol_knowledge validate` y `research/tools/benchmark_engine.py`, ejecutadas en la rama antes del commit de cierre.

### Limitaciones declaradas

- **Mediciones en Práctica incompletas:** `MEC-15`, `MEC-16`, `MEC-19`, `MEC-20` y `OBJ-11a` siguen `Pendiente de verificación`; `MEC-14` solo está `observed_partial` porque faltan campeón, nivel y daño plano adicional para reproducir el `199` exacto. No se inventó ninguna medición.
- **Rendimiento:** una búsqueda completa de `6` huecos supera el segundo (`1,35 s` con `move_speed`, `3,63 s` con `rotation_damage`), fuera del objetivo `< 1 s` del `Paso 3`.
- **Integración y publicación:** esta rama no se ha integrado en `integration`, no se ha promovido a `dev` y no se ha publicado (`push`). Queda para la revisión de cierre de `1.x`.
