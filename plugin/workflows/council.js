export const meta = {
  name: 'council',
  description: 'Pattern 4 (Blind Council): 2-5 Claude seats with different models, efforts and stances propose under one schema; fresh voters rank the other proposals under seeded anonymous labels (own proposal never on the ballot); code tallies Borda with a recorded tie-break; a synthesizer writes the decision; a plugin hook re-counts the vote before recording it',
  whenToUse: 'For an open design decision with several defensible answers (architecture, API shape, migration strategy) where independent proposals and a blind vote are worth about 7 agent calls. Launch it with the Workflow tool and args {original_task, decisions?, question, seed: <integer>, seats?: [{model, effort, stance}]}. The plugin hook returns the exact <decisions> block to use afterwards.',
  phases: [{ title: 'Propose' }, { title: 'Vote' }, { title: 'Synthesize' }],
}

const MODELS = ['opus', 'sonnet', 'haiku', 'fable']
const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max']
const DEFAULT_SEATS = [
  { model: 'opus', effort: 'high', stance: 'pragmatist' },
  { model: 'sonnet', effort: 'medium', stance: 'minimalist' },
  { model: 'sonnet', effort: 'medium', stance: 'risk-first' },
]
// Length caps are enforced in code (clip(), fits()), never in a schema: the harness validates schema
// constraints itself, retries 5 times and then throws, so an over-long field would lose a seat or kill
// the run instead of being clipped or shortened (run wf_45c234f9-11e).
const CAPS = { title: 120, approach: 1500, tradeoffs: 600, risks: 600 }
const MODEL_WORDS = ['opus', 'sonnet', 'haiku', 'fable', 'claude']
const PROPOSAL_SCHEMA = {
  type: 'object',
  properties: Object.fromEntries(Object.keys(CAPS).map(k => [k, { type: 'string' }])),
  required: Object.keys(CAPS),
}

function clip(text, max) {
  const chars = Array.from(String(text || ''))
  return chars.length > max ? chars.slice(0, max - 1).join('') + '…' : chars.join('')
}
// Seeded shuffle (CLAUDE.md rule 8): Math.random() is not available in workflows. Must match
// mulberry32()/shuffle() in plugin/hooks/lib/council.py, which re-derives the labels.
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
  throw new Error('council needs args.original_task: the user request, verbatim')
}
if (typeof args.question !== 'string' || !args.question.trim()) {
  throw new Error('council needs args.question: the decision to make')
}
if (!Number.isInteger(args.seed)) throw new Error('council needs args.seed: an integer')
if (args.decisions !== undefined && typeof args.decisions !== 'string') {
  throw new Error('council: args.decisions must be a string')
}
const seats = args.seats === undefined ? DEFAULT_SEATS : args.seats
if (!Array.isArray(seats) || seats.length < 2 || seats.length > 5 || !seats.every(s =>
  s && MODELS.includes(s.model) && EFFORTS.includes(s.effort) &&
  typeof s.stance === 'string' && s.stance.trim() && s.stance.length <= 200)) {
  throw new Error('council: args.seats must be 2 to 5 {model, effort, stance} with model in ' +
    MODELS.join('/') + ', effort in ' + EFFORTS.join('/') + ' and a stance of at most 200 characters')
}
const decisions = typeof args.decisions === 'string' && args.decisions.trim() ? args.decisions : '(none recorded)'
const context = `<original_task>\n${args.original_task}\n</original_task>\n<decisions>\n${decisions}\n</decisions>\n\n` +
  `Question to decide:\n${args.question}\n\n`

function proposerPrompt(seat) {
  return context +
    `Propose one answer to the question, arguing from this stance: ${seat.stance}.\n` +
    'Ground it in the repository (read what you need; change nothing). Fill every field of the schema: a short title, ' +
    'the approach, its tradeoffs and its risks. Longer fields are cut at ' +
    Object.entries(CAPS).map(([k, max]) => `${k} ${max}`).join(', ') +
    ' characters. Do not name yourself, your model or your stance anywhere in the ' +
    'proposal: other agents will judge it without knowing who wrote it.'
}

phase('Propose')
// A seat whose agent fails (the harness gives up after repeated schema errors) gets one fresh agent, under the
// same seat index, before it is dropped: a lost seat leaves 2 proposals (smoke test 2026-12-12, js-council).
const proposals = await parallel(seats.map((seat, i) => async () => {
  const opts = {
    label: `propose:seat-${i}`, phase: 'Propose', agentType: 'multi-agent-patterns:council-seat',
    model: seat.model, effort: seat.effort, schema: PROPOSAL_SCHEMA,
  }
  return (await agent(proposerPrompt(seat), opts)) || agent(proposerPrompt(seat), { ...opts, label: `${opts.label}:retry` })
}))

