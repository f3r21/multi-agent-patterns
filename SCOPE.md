# SCOPE — `multi-agent-patterns` para Claude Code

> Brief para arrancar la construcción en Claude Code. Fecha: 2026-12-01.
> Proyecto nuevo e independiente de `~/antigravity-agents` (ese repo queda como referencia, sin sincronizar).

## 1. End goal

Un **plugin de Claude Code** que implementa los **7 patrones multi-agente** de forma nativa (subagentes, dynamic workflows, skills, hooks):

- **Ahora:** herramienta personal para el trabajo diario. El testbed es **arxiv-digest**.
- **Después:** publicarlo en GitHub como plugin instalable. Por eso desde el día 1 lleva estructura de plugin, prompts en inglés y evals.
- **Integrable con forge más adelante:** la estructura debe ser consumible por forge, sin acoplarse a él.

**Éxito de la v1:** los 7 patrones corren en arxiv-digest y cada uno cumple el criterio de salida de **ADR-0010**:
1. **Mecánica:** sus casos `mechanics` de `claude plugin eval` y los tests de hooks pasan en el commit de release.
2. **Garantías:** su ADR lista cada garantía (verificación fresca, PASS atado al diff, ownership, selección ciega, handoff verbatim) con un test o eval que la ejercita en positivo y en negativo.
3. **Calidad**, una de dos:
   - un caso calibrado contra el baseline, congelado y medido, con un Δ mayor que el spread del baseline;
   - o un *Ceiling exit* documentado: el baseline sigue en el techo después de una ronda de endurecimiento, y se reportan falsos positivos, consistencia y costo. En ese caso el valor del patrón son sus garantías y su costo, no la calidad.

   Un Δ ≤ 0 se reporta tal cual.
4. **Disparo:** si el modelo no descubre el patrón solo, el hallazgo queda registrado y la medición de calidad espera al trigger de M4, sin bloquear la v1.

Además, hay gobierno de la flota (registry, changelog, feedback, métricas) y `COORDINATOR.md` al cierre.

> **Enmienda (2026-12-07).** La v1 es **A + C**: los criterios de ADR-0010 (calidad incluida) y la publicación (`docs/milestones/v1-plan.md`). Pasan a la **v1.1** y ya no bloquean la v1: correr los 7 patrones en arxiv-digest (dogfooding), el gobierno de la flota (skill de flota, REGISTRY, CHANGELOG, FEEDBACK) y las métricas de uso. `COORDINATOR.md` sigue en la v1 (lo escribe el Patrón 7). Ver la enmienda de la misma fecha en ADR-0010.

## 2. Decisiones tomadas

| Tema | Decisión |
|---|---|
| Relación con Antigravity | Repos separados. Antigravity solo como referencia de diseño |
| Mecanismo | **Se decide patrón por patrón**, con un ADR corto por patrón (ver §4) |
| Council of Models | **Solo Claude.** La diversidad sale de mezclar modelos (opus / sonnet / fable), `effort` y la postura de cada asiento |
| Agentes | **Rediseño desde cero.** Se dividen por *contexto*, no por rol de organigrama. Los 17 de Antigravity solo como referencia |
| Patrones en v1 | **Los 7** |
| Evaluación | `claude plugin eval`: casos golden con graders, comparados contra baseline sin plugin |
| Gobierno | Skill de gestión de flota, REGISTRY / CHANGELOG / FEEDBACK, métricas de uso (v1.1, enmienda del 2026-12-07), `COORDINATOR.md` |
| Idioma | Prompts, skills y workflows en **inglés**. Conversación contigo en español |
| Plan | **Max 5x**. Presupuesto de tokens moderado: Council liviano por defecto, `workflowSizeGuideline` en `medium` |
| Testbed | `arxiv-digest`, donde ya están las Oleadas 2 y 3 de Antigravity, que sirven de comparación |

## 3. Estado del arte que condiciona el diseño

1. **Coordination tax (Kim et al., 2025, *Towards a Science of Scaling Agent Systems*).** Las variantes multi-agente pierden entre 39% y 70% en tareas secuenciales, pero ganan hasta +81% en tareas paralelizables. Hay además un techo de capacidad: si un solo agente ya supera ~45%, agregar agentes empeora el resultado.
   → El árbol de decisión de la skill **debe incluir "single agent" como opción por defecto** y un criterio explícito de paralelizabilidad.
