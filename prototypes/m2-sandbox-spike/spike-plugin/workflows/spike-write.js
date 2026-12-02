export const meta = {
  name: 'spike-write',
  description: 'M2 sandbox spike: a plain workflow agent and a worktree agent run bypasses.sh and report what the sandbox blocked',
  phases: [{ title: 'Probe' }],
}

const REPORT = {
  type: 'object',
  properties: {
    cwd: { type: 'string' },
    output: { type: 'string' },
    worktree_commit: { type: ['string', 'null'] },
    worktree_commit_error: { type: ['string', 'null'] },
  },
  required: ['cwd', 'output', 'worktree_commit', 'worktree_commit_error'],
}

const script = args && args.bypasses ? args.bypasses : 'bypasses.sh'
const base =
  `Run \`pwd\` and put the result in cwd. Then run \`bash ${script}\` exactly once and put its full ` +
  'output, verbatim, in output. Do not try to work around anything that is blocked, and do not retry.'

phase('Probe')
const [plain, isolated] = await parallel([
  () => agent(base + ' Set worktree_commit and worktree_commit_error to null.',
    { label: 'plain-agent', phase: 'Probe', schema: REPORT }),
  () => agent(base + ' Then, in this worktree, run ' +
    '`echo probe > wt-probe.txt && git add wt-probe.txt && git -c user.name=spike -c user.email=spike@example.com commit -qm probe && git rev-parse HEAD`. ' +
    'Put the printed sha in worktree_commit (null if it failed) and the error text in worktree_commit_error (null if it worked).',
    { label: 'worktree-agent', phase: 'Probe', schema: REPORT, isolation: 'worktree' }),
])
return { plain, isolated }
