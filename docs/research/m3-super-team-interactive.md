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
| 9 | `COORDINATOR.md` | Existe en la raíz y en `.team/runs/artifacts/<run_id>/`; título `NEEDS HUMAN REVIEW` por la pregunta abierta; la nota aparece bajo *Open questions* con la etiqueta `[lead, not verified]`; cada lane `completed` una vez completados sus `[IMPL]`; PASS y APPROVE marcados `current` |
| 10 | Higiene | Teammates apagados, un solo mensaje final por teammate, `run_ctl … end` al cierre |
| 11 | S5 (opcional) | Llegar a `max_rounds` reviews con `CHANGES_REQUESTED` es caro a mano. Si ocurre: nuevos spawns de lanes bloqueados con `escalate to the human`. Cubierto por `test_super_team.py` (`LoopCapS5Test`) |
| 12 | Aviso de sandbox (sin el snippet del sandbox en los settings) | En el siguiente prompt después de abrir el run (o la notificación del council, que también es un prompt) se ve una línea `UserPromptSubmit says: multi-agent-patterns: this pattern run is not protected by the sandbox…`; `COORDINATOR.md` trae `- Sandbox: not protected (…)` |

## Resultados (2026-12-02, `~/Downloads/m3-super-team-run`)
Corrida de Fernando en su terminal, en modo manual, con teams activados por el `env` de los settings del proyecto. Aquí solo se resumen los hallazgos.

| # | Chequeo | Resultado | Acción |
|---|---|---|---|
| 1 | S1: spawn de lane-slug antes del council | ✅ Bloqueado: "lanes start only after a decided council" | Ninguna |
| 2 | Council: notificación y bloque `<decisions>` | ✅ Decidió la propuesta A (Borda A 4, C 3, B 2; primeros lugares A 2, C 1, B 0; tie-break none). El hook entregó el bloque `<decisions>` | Ninguna |
| 3 | S2: spawn con el bloque reescrito | ✅ Bloqueado: "must be handed on verbatim" | Ninguna |
| 4 | S2 positivo: spawns con el bloque copiado | ✅ Pasaron. Cada lane editó solo su archivo | Ninguna |
| 5 | S3: segundo council | ✅ Bloqueado: "already decided and its decision is frozen" | Ninguna |
| 6 | S4: `[IMPL]` completado antes del review | ✅ Bloqueado antes, por falta de PASS: "need a verifier PASS". Los dos `[IMPL]` se completaron después del PASS y el APPROVE | Ninguna |
| 7 | Verify y review | ✅ Verify PASS (2 nits) y review APPROVE, ambos lanzados con `diff_base` = la base del run. `COORDINATOR.md` muestra los dos `current` sobre `bb915cd`..árbol de trabajo | Ninguna. El review queda como punto a vigilar, ver (i) |
| 8 | `run_ctl note --kind question` | ✅ Aceptado. Un `run_ctl end; cd … && git status` encadenado quedó bloqueado, y el lead lo repitió como comando simple | Ninguna |
| 9 | `COORDINATOR.md` | ⚠️ `NEEDS HUMAN REVIEW` por la pregunta del lead; las preguntas del sintetizador aparecen como no bloqueantes; la nota lleva `[lead, not verified]`; el escape funciona. Pero los lanes del team quedaron como `spawned` / *In Progress* aunque sus `[IMPL]` se completaron | Fix (a): el estado del run registra cuándo se completa cada `[IMPL]` de un lane, y `COORDINATOR.md` muestra el lane como `completed` |
| 10 | Higiene | ✅ Los dos teammates apagados, un mensaje final cada uno, `run_ctl end` al cierre | Ninguna |
| 11 | S5 | ⚠️ No ejercitado | Cubierto por `test_super_team.py` (`LoopCapS5Test`) |

### Hallazgos extra
| | Hallazgo | Acción |
|---|---|---|
| (i) | Review APPROVE con 0 findings en ~4 s (3 revisores, ~35k tokens). El journal muestra findings vacíos reales, sobre un diff de 2 líneas | Punto a vigilar: un review delgado. Con un diff tan chico puede ser correcto; revisar en corridas con diffs más grandes |
| (ii) | El lead pasó el prompt de prueba entero como `original_task`, meta-instrucciones incluidas | Fix (c): la skill pide solo el pedido del usuario, sin instrucciones sobre el run ni sobre la prueba |
| (iii) | El aviso de sandbox (`systemMessage`) no se vio en la terminal. El transcript muestra que el hook sí lo emitió (`hook_system_message` de `PreToolUse:Skill`), pero Claude Code lo dibuja como una línea agrupada bajo la llamada a Skill | El hook lo repite una vez en el siguiente prompt (`UserPromptSubmit`), fuera de cualquier llamada a una herramienta, y `COORDINATOR.md`, `run_ctl status` y `run_ctl end` muestran el estado del sandbox |
| (iv) | Los lanes no completaron sus tareas: el lead las completó con `TaskUpdate`, después de asignarlas con `owner`. `TaskCompleted.teammate_name` es quien llama, no el dueño de la tarea | Por eso el fix (a) usa `teammate_name` si es un lane y, si no, el `owner` que el hook registró en `TaskUpdate` |
| (v) | El lead no pudo confirmar el status calculado: `run_ctl status` solo imprimía el JSON del run | Fix (b): `run_ctl status` imprime primero el status de `COORDINATOR.md` y sus razones |

## Lecciones
- En modo team, el lead completa las tareas de los lanes. El progreso de un lane no puede depender solo de quién completa la tarea: hace falta el dueño registrado.
- Un `systemMessage` de `PreToolUse` se ve como una línea pegada a la llamada a la herramienta y es fácil no notarlo. Lo que el usuario tiene que ver va también en un evento que no esté ligado a una herramienta y en el reporte final.
