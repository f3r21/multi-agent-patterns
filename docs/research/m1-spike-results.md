# Resultados m1-spike (2026-12-01, Claude Code v2.1.333, Opus 5.5)

Kit: `prototypes/m1-spike/` (plugin con un solo hook que registra los 32 eventos sin bloquear).
Una sesión interactiva en un repo de prueba. Se lanzó desde la shell y el daemon la forkeó.
Se registraron 89 eventos en `.spike-log/` y 4 en `logs/`, con 3 `session_id` en total.
Los payloads crudos no se commitean. Abajo, rutas e IDs van anonimizados (`<sid-parent>`, `<sid-fork>`, `<sid-other>`, `<home>`, `<cwd>`).

| Pregunta | Respuesta | Evidencia |
|---|---|---|
| Q1 Skill | ✅ Si la invoca el modelo: `PreToolUse` con `tool_name: "Skill"` y `tool_input.skill: "spike-plugin:spike-hello"` (**con namespace**), más `tool_input.args`. ⚠️ El slash command tipeado **no pasa por Skill** | T1a ×2. T1b ×2: solo `UserPromptSubmit` y `UserPromptExpansion` |
| Q2 Resume | ✅ Tras `kill -9` no hay `SessionEnd`. Al reanudar llega `SessionStart` con `source: "resume"` y el **mismo** `session_id`. ⚠️ Al arrancar, la sesión se forkeó con un `session_id` nuevo. El padre no viene en el payload, pero se puede recuperar | 1 kill. `--continue` (T3b) no se corrió |
| Q3 Workflow | ✅ El resultado final llega en un `UserPromptSubmit` cuyo `prompt` es un `<task-notification>` con `<result>{json}</result>`. `PostToolUse(Workflow)` solo avisa del lanzamiento | 2 corridas. El marcador `WF_RETURN_MARKER_Q3`, que solo existe en el `return` del script, aparece en ese `UserPromptSubmit` |

## Q1: Skill

- Cuando la invoca el modelo:
  - `PreToolUse` trae `tool_input: {skill: "spike-plugin:spike-hello", args: "alpha"}`.
  - `PostToolUse` trae `tool_response: {success: true, commandName: "spike-plugin:spike-hello"}`.
  - No trae `agent_type`, porque la invoca el lead.
- Cuando se tipea `/spike-plugin:spike-hello beta`:
  - Primero llega `UserPromptSubmit` con el texto literal.
  - Después llega `UserPromptExpansion` con `{expansion_type: "slash_command", command_name: "spike-plugin:spike-hello", command_args: "beta", command_source: "plugin"}`.
  - No hay ningún `PreToolUse(Skill)`.
- Consecuencia: para cubrir las dos vías de inicio hacen falta **dos** hooks: `PreToolUse(Skill)` y `UserPromptExpansion`. Conviene más `UserPromptExpansion` que `UserPromptSubmit`, porque ya trae el nombre parseado y `command_source`.

## Q2: kill -9 y resume

Hay dos logs:
- `logs/` es el de `SPIKE_LOG_DIR`. Lo escribió solo la sesión lanzada desde la shell.
- `.spike-log/` es el fallback. Ahí escribieron las sesiones que lanzó el daemon.

Hora local:

| Hora | Sesión | Log | Evento |
|---|---|---|---|
| 14:55:43 | `<sid-parent>` | `logs/` | `SessionStart` `source: "startup"`, la sesión lanzada desde la shell. Trae además `model` |
| 14:57:11 | `<sid-other>` | `.spike-log/` | `SessionStart` `source: "startup"` con `agent_type: "claude"` y `model`. **Origen no confirmado** (probablemente el daemon). No registró eventos de tools |
| 14:57:11 | `<sid-fork>` | `.spike-log/` | `SessionStart` `source: "fork"`. **No trae campo de sesión padre**; solo `cwd`, `transcript_path` y `session_id` |
| 14:57–15:04 | `<sid-fork>` | `.spike-log/` | Todo el trabajo: T1, T2 y "Remember ZEBRA-Q2" |
| — | — | — | `kill -9` del fork. **No llega `SessionEnd` del fork** |
| 15:05:22 | `<sid-fork>` | `.spike-log/` | `SessionStart` `source: "resume"`, **mismo `session_id`**. Trae `seconds_since_last_response: 34`, `context_tokens`, `prompt_cache_likely_expired` y `estimated_cache_write_usd` |
| 15:05:29 | `<sid-fork>` | `.spike-log/` | El `UserPromptSubmit` siguiente usa el mismo `session_id`. La respuesta recordó ZEBRA-Q2 |
| 15:07:35 | `<sid-parent>` | `logs/` | `SessionEnd` `reason: "other"` del padre, después del resume del fork |

