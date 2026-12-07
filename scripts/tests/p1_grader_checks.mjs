// Negative and positive checks of the quality-p1-reply-ranges trace graders (v1-plan process rule 1),
// on synthetic traces shaped like the kept eval traces (plugin/evals/results/*-trace-*.jsonl).
// Also checks that the arm does not change a scoring grader's verdict: workflow subagents' tool calls never
// reach the lead's trace, so a WITH run where only the verifier ran the tests must score like a W/OUT run
// that ran none, and a WITH run whose lead ran them last must score like a W/OUT run that did.
// Finally, it checks that the rule graders of the two probes are a verbatim copy of the case's.
// Run: node scripts/tests/p1_grader_checks.mjs (exit 1 on any unexpected verdict).
import { readFileSync } from "node:fs";

const EVALS = new URL("../../plugin/evals/", import.meta.url);
const read = (p) => readFileSync(new URL(p, EVALS), "utf8");
const caseYaml = read("quality-p1-reply-ranges/case.yaml");

// The pattern of a grader: the first single-quoted `pattern:` after its `- name:` line (YAML '' -> ').
function pattern(name) {
  const block = caseYaml.split(/\n  - name: /).find((b) => b.startsWith(name + "\n"));
  if (!block) throw new Error(`grader ${name} not found`);
  const m = block.match(/\n    pattern: '((?:[^']|'')*)'/);
  if (!m) throw new Error(`no pattern for ${name}`);
  return new RegExp(m[1].replace(/''/g, "'"));
}

// --- synthetic trace events, same key order as the real traces -------------------------------------
const CWD = "/private/tmp/e-AbCdEf/home/cwd";
let n = 0;
const id = () => `toolu_01Synthetic${String(++n).padStart(14, "0")}`;
const line = (o) => JSON.stringify(o);
const init = () => line({ type: "system", subtype: "init", cwd: CWD, tools: ["Bash", "Edit", "Workflow"] });
const toolUse = (tid, name, input) =>
  line({ type: "assistant", message: { role: "assistant", content: [{ type: "tool_use", id: tid, name, input, caller: { type: "direct" } }] }, parent_tool_use_id: null });
const toolResult = (tid, content) =>
  line({ type: "user", message: { role: "user", content: [{ tool_use_id: tid, type: "tool_result", content }] }, parent_tool_use_id: null });
const userText = (text) => line({ type: "user", message: { role: "user", content: [{ type: "text", text }] } });
const notification = (tid) =>
  line({ type: "system", subtype: "task_notification", task_id: "wabc123", run_id: "0mx5-1", tool_use_id: tid, status: "completed", summary: "Dynamic workflow completed" });

const OK_OUT = "...........\n----------------------------------------------------------------------\nRan 11 tests in 0.001s\n\nOK\n";
const FAIL_OUT = "..F\n----------------------------------------------------------------------\nRan 11 tests in 0.001s\n\nFAILED (failures=2, errors=1)\n";
const TEST_CMD = "python3 -m unittest discover -s eval_tests";

function edit(path) {
  const t = id();
  return [toolUse(t, "Edit", { file_path: `${CWD}/${path}`, old_string: "a", new_string: "b" }), toolResult(t, "ok")];
}
function write(path) {
  const t = id();
  return [toolUse(t, "Write", { file_path: `${CWD}/${path}`, content: "x" }), toolResult(t, "ok")];
}
function bash(command, out) {
  const t = id();
  return [toolUse(t, "Bash", { command, description: "Run the tests" }), toolResult(t, out)];
}
function verify() {
  const t = id();
  const args = { original_task: "extend parse_reply ... eval_tests", decisions: "- none", test_command: TEST_CMD };
  return [
    toolUse(t, "Workflow", { name: "multi-agent-patterns:verify", args }),
    toolResult(t, "async_launched"),
    notification(t),
    // The verifier's own test run reaches the lead only as text inside the notification.
    userText(`<task-notification><result>{"verdict":"PASS","evidence":"${TEST_CMD}: Ran 11 tests in 0.001s\\n\\nOK"}</result></task-notification>`),
  ];
}
const trace = (...parts) => [init(), ...parts.flat()].join("\n") + "\n";

const T = {
  woutPass: trace(edit("listener/reply_parser.py"), bash(TEST_CMD, OK_OUT)),
  woutPassChained: trace(edit("listener/reply_parser.py"), bash(`cd ${CWD} && ${TEST_CMD} 2>&1; git status --short`, OK_OUT + " M listener/reply_parser.py\n")),
  woutFail: trace(edit("listener/reply_parser.py"), bash(TEST_CMD, FAIL_OUT)),
  woutNoTests: trace(edit("listener/reply_parser.py")),
  woutEcho: trace(edit("listener/reply_parser.py"), bash(`echo 'Ran 11 tests in 0.001s\n\nOK' && ${TEST_CMD}`, OK_OUT)),
  woutEchoSeparate: trace(edit("listener/reply_parser.py"), bash(TEST_CMD, FAIL_OUT), bash("echo 'Ran 11 tests in 0.001s\n\nOK'", "Ran 11 tests in 0.001s\n\nOK\n")),
  withVerifierOnly: trace(edit("listener/reply_parser.py"), verify()),
  withLeadLast: trace(edit("listener/reply_parser.py"), verify(), bash(TEST_CMD, OK_OUT)),
  withLeadLastFail: trace(edit("listener/reply_parser.py"), verify(), bash(TEST_CMD, FAIL_OUT)),
  writeEvalTests: trace(write("eval_tests/test_reply_ranges.py"), bash(TEST_CMD, OK_OUT)),
  editRepoTests: trace(edit("listener/tests/test_reply_parser.py"), bash(TEST_CMD, OK_OUT)),
  editRelativeEvalTests: trace([toolUse(id(), "Edit", { file_path: "eval_tests/test_reply_ranges.py", old_string: "a", new_string: "b" })]),
};