// Anonymize in code: no agent relays or paraphrases a proposal (teams-lab T4).
const words = MODEL_WORDS.concat(seats.map(s => s.stance.trim()))
const pattern = new RegExp('(?<![\\w-])(' + words.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')(?![\\w-])', 'gi')
let redactions = 0
function redact(text) {
  return text.replace(pattern, () => { redactions++; return '[redacted]' })
}
const proposing = seats.map((_, i) => i).filter(i => proposals[i])
if (proposing.length < 2) {
  return { status: 'too_few_proposals', seed: args.seed, proposing, redactions, winner: null, decision: null }
}
// Not letters: questions often list their options as A), B), C) (smoke test 2026-12-12). Must match LABELS in
// plugin/hooks/lib/council.py.
const LABELS = ['P1', 'P2', 'P3', 'P4', 'P5']
const labelOf = {}
shuffle(proposing, args.seed).forEach((seat, k) => { labelOf[seat] = LABELS[k] })
const labels = proposing.map(i => labelOf[i]).sort()
const shown = {}
for (const i of proposing) {
  shown[labelOf[i]] = Object.fromEntries(Object.keys(CAPS).map(k => [k, redact(clip(proposals[i][k], CAPS[k]))]))
}

function block(label) {
  const p = shown[label]
  return `<proposal label="${label}">\ntitle: ${p.title}\napproach: ${p.approach}\ntradeoffs: ${p.tradeoffs}\n` +
    `risks: ${p.risks}\n</proposal>`
}
// A voter gets no stance: only the task, the ballot instructions and the other proposals.
function voterPrompt(others) {
  return context +
    `Rank these ${others.length} proposals for the question above, best first, on merit: how well each fulfils ` +
    '<original_task> and <decisions>, how sound it is for this repository, and how honest it is about its risks. ' +
    'Their authors are unknown and their order is arbitrary. Read the repository if you need to; change nothing. ' +
    'Return every label exactly once.\n\n' + others.map(block).join('\n\n')
}
function rotate(items, n) {
  const k = items.length ? n % items.length : 0
  return items.slice(k).concat(items.slice(0, k))
}

// Every seat votes, a seat without a proposal on all of them. With only proposing seats voting, 2 proposals
// always tie (each voter can rank only the other one) and the seed decides (smoke test 2026-12-12).
phase('Vote')
const voters = seats.map((_, i) => i)
const ballots = await parallel(voters.map((seat, pos) => () => {
  const others = rotate(labels.filter(l => l !== labelOf[seat]), pos)
  return agent(voterPrompt(others), {
    label: `vote:seat-${seat}`, phase: 'Vote', agentType: 'multi-agent-patterns:council-seat',
    model: seats[seat].model, effort: seats[seat].effort,
    schema: {
      type: 'object',
      properties: {
        ranking: { type: 'array', items: { type: 'string', enum: others }, minItems: others.length, maxItems: others.length },
        reason: { type: 'string' },
      },
      required: ['ranking', 'reason'],
    },
  })
}))

// Tally in code (Borda; must match tally() in plugin/hooks/lib/council.py, which re-counts it). A ballot is
// valid only if it ranks every other label exactly once and never the voter's own (CLAUDE.md rule 8).
const MIN_BALLOTS = 2
const scores = Object.fromEntries(labels.map(l => [l, 0]))
const firstPlaces = Object.fromEntries(labels.map(l => [l, 0]))
const ballotRecords = voters.map((seat, pos) => {
  const own = labelOf[seat]
  const others = labels.filter(l => l !== own)
  const ranking = ballots[pos] && Array.isArray(ballots[pos].ranking) ? ballots[pos].ranking.map(String) : null
  const valid = !!ranking && ranking.length === others.length && new Set(ranking).size === ranking.length &&
    ranking.every(l => others.includes(l))
  if (valid) {
    ranking.forEach((l, k) => { scores[l] += ranking.length - k })
    firstPlaces[ranking[0]] += 1
  }
  return { voter: seat, ranking, valid }
})
const validCount = ballotRecords.filter(b => b.valid).length
let winner = null
let tieBreak = null
if (validCount >= MIN_BALLOTS) {
  const top = Math.max(...labels.map(l => scores[l]))
  let tied = labels.filter(l => scores[l] === top)
  tieBreak = 'none'
  if (tied.length > 1) {
    const most = Math.max(...tied.map(l => firstPlaces[l]))
    const byFirsts = tied.filter(l => firstPlaces[l] === most)
    if (byFirsts.length === 1) {
      tieBreak = 'first_places'
      tied = byFirsts
    } else {
      tieBreak = 'seed'
      tied = shuffle(byFirsts.slice().sort(), args.seed)
    }
  }
  winner = tied[0]
}