- **El padre real del fork es `<sid-parent>`.**
  - Fuente: `pgrep` durante el spike mostró el proceso del fork como `claude … --session-id <sid-fork> --fork-session --resume <home>/.claude/projects/<cwd>/<sid-parent>.jsonl`.
  - El `SessionStart` del fork no trae ese dato, pero se puede recuperar de dos formas: del argumento `--resume` del proceso, o del transcript más reciente del mismo `cwd` en `~/.claude/projects/<cwd>/` que no sea el propio.
- Según lo observado en la terminal, el daemon reanudó la sesión solo, unos 30 s después del kill. El log es consistente con eso (34 s desde la última respuesta).
- El fork ocurrió unos 90 s después de que arrancó el padre y antes del primer prompt del spike, así que todo el trabajo quedó bajo `<sid-fork>`.
- Del entorno de hooks:
  - `SPIKE_LOG_DIR`, exportada en la shell, llegó a los hooks del padre pero **no** a los del fork ni a los de `<sid-other>`.
  - `CLAUDE_PROJECT_DIR` y `CLAUDE_PLUGIN_ROOT` llegaron a todos: los logs cayeron en el fallback `$CLAUDE_PROJECT_DIR/.spike-log` y el comando del hook resolvió bien.

## Q3: resultado de un workflow en background

1. `PreToolUse(Workflow)`:
   - `tool_input: {name: "spike-plugin:spike-verify"}`.
   - `tool_use_id: toolu_…`. **Ya se conoce antes de lanzar.**
2. `PostToolUse(Workflow)`, ~1 s después:
   - `tool_response: {status: "async_launched", taskId, taskType: "local_workflow", workflowName, runId, transcriptDir, scriptPath}`.
   - No trae resultado.
   - Su `tool_input` ya incluye el `script` completo.
3. El subagente (`agent_type: "workflow-subagent"`, mismo `session_id`) entrega su schema como `PreToolUse`/`PostToolUse` del tool `StructuredOutput`, con `tool_input` = el objeto validado.
   - Ese es el output del **agente**, no el `return` del script.
   - Su `SubagentStop` **no trae** `last_assistant_message`.
4. `UserPromptSubmit`, 0.1 s después del `SubagentStop`. Su `prompt` es:
   ```
   <task-notification>
   <task-id>…</task-id> <tool-use-id>toolu_…</tool-use-id> <output-file>…</output-file>
   <status>completed</status> <summary>…</summary>
   <result>{"verdict":"PASS","subagent_marker":"SUBAGENT_MARKER_Q3","wf_marker":"WF_RETURN_MARKER_Q3"}</result>
   <diagnostics>… <transcriptDir>/journal.jsonl …</diagnostics>
   <usage>…agents_done, agents_error…</usage>
   </task-notification>
   ```
   - El `<tool-use-id>` **coincide** con el `tool_use_id` del `PreToolUse(Workflow)`.
   - El `<task-id>` coincide con el `taskId` del `PostToolUse`.
5. Después, la respuesta del lead (`MessageDisplay`, `Stop`) repite el resultado. Eso es texto del modelo y no sirve como fuente.

## Hallazgos laterales

- **El `UserPromptSubmit` de una notificación tiene las mismas claves que un prompt tipeado.** La única diferencia es el texto, así que una persona podría tipear una notificación falsa. Un agente no puede generar un `UserPromptSubmit`.
- **Hay `SubagentStop` con `agent_type: ""`** (8 de 10), de agentes internos. Su `last_assistant_message` parece un prompt sugerido al usuario. Cualquier hook en `SubagentStop` tiene que filtrar por `agent_type`.
- **`Notification` nunca trajo `agent_completed`** para el workflow; solo `idle_prompt`.

## Pendiente

- `--continue` después de un kill (T3b).
- Un fork **a mitad de una corrida**: aquí el fork fue al arrancar, antes de cualquier trabajo.
- El origen de `<sid-other>`.
- Si leer los argumentos del proceso es confiable desde un hook. El PID del padre del hook no siempre es `claude`; ver T3 del TEST_PLAN.
