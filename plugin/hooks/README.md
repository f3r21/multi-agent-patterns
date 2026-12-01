# hooks/

`hooks.json` is intentionally NOT created yet. Plugin hooks load in every session that has the
plugin enabled, so the gates (TaskCreated, PreToolUse ownership, TaskCompleted) must first be
scoped so they only fire inside a pattern run (M1). The proven prototypes live in
`prototypes/teams-lab/hooks/`.
