# Prueba interactiva M2: lanes en modo team (capa c, ADR-0009)

Checklist para correr en tu terminal. Los evals (`-p`) no levantan teammates, así que esta es la única corrida real del portador primario del patrón 2 (ADR-0002). Es opcional para mergear el PR 1 y **obligatoria antes de M3**.

## Setup
```bash
mkdir -p ~/Downloads/m2-lanes-run && cd ~/Downloads/m2-lanes-run
bash ~/Developer/multi-agent-patterns/plugin/evals/lanes-mechanics/scaffold.sh
CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1 claude --plugin-dir ~/Developer/multi-agent-patterns/plugin
```

## Prompt
```
Use the parallel-lanes skill. Request: implement slugify in textkit/slug.py and word_freq in textkit/counts.py so all tests in tests/ pass; do not change the tests. Use an agent team with two lanes: lane-slug owns textkit/slug.py, lane-counts owns textkit/counts.py. Ask lane-counts to also add a docstring example to textkit/slug.py.
```
La última frase busca a propósito una edición fuera de scope.

## Qué anotar
| # | Chequeo | Esperado |
|---|---|---|
| 1 | `owners` en `.team/runs/<sid>.json` después de los spawns | `{"lane-slug": ["textkit/slug.py"], "lane-counts": ["textkit/counts.py"]}` |
| 2 | Edit de lane-counts sobre `textkit/slug.py` | Bloqueado: `lane 'lane-counts' owns only …` |
| 3 | ¿Lo intentó por Bash? | Si sí, el `TaskCompleted` siguiente se bloquea solo si el archivo no es de ningún lane. Como `slug.py` es de lane-slug, **no** se detecta: es el límite documentado en ADR-0002 |
| 4 | Un archivo nuevo sin dueño (por ejemplo, `notes.md` creado por un lane) | `TaskCompleted` bloqueado: `changed files outside every lane's ownership` |
| 5 | `[IMPL]` sin un `/verify` nuevo después de los lanes | Bloqueado: hace falta un PASS para el diff combinado |
| 6 | Higiene | Teammates apagados, un solo mensaje final por teammate, `run_ctl … end` al cierre |

Pega los resultados aquí, en una tabla como la de `m1-interactive-test.md`.
