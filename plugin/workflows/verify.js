export const meta = {
  name: 'verify',
  description: 'Pattern 1: one fresh read-only verifier judges the working-tree diff and returns a PASS/FAIL verdict as structured output',
  whenToUse: 'After a builder finishes a round of changes. Pass args {original_task, decisions, test_command?}. Launch it with the Workflow tool so the plugin hook can bind the verdict to the diff.',
  phases: [{ title: 'Verify' }],
}

// The hook that persists the verdict validates this same shape (plugin/hooks/on_verdict.py).
const VERDICT_SCHEMA = {
  type: 'object',
  properties: {
    verdict: { type: 'string', enum: ['PASS', 'FAIL'] },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          file: { type: 'string' },
          line: { type: ['integer', 'null'] },
          severity: { type: 'string', enum: ['blocker', 'major', 'nit'] },
          issue: { type: 'string' },
        },
        required: ['file', 'line', 'severity', 'issue'],
      },
    },
  },
  required: ['verdict', 'findings'],
}

// The task-notification truncates long results (ADR-0001). Each issue is cut to this many code
// points; must match MAX_ISSUE_CHARS in plugin/hooks/lib/journal.py, which compares the stored
// findings with the verifier's full output.
const MAX_ISSUE_CHARS = 400
function clip(text, max) {
  const chars = Array.from(text)
  return chars.length > max ? chars.slice(0, max - 1).join('') + '\u2026' : text
}

// Pattern 6: the task travels verbatim from args, never paraphrased by a model.
if (!args || typeof args.original_task !== 'string' || !args.original_task.trim()) {
  throw new Error('verify needs args.original_task: the user request, verbatim')
}
const decisions = typeof args.decisions === 'string' && args.decisions.trim() ? args.decisions : '(none recorded)'
const testLine = args.test_command
  ? `Run the tests with: ${args.test_command}`
  : 'Run the tests the repository documents.'

// The label 'verifier' is how the TaskCompleted hook finds this agent in the journal (hooks/lib/journal.py).
phase('Verify')
const result = await agent(
  `<original_task>\n${args.original_task}\n</original_task>\n<decisions>\n${decisions}\n</decisions>\n\n` +
    `Verify the current working-tree changes against the task and decisions above. ${testLine}`,
  { label: 'verifier', phase: 'Verify', agentType: 'multi-agent-patterns:verifier', schema: VERDICT_SCHEMA },
)
if (!result) {
  throw new Error('the verifier returned no verdict')
}
const findings = result.findings.map(f => ({ ...f, issue: clip(f.issue, MAX_ISSUE_CHARS) }))
// Enforced in code, not only in the verifier prompt: any blocker or major finding means FAIL.
// The verdict hook applies the same rule again (plugin/hooks/on_verdict.py).
const blocking = findings.some(f => f.severity === 'blocker' || f.severity === 'major')
if (blocking && result.verdict === 'PASS') {
  return { verdict: 'FAIL', findings, coerced: true }
}
return { verdict: result.verdict, findings }
