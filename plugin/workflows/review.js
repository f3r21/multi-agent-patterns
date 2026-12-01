export const meta = {
  name: 'review',
  description: 'Review uncommitted code changes: security, simplicity and edge-case specialists find issues, a fresh verifier checks each one, and the result is APPROVE or CHANGES_REQUESTED',
  whenToUse: "When asked to review, audit or check a change or diff before accepting it (e.g. 'review these changes'). Pass args {original_task: the request the change implements, verbatim, decisions?}. Launch it with the Workflow tool and wait for its result.",
  phases: [{ title: 'Find' }, { title: 'Verify' }],
}

// Most severe first. The verdict hook applies the same rules again (plugin/hooks/on_verdict.py).
const SEVERITIES = ['blocker', 'major', 'nit']
const BLOCKING = ['blocker', 'major']
const DIMENSIONS = ['security', 'simplicity', 'edge-case']
const MAX_PER_DIMENSION = 5
// A refutation needs at least this much evidence; must match MIN_EVIDENCE_CHARS in on_verdict.py.
const MIN_EVIDENCE_CHARS = 20

const FINDINGS_SCHEMA = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          file: { type: 'string' },
          line: { type: ['integer', 'null'] },
          severity: { type: 'string', enum: SEVERITIES },
          issue: { type: 'string' },
          evidence: { type: 'string' },
        },
        required: ['file', 'line', 'severity', 'issue', 'evidence'],
      },
    },
  },
  required: ['findings'],
}

const CHECK_SCHEMA = {
  type: 'object',
  properties: {
    confirmed: { type: 'boolean' },
    severity: { type: 'string', enum: SEVERITIES },
    evidence: { type: 'string', minLength: MIN_EVIDENCE_CHARS },
  },
  required: ['confirmed', 'severity', 'evidence'],
}

// Pattern 6: the task travels verbatim from args, never paraphrased by a model.
if (!args || typeof args.original_task !== 'string' || !args.original_task.trim()) {
  throw new Error('review needs args.original_task: the user request, verbatim')
}
const decisions = typeof args.decisions === 'string' && args.decisions.trim() ? args.decisions : '(none recorded)'
const context = `<original_task>\n${args.original_task}\n</original_task>\n<decisions>\n${decisions}\n</decisions>\n\n`

const rank = s => SEVERITIES.indexOf(s)
const lessSevere = (a, b) => (rank(a) >= rank(b) ? a : b)
const bySeverity = (a, b) => rank(a.severity) - rank(b.severity)

// Labels never use 'verifier': that label marks Pattern 1 runs in the journal (hooks/lib/journal.py).
async function check(dimension, finding, i) {
  const prompt =
    context +
    `A ${dimension} reviewer reported this finding about the current working-tree changes:\n` +
    `${JSON.stringify(finding, null, 2)}\n\n` +
    `Reproduce or refute it against the code. Rate its severity with the ${dimension} rubric ` +
    '(blocker / major / nit) of the multi-agent-patterns:' + dimension + '-reviewer agent.'
  const opts = { label: `check:${dimension}:${i}`, phase: 'Verify', agentType: 'multi-agent-patterns:finding-verifier', schema: CHECK_SCHEMA }
  const first = await agent(prompt, opts)
  return first || agent(prompt, { ...opts, label: `${opts.label}:retry` })
}

// Enforced in code: confirmed keeps the less severe rating; a refutation without real evidence,
// or no answer after the retry, leaves the finding unverified with the reviewer's severity.
function classify(dimension, finding, result) {
  const base = {
    dimension, file: finding.file, line: finding.line, issue: finding.issue, evidence: finding.evidence,
    finder_severity: finding.severity,
    verifier_severity: result ? result.severity : null,
    verifier_evidence: result && typeof result.evidence === 'string' ? result.evidence.trim() : null,
  }
  if (result && result.confirmed === true) {
    return { ...base, status: 'confirmed', severity: lessSevere(finding.severity, result.severity) }
  }
  if (result && result.confirmed === false && base.verifier_evidence.length >= MIN_EVIDENCE_CHARS) {
    return { ...base, status: 'refuted', severity: finding.severity }
  }
  return { ...base, status: 'unverified', severity: finding.severity }
}

const results = await pipeline(
  DIMENSIONS,
  dimension => agent(context + 'Review the current working-tree changes in your dimension.', {
    label: `review:${dimension}`, phase: 'Find', agentType: `multi-agent-patterns:${dimension}-reviewer`, schema: FINDINGS_SCHEMA,
  }),
  async (found, dimension) => {
    if (!found) {
      throw new Error(`no findings from the ${dimension} reviewer`)
    }
    const sorted = [...found.findings].sort(bySeverity)
    const kept = sorted.slice(0, MAX_PER_DIMENSION)
    const capped = sorted.slice(MAX_PER_DIMENSION)
    if (capped.length) {
      log(`${dimension}: ${capped.length} finding(s) over the cap of ${MAX_PER_DIMENSION} were not verified`)
    }
    const checks = await parallel(kept.map((f, i) => () => check(dimension, f, i)))
    return {
      classified: kept.map((f, i) => classify(dimension, f, checks[i])),
      capped: capped.length,
      capped_blocking: capped.filter(f => BLOCKING.includes(f.severity)).length,
    }
  },
)

// A dimension with no result was not reviewed: an APPROVE would misstate the coverage.
const missing = DIMENSIONS.filter((_, i) => !results[i])
if (missing.length) {
  throw new Error(`review incomplete: no result for ${missing.join(', ')}`)
}

const all = results.flatMap(r => r.classified)
const findings = all.filter(f => f.status !== 'refuted').sort(bySeverity)
const refuted = all.filter(f => f.status === 'refuted')
const capped = results.reduce((n, r) => n + r.capped, 0)
const cappedBlocking = results.reduce((n, r) => n + r.capped_blocking, 0)

// The verdict is derived here, never taken from a model. Unverified and capped blocker/major
// findings count as blocking: a finding nobody could check never yields an APPROVE.
const blocking = cappedBlocking > 0 || findings.some(f => BLOCKING.includes(f.severity))
return {
  verdict: blocking ? 'CHANGES_REQUESTED' : 'APPROVE',
  findings,
  refuted,
  unverified: findings.filter(f => f.status === 'unverified').length,
  capped,
  capped_blocking: cappedBlocking,
}
