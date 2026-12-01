# Resultados teams-lab (2026-12-01, Claude Code v2.1.333, Opus 5.5 lead)

| Test | ¿Funcionó? | Observaciones |
|---|---|---|
| T1 Lanes + Verbatim | ✅ | `TaskCreated` rechazó la tarea sin `<original_task>`. Cada lane editó solo su archivo. El lead no implementó nada |
| T1b Ownership hook | ✅ Edit / ⚠️ Bash | El `PreToolUse` trae `agent_type` = nombre del teammate. El Edit quedó bloqueado. Con Bash, el lane se negó por criterio del modelo, no por el hook → se agregó un respaldo con `git status` en `TaskCompleted` |
| T2 Builder+Verifier gate | ✅ | Los lanes quedaron bloqueados hasta el PASS. El verifier escribió el veredicto (probablemente vía Bash) |
| T3 Reviewers debate | ✅ con ruido | El debate corrigió un benchmark sesgado y descartó falsos positivos. Mucho ruido de mensajes de cierre. El contexto del lead pasó de 68k a 88k |
| T4 Council ciego | ⚠️ | Mapa de autoría: A=c-fable, B=c-opus, C=c-sonnet. Solo c-fable se puso primero a sí mismo. B gana con o sin el voto propio. Ceguera débil (el lead conservó detalles reconocibles) → mover a workflow |
| T4b Las 3 compuertas | ✅ | Ownership bloqueó `tests/test_counts.py` 2 veces. El lead lanzó al verifier antes del cierre |
| T4c Stale verdict | ✅ | `Stale verdict: 6c8a083c5c3a → a33bbd4f2f41`. Un verifier nuevo destrabó el cierre |
| T5 Best of N worktrees | ✅ / ⚠️ | Un teammate puede lanzar subagentes con worktree. 3 implementaciones distintas, todas 5/5 (tests no discriminantes). 3 worktrees huérfanos que hubo que borrar a mano |
| T6 Workflow + idle + resume | ✅ / pendiente | El workflow corrió con el team vivo (6 agentes, ~40s) y encontró el bug NFC que T3 no vio. `/exit` solo mandó la sesión a segundo plano: 13 teammates seguían vivos. Ni el costo en reposo ni `/resume` se midieron limpiamente |

Uso de la ventana de 5h: 92% → 78% restante a lo largo de toda la sesión (~56 min).

Incidente: 3 líneas reales de `PreToolUse.jsonl` se borraron por error (ver `.team/log/NOTE-pretooluse-recovered.md`).
