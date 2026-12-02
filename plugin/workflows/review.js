export const meta = {
  name: 'review',
  description: 'Review uncommitted code changes: security, simplicity and edge-case specialists find issues, a fresh verifier checks each one, and the result is APPROVE or CHANGES_REQUESTED',
  whenToUse: "When asked to review, audit or check a change or diff before accepting it (e.g. 'review these changes'). Pass args {original_task: the request the change implements, verbatim, decisions?, diff_base?} (diff_base: only in a super-team run, the base commit its hook gave you). Launch it with the Workflow tool and wait for its result.",
  phases: [{ title: 'Find' }, { title: 'Verify' }],
}

// Most severe first. The verdict hook applies the same rules again (plugin/hooks/on_verdict.py).
const SEVERITIES = ['blocker', 'major', 'nit']
const BLOCKING = ['blocker', 'major']
const DIMENSIONS = ['security', 'simplicity', 'edge-case']
const MAX_PER_DIMENSION = 5
// A refutation needs at least this much evidence; must match MIN_EVIDENCE_CHARS in on_verdict.py.
const MIN_EVIDENCE_CHARS = 20
// The task-notification truncates <result> at about 8000 characters (observed in v2.1.333), and a
// truncated result does not parse. Text fields start at MAX_FIELD_CHARS and shrink until the
// result fits RESULT_BUDGET. The verdict hook can still read an oversized result from the
// workflow record (plugin/hooks/on_verdict.py).
const MAX_FIELD_CHARS = 400
const MIN_FIELD_CHARS = 60
const RESULT_BUDGET = 7000
const TEXT_FIELDS = ['issue', 'evidence', 'verifier_evidence']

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
    // No minLength: the harness enforces schema constraints itself and throws after 5 retries, which
    // would turn a short confirmation into an unverified finding. classify() requires
    // MIN_EVIDENCE_CHARS only where it matters, for a refutation (run wf_45c234f9-11e).
    evidence: { type: 'string' },
  },
  required: ['confirmed', 'severity', 'evidence'],
}

// Pattern 6: the task travels verbatim from args, never paraphrased by a model.
if (!args || typeof args.original_task !== 'string' || !args.original_task.trim()) {
  throw new Error('review needs args.original_task: the user request, verbatim')
}
const decisions = typeof args.decisions === 'string' && args.decisions.trim() ? args.decisions : '(none recorded)'
// ADR-0007: in a super-team run the change is diff_base..working tree (commits between rounds included);
// the hook checks diff_base against the run's base_sha. Otherwise it is the working tree vs HEAD.
if (args.diff_base !== undefined && !(typeof args.diff_base === 'string' && /^[0-9a-f]{40}$/.test(args.diff_base))) {
  throw new Error('args.diff_base must be a full 40-character commit sha')
}
const base = args.diff_base || 'HEAD'
const diffLine = `The change to check is \`git diff ${base}\` plus the untracked files in \`git status --short\`` +
  (args.diff_base ? `: it includes every commit since ${base}, not only the uncommitted changes.` : '.')
const context = `<original_task>\n${args.original_task}\n</original_task>\n<decisions>\n${decisions}\n</decisions>\n\n${diffLine}\n\n`

// Counts code points, like Python's len(), so the hook could reproduce the cut.
function clip(text, max) {
  const chars = Array.from(text)
  return chars.length > max ? chars.slice(0, max - 1).join('') + '\u2026' : text
}

function clipFields(f, max) {
  const out = { ...f }
  for (const k of TEXT_FIELDS) {
    if (typeof out[k] === 'string') out[k] = clip(out[k], max)
  }
  return out
}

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
function build(max) {
  return {
    verdict: blocking ? 'CHANGES_REQUESTED' : 'APPROVE',
    findings: findings.map(f => clipFields(f, max)),
    refuted: refuted.map(f => clipFields(f, max)),
    unverified: findings.filter(f => f.status === 'unverified').length,
    capped,
    capped_blocking: cappedBlocking,
  }
}
let max = MAX_FIELD_CHARS
let out = build(max)
while (JSON.stringify(out).length > RESULT_BUDGET && max > MIN_FIELD_CHARS) {
  max = Math.max(MIN_FIELD_CHARS, Math.floor(max * 0.8))
  out = build(max)
}
return out
