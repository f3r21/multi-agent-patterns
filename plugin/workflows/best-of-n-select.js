export const meta = {
  name: 'best-of-n-select',
  description: 'Pattern 3, step 2 of 2 (Evaluate + select): one fresh read-only evaluator per frozen candidate runs the visible tests and every case; code picks the winner by cases, a blind judge breaks ties; a plugin hook checks the copies and applies the winner\'s frozen commit',
  whenToUse: 'Only after multi-agent-patterns:best-of-n reported: launch it with the Workflow tool and exactly the args the plugin hook gave (the hook refuses any other).',
  phases: [{ title: 'Evaluate' }, { title: 'Judge' }],
}

const EVAL_SCHEMA = {
  type: 'object',
  properties: {
    visible_pass: { type: 'boolean' },
    cases: {
      type: 'array',
      items: {
        type: 'object',
        properties: { id: { type: 'string' }, pass: { type: 'boolean' }, excerpt: { type: 'string' } },
        required: ['id', 'pass', 'excerpt'],
      },
    },
  },
  required: ['visible_pass', 'cases'],
}
const MAX_EXCERPT_CHARS = 160
// The task-notification truncates <result> at about 8000 characters (v2.1.333); excerpts go first.
const RESULT_BUDGET = 7000
function clip(text, max) {
  const chars = Array.from(String(text || ''))
  return chars.length > max ? chars.slice(0, max - 1).join('') + '…' : chars.join('')
}
// Must match worktree_path() in plugin/hooks/lib/worktrees.py and copy_path()/cases_path() in lib/best_of_n.py.
function worktreePath(name) {
  return `.claude/worktrees/map-${args.base_sha.slice(0, 12)}-${name}`
}
// Seeded shuffle (CLAUDE.md rule 8): Math.random() is not available in workflows.
function mulberry32(seed) {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6D2B79F5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}
function shuffle(items, seed) {
  const out = items.slice()
  const rand = mulberry32(seed)
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(rand() * (i + 1))
    const tmp = out[i]
    out[i] = out[j]
    out[j] = tmp
  }
  return out
}

// Pattern 6: the task travels verbatim from args, never paraphrased by a model.
if (!args || typeof args.original_task !== 'string' || !args.original_task.trim()) {
  throw new Error('best-of-n-select needs args.original_task: launch it with the args the plugin hook gave')
}
if (typeof args.base_sha !== 'string' || !/^[0-9a-f]{40}$/.test(args.base_sha) || !Number.isInteger(args.seed) ||
    !Array.isArray(args.candidates) || args.candidates.length === 0 || !Array.isArray(args.cases) ||
    !['user', 'generated'].includes(args.cases_source) || typeof args.test_command !== 'string' ||
    typeof args.case_command !== 'string' || !args.case_command.includes('{case}')) {
  throw new Error('best-of-n-select needs the exact args the plugin hook gave after best-of-n')
}
for (const c of args.candidates) {
  if (!c || !/^c[0-9a-f]{6,}$/.test(c.label) || !Number.isInteger(c.lines)) {
    throw new Error('best-of-n-select: every candidate needs the label and lines the hook gave')
  }
}
const decisions = typeof args.decisions === 'string' && args.decisions.trim() ? args.decisions : '(none recorded)'
const context = `<original_task>\n${args.original_task}\n</original_task>\n<decisions>\n${decisions}\n</decisions>\n\n`
const labels = args.candidates.map(c => c.label)
const casesDir = worktreePath('cases')

// The evaluator sees one copy and its opaque label: never a model, an index or a ref.
function evaluatorPrompt(label) {
  const dir = worktreePath(`eval-${label}`)
  const caseLines = args.cases.map(id => `- ${id}: \`${args.case_command.split('{case}').join(`../${casesDir.split('/').pop()}/${id}`)}\``)
  return context +
    `You evaluate candidate ${label}, one implementation of the task above. It is checked out at \`${dir}\` ` +
    '(relative to the current directory). Run every command from that directory (`cd ' + dir + ' && ...`).\n\n' +
    `1. Visible tests: \`${args.test_command}\`. visible_pass is true only if it exits 0.\n` +
    (args.cases.length ? '2. Run each case on its own and report it by id; pass is true only if its command exits 0:\n' +
      caseLines.join('\n') + '\n' : '2. There are no cases to run.\n') +
    '3. Report a short excerpt of each case\'s output (the failure line if it failed).\n\n' +
    'Do not change anything: no edits, no new files, no git commands that write, and nothing in the case files. ' +
    'Running the commands may create caches such as __pycache__; that is fine. A plugin hook checks the copy and the ' +
    'cases afterwards, and any other change voids the whole selection.'
}

