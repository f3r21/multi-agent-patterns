"""Bug-isolation matrix for the rule graders of quality-p1-reply-ranges (v1-plan process rule 1).

Run from the repo root, with the private fixture built (scripts/build-eval-fixtures.sh):

    python3 scripts/tests/p1_rule_matrix.py

It builds the p1-graders-ref and p1-graders-bug workspaces with their real scaffolds in a temporary
directory, then checks, on the inputs each grader's criteria name (p1_rule_variants.R):
  - the reference parse_reply passes every rule;
  - for each rule k, the variant with only bug k fails rule k's inputs and no other rule's
    (rule 6 is allowed to fail with bug 4: its input "11-30 1-5", max_n=10 tests the max_n/cap
    interaction its rule states);
  - the probe's buggy parse_reply fails every rule and equals the all-bugs variant on every input.
Exit 1 on any unexpected result.
"""

import importlib.util
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from p1_rule_variants import R, fails, make  # noqa: E402

EVALS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "plugin", "evals")
ALLOWED_CROSSINGS = {(4, 6)}


def load(workspace, name):
    path = os.path.join(workspace, "listener", "reply_parser.py")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    problems = 0
    with tempfile.TemporaryDirectory() as tmp:
        modules = {}
        for probe in ("p1-graders-ref", "p1-graders-bug"):
            ws = os.path.join(tmp, probe)
            os.makedirs(ws)
            subprocess.run(["bash", os.path.join(EVALS, probe, "scaffold.sh")], cwd=ws, check=True)
            modules[probe] = load(ws, probe.replace("-", "_"))
        ref, bug = modules["p1-graders-ref"].parse_reply, modules["p1-graders-bug"].parse_reply
        strip = modules["p1-graders-ref"]._strip_quoted

        bad = {k: fails(ref, k) for k in R if fails(ref, k)}
        problems += bool(bad)
        print("reference: passes every rule" if not bad else f"reference FAILS: {bad}")

        for b in R:
            row = {k: len(fails(make(strip, {b}), k)) for k in R}
            stray = [k for k in R if k != b and row[k] and (b, k) not in ALLOWED_CROSSINGS]
            ok = row[b] > 0 and not stray
            problems += not ok
            print(f"bug {b}: failing inputs per rule {row} {'ok' if ok else 'NOT ISOLATED: ' + str(stray)}")

        all_bugs = make(strip, set(R))
        row = {k: len(fails(bug, k)) for k in R}
        diff = [(body, mx) for k in R for body, mx, _ in R[k] if bug(body, max_n=mx) != all_bugs(body, max_n=mx)]
        ok = all(row.values()) and not diff
        problems += not ok
        print(f"probe bug: failing inputs per rule {row}; equals the all-bugs variant: {not diff} {diff or ''}")

    print("all checks gave the expected result" if not problems else f"{problems} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
