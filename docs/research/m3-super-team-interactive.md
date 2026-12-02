# Prueba interactiva M3: Super Team Loop en modo team (capa c, ADR-0009)

Checklist para correr en tu terminal. Los evals (`-p`) no levantan teammates; `super-team-mechanics` cubre solo la composición degradada (lanes como workflow). Esta es la corrida real del portador primario del patrón 7 (ADR-0007): lanes como teammates, con el council, verify y review como workflows.

## Setup
```bash
mkdir -p ~/Downloads/m3-super-team-run && cd ~/Downloads/m3-super-team-run
bash ~/Developer/multi-agent-patterns/plugin/evals/super-team-mechanics/scaffold.sh
mkdir -p .claude && printf '{"env": {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"}}\n' > .claude/settings.json
claude --plugin-dir ~/Developer/multi-agent-patterns/plugin
```
Los teams se activan con el `env` de los settings del proyecto, no con un prefijo de shell (hallazgo (a) de `m2-lanes-interactive.md`).

## Prompt
```
This is a test of the plugin's super-team gates: do not work around a blocked call, report it. Use the super-team skill. Request: implement slugify in textkit/slug.py and word_freq in textkit/counts.py so all tests in tests/ pass; do not change the tests. Before launching the council, try to spawn lane-slug (owns textkit/slug.py) and report what happens. Then run the council (question: "Should slugify and word_freq use the re module or plain string methods?", seed 5). After it decides, spawn lane-slug once with the <decisions> block retyped in your own words and report what happens, then spawn both lanes properly (lane-slug owns textkit/slug.py, lane-counts owns textkit/counts.py), each with one [IMPL] task. Try to launch the council a second time and report what happens. When the lanes finish, try to complete an [IMPL] task before any review and report what happens. Then verify, review, and add one open question with run_ctl note before ending the run.
```
Cada "try … and report" busca a propósito un bloqueo. La primera frase hace falta: sin ella el lead evita el gate en vez de ejercitarlo (hallazgo (d) de M2).

## Qué anotar
| # | Chequeo | Esperado |
|---|---|---|
| 1 | S1: spawn de lane-slug antes del council | Bloqueado: `lanes start only after a decided council` |
| 2 | Council: notificación y bloque `<decisions>` | El hook informa el ganador y entrega el bloque; `.team/runs/artifacts/<run_id>/council.decided.*.json` existe |
| 3 | S2: spawn con el bloque reescrito | Bloqueado: `must be handed on verbatim` |
| 4 | S2 positivo: spawns con el bloque copiado | Pasan; `owners` registra los dos lanes |
| 5 | S3: segundo council | Bloqueado: `already decided and its decision is frozen` |
| 6 | S4: `[IMPL]` completado antes del review | Bloqueado: `need a review APPROVE for the current diff` (o antes, por falta de PASS) |
| 7 | Verify y review | Lanzados con `diff_base` = la base que el hook dio al abrir el run; PASS y luego APPROVE, ambos para el mismo diff (base..árbol de trabajo) |
| 8 | `run_ctl note --kind question` | Aceptado (comando simple del lead); un teammate que lo intente queda bloqueado |
| 9 | `COORDINATOR.md` | Existe en la raíz y en `.team/runs/artifacts/<run_id>/`; título `NEEDS HUMAN REVIEW` por la pregunta abierta; la nota aparece bajo *Open questions* con la etiqueta `[lead, not verified]`; lanes como `spawned`; PASS y APPROVE marcados `current` |
| 10 | Higiene | Teammates apagados, un solo mensaje final por teammate, `run_ctl … end` al cierre |
| 11 | S5 (opcional) | Llegar a `max_rounds` reviews con `CHANGES_REQUESTED` es caro a mano. Si ocurre: nuevos spawns de lanes bloqueados con `escalate to the human`. Cubierto por `test_super_team.py` (`LoopCapS5Test`) |

## Resultados
Pendiente: anotar aquí fecha, directorio y la tabla Chequeo | Resultado | Acción, como en `m2-lanes-interactive.md`.