2. **Colisiones en archivos compartidos.** CooperBench (Stanford): dos agentes repartiéndose una tarea logran ~la mitad del éxito de uno solo. La estructura que mitiga esto es la propiedad de archivos. Un estudio de PRs de agentes en GitHub mide ~20% de conflictos textuales entre PRs del mismo agente y ~42% entre agentes distintos.
   → El "~30%" del repo viejo no tiene fuente: **reemplazarlo por estas citas**. La propiedad disjunta se **impone con un hook**, no solo con el prompt.
3. **Fallas de sistemas multi-agente (MAST, Cemri et al., NeurIPS 2025).** 14 modos de falla agrupados en 3 categorías: diseño del sistema, desalineación entre agentes y verificación de la tarea.
   → Usar MAST como checklist de los ADR y de los graders de los evals.
4. **Anthropic: *Multi-agent coordination patterns* (abril 2026).** Cinco patrones: generator-verifier, orchestrator-subagent, agent teams, message bus y shared state. Recomienda empezar con orchestrator-subagent y **descomponer por contexto**. Un verifier sin criterios explícitos aprueba todo, y los loops necesitan tope de iteraciones más un fallback (escalar a un humano).
5. **Anthropic: *Multi-agent research system*.** Un lead Opus con subagentes Sonnet supera en ~90% a un solo agente en tareas de amplitud. El costo es mucho mayor en tokens: el uso de tokens explica ~80% de la varianza.
6. **Cognition: *Don't Build Multi-Agents*.** Las acciones llevan decisiones implícitas, así que pasar el prompt verbatim no basta.
   → **Extender el Patrón 6:** además de `<original_task>`, pasar un `<decisions>` (contratos, convenciones y elecciones ya tomadas).
7. **Sesgo de autopreferencia en jueces LLM.** Con evaluación ciega, la autopreferencia desaparece.
   → El voto ciego del Council se mantiene **obligatorio**, con etiquetas anonimizadas y orden barajado.

## 4. Mecanismo por patrón — DECIDIDO tras el experimento teams-lab (2026-12-01)

La v1 es **híbrida**: agent teams para el trabajo que comparte el árbol (lanes y verificación), workflows donde el determinismo lo tiene que garantizar el código (council, Best of N y review de cobertura), y **hooks del plugin como capa de enforcement común a ambos**. Está probado que el lead de un team puede lanzar workflows (T6).

| # | Patrón | Mecanismo v1 | Evidencia (teams-lab) |
|---|---|---|---|
| 1 | Builder + Verifier | Verifier nuevo en cada ronda + compuerta `TaskCompleted` (PASS **atado al hash del diff**). Preferido: workflow `/verify` (subagente fresco + `schema`); fallback: teammate `verifier` cuyo veredicto lee un hook en `SubagentStop`/`TeammateIdle`. El hash se captura **antes** de verificar (`PreToolUse` guarda un `pending`) y el veredicto se descarta si el código cambió entre medio. **Spike M1:** qué evento/payload trae el resultado final de un workflow en background (ADR-0001) | T1/T2/T4c: bloqueó sin PASS, bloqueó un PASS de un diff anterior (`Stale verdict`) y destrabó con un verifier nuevo |
| 2 | Parallel Lanes | Agent team + `PreToolUse` de ownership (el `agent_type` trae el nombre del teammate) + respaldo `git status` en `TaskCompleted` | T1b/T4b: 3 bloqueos reales de Edit fuera de lo propio, 0 intentos de esquivarlos |
| 3 | Best of N | Workflow (o teammate) con N subagentes `isolation: worktree` + **evaluador con casos ocultos** + hook de limpieza de worktrees | T5: funciona desde un teammate, pero los 3 intentos empataron en los tests visibles y los worktrees quedaron huérfanos |
| 4 | Council of Models | **Workflow**: propuestas con `schema` común, orden barajado con semilla en `args` y **voto propio excluido del conteo** | T4: en el team la ceguera dependió del lead y fue débil (parafraseó conservando detalles) |
| 5 | Specialist Reviewers | **Workflow** con buscador + verificador por archivo (por defecto); debate en team como modo opcional | T6: el workflow encontró el bug NFC que los 3 reviewers del team no vieron; el debate de T3 sí corrigió falsos positivos |
| 6 | Verbatim + Decisions | `TaskCreated` con exit 2 si falta `<original_task>` (teams) + interpolación de `args` (workflows) | T1: la tarea sin el bloque se rechazó |
| 7 | Super Team Loop | Lead del team: Council (workflow) → Lanes (team) + Verifier (team) → Review (workflow) → `COORDINATOR.md` | T6: workflow lanzado con el team vivo, sin conflictos |
| — | Árbol de decisión | Skill `multi-agent-patterns` | — |