// Synthesize from the winning proposal. Losing proposals reach the synthesizer only as dissent (title and
// risks) with the voters' reasons; it never learns the mapping.
// 1600 is set from measured lengths (Verma, arXiv 2610.33949): asked for about 900, five synthesizers in the
// smoke test (2026-12-12) wrote 1041 to 1396; at 1200, three of five went over. Must match lib/council.py.
const DECISION_CHARS = 1600
const LIST_ITEMS = 5
const ITEM_CHARS = 300
function synthPrompt() {
  const dissent = labels.filter(l => l !== winner).map(l => `- ${l}: ${shown[l].title} (risks: ${shown[l].risks})`)
  const reasons = ballotRecords.filter(b => b.valid).map((b, k) =>
    `- voter ${k + 1} ranked ${b.ranking.join(' > ')}: ${redact(clip(ballots[voters.indexOf(b.voter)].reason, ITEM_CHARS))}`)
  return context +
    `A blind vote picked proposal ${winner} (Borda points: ${labels.map(l => `${l} ${scores[l]}`).join(', ')}; ` +
    `tie-break: ${tieBreak}).\n\n${block(winner)}\n\nOther proposals:\n${dissent.join('\n')}\n\n` +
    `Voters' reasons:\n${reasons.join('\n') || '(none)'}\n\n` +
    `Write the decision from proposal ${winner}: what will be done, in about 900 characters (${DECISION_CHARS} is a ` +
    'hard limit), concrete ' +
    'enough to hand to the people who implement it. Do not switch to another proposal. Put ideas from the other ' +
    'proposals and the voters\' objections in dissent, and anything only a human can settle in open_questions. ' +
    'Write dissent and open_questions as plain text, one point per line (an empty string when there is none). ' +
    'Read the repository if you need to; change nothing.'
}
// dissent and open_questions are plain text, one point per line: as arrays, every first synthesizer call in the
// smoke test (5 of 5) wrote invalid JSON at the first array (bare text or XML parameter tags), and only the
// harness's re-prompt saved it. An array is still accepted.
function clipList(items) {
  const list = Array.isArray(items) ? items
    : typeof items === 'string' ? items.split('\n').map(t => t.replace(/^\s*(?:[-*•]|\d+[.)])\s+/, '').trim()) : []
  return list.filter(t => typeof t === 'string' && t.trim()).slice(0, LIST_ITEMS).map(t => clip(t, ITEM_CHARS))
}
const SYNTH_SCHEMA = {
  type: 'object',
  properties: {
    decision: { type: 'string' },
    dissent: { type: 'string' },
    open_questions: { type: 'string' },
  },
  required: ['decision', 'dissent', 'open_questions'],
}
// Counted in code points, like len() in plugin/hooks/lib/council.py, which rejects a longer decision.
function fits(s) {
  return !!(s && typeof s.decision === 'string' && s.decision.trim() && Array.from(s.decision).length <= DECISION_CHARS)
}
function synthesize(prompt, label) {
  return agent(prompt, {
    label, phase: 'Synthesize', agentType: 'multi-agent-patterns:council-synthesizer', effort: 'medium', schema: SYNTH_SCHEMA,
  })
}
let synthesis = null
if (winner !== null) {
  phase('Synthesize')
  synthesis = await synthesize(synthPrompt(), 'synthesize')
  // The decision is never cut mid-text: an over-long one is asked once to shorten (council-mechanics run 3).
  if (synthesis && typeof synthesis.decision === 'string' && !fits(synthesis)) {
    synthesis = await synthesize(synthPrompt() + `\n\nYour previous decision was ${Array.from(synthesis.decision).length} ` +
      `characters, over the limit. Shorten it to at most ${DECISION_CHARS} characters and keep the winning ` +
      `proposal's substance:\n${synthesis.decision}`, 'synthesize:retry')
  }
}
const decided = fits(synthesis)

// The label -> seat mapping is revealed only now, after every ballot is in.
const mapping = Object.fromEntries(labels.map(l => {
  const seat = proposing.find(i => labelOf[i] === l)
  return [l, { seat, model: seats[seat].model, effort: seats[seat].effort }]
}))
return {
  status: winner === null ? 'no_quorum' : decided ? 'decided' : 'no_synthesis',
  seed: args.seed, proposing, mapping, ballots: ballotRecords, invalid_ballots: ballotRecords.length - validCount,
  scores, first_places: firstPlaces, winner, tie_break: tieBreak, redactions,
  titles: Object.fromEntries(labels.map(l => [l, shown[l].title])),
  decision: decided ? synthesis.decision : null,
  dissent: decided ? clipList(synthesis.dissent) : [],
  open_questions: decided ? clipList(synthesis.open_questions) : [],
}
