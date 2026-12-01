# m1-spike: las 3 preguntas que bloquean M1 (ADR-0001 y ADR-0008)

1. **Q1:** ¿`PreToolUse` se dispara con el tool `Skill`? ¿Qué campo trae el nombre de la skill?
2. **Q2:** ¿`/resume` conserva el `session_id` cuando la sesión murió de verdad (`kill -9`, no `/exit`)? ¿Qué trae `SessionStart`?
3. **Q3:** ¿Qué evento y qué payload traen el resultado final de un workflow en background?

El kit es un plugin desechable (`spike-plugin/`). Su único hook (`log_payload.py`) registra **todos** los eventos (32, todos menos `WorktreeCreate`/`WorktreeRemove`) en `logs/<evento>.jsonl` + `logs/all.jsonl` con `_ts`. **No bloquea nada:** siempre sale con exit 0 y no imprime nada en stdout.
Los `logs/*.jsonl` están en `.gitignore`. Solo se commitea el resumen anonimizado.

## Setup (una vez)

```bash
mkdir -p ~/Downloads/m1-spike-run && cd ~/Downloads/m1-spike-run
git init -q && echo hi > a.txt && git add -A && git commit -qm base
export SPIKE=~/Developer/multi-agent-patterns/prototypes/m1-spike
SPIKE_LOG_DIR=$SPIKE/logs claude --plugin-dir $SPIKE/spike-plugin     # interactivo, NO -p
```
- Acepta la confianza de la carpeta. Corre `/hooks` y confirma que aparecen los eventos del plugin (PreToolUse, SessionStart, SubagentStop, etc.).
- Anota el `session_id`: en otra terminal, `tail -1 $SPIKE/logs/SessionStart.jsonl`.
- Corre las pruebas en orden y en la misma sesión. **T3 va al final** porque mata la sesión.

---

## T1: Skill (Q1)

T1a (la invoca el modelo):
```
Use the spike-hello skill with argument "alpha". Do nothing else.
```
T1b (la escribes tú, como slash command):
```
/spike-plugin:spike-hello beta
```
**Qué observar:** la respuesta debería contener `SKILL_BODY_MARKER_Q1`. En `logs/PreToolUse.jsonl`, ¿hay alguna entrada con `tool_name: "Skill"`? ¿Qué clave de `tool_input` trae el nombre y qué valor exacto tiene (`spike-hello` o `spike-plugin:spike-hello`)? ¿T1b pasa por el tool `Skill` o solo aparece en `UserPromptExpansion`/`UserPromptSubmit`?

## T2: Workflow en background (Q3)

```
Run the workflow spike-plugin:spike-verify. Do not wait actively; when it finishes, tell me its exact return value.
```
Cuando llegue el aviso de que terminó, manda un solo seguimiento:
```
What did the workflow return?
```
Si el workflow con nombre no aparece (T2b), usa este prompt en su lugar:
```
Use a workflow with an inline script: one agent() with schema {verdict: "PASS"|"FAIL", marker: string} that runs `git status --porcelain` read-only and sets marker to SUBAGENT_MARKER_Q3; the script returns {verdict, subagent_marker, wf_marker: "WF_RETURN_MARKER_Q3"}. Tell me the exact return value when it finishes.
```
**Qué observar:** el script devuelve `WF_RETURN_MARKER_Q3`, un marcador que el subagente nunca ve. Cualquier payload que lo contenga trae el resultado final. Revisa:
- ¿`PostToolUse` (tool `Workflow`) se dispara al lanzar el workflow? ¿Qué hay en su `tool_response`?
- ¿Qué eventos posteriores contienen el marcador? Los candidatos son `SubagentStop` (`last_assistant_message`), `Notification`, `UserPromptSubmit`, `MessageDisplay` y `PostToolUse` de otro tool.
- Comando rápido: `grep -l WF_RETURN_MARKER_Q3 $SPIKE/logs/*.jsonl`

## T3: /resume tras matar el proceso (Q2)

1. En la sesión, ubica el PID de Claude. **No uses `$PPID` a ciegas:**
   ```
   ! ps -o pid,ppid,command -p $PPID
   ```
   Si la columna `command` **no** es el proceso `claude`, en otra terminal corre:
   ```bash
   pgrep -fl "claude --plugin-dir"
   ```
   **Confirma que el PID que vas a matar corresponde a `claude --plugin-dir …` antes de seguir.** Si hay más de uno, para y avísame.
2. En la sesión:
   ```
   Remember the word ZEBRA-Q2.
   ```
3. En otra terminal: `kill -9 <PID>`. Comprueba que murió con `ps -p <PID>` (no debe listar nada).
4. Reabre en la misma carpeta, con el `session_id` que anotaste:
   ```bash
   cd ~/Downloads/m1-spike-run
   SPIKE_LOG_DIR=$SPIKE/logs claude --plugin-dir $SPIKE/spike-plugin --resume <session_id>
   ```
   ```
   What word did I ask you to remember?
   ```
5. T3b (opcional): repite los pasos 1 a 3 y reabre con `--continue` en vez de `--resume <id>`.

**Qué observar:** en el `SessionStart` posterior al resume, ¿qué trae en `source`, `session_id`, `cwd` y `transcript_path`? Los `UserPromptSubmit` y `PreToolUse` que vienen después, ¿usan el `session_id` viejo o uno nuevo? ¿Hubo un `SessionEnd` al matar el proceso? (Lo esperado es que no.)

---

## Al terminar
Avísame. Los logs ya quedan en `prototypes/m1-spike/logs/` y los leo directo. Si quieres, anota lo que viste en `prototypes/m1-spike/RESULTS.md`.
Yo escribo `docs/research/m1-spike-results.md` (resumen anonimizado, sin payloads crudos) y propongo los cambios a ADR-0001 y ADR-0008.
