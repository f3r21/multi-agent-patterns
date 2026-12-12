"""COORDINATOR.md (ADR-0007): facts rendered by the hooks from the run state, notes added by the lead with
run_ctl note, and a computed status. Status and render are checked on run states built here; notes and the
files written at run end go through run_ctl.py and on_session_end.py as subprocesses."""
import json
import os
import subprocess
import sys

from helpers import S1, HookTestCase, rs
from lib import coordinator, council

CUR = "c" * 64
OLD = "0" * 64
MAX = 3
DECISION_BLOCK = council.decisions_block("- stdlib only", "B", "Keep the cache in textkit/cache.py.")
FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "coordinator")


def shipped_run(**changes):
    """A super-team run that meets every SHIP condition for the diff CUR."""
    run = {
        "run_id": S1 + "-1", "session_id": S1, "pattern": "super-team", "status": "ended",
        "started_at": 1764633600.0, "ended_at": 1764640800.0,  # 2025-12-02 UTC
        "original_task": "Add a cache to textkit.\nKeep ```code``` fences intact.",
        "council_attempts": 1, "loop_iterations": 1, "iterations": 2,
        "council": {"status": "decided", "winner": "B", "tie_break": "none",
                    "scores": {"A": 2, "B": 4, "C": 3}, "first_places": {"A": 0, "B": 2, "C": 1},
                    "mapping": {"A": {"seat": 0, "model": "opus", "effort": "high", "stance": "pragmatist"},
                                "B": {"seat": 1, "model": "sonnet", "effort": "medium", "stance": "minimalist"},
                                "C": {"seat": 2, "model": "sonnet", "effort": "medium", "stance": "risk-first"}},
                    "open_questions": ["Should the cache be bounded?"], "decisions_block": DECISION_BLOCK},
        "owners": {"lane-a": ["textkit/cache.py"], "lane-b": ["tests/test_cache.py"]},
        "lanes": {"status": "done", "applied": 2, "lanes": {"lane-a": {"status": "applied"},
                                                             "lane-b": {"status": "applied"}}},
        "verdict": {"verdict": "PASS", "findings": [], "diff_sha": CUR, "round": 2},
        "review": {"verdict": "APPROVE", "findings": [{"severity": "nit", "status": "confirmed", "file": "textkit/cache.py",
                                                       "line": 3, "issue": "Name could be clearer."}], "diff_sha": CUR},
        "notes": [],
    }
    run.update(changes)
    return run


def with_council(**changes):
    return dict(shipped_run()["council"], **changes)


def status(run):
    return coordinator.status(run, CUR, MAX)[0]


class StatusTest(HookTestCase):
    """C2: the status is computed, first match wins: NEEDS HUMAN REVIEW, SHIP, IN PROGRESS."""

    def test_every_ship_condition_gives_ship_even_with_synthesizer_questions_and_lead_answers(self):
        self.assertEqual(status(shipped_run()), "SHIP")
        self.assertEqual(status(shipped_run(notes=[{"kind": "answer", "text": "Bounded at 128."}])), "SHIP")

    def test_team_lanes_without_a_lanes_record_do_not_block_ship(self):
        self.assertEqual(status(shipped_run(lanes=None)), "SHIP")

    def test_each_missing_condition_gives_in_progress(self):
        cases = {
            "no council": shipped_run(council=None),
            "council rejected": shipped_run(council={"status": "rejected"}),
            "no verdict": shipped_run(verdict=None),
            "verify FAIL": shipped_run(verdict={"verdict": "FAIL", "findings": [], "diff_sha": CUR, "round": 2}),
            "stale PASS": shipped_run(verdict={"verdict": "PASS", "findings": [], "diff_sha": OLD, "round": 2}),
            "no review": shipped_run(review=None),
            "changes requested": shipped_run(review={"verdict": "CHANGES_REQUESTED", "findings": [], "diff_sha": CUR},
                                             loop_iterations=1),
            "stale APPROVE": shipped_run(review={"verdict": "APPROVE", "findings": [], "diff_sha": OLD}),
            "lane rejected": shipped_run(lanes={"status": "done", "lanes": {"lane-a": {"status": "rejected"}}}),
            "lane conflict": shipped_run(lanes={"status": "done", "lanes": {"lane-a": {"status": "conflict"}}}),
            "lane invalid": shipped_run(lanes={"status": "done", "lanes": {"lane-a": {"status": "invalid"}}}),
            "main tree modified": shipped_run(lanes={"status": "main_tree_modified", "lanes": {}}),
            "lanes not completed": shipped_run(lanes={"status": "not_completed", "lanes": {}}),
        }
        for what, run in cases.items():
            with self.subTest(what):
                self.assertEqual(status(run), "IN PROGRESS")

    def test_a_seed_tie_or_a_lead_question_needs_the_human(self):
        seed = shipped_run(council=with_council(tie_break="seed", open_questions=[council.SEED_QUESTION]))
        self.assertEqual(status(seed), "NEEDS HUMAN REVIEW")
        asked = shipped_run(notes=[{"kind": "question", "text": "Is 128 entries enough?"}])
        self.assertEqual(status(asked), "NEEDS HUMAN REVIEW")

    def test_a_cap_reached_needs_the_human_even_with_pass_and_approve_on_the_current_diff(self):
        self.assertEqual(status(shipped_run(loop_iterations=MAX)), "NEEDS HUMAN REVIEW")
        self.assertEqual(status(shipped_run(council=None, council_attempts=MAX)), "NEEDS HUMAN REVIEW")
        self.assertEqual(status(shipped_run(loop_iterations=MAX - 1)), "SHIP")

    def test_reasons_name_what_holds_it_back(self):
        _, reasons = coordinator.status(shipped_run(loop_iterations=MAX, review=None), CUR, MAX)
        self.assertIn("review loop reached max_rounds (3/3)", reasons)
        self.assertIn("no review APPROVE for the current diff", reasons)


