export const meta = {
  name: 'best-of-n',
  description: 'Pattern 3, step 1 of 2 (Generate): N candidates implement the same task independently, each in its own git worktree, plus a case-writer when no hidden tests are given; a plugin hook then freezes each candidate as a commit and hands out the args for best-of-n-select',
  whenToUse: 'When one task has a reliable way to tell a better solution from a worse one (hidden or generated test cases) and trying it several times is worth N times the cost. Commit or stash first, then pass args {original_task, decisions, base_sha: <git rev-parse HEAD>, seed: <integer>, test_command, case_command (contains {case}), models?, hidden_tests?, extra_candidates?}. Launch it with the Workflow tool; when its result arrives, launch multi-agent-patterns:best-of-n-select with exactly the args the plugin hook gives.',
  phases: [{ title: 'Generate' }],
}

// The hook commits each candidate's worktree itself; the agent only reports what it did.
const CANDIDATE_SCHEMA = {
  type: 'object',
  properties: { summary: { type: 'string' } },
  required: ['summary'],
}
// Must match CASE_NAME, MAX_CASES and MAX_CASE_BYTES in plugin/hooks/lib/best_of_n.py: the hook drops the
// whole set if any case breaks them.
const CASE_NAME = '^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$'
const MAX_CASES = 16
const CASES_SCHEMA = {
  type: 'object',
  properties: {
    cases: {
      type: 'array',
      maxItems: MAX_CASES,
      items: {
        type: 'object',
        properties: { name: { type: 'string', pattern: CASE_NAME }, content: { type: 'string' } },
        required: ['name', 'content'],
      },
    },
  },
  required: ['cases'],
}
const MODELS = ['opus', 'sonnet', 'haiku', 'fable']
const DEFAULT_MODELS = ['opus', 'sonnet', 'sonnet']
const MAX_SUMMARY_CHARS = 400
function clip(text, max) {
  const chars = Array.from(String(text || ''))
  return chars.length > max ? chars.slice(0, max - 1).join('') + '…' : chars.join('')
}
// Must match worktree_path() in plugin/hooks/lib/worktrees.py: the launch hook creates the worktree here.
function worktreePath(name) {
  return `.claude/worktrees/map-${args.base_sha.slice(0, 12)}-${name}`
}

// Pattern 6: the task travels verbatim from args, never paraphrased by a model.
if (!args || typeof args.original_task !== 'string' || !args.original_task.trim()) {
  throw new Error('best-of-n needs args.original_task: the user request, verbatim')
}
if (typeof args.base_sha !== 'string' || !/^[0-9a-f]{40}$/.test(args.base_sha)) {
  throw new Error('best-of-n needs args.base_sha: the full sha of the committed HEAD the candidates start from')
}
if (!Number.isInteger(args.seed)) throw new Error('best-of-n needs args.seed: an integer')
if (typeof args.test_command !== 'string' || !args.test_command.trim()) {
  throw new Error('best-of-n needs args.test_command: the command that runs the visible tests')
}
if (typeof args.case_command !== 'string' || !args.case_command.includes('{case}')) {
  throw new Error('best-of-n needs args.case_command: the command that runs one case file, with {case} for its path')
}
const models = args.models === undefined ? DEFAULT_MODELS : args.models
if (!Array.isArray(models) || !models.every(m => MODELS.includes(m))) {
  throw new Error(`best-of-n args.models must be a list of ${MODELS.join(', ')}`)
}
const hidden = Array.isArray(args.hidden_tests) && args.hidden_tests.length > 0
const decisions = typeof args.decisions === 'string' && args.decisions.trim() ? args.decisions : '(none recorded)'
const context = `<original_task>\n${args.original_task}\n</original_task>\n<decisions>\n${decisions}\n</decisions>\n\n`

// Every candidate gets the same prompt; only its worktree differs.
function candidatePrompt(dir) {
  return context +
    'You are one of several independent attempts at this task. Implement it completely and as well as you can.\n\n' +
    `Your workspace is the git worktree \`${dir}\` (relative to the current directory), a checkout of the base ` +
    'commit made for you by a plugin hook. Rules:\n' +
    `1. Work only inside \`${dir}\`: edit files by their path inside it and run commands from it (\`cd ${dir} && ...\`). ` +
    'Never touch files outside it: a change to the main tree means nothing is applied.\n' +
    '2. Do not read other directories under `.claude/worktrees/`, nor untracked or gitignored files of the main checkout.\n' +
    `3. Run the visible tests from inside the worktree: \`${args.test_command}\`.\n` +
    '4. Do not commit, checkout, reset or stash, and do not write under `.team/` or `.claude/`: the hook commits your ' +
    'worktree when the workflow ends, and a candidate that writes those paths is discarded.\n' +
    '5. Put a short account of what you did (and anything you could not do) in summary.'
}

function caseWriterPrompt() {
  return context +
    'Write hidden test cases for the task above. Several independent implementations of it will be scored by how many ' +
    'of your cases they pass, so each case must check one requirement that the task states explicitly, especially ' +
    'edge cases the repository\'s visible tests do not cover. Do not test anything the task does not ask for.\n\n' +
    'Read the repository in the current directory (it is at the base commit) to learn its layout and test style. ' +
    'Do not write or change any file: return the cases as structured output.\n\n' +
    `Each case is one file, run on its own from the root of an implementation with \`${args.case_command}\`, where ` +
    '{case} is the path to your file (outside the implementation\'s directory). It must exit 0 when the requirement ' +
    `is met and non-zero otherwise. The visible tests run with \`${args.test_command}\`. ` +
    `Return 1 to ${MAX_CASES} cases; file names must match ${CASE_NAME} and be unique.`
}

phase('Generate')
const thunks = models.map((model, i) => () =>
  agent(candidatePrompt(worktreePath(`cand-${i}`)), { label: `candidate:${i}`, phase: 'Generate', model, schema: CANDIDATE_SCHEMA }))
if (!hidden) {
  thunks.push(() => agent(caseWriterPrompt(), { label: 'case-writer', phase: 'Generate', schema: CASES_SCHEMA }))
}
const results = await parallel(thunks)
const writer = hidden ? null : results[models.length]
return {
  base_sha: args.base_sha,
  candidates: models.map((_, i) => ({
    index: i,
    summary: results[i] ? clip(results[i].summary, MAX_SUMMARY_CHARS) : 'the candidate agent returned no result',
  })),
  // The hook writes these files at the checkpoint, after every candidate has finished (ADR-0003).
  cases: writer && Array.isArray(writer.cases) ? writer.cases : null,
}