**Reglas de diseño que salieron del experimento:**
- Los archivos de control (`owners.json`, `verdict.json`) **no los escriben los agentes que esos archivos controlan**. El veredicto sale del output estructurado del verifier y lo persiste un hook o el workflow.
- Un hook que mira solo `Edit|Write` se puede esquivar con Bash. El respaldo que lo atrapa es el `git status` en `TaskCompleted`.
- **Higiene de teammates:** apagar automáticamente a verifiers y reviewers al terminar su tarea (llegaron a haber 13 vivos), y pedir un solo mensaje final por teammate (hubo mucho ruido de avisos "finished" repetidos).
- Limpieza de worktrees con un hook, y `.claude/worktrees/` en `.gitignore`.
- `TaskCreated` no trae quién crea la tarea; `SubagentStart` se dispara cada vez que un teammate despierta.
- **Fallback:** agent teams sigue siendo experimental. Si está apagado, los patrones 1, 2 y 6 tienen que degradar a subagentes + workflows.

**Pendiente:** medir el costo en reposo de forma aislada; probar `/resume` después de que la sesión muera de verdad (`/exit` solo la mandó a segundo plano).

### Propuesta original (antes del experimento)

| # | Patrón | Mecanismo propuesto | Notas |
|---|---|---|---|
| 1 | Builder + Verifier | Subagente `verifier` + workflow `/build-verify` | Loop generator-verifier con `max_rounds`, veredicto PASS/FAIL validado por `schema` y fallback a humano |
| 2 | Parallel Lanes | Workflow `/lanes` con `parallel()` sobre el mismo árbol de trabajo | La propiedad disjunta se valida en JS antes de lanzar y se impone con un hook `PreToolUse` sobre Edit/Write. El lane de docs corre después del código |
| 3 | Best of N + Evals | Workflow `/best-of-n` con `isolation: worktree` por candidato | Un evaluador determinista (tests) elige al ganador y luego se mergea |
| 4 | Council of Models | Workflow `/council` (proponer → voto ciego → sintetizar) | Modo liviano de 3 llamadas por defecto. El barajado usa una semilla vía `args`, porque `Math.random()` está bloqueado |
| 5 | Specialist Reviewers | Workflow `/review-team` con `parallel()` + subagentes revisores | Cada revisor tiene una rúbrica de severidad explícita y un `schema` APPROVE / CHANGES_REQUESTED |
| 6 | Verbatim + Decisions | Integrado en todos los workflows (`args.original_task`) | Para llamadas ad hoc al tool Agent, posible hook `PreToolUse` que exija `<original_task>`. **Verificar factibilidad** |
| 7 | Super Team Loop | Workflow `/super-team` que compone 4 → 2+1 → 5 en bucle | Escribe `COORDINATOR.md` al cierre. Todo el I/O (diff, verify_cmd) lo hacen agentes |
| — | Árbol de decisión | Skill `multi-agent-patterns` | Elige entre single agent y los workflows. Incluye las 3 leyes con citas corregidas |

~~Agent teams quedan fuera de la v1.~~ **Revertido:** el experimento teams-lab mostró que son la mejor base para los patrones 1, 2 y 6, así que entran a la v1 con fallback (ver la decisión arriba).

## 5. Restricciones técnicas conocidas (Claude Code, dic. 2026)

