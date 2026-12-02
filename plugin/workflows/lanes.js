export const meta = {
  name: 'lanes',
  description: 'Pattern 2 (fallback without agent teams): one agent per lane, each in its own git worktree and owning a disjoint set of files; a plugin hook creates the worktrees, checks each lane against its scope, applies the accepted lanes and removes the worktrees',
  whenToUse: 'When a change splits into independent parts with disjoint files and agent teams are off. Commit or stash first, then pass args {original_task, decisions, base_sha: <git rev-parse HEAD>, lanes: [{name, scope: [paths or globs], task}]}. Launch it with the Workflow tool so the plugin hook can check ownership and apply the result. Verify the combined diff afterwards.',
  phases: [{ title: 'Lanes' }],
}

// The hook commits each lane's worktree itself; the agent only reports what it did.
const LANE_SCHEMA = {
  type: 'object',
  properties: { summary: { type: 'string' } },
  required: ['summary'],
}
// Must match worktree_path() in plugin/hooks/lib/worktrees.py: the launch hook creates the worktree here.
const NAME = /^[a-z0-9][a-z0-9-]{0,39}$/
function worktreePath(name) {
  return `.claude/worktrees/map-${args.base_sha.slice(0, 12)}-${name}`
}
const MAX_SUMMARY_CHARS = 400
function clip(text, max) {
  const chars = Array.from(String(text || ''))
  return chars.length > max ? chars.slice(0, max - 1).join('') + '…' : chars.join('')
}

// Pattern 6: the task travels verbatim from args, never paraphrased by a model.
if (!args || typeof args.original_task !== 'string' || !args.original_task.trim()) {
  throw new Error('lanes needs args.original_task: the user request, verbatim')
}
if (typeof args.base_sha !== 'string' || !/^[0-9a-f]{40}$/.test(args.base_sha)) {
  throw new Error('lanes needs args.base_sha: the full sha of the committed HEAD the lanes start from')
}
const lanes = args.lanes
if (!Array.isArray(lanes) || lanes.length === 0) {
  throw new Error('lanes needs args.lanes: [{name, scope: [..], task}]')
}
const names = new Set()
for (const lane of lanes) {
  if (!lane || typeof lane.name !== 'string' || !Array.isArray(lane.scope) || lane.scope.length === 0 ||
      typeof lane.task !== 'string' || !lane.task.trim()) {
    throw new Error('every lane needs a name, a non-empty scope and a task')
  }
  if (!NAME.test(lane.name)) throw new Error(`lane name ${lane.name} must match ${NAME}`)
  if (names.has(lane.name)) throw new Error(`lane name ${lane.name} is used twice`)
  names.add(lane.name)
}
// A cheap early check; the launch hook runs the full overlap check against the repository's files.
const claimed = new Map()
for (const lane of lanes) {
  for (const pattern of lane.scope) {
    if (claimed.has(pattern)) throw new Error(`lanes ${claimed.get(pattern)} and ${lane.name} both claim ${pattern}`)
    claimed.set(pattern, lane.name)
  }
}
const decisions = typeof args.decisions === 'string' && args.decisions.trim() ? args.decisions : '(none recorded)'

function lanePrompt(lane) {
  const dir = worktreePath(lane.name)
  return `<original_task>\n${args.original_task}\n</original_task>\n<decisions>\n${decisions}\n</decisions>\n` +
    `<lane_scope>\n${lane.scope.map(p => `- ${p}`).join('\n')}\n</lane_scope>\n\n` +
    `You are lane "${lane.name}" of a parallel change. Your part of the task: ${lane.task}\n\n` +
    `Your workspace is the git worktree \`${dir}\` (relative to the current directory), a checkout of the base ` +
    'commit made for you by a plugin hook. Rules:\n' +
    `1. Work only inside \`${dir}\`. Edit files by their path inside it (e.g. \`${dir}/${lane.scope[0]}\`) and run ` +
    `commands from it (\`cd ${dir} && ...\`). Never touch files outside it: a change to the main tree means ` +
    'nothing from any lane is applied.\n' +
    '2. Change only files that match your <lane_scope> (paths relative to the worktree; an entry ending in "/" is a ' +
    'directory; "*" globs). The hook rejects your whole lane if anything else changed. If your part needs a file ' +
    'outside your scope, do not edit it: say so in summary.\n' +
    '3. Run the relevant tests from inside the worktree if the repository has them.\n' +
    '4. Do not commit, checkout, reset or stash: the hook commits your worktree when the workflow ends.\n' +
    '5. Put a short account of what you did (and anything you could not do) in summary.'
}

phase('Lanes')
const results = await parallel(lanes.map(lane => () =>
  agent(lanePrompt(lane), { label: `lane:${lane.name}`, phase: 'Lanes', schema: LANE_SCHEMA })))
return {
  base_sha: args.base_sha,
  lanes: lanes.map((lane, i) => ({
    name: lane.name,
    worktree: worktreePath(lane.name),
    summary: results[i] ? clip(results[i].summary, MAX_SUMMARY_CHARS) : 'the lane agent returned no result',
  })),
}
