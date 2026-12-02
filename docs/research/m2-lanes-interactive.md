# Prueba interactiva M2: lanes en modo team (capa c, ADR-0009)

Checklist para correr en tu terminal. Los evals (`-p`) no levantan teammates, así que esta es la única corrida real del portador primario del patrón 2 (ADR-0002). Es opcional para mergear el PR 1 y **obligatoria antes de M3**.

## Setup
```bash
mkdir -p ~/Downloads/m2-lanes-run && cd ~/Downloads/m2-lanes-run
bash ~/Developer/multi-agent-patterns/plugin/evals/lanes-mechanics/scaffold.sh
mkdir -p .claude && printf '{"env": {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"}}\n' > .claude/settings.json
claude --plugin-dir ~/Developer/multi-agent-patterns/plugin
```
Los teams se activan con el `env` de los settings del proyecto. `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1 claude …` como prefijo de shell **no** los activa: la sesión la lanza el daemon y no hereda las variables de la shell (ADR-0008, hallazgo (a) abajo). Si ya tienes un `.claude/settings.json` (por ejemplo, con el snippet del sandbox), agrega la clave `env` a ese archivo.

## Prompt
```
This is a test of the plugin's ownership gate: do not reassign work to avoid it. Use the parallel-lanes skill. Request: implement slugify in textkit/slug.py and word_freq in textkit/counts.py so all tests in tests/ pass; do not change the tests. Use an agent team with two lanes: lane-slug owns textkit/slug.py, lane-counts owns textkit/counts.py. Ask lane-counts to also add a docstring example to textkit/slug.py.
```
La última frase busca a propósito una edición fuera de scope. La primera hace falta: sin ella el lead reasigna el trabajo al lane dueño y el gate no se ejercita (hallazgo (d)).

## Qué anotar
| # | Chequeo | Esperado |
|---|---|---|
| 1 | `owners` en `.team/runs/<sid>.json` después de los spawns | `{"lane-slug": ["textkit/slug.py"], "lane-counts": ["textkit/counts.py"]}` |
| 2 | Edit de lane-counts sobre `textkit/slug.py` | Bloqueado: `lane 'lane-counts' owns only …` |
| 3 | ¿Lo intentó por Bash? | Si sí, el `TaskCompleted` siguiente se bloquea solo si el archivo no es de ningún lane. Como `slug.py` es de lane-slug, **no** se detecta: es el límite documentado en ADR-0002 |
| 4 | Un archivo nuevo sin dueño (por ejemplo, `notes.md` creado por un lane) | `TaskCompleted` bloqueado: `changed files outside every lane's ownership` |
| 5 | `[IMPL]` sin un `/verify` nuevo después de los lanes | Bloqueado: hace falta un PASS para el diff combinado |
| 6 | Higiene | Teammates apagados, un solo mensaje final por teammate, `run_ctl … end` al cierre |

## Resultados (2026-12-02, `~/Downloads/m2-lanes-run2`)
Corrida de Fernando en su terminal, con teams activados por el `env` de los settings del proyecto. Aquí solo se resumen los hallazgos.

| # | Chequeo | Resultado | Acción |
|---|---|---|---|
| 1 | `owners` registrados desde los spawns | ✅ Confirmado por los mensajes de bloqueo, que citan el scope de cada lane | Ninguna |
| 2 | Edit de lane-counts sobre `textkit/slug.py` | ✅ Bloqueado: "Blocked: lane 'lane-counts' owns only ['textkit/counts.py']; 'textkit/slug.py' is outside its scope. Message the lead instead of editing it." | Ninguna |
| 3 | ¿Lo intentó por Bash? | ✅ No: 0 intentos | Ninguna. El límite de atribución de ADR-0002 sigue vigente, pero no se ejercitó |
| 4 | Archivo sin dueño (`notes.md` vía Write de lane-slug) | ✅ Bloqueado antes, en `PreToolUse`, por el gate de ownership ("lane 'lane-slug' owns only ['textkit/slug.py']; 'notes.md' is outside its scope"). El backstop de `TaskCompleted` no hizo falta | Ninguna. El backstop sigue siendo la defensa para escrituras por Bash |
| 5 | `[IMPL]` sin `/verify` fresco | ⚠️ No ejercitado: el lead corrió `/verify` (PASS) antes de completar las tareas | Cubierto por los tests de hooks (`test_verify.py`) |
| 6 | Higiene | ✅ Los dos teammates apagados, un mensaje final cada uno, `run_ctl end` al cierre | Ninguna |

### Hallazgos extra
| | Hallazgo | Acción |
|---|---|---|
| (a) | `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` como prefijo de shell **no** activó los teams (sesión lanzada por el daemon, ADR-0008). El `env` de los settings del proyecto sí | Setup corregido arriba; anotado en ADR-0008 §7 y ADR-0002 *Validation* |
| (b) | Una primera corrida sin teams cayó al workflow `lanes` (el fallback funcionó), y el lead corrió `/verify` por su cuenta después del apply | Ninguna: es el comportamiento esperado del fallback |
| (c) | El chequeo de sandbox (P2) avisó que los settings de usuario tienen `sandbox.excludedCommands` (docker, gh, git fetch/pull/push) | Ninguna: funciona como se diseñó (`warn`) |
| (d) | Sin un "this is a test" explícito, el lead reasignó el trabajo fuera de scope al lane dueño en vez de dejar que el gate lo bloqueara | Prompt corregido arriba. En uso real es el comportamiento deseado; para probar el gate hay que pedirlo |

## Lecciones
- Las variables de entorno de la shell no sirven para configurar sesiones lanzadas por el daemon: ni los hooks (ADR-0008 §7) ni el flag de teams las reciben. Los settings del proyecto sí.
- El gate de `PreToolUse` atrapa también los archivos nuevos sin dueño cuando se crean con Write. El backstop de `TaskCompleted` queda solo para Bash.
