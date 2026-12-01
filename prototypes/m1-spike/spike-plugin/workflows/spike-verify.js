export const meta = {
  name: 'spike-verify',
  description: 'M1 spike: one fresh subagent returns a schema-bound verdict; the script adds a marker the subagent never sees',
  phases: [{ title: 'Verify' }],
}

phase('Verify')
const result = await agent(
  'Run `git status --porcelain` (read-only, do not edit anything). ' +
    'Return verdict PASS if the command succeeds, FAIL otherwise, and set marker to the literal string SUBAGENT_MARKER_Q3.',
  {
    label: 'spike-verifier',
    phase: 'Verify',
    schema: {
      type: 'object',
      properties: {
        verdict: { type: 'string', enum: ['PASS', 'FAIL'] },
        marker: { type: 'string' },
      },
      required: ['verdict', 'marker'],
    },
  },
)

// WF_RETURN_MARKER_Q3 only exists in the script's return value: any hook payload
// that contains it is carrying the workflow's final result.
return {
  verdict: result ? result.verdict : null,
  subagent_marker: result ? result.marker : null,
  wf_marker: 'WF_RETURN_MARKER_Q3',
}