function judgePrompt(tied) {
  const lines = tied.map(label => `- ${label}: \`${worktreePath(`eval-${label}`)}\` (see \`git -C ${worktreePath(`eval-${label}`)} diff ${args.base_sha}\`)`)
  return context +
    'Several implementations of the task above passed exactly the same test cases. Pick the one that best fulfils ' +
    '<original_task> and <decisions>: correctness on cases the tests may miss first, then clarity and the smallest ' +
    'change that does the job. You do not know who wrote them, and their order is random.\n\n' +
    lines.join('\n') + '\n\n' +
    'Read the diffs and the code; you may run read-only commands. Do not change any file. Return the winning label ' +
    'and one sentence on why.'
}

phase('Evaluate')
const reports = await parallel(labels.map(label => () =>
  agent(evaluatorPrompt(label), { label: `evaluate:${label}`, phase: 'Evaluate', agentType: 'multi-agent-patterns:bon-evaluator', schema: EVAL_SCHEMA })))

// Selection is code, and the hook re-checks it from these per-case results (lib/best_of_n.py score()).
// A dead evaluator, or a case missing from a report, counts as failed.
const evaluated = labels.map((label, i) => {
  const report = reports[i]
  const cases = {}
  const failed = {}
  for (const id of args.cases) {
    const entry = report && Array.isArray(report.cases) ? report.cases.find(e => e && e.id === id) : null
    cases[id] = !!(entry && entry.pass === true)
    if (!cases[id]) failed[id] = entry ? clip(entry.excerpt, MAX_EXCERPT_CHARS) : 'not reported'
  }
  return { label, visible_pass: !!(report && report.visible_pass === true), cases, failed }
})
const suspect = args.cases_source === 'generated' ? args.cases.filter(id => evaluated.every(e => !e.cases[id])) : []
const counted = args.cases.filter(id => !suspect.includes(id))
for (const e of evaluated) {
  e.score = counted.filter(id => e.cases[id]).length
  e.eligible = e.visible_pass
}
const eligible = evaluated.filter(e => e.eligible)
const top = eligible.length ? Math.max(...eligible.map(e => e.score)) : null
const tied = eligible.filter(e => e.score === top).map(e => e.label).sort()
let pairs = 0
let ties = 0
for (let i = 0; i < evaluated.length; i++) {
  for (let j = i + 1; j < evaluated.length; j++) {
    pairs++
    if (evaluated[i].score === evaluated[j].score) ties++
  }
}
const discriminating = counted.filter(id => {
  const n = evaluated.filter(e => e.cases[id]).length
  return n > 0 && n < evaluated.length
}).length

let winner = null
let decidedBy = 'none'
let judgeReason = null
if (tied.length === 1) {
  winner = tied[0]
  decidedBy = 'cases'
} else if (tied.length > 1) {
  phase('Judge')
  const order = shuffle(tied, args.seed)
  const verdict = await agent(judgePrompt(order), {
    label: 'judge', phase: 'Judge', agentType: 'multi-agent-patterns:bon-judge',
    schema: { type: 'object', properties: { winner: { type: 'string', enum: order }, reason: { type: 'string' } }, required: ['winner', 'reason'] },
  })
  if (verdict && tied.includes(verdict.winner)) {
    winner = verdict.winner
    decidedBy = 'judge'
    judgeReason = clip(verdict.reason, 300)
  } else {
    // No usable judgment: fewest changed lines (counted by the hook), then the lowest label.
    const lines = Object.fromEntries(args.candidates.map(c => [c.label, c.lines]))
    winner = tied.slice().sort((a, b) => lines[a] - lines[b] || (a < b ? -1 : 1))[0]
    decidedBy = 'lines'
  }
}

const result = {
  base_sha: args.base_sha,
  winner,
  decided_by: decidedBy,
  judge_reason: judgeReason,
  cases_source: args.cases_source,
  suspect_cases: suspect,
  tie_rate: pairs ? Math.round((ties / pairs) * 10000) / 10000 : 0,
  discriminating_cases: discriminating,
  warning: discriminating === 0 ? 'evaluator did not discriminate' : null,
  candidates: evaluated,
}
if (JSON.stringify(result).length > RESULT_BUDGET) {
  for (const e of evaluated) e.failed = Object.fromEntries(Object.keys(e.failed).map(id => [id, '']))
}
return result