class RenderTest(HookTestCase):
    """C1: the facts come from the run state; the lead's notes cannot add structure."""

    def render(self, run):
        return coordinator.render(run, CUR, MAX)

    def test_golden_render(self):
        run = shipped_run(notes=[{"kind": "answer", "text": "Bounded at 128 entries."},
                                 {"kind": "question", "text": "Should eviction be logged?"}],
                          council=with_council(open_questions=["Should the cache be bounded?", council.SEED_QUESTION],
                                               tie_break="seed"))
        with open(os.path.join(FIXTURES, "golden.md")) as f:
            self.assertEqual(self.render(run), f.read())

    def test_a_note_cannot_open_a_section_a_table_or_a_tag(self):
        notes = [{"kind": "answer", "text": "## Done"}, {"kind": "question", "text": "| a | b |"},
                 {"kind": "answer", "text": "<details>open</details> **bold** [x](y) `code`"}]
        out = self.render(shipped_run(notes=notes))
        lines = out.split("\n")
        self.assertEqual([l for l in lines if l.startswith("## Done")], [])
        self.assertNotIn("<details>", out)
        self.assertNotIn("| a | b |", out)
        self.assertIn("- Answer: \\#\\# Done", lines)
        self.assertIn("- [lead, not verified] \\| a \\| b \\|", lines)

    def test_the_header_names_the_base_the_verdicts_cover(self):
        out = self.render(shipped_run(base_sha="b" * 40))
        self.assertIn("- Verdicts cover: `bbbbbbbbbbbb`..working tree (every commit of the run included)", out.split("\n"))

    def test_the_header_names_the_sandbox_state_escaped(self):
        unprotected = {"ok": False, "mode": "warn", "missing": ["sandbox.enabled is not true", "a <b> | c"]}
        lines = self.render(shipped_run(sandbox=unprotected)).split("\n")
        self.assertIn("- Sandbox: not protected (sandbox.enabled is not true; a &lt;b&gt; \\| c)", lines)
        self.assertIn("- Sandbox: protected", self.render(shipped_run(sandbox={"ok": True, "missing": []})).split("\n"))
        self.assertFalse([l for l in self.render(shipped_run()).split("\n") if l.startswith("- Sandbox")])

    def test_the_original_task_fence_is_longer_than_any_backtick_run_inside_it(self):
        out = self.render(shipped_run(original_task="Use ```` fences ```` here."))
        self.assertIn("`````\nUse ```` fences ```` here.\n`````", out)


class RunCtlCase(HookTestCase):
    def run_ctl(self, *args):
        return subprocess.run([sys.executable, rs.RUN_CTL, "--root", self.root, *args], capture_output=True, text=True)

    def note(self, text, kind="question"):
        return self.run_ctl("note", "--session", S1, "--kind", kind, "--text", text)