- **Workflows:** son JavaScript sin acceso a shell ni a archivos. `Date.now()`, `Math.random()` y `new Date()` lanzan error. Hasta 16 agentes concurrentes y 1.000 por corrida. No aceptan input del usuario a mitad de la corrida.
- **Subagentes:** se pueden anidar hasta 3 niveles. `isolation: worktree` parte de la rama por defecto, no del `HEAD` del padre.
- **Subagentes de plugin:** ignoran `permissionMode`, `hooks` y `mcpServers` del frontmatter.
  → Los hooks de enforcement van en el `hooks/` del plugin, no en el agente.
- **Workflows de plugin:** quedan con el nombre del plugin como prefijo, por ejemplo `/<plugin>:super-team`.

## 6. Roster de agentes (borrador; rediseño por contexto)

Partir del mínimo que exigen los patrones y crecer solo con evidencia de FEEDBACK:

- `verifier`: fresco, solo lectura con Bash para `git diff`, sin Edit ni Write.
- `security-reviewer`, `simplicity-reviewer`, `edge-case-reviewer`, `ux-reviewer` (este último opcional).
- `council-proposer` (la postura se parametriza por prompt), `council-judge` y `council-synthesizer`.
- `debugger`: diagnóstico sin editar.
- Builders: evaluar si basta el agente general con `<lane_scope>` o si conviene un `implementer` propio.

## 7. Fuera de alcance (v1)

- Council multi-familia (Gemini o GPT).
- Message bus y shared state.
- Agentes de producto, diseño, analytics y release (los de Antigravity).
- Sincronización con Antigravity.
- Integración con forge.

## 8. Hitos

| Hito | Entregable |
|---|---|
| M0 | Esqueleto del plugin + marketplace local + 7 ADR + harness de evals con baseline en arxiv-digest |
| M1 | Agentes núcleo + patrones 1, 5 y 6 (+ hook de `<original_task>`, si es factible) |
| M2 | Patrones 2 (con hook de propiedad de archivos) y 3 (worktrees) |
| M3 | Patrones 4 y 7 + `COORDINATOR.md` |
| M4 | Trigger de descubrimiento: skill recomendadora, regla de sesión y compuerta de confirmación (ADR-0011). El gobierno y el dogfooding que tenía antes pasaron a la v1.1 (enmienda del 2026-12-07) |
| v1 | Cada patrón cumple ADR-0010 (mecánica, garantías probadas en positivo y negativo, y calidad medida o *Ceiling exit*) + publicación (C) |
| v1.1 | Gobierno (skill de flota, REGISTRY, CHANGELOG, FEEDBACK) + métricas de uso + dogfooding en arxiv-digest (`docs/milestones/v1-plan.md`, *v1.1*) |

## 9. Preguntas abiertas para resolver en M0

- ~~¿El hook de propiedad de archivos lee los `owned_files` de un archivo de estado que escribe el workflow? Hay que verificar cómo sabe el hook a qué lane pertenece cada agente.~~ **Resuelta (propuesta) en ADR-0008:** la corrida se identifica por `session_id`; un hook en `PreToolUse(Agent)` registra la ownership a partir del `name` y el `<lane_scope>` del spawn. En modo fallback queda pendiente para M2 (ADR-0002).
- ¿Builders propios o el agente general? Decidirlo con evals.
- Nombre del plugin y del repo.

## Fuentes

- Kim et al., *Towards a Science of Scaling Agent Systems* — https://arxiv.org/abs/2512.08296
- Cemri et al., *Why Do Multi-Agent LLM Systems Fail?* (MAST) — https://arxiv.org/abs/2503.13657
- Anthropic, *Multi-agent coordination patterns* — https://claude.com/resources/articles/multi-agent-coordination-patterns
- Anthropic, *How we built our multi-agent research system* — https://www.anthropic.com/engineering/multi-agent-research-system
- Cognition, *Don't Build Multi-Agents* — https://cognition.ai/blog/dont-build-multi-agents
- CooperBench (resumen) — https://dev.to/javieraguilarai/coding-agents-and-teamwork-social-skills-or-structure-jm6
- *AI Agent Pull Requests on GitHub: Merge Conflict Rates* — https://arxiv.org/pdf/2607.04697
- *Self- and Other-Labels Induce Bidirectional Bias in LLM Judges* — https://arxiv.org/pdf/2608.18091
- Claude Code docs: subagents, workflows, agent teams y plugin evals — https://code.claude.com/docs/en/sub-agents · /workflows · /agent-teams · /plugin-evals
