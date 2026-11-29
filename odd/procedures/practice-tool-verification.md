# QA-01 — Verificación empírica en Herramienta de Práctica

Procedimiento reproducible para resolver las interacciones que hoy degradan a `Pendiente de verificación`. Todos los valores observados se anotan en `tests/fixtures/in_game_measurements.json` con `status: "verified"`, `"observed_partial"` o `"pending_measurement"`; **no se inventa ninguna medición**.

## Condiciones generales

- Parche objetivo: el de `data/current/` (mediciones de este documento: `16.23.1`).
- Fecha de medición: `2026-11-29`.
- Mapa: Grieta del Invocador, Herramienta de Práctica.
- Muñeco de práctica: vida máxima conocida, armadura y resistencia mágica anotadas por escenario.
- Aritmética del motor: `Fraction` exacta; los valores mostrados por el cliente se anotan tal cual aparecen en pantalla/registro de muerte.

## Batería de 12 experimentos

| # | ID | Campeón | Nivel | Runas / Objetos | Stats del muñeco de práctica | Acción exacta | Resultado observado |
|---|---|---|---|---|---|---|---|
| 1 | RUN-03a | Campeón AD (p. ej. Garen) | 1 | Fragmento +9 Fuerza Adaptable (`5008`), 0 objetos | Armadura 0, RM 0, vida máxima conocida | Comprobar en el panel de estadísticas a qué stat se aplica el fragmento en el empate `0 == 0` | **Verificado (`2026-11-29`):** se aplica al stat por defecto/más alto del campeón; en campeón AD da `5,4` de DA adicional (no AP) |
| 2 | RUN-03b | Campeón AP (p. ej. Ahri) | 1 | Fragmento +9 Fuerza Adaptable (`5008`), 0 objetos | Armadura 0, RM 0, vida máxima conocida | Comprobar en el panel de estadísticas a qué stat se aplica el fragmento en el empate `0 == 0` | **Verificado (`2026-11-29`):** se aplica al stat por defecto/más alto del campeón; en campeón AP da `9` de PH (no DA) |
| 3 | MEC-14 | Campeón con crítico (no registrado) | No registrado | Solo Filo infinito (`3031`); `149` AD; sin daño plano adicional confirmado | Armadura 0, vida máxima `1000` | Golpe básico normal y golpe crítico; registrar el daño total mostrado | **Parcial (`2026-11-29`):** `199` de daño normal y `344` de daño crítico. Faltan campeón, nivel y si el básico tenía daño plano adicional para reproducir el `199` exacto |
| 4 | MEC-15 | Campeón con robo de vida (p. ej. Aatrox) | 18 | Objeto con robo de vida (anotar ID) | Vida máxima conocida, armadura 0 | Golpe letal con *overkill* y observar la curación aplicada | **Pendiente de medición:** los muñecos de práctica no mueren; hace falta un súbdito u objetivo que pueda morir para provocar el *overkill* |
| 5 | MEC-16 | Campeón con omnivampirismo (p. ej. Sylas) | 18 | Objeto con omnivampirismo (anotar ID) | Vida máxima conocida, armadura 0 | Golpe letal y observar la suma de robo de vida + omnivampirismo sobre la misma parte | **Pendiente de medición** |
| 6 | MEC-19 | Campeón con alta velocidad de ataque (p. ej. Jinx) | 13 → 14 | Sin objetos (subir nivel a mitad de animación) | Armadura 0, vida máxima conocida | Iniciar animación de ataque, subir nivel a mitad y observar el temporizador de ataque | **Pendiente de medición:** el recálculo del temporizador no es medible a ojo; requiere captura por fotogramas o instrumentación del cliente |
| 7 | MEC-20 | Campeón con efecto temporal (p. ej. Fiora) | 18 | Objeto/efecto temporal (anotar ID) | Armadura 0, vida máxima conocida | Golpe que activa el efecto temporal y comprobar si el mismo impacto recibe su bono | **Pendiente de medición** |
| 8 | OBJ-10 | Campeón con *El final* (`3302`) | 18 | `3302` | Armadura 0, vida máxima conocida | Desde 0 cargas, comprobar cuál es el primer golpe; el objeto alterna automáticamente luminoso y sombrío | **Verificado (`2026-11-29`):** el primer golpe es luminoso (Luz: armadura/RM primero) y después alterna con Oscuridad |
| 9 | OBJ-11a | Campeón con *Verdugo de krakens* (`6672`) | 18 | `6672` | Armadura 0, vida máxima conocida | Renovar acumulaciones y registrar el daño mostrado | **Pendiente de medición** |
| 10 | OBJ-11b | Campeón con *Verdugo de gigantes* (`3036`) | 18 | `3036` | Vida máxima `2500` con `1500` de vida adicional, armadura 0, RM 0 | Observar la rampa lineal de daño según vida adicional del objetivo | **Verificado (`2026-11-29`):** `184` de daño normal y `212` con `+1500` de vida adicional (`2500` HP totales); confirma el `+15 %` |
| 11 | MEC-12 | Cualquier campeón con daño no entero (mismo escenario de `3036`) | 18 | `3036` | Vida máxima `2500` con `1500` de vida adicional, armadura 0, RM 0 | Comparar el daño exacto del motor con el número mostrado por el cliente | **Verificado (`2026-11-29`):** `184 × 1,15 = 211,6` se muestra como `212`; el redondeo visual es al entero más cercano (mitad hacia arriba) |
| 12 | OBS-3153 | Campeón con *Espada del rey arruinado* (`3153`) | No registrado | `3153` | Vida máxima `2500`, armadura 0, RM 0 | Ataque básico y desglose del daño del impacto del objeto | **Verificado (`2026-11-29`):** `339` de daño total, de los cuales `225` proceden exactamente del impacto del objeto (`2500 × 9 %`) |

## Sección opcional — Amplificadores de MEC-32 (dragones / Barón / mejoras roja y azul)

Solo si el jugador ya está dentro de la Herramienta de Práctica. No forman parte de los 12 experimentos anteriores.

| ID | Amplificador | Acción exacta | Valor observado en juego (Pendiente de verificación) |
|---|---|---|---|
| MEC-32a | Dragón infernal | Activar y medir el amplificador de daño (AP/AD) | Pendiente de verificación |
| MEC-32b | Dragón montaña | Activar y medir el amplificador de resistencias | Pendiente de verificación |
| MEC-32c | Dragón océano | Activar y medir la regeneración | Pendiente de verificación |
| MEC-32d | Dragón nube | Activar y medir la velocidad de movimiento | Pendiente de verificación |
| MEC-32e | Barón Nashor | Activar y medir el amplificador de estadísticas | Pendiente de verificación |
| MEC-32f | Mejora roja | Activar y medir el daño verdadero por impacto | Pendiente de verificación |
| MEC-32g | Mejora azul | Activar y medir la regeneración de maná y reducción de enfriamiento | Pendiente de verificación |