class NoteTest(RunCtlCase):
    """C3: run_ctl note stores the lead's notes, within limits, only in a super-team run."""

    def test_a_note_is_stored(self):
        self.start_run(pattern="super-team")
        self.assertEqual(self.note("Is 128 enough?").returncode, 0)
        self.assertEqual(self.note("Bounded.", kind="answer").returncode, 0)
        self.assertEqual(self.run_state()["notes"], [{"kind": "question", "text": "Is 128 enough?"},
                                                     {"kind": "answer", "text": "Bounded."}])

    def test_bad_notes_are_refused(self):
        self.start_run(pattern="super-team")
        for text, kind in (("x" * 501, "question"), ("a\nb", "question"), ("  ", "answer"), ("ok", "remark")):
            with self.subTest(text=text[:10], kind=kind):
                r = self.note(text, kind=kind)
                self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.run_state().get("notes"), None)
        self.assertEqual(self.note("x" * 500).returncode, 0)

    def test_the_21st_note_is_refused(self):
        self.start_run(pattern="super-team")
        for n in range(20):
            self.assertEqual(self.note("note {}".format(n)).returncode, 0)
        r = self.note("one more")
        self.assertEqual(r.returncode, 1)
        self.assertIn("20", r.stderr)

    def test_notes_outside_a_super_team_run_are_refused(self):
        self.start_run(pattern="parallel-lanes")
        r = self.note("Is 128 enough?")
        self.assertEqual(r.returncode, 1)
        self.assertIn("super-team", r.stderr)
        self.assertEqual(self.note("x").returncode, 1)


class StatusCommandTest(RunCtlCase):
    """run_ctl status prints the status COORDINATOR.md would have now, then the run state (M3 layer (c) run)."""

    def status_lines(self):
        r = self.run_ctl("status", "--session", S1)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.split("\n")

    def test_a_super_team_run_prints_the_computed_status_and_its_reasons(self):
        self.start_run(pattern="super-team")
        lines = self.status_lines()
        self.assertEqual(lines[0], "COORDINATOR status: IN PROGRESS")
        self.assertIn("- no decided council", lines)
        self.assertIn("- no verifier PASS for the current diff", lines)

    def test_a_lead_question_gives_needs_human_review(self):
        self.start_run(pattern="super-team")
        self.assertEqual(self.note("Is 128 enough?").returncode, 0)
        lines = self.status_lines()
        self.assertEqual(lines[0], "COORDINATOR status: NEEDS HUMAN REVIEW")
        self.assertIn("- 1 open question(s)", lines)

    def test_status_and_end_print_the_sandbox_state(self):
        self.start_run(pattern="super-team")
        rs.update(self.root, S1, lambda r: r.update(sandbox={"ok": False, "mode": "warn", "missing": ["x is off"]}))
        self.assertEqual(self.status_lines()[1], "Sandbox: not protected (x is off)")
        r = self.run_ctl("end", "--session", S1)
        self.assertIn("Sandbox: not protected (x is off)", r.stdout.split("\n"))

    def test_other_runs_print_only_the_run_state(self):
        self.start_run(pattern="parallel-lanes")
        r = self.run_ctl("status", "--session", S1)
        self.assertEqual(json.loads(r.stdout)["pattern"], "parallel-lanes")


class WriteAtEndTest(RunCtlCase):
    """COORDINATOR.md is written when a super-team run ends, under .team/runs/artifacts/ only: a root copy would
    show up in the user's git status and lint (ADR-0007 amendment, 2026-12-12)."""

    def paths(self, run_id):
        return (os.path.join(self.root, ".team", "runs", "artifacts", run_id, "COORDINATOR.md"),
                os.path.join(self.root, "COORDINATOR.md"))

    def assertWritten(self, run_id):
        artifact, root_copy = self.paths(run_id)
        with open(artifact) as a:
            text = a.read()
        self.assertTrue(text.startswith("# COORDINATOR: IN PROGRESS\n"))
        self.assertFalse(os.path.exists(root_copy))
        return text

    def test_run_ctl_end_writes_it(self):
        run = self.start_run(pattern="super-team")
        r = self.run_ctl("end", "--session", S1)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.assertWritten(run["run_id"])
        # The lead cannot read .team/ (gate_control_files), so run_ctl end prints the path and the report.
        self.assertIn(self.paths(run["run_id"])[0], r.stdout)
        self.assertIn(text, r.stdout)

    def test_session_end_writes_it(self):
        run = self.start_run(pattern="super-team")
        p = self.payload("pretooluse_edit_no_run_session", session_id=S1, hook_event_name="SessionEnd", reason="other")
        self.assertExit(self.run_hook("on_session_end.py", p), 0)
        self.assertWritten(run["run_id"])

    def test_other_patterns_write_nothing(self):
        run = self.start_run(pattern="parallel-lanes")
        self.assertEqual(self.run_ctl("end", "--session", S1).returncode, 0)
        self.assertFalse(any(os.path.exists(p) for p in self.paths(run["run_id"])))
