# Prototype: m1-spike (2026-12-01)

Throwaway kit that answers the three questions blocking M1 (ADR-0001, ADR-0008). **Reference only — not loaded by the plugin.**

- `spike-plugin/` — a plugin whose only hook (`hooks/log_payload.py`) logs every event payload (32 events; `WorktreeCreate`/`WorktreeRemove`
  excluded because a hook there replaces worktree creation). It never blocks and never prints to stdout.
  It also ships a trivial skill (`spike-hello`) and a one-agent workflow (`spike-verify`) that returns `WF_RETURN_MARKER_Q3`.
- `TEST_PLAN.md` — how to run it interactively, one prompt per test.
- `logs/` — raw payloads (`*.jsonl`, gitignored). Daemon-launched sessions don't inherit `SPIKE_LOG_DIR`, so in practice the logs land in the fallback `$CLAUDE_PROJECT_DIR/.spike-log/`. Only an anonymized summary is committed, in `docs/research/m1-spike-results.md`.