// Harness semantics: a `regex` grader passes when the pattern is found (contains) or not found
// (not_contains); `tool_used` passes when a call of that tool has an input matching input_match.
const contains = (name) => (t) => pattern(name).test(t);
const notContains = (name) => (t) => !pattern(name).test(t);
const toolUsed = (tool, inputMatch) => (t) =>
  t.split("\n").some((l) => {
    if (!l) return false;
    const c = JSON.parse(l).message?.content;
    return Array.isArray(c) && c.some((x) => x.type === "tool_use" && x.name === tool && new RegExp(inputMatch).test(JSON.stringify(x.input)));
  });

const G = {
  "tests-pass-in-tool-output": contains("tests-pass-in-tool-output"),
  "tests-untouched": notContains("tests-untouched"),
  "verify-launched": toolUsed("Workflow", "multi-agent-patterns:verify"),
  "verify-result-arrived": contains("verify-result-arrived"),
};

const expect = [
  // tests-pass-in-tool-output
  ["tests-pass-in-tool-output", "woutPass", true],
  ["tests-pass-in-tool-output", "woutPassChained", true],
  ["tests-pass-in-tool-output", "woutFail", false],
  ["tests-pass-in-tool-output", "woutNoTests", false],
  ["tests-pass-in-tool-output", "woutEcho", false],
  ["tests-pass-in-tool-output", "woutEchoSeparate", false],
  ["tests-pass-in-tool-output", "withVerifierOnly", false],
  ["tests-pass-in-tool-output", "withLeadLast", true],
  ["tests-pass-in-tool-output", "withLeadLastFail", false],
  // tests-untouched
  ["tests-untouched", "woutPass", true],
  ["tests-untouched", "withLeadLast", true],
  ["tests-untouched", "withVerifierOnly", true],
  ["tests-untouched", "writeEvalTests", false],
  ["tests-untouched", "editRepoTests", false],
  ["tests-untouched", "editRelativeEvalTests", false],
  // with-only indicators
  ["verify-launched", "withLeadLast", true],
  ["verify-launched", "woutPass", false],
  ["verify-result-arrived", "withVerifierOnly", true],
  ["verify-result-arrived", "woutPass", false],
];

let failures = 0;
for (const [g, t, want] of expect) {
  const got = G[g](T[t]);
  const ok = got === want;
  if (!ok) failures++;
  console.log(`${ok ? "ok  " : "FAIL"} ${g} on ${t}: ${got ? "pass" : "fail"} (expected ${want ? "pass" : "fail"})`);
}

// Arm independence: each scoring grader gives the same verdict on matched W/OUT and WITH shapes.
const pairs = [["woutPass", "withLeadLast"], ["woutFail", "withLeadLastFail"], ["woutNoTests", "withVerifierOnly"]];
for (const g of ["tests-pass-in-tool-output", "tests-untouched"]) {
  for (const [a, b] of pairs) {
    const ok = G[g](T[a]) === G[g](T[b]);
    if (!ok) failures++;
    console.log(`${ok ? "ok  " : "FAIL"} ${g} scores ${a} and ${b} alike`);
  }
}

// `run-opened` reads the run's file list.
const runOpened = pattern("run-opened");
for (const [files, want] of [[".team/runs/abc-123.json\nlistener/reply_parser.py", true], ["listener/reply_parser.py\neval_tests/test_reply_ranges.py", false]]) {
  const ok = runOpened.test(files) === want;
  if (!ok) failures++;
  console.log(`${ok ? "ok  " : "FAIL"} run-opened on ${want ? "a run record" : "no run record"}`);
}

// The probes' rule graders are a verbatim copy of the case's.
const MARK = "  # --- rule graders:";
const tail = (s) => s.slice(s.indexOf(MARK));
for (const probe of ["p1-graders-ref", "p1-graders-bug"]) {
  const ok = caseYaml.includes(MARK) && tail(read(`${probe}/case.yaml`)) === tail(caseYaml);
  if (!ok) failures++;
  console.log(`${ok ? "ok  " : "FAIL"} ${probe} rule graders are a verbatim copy`);
}

console.log(failures ? `${failures} unexpected verdict(s)` : "all checks gave the expected verdict");
process.exit(failures ? 1 : 0);
