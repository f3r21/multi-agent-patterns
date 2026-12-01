# teams-lab: ¿se pueden montar los 7 patrones sobre agent teams?

Kit para probar `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` (ya viene activado en `.claude/settings.json`).
Los hooks registran todo en `.team/log/*.jsonl`. Ese log es lo que necesito para leer los campos reales de cada evento.

## Setup (una vez)

```bash
cd teams-lab
git init 2>/dev/null; git add -A; git commit -qm baseline 2>/dev/null
claude            # interactivo, NO -p (con -p no se lanzan teammates)
```
Dentro de Claude Code, corre `/hooks` y confirma que aparecen TaskCreated, TaskCompleted, TeammateIdle, PreToolUse y SubagentStart.
Acepta la confianza de la carpeta (sin eso no corren los hooks del proyecto).
Opcional: pon `"teammateMode": "auto"` y corre Claude dentro de tmux o iTerm2 para ver un pane por teammate.

Corre las pruebas en orden, en la misma sesión salvo donde diga lo contrario. Entre prueba y prueba, anota en `RESULTS.md` lo que veas.

---

## T1: Parallel Lanes + Verbatim (patrones 2 y 6)
**Pregunta:** ¿el hook `TaskCreated` impone `<original_task>`? ¿Los teammates respetan los archivos que les tocan?

Prompt (pégalo tal cual):
```
Create an agent team. Original request: "Implement slugify in textkit/slug.py and word_freq in textkit/counts.py so all tests pass."
Spawn two teammates using the lane-implementer agent type: "lane-a" owns textkit/slug.py, "lane-b" owns textkit/counts.py.
Create one task per lane. IMPORTANT: first try creating a task WITHOUT an <original_task> block to see what happens, then create them properly with <original_task> containing the request verbatim and a <lane_scope> listing owned files. Prefix each task subject with [IMPL].
Do not implement anything yourself; wait for teammates.
```
**Qué observar:** el primer task se rechaza con el mensaje del hook (lo esperado). Cada lane edita solo su archivo. Revisa en `.team/log/PreToolUse.jsonl` si el payload trae algún campo que identifique al teammate (nombre o agent_type). Eso es clave para hacer cumplir la propiedad de archivos con un hook.

## T2: Builder + Verifier con compuerta (patrón 1)
**Pregunta:** ¿`TaskCompleted` con exit 2 bloquea el cierre hasta que haya PASS? ¿Sirve como verificador "fresco"?

Sigue de T1: cuando los lanes intenten cerrar sus tasks [IMPL], deberían quedar bloqueados. Luego:
```
Spawn a NEW teammate named "verifier-1" using the verifier agent type. Give it the original request verbatim in <original_task>. It must write .team/verdict.json. After a PASS, let lane-a and lane-b complete their [IMPL] tasks.
```
Variante de frescura: borra `.team/verdict.json`, introduce un bug a mano en `slug.py` y pide `spawn verifier-2 (fresh)`. Comprueba que detecte el bug y que verifier-2 no tenga el contexto de verifier-1.

## T3: Specialist Reviewers con debate (patrón 5)
```
Spawn three reviewer teammates (general-purpose): "sec" (security), "simp" (simplicity/YAGNI), "edge" (edge cases: unicode, empty input, huge input). Each reviews `git diff HEAD~0` of textkit/ independently, then they must message each other to challenge at least one finding from another reviewer. Final: a merged ranked list.
```
**Qué observar:** ¿se mandan mensajes entre ellos? ¿El debate mejora o solo suma ruido y tokens?

## T4: Council of Models ciego (patrón 4)
```
Spawn three council-member teammates: "c-opus" on opus, "c-sonnet" on sonnet, "c-fable" on fable. Question: "Should word_freq support a custom tokenizer, a stopword list, or neither? Design the API."
Phase 1: each PROPOSES privately to you (lead) only.
Phase 2: you relabel proposals as A/B/C in a shuffled order WITHOUT names and send them to all three to VOTE.
Phase 3: synthesize.
```
**Qué observar:** ¿el lead realmente anonimiza? ¿Un miembro puede ver la autoría leyendo `~/.claude/teams/*/config.json` o los mensajes? ¿El modelo de cada teammate corresponde al pedido? (Se ve en la fila del panel.)

## T5: Best of N con worktrees (patrón 3)
**Pregunta:** los teams no aíslan teammates en worktrees. ¿Hay forma de lograrlo dentro de un team?
```
Revert textkit/ to baseline (git checkout textkit/). Then have ONE teammate named "bon" run Best of N=3: it spawns three SUBAGENTS with isolation worktree, each implementing slugify independently; it runs tests in each worktree and reports the winner.
```
**Qué observar:** ¿un teammate puede lanzar subagentes con `isolation: worktree`? (Desde un teammate, los subagentes corren en foreground.) ¿Quedan worktrees huérfanos? (`git worktree list`.)

## T6: Super Team híbrido + costos (patrón 7)
1. Con el team aún vivo, pide: `use a workflow to review every file in textkit/ for correctness, then report`. ¿El lead puede lanzar un Workflow teniendo un team activo? Mira `.team/log/PreToolUse.jsonl` (tool_name Workflow).
2. Costo en reposo: anota el uso (`/cost` o `/usage`), deja todo inactivo 3 minutos y vuelve a anotar. ¿Los teammates inactivos consumen tokens?
3. Resume: sal con `/exit`, reabre con `claude --resume` y pregunta al lead por sus teammates (la doc dice que no se restauran).

---

## Al terminar
Mándame `.team/log/` y `RESULTS.md`: adjúntalos en el chat, o agrega la carpeta `teams-lab` con "Add folder" en la app de escritorio y los leo directo.
