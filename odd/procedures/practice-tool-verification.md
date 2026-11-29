# QA-01 — Verificación empírica en Herramienta de Práctica

Procedimiento reproducible para resolver las interacciones que hoy degradan a `Pendiente de verificación`. Todos los valores observados se anotan en `tests/fixtures/in_game_measurements.json` con `status: "pending_measurement"` hasta que se midan en partida; **no se inventa ninguna medición**.

## Condiciones generales

- Parche objetivo: el de `data/current/` (anotar el parche exacto observado).
- Fecha de medición: anotar.
- Mapa: Grieta del Invocador, Herramienta de Práctica.
- Muñeco de práctica: vida máxima conocida, armadura y resistencia mágica anotadas por escenario.
- Aritmética del motor: `Fraction` exacta; los valores mostrados por el cliente se anotan tal cual aparecen en pantalla/registro de muerte.

## Batería de 12 experimentos

| # | ID | Campeón | Nivel | Runas / Objetos | Stats del muñeco de práctica | Acción exacta | Valor observado en juego (Pendiente de verificación) |
|---|---|---|---|---|---|---|---|
| 1 | RUN-03a | Campeón AD (p. ej. Garen) | 1 | Sin runas ni objetos | Armadura 0, RM 0, vida máxima conocida | Abrir Herramienta de Práctica, comprobar fuerza adaptable mostrada en el panel de estadísticas | Pendiente de verificación |
| 2 | RUN-03b | Campeón AP (p. ej. Ahri) | 1 | Sin runas ni objetos | Armadura 0, RM 0, vida máxima conocida | Abrir Herramienta de Práctica, comprobar fuerza adaptable mostrada en el panel de estadísticas | Pendiente de verificación |
| 3 | MEC-14 | Campeón con crítico (p. ej. Yasuo) | 18 | Objetos con daño crítico adicional (anotar IDs exactos) | Armadura 0, vida máxima conocida | Golpe crítico básico y registrar el daño total mostrado | Pendiente de verificación |
| 4 | MEC-15 | Campeón con robo de vida (p. ej. Aatrox) | 18 | Objeto con robo de vida (anotar ID) | Vida máxima conocida, armadura 0 | Golpe letal con overkill y observar la curación aplicada | Pendiente de verificación |
| 5 | MEC-16 | Campeón con omnivampirismo (p. ej. Sylas) | 18 | Objeto con omnivampirismo (anotar ID) | Vida máxima conocida, armadura 0 | Golpe letal y observar la suma de robo de vida + omnivampirismo sobre la misma parte | Pendiente de verificación |
| 6 | MEC-19 | Campeón con alta velocidad de ataque (p. ej. Jinx) | 13 → 14 | Sin objetos (subir nivel a mitad de animación) | Armadura 0, vida máxima conocida | Iniciar animación de ataque, subir nivel a mitad y observar el temporizador de ataque | Pendiente de verificación |
| 7 | MEC-20 | Campeón con efecto temporal (p. ej. Fiora) | 18 | Objeto/efecto temporal (anotar ID) | Armadura 0, vida máxima conocida | Golpe que activa el efecto temporal y comprobar si el mismo impacto recibe su bono | Pendiente de verificación |
| 8 | OBJ-10a | Campeón con *El final* (3302) | 18 | 3302 | Armadura 0, vida máxima conocida | Primer golpe luminoso y registrar el daño mostrado | Pendiente de verificación |
| 9 | OBJ-10b | Campeón con *El final* (3302) | 18 | 3302 | Armadura 0, vida máxima conocida | Primer golpe sombrío y registrar el daño mostrado | Pendiente de verificación |
| 10 | OBJ-11a | Campeón con *Verdugo de krakens* (6672) | 18 | 6672 | Armadura 0, vida máxima conocida | Renovar acumulaciones y registrar el daño mostrado | Pendiente de verificación |
| 11 | OBJ-11b | Campeón con *Verdugo de gigantes* (3036) | 18 | 3036 | Vida máxima conocida (bonificada), armadura 0 | Observar la rampa lineal de daño según vida adicional del objetivo | Pendiente de verificación |
| 12 | MEC-12 | Cualquier campeón con daño no entero (p. ej. Ahri) | 18 | Sin objetos o con objeto de daño fraccionado | Armadura 0, vida máxima conocida | Comparar el daño exacto del motor con el número mostrado por el cliente | Pendiente de verificación |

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
