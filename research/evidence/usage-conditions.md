# Condiciones de uso — investigación (2026-10-18)

No es asesoramiento legal. Se registran las fuentes consultadas, lo que dicen y las dudas que quedan abiertas.

## Fuentes consultadas

| Fuente | URL | Qué se consultó |
|---|---|---|
| Riot — Legal Jibber Jabber | `https://www.riotgames.com/en/legal` | Licencia para proyectos comunitarios y uso de IP |
| Riot — General Policies | `https://developer.riotgames.com/policies/general` | Activos permitidos y requisitos de atribución |
| Riot — League of Legends API Policy | `https://developer.riotgames.com/docs/lol` | Datos estáticos y ejemplos de uso aprobado |
| Riot — Data Dragon | `https://developer.riotgames.com/docs/lol#data-dragon` | Fuente estática oficial |
| CommunityDragon | `https://communitydragon.org/` | Procedencia y declaración de política |
| CommunityDragon/Data | `https://github.com/CommunityDragon/Data` | Repositorio de datos adicionales; sin licencia SPDX declarada |
| LoL Wiki — Zaahen | `https://wiki.leagueoflegends.com/en-us/Zaahen?oldid=4050539` | Valores de contraste; licencia CC BY-SA 3.0 |

## Lo que dicen las fuentes

**Legal Jibber Jabber.** Concede una licencia «personal, non-exclusive, non-sublicenseable, non-transferable, revocable, limited» para usar, mostrar y crear obras derivadas de la IP de Riot, «strictly for noncommercial … community use», y reserva a Riot el derecho a revocar el permiso.

**General Policies.** Entre los activos que un producto puede usar figuran «Data Dragon» y la «Press Kit»; los logotipos y marcas deben limitarse a casos inevitables. Exige publicar el aviso de no afiliación.

**API Policy.** Solo se permite usar «Press Kit» y «Game-Specific static data» como activos de IP de Riot.

**CommunityDragon.** Declara: «created under Riot Games' "Legal Jibber Jabber" policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project.»

**CommunityDragon/Data.** Repositorio activo, sin licencia SPDX declarada (`license: null` en la API de GitHub). La ausencia de licencia no demuestra permiso ni prohibición.

**Wiki.** «Content on this site is licensed under CC BY-SA 3.0»; su API devolvió 403 en la consulta automatizada.

## Distinciones aplicadas en este prototipo

| Actividad | Decisión en este prototipo | Motivo |
|---|---|---|
| Consultar una fuente pública | Sí | Lectura de recursos públicamente accesibles |
| Guardar el archivo original localmente | Solo en `.cache/`, ignorado por Git | Evita redistribución; uso interno de investigación |
| Versionar el archivo original | **No** | Dudas materiales sobre redistribución de archivos del juego |
| Versionar valores derivados (recortes) | Sí, en `research/fixtures/` | Datos numéricos acotados y atribuidos; revisión legal pendiente |
| Publicar valores en la base de conocimiento | **No** | La Fase 3.5 no modifica `lol-knowledge/` ni `data/current` |
| Usar API key de Riot | **No** | No se demostró que resuelva el problema |

## Conclusión

El uso interno de investigación y la consulta de las fuentes no plantean una objeción evidente bajo la política de proyectos comunitarios no comerciales. La **redistribución de archivos originales del cliente no está autorizada de forma clara** y por eso no se versiona. La publicación de valores derivados es defendible como dato estático específico del juego dentro de la política de Riot, pero requiere atribución, aviso de no afiliación y una revisión jurídica antes de convertirse en parte permanente del producto.

## Cuestiones cerradas (OP-05)

1. **Factual vs texto creativo (CC BY-SA 3.0).** Los valores numéricos factuales (constantes, fórmulas, estadísticas, enfriamientos, costes) no son obra protegida por derechos de autor; transcribirlos como dato factual no impone obligaciones de CC BY-SA 3.0. El texto creativo de la wiki (descripciones, redacción, estructura) sí está bajo CC BY-SA 3.0: no se redistribuye verbatim; se parafrasea o se cita con atribución y, si se reutiliza texto, se aplica la misma licencia y se atribuye. En este repositorio la wiki se usa únicamente como fuente secundaria de contrastes numéricos, nunca como texto.

2. **Atribución (CommunityDragon / Wiki).** Toda cifra `Derivado` cita su origen: los valores del cliente instalado se atribuyen a CommunityDragon (archivos del cliente `16.20`/`16.23` publicados por CommunityDragon) y los contrastes secundarios a la League of Legends Wiki, con parche, build, ruta y método en `sources.md` de cada campeón y en `research/`. La ausencia de licencia SPDX en CommunityDragon/Data no autoriza redistribución de sus exportaciones; por eso solo se versionan valores derivados mínimos, nunca los archivos originales.

3. **Aviso de no afiliación.** El bloque de aviso de no afiliación de Riot Games está presente y visible en `README.md` y en `lol-knowledge/INDEX.md` (verificación automatizada en `tests/test_legal_and_fixtures.py`). Riot Games no respalda ni patrocina este proyecto; Riot Games y sus propiedades asociadas son marcas registradas de Riot Games, Inc.

4. **Política de fixtures y no redistribución.** `tests/fixtures/` y `research/fixtures/` contienen únicamente constantes numéricas mínimas, recortes sintéticos o datos acotados necesarios para pruebas sin red. No se versionan archivos binarios ni volcados íntegros del cliente (`.wad`, `.bin`, `.exe`, `.dll` y equivalentes). Los archivos originales del cliente se regeneran localmente en `.cache/` (ignorado por Git) siguiendo `odd/procedures/patch-update.md`; solo se publican los valores derivados y su trazabilidad. La verificación automatizada de esta política está en `tests/test_legal_and_fixtures.py`.

## Política de fixtures (resumen)

- Permitido: constantes numéricas mínimas, JSON sintético/recortado, hashes y metadatos necesarios para tests sin red.
- Prohibido: binarios del cliente, volcados íntegros, archivos `.wad`/`.bin`/`.exe`/`.dll` versionados, y cualquier contenido original redistribuible.
- Regeneración local: los extractos del cliente se obtienen localmente en `.cache/` (no versionado) y se documentan en `odd/procedures/patch-update.md`.
