"""Pattern 7 (ADR-0007): the super-team state machine S1-S5, enforced by the existing hooks only when the
run's pattern is super-team. Run state is seeded the way the hooks write it; the hooks run as subprocesses."""
import os
import subprocess
import sys

from helpers import GIT, S1, HookTestCase, rs
from lib import council
from lib.diff_hash import diff_hash

LANES = "multi-agent-patterns:lanes"
COUNCIL = "multi-agent-patterns:council"
BLOCK = council.decisions_block("- stdlib only", "B", "Keep the cache in textkit/cache.py.\n  Use an LRU of 128 entries.")
BODY = BLOCK[len("<decisions>\n"):-len("\n</decisions>")]
TASK = "Add a cache to textkit."
LANE_PROMPT = ("<original_task>{}</original_task>\n<decisions>\n{}\n</decisions>\n"
               "<lane_scope>\n- textkit/slug.py\n</lane_scope>\nImplement the slug part.")


def git(root, *args):
    return subprocess.run(GIT + list(args), cwd=root, capture_output=True, text=True, check=True).stdout.strip()


class SuperTeamCase(HookTestCase):
    pattern = "super-team"

    def setUp(self):
        super().setUp()
        self.write("textkit/counts.py", "def word_freq(text):\n    return {}\n")
        self.write(".gitignore", ".team/\n.claude/worktrees/\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "two modules")
        self.base = git(self.root, "rev-parse", "HEAD")
        self.start_run(pattern=self.pattern)

    def set_council(self, status="decided", **extra):
        record = {"status": status}
        if status == "decided":
            record.update(decisions_block=BLOCK, original_task=TASK, winner="B")
        record.update(extra)
        rs.update(self.root, S1, lambda r: r.update(council=record))

    def set_run(self, **fields):
        rs.update(self.root, S1, lambda r: r.update(fields))

    def workflow(self, name, args, tool_use_id="toolu_st_01"):
        p = self.payload("pretooluse_workflow_review", session_id=S1, tool_use_id=tool_use_id)
        p["tool_input"] = {"name": name, "args": args}
        return self.run_hook("on_run_entry.py", p)

    def lanes(self, decisions=BODY):
        return self.workflow(LANES, {"original_task": TASK, "decisions": decisions, "base_sha": self.base,
                                     "lanes": [{"name": "lane-a", "scope": ["textkit/slug.py"], "task": "slug"}]})

    def spawn(self, decisions=BODY, name="lane-a", scope=True):
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        prompt = LANE_PROMPT.format(TASK, decisions)
        if not scope:
            prompt = prompt.replace("<lane_scope>\n- textkit/slug.py\n</lane_scope>\n", "")
        p["tool_input"]["prompt"] = prompt
        p["tool_input"]["name"] = name
        return self.run_hook("gate_handoff.py", p)


class OrderS1Test(SuperTeamCase):
    def test_lanes_before_any_council_are_refused(self):
        r = self.lanes()
        self.assertExit(r, 2)
        self.assertIn("decided council", r.stderr)
        r = self.spawn()
        self.assertExit(r, 2)
        self.assertIn("decided council", r.stderr)
        self.assertEqual(self.run_state()["owners"], {})

    def test_lanes_after_a_failed_council_are_refused(self):
        for status in ("rejected", "no_quorum"):
            self.set_council(status)
            self.assertExit(self.lanes(), 2)
            self.assertExit(self.spawn(), 2)

    def test_lanes_after_a_decided_council_pass(self):
        self.set_council()
        self.assertExit(self.lanes(), 0)
        self.assertIn("lane-a", self.run_state()["pending_lanes"]["worktrees"])
        self.assertExit(self.spawn(), 0)

    def test_a_named_spawn_without_a_lane_scope_is_not_a_lane(self):
        self.assertExit(self.spawn(scope=False), 0)


def variants():
    lines = BODY.split("\n")
    passing = {
        "exact": BODY,
        "trailing spaces and tabs": "\n".join(l + (" \t" if i % 2 else "  ") for i, l in enumerate(lines)),
        "crlf": BODY.replace("\n", "\r\n"),
        "extra final newlines": BODY + "\n\n",
        "leading blank line": "\n" + BODY,
        "extra lines around": "- earlier: no new dependencies\n" + BODY + "\n- review fix: bound the cache",
    }
    failing = {
        "different leading indentation": BODY.replace("  Use an LRU", "    Use an LRU"),
        "indentation removed": BODY.replace("  Use an LRU", "Use an LRU"),
        "interior blank line added": BODY.replace("\n  Use an LRU", "\n\n  Use an LRU"),
        "one word changed": BODY.replace("128", "256"),
        "a line dropped": "\n".join(lines[:-1]),
        "missing": "- stdlib only",
    }
    return passing, failing


class VerbatimS2Test(SuperTeamCase):
    def setUp(self):
        super().setUp()
        self.set_council()

    def task(self, decisions):
        p = self.payload("taskcreated_missing_original_task",
                         task_description="<original_task>{}</original_task>\n<decisions>\n{}\n</decisions>\nDo it.".format(
                             TASK, decisions))
        return self.run_hook("gate_handoff.py", p)

    def verifier(self, decisions):
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        p["tool_input"] = {"description": "Verify", "subagent_type": "multi-agent-patterns:verifier",
                           "prompt": "<original_task>{}</original_task>\n<decisions>\n{}\n</decisions>\nCheck.".format(
                               TASK, decisions)}
        return self.run_hook("gate_handoff.py", p)

    def checks(self):
        return {
            "lane spawn": lambda d: self.spawn(decisions=d),
            "task": self.task,
            "plugin agent": self.verifier,
            "verify args": lambda d: self.workflow("multi-agent-patterns:verify", {"original_task": TASK, "decisions": d}),
            "review args": lambda d: self.workflow("multi-agent-patterns:review", {"original_task": TASK, "decisions": d}),
        }

    def test_the_body_verbatim_passes_with_only_trailing_whitespace_or_surrounding_lines_different(self):
        passing, _ = variants()
        for where, check in self.checks().items():
            for what, decisions in passing.items():
                with self.subTest(where=where, variant=what):
                    self.assertExit(check(decisions), 0)

    def test_anything_else_is_refused(self):
        _, failing = variants()
        for where, check in self.checks().items():
            for what, decisions in failing.items():
                with self.subTest(where=where, variant=what):
                    r = check(decisions)
                    self.assertExit(r, 2)
                    self.assertIn("verbatim", r.stderr)

    def test_lanes_args_are_checked_too(self):
        _, failing = variants()
        self.assertExit(self.lanes(decisions=failing["one word changed"]), 2)
        self.assertIsNone(self.run_state().get("pending_lanes"))
        self.assertExit(self.lanes(), 0)

    def test_the_body_outside_the_decisions_element_does_not_count(self):
        p = self.payload("taskcreated_missing_original_task", task_description=(
            "<original_task>{}</original_task>\n<decisions>\n- none\n</decisions>\n{}".format(TASK, BODY)))
        self.assertExit(self.run_hook("gate_handoff.py", p), 2)

    def test_utility_subagents_stay_exempt(self):
        p = self.payload("pretooluse_agent_lead_spawn_lane")
        p["tool_input"] = {"description": "Find", "subagent_type": "Explore", "prompt": "Find callers."}
        self.assertExit(self.run_hook("gate_handoff.py", p), 0)

    def test_before_a_decision_any_decisions_pass(self):
        self.set_council("rejected")
        self.assertExit(self.task("- none"), 0)
        self.assertExit(self.workflow("multi-agent-patterns:verify", {"original_task": TASK, "decisions": "- none"}), 0)


class FrozenDecisionS3Test(SuperTeamCase):
    def council(self, n=1):
        from test_council_workflow import council_args
        return self.workflow(COUNCIL, council_args(original_task=TASK), tool_use_id="toolu_council_{}".format(n))

    def test_a_council_after_a_decided_one_is_refused(self):
        self.set_council()
        r = self.council()
        self.assertExit(r, 2)
        self.assertIn("frozen", r.stderr)
        self.assertIsNone(self.run_state().get("pending_council"))

    def test_failed_councils_may_be_retried_and_each_launch_counts(self):
        self.assertExit(self.council(1), 0)
        run = self.run_state()
        self.assertEqual((run["council_attempts"], run["original_task"]), (1, TASK))
        for n, status in enumerate(("rejected", "no_quorum"), start=2):
            self.set_council(status)
            self.assertExit(self.council(n), 0)
            self.assertEqual(self.run_state()["council_attempts"], n)

    def test_every_failed_status_allows_a_retry(self):
        for status in ("rejected", "no_quorum", "too_few_proposals", "no_synthesis", "not_completed"):
            with self.subTest(status=status):
                self.set_run(council_attempts=0)
                self.set_council(status)
                self.assertExit(self.council(), 0)

    def test_the_launch_after_max_rounds_attempts_is_refused(self):
        max_rounds = rs.config()["max_rounds"]
        self.set_run(council_attempts=max_rounds)
        self.set_council("no_quorum")
        r = self.council()
        self.assertExit(r, 2)
        self.assertIn("escalate to the human", r.stderr)
        self.assertEqual(self.run_state()["council_attempts"], max_rounds)


class ClosureS4Test(SuperTeamCase):
    def setUp(self):
        super().setUp()
        self.set_council()
        self.write("textkit/slug.py", "def slugify(text):\n    return text.lower()\n")
        sha = diff_hash(self.root)
        self.set_run(verdict={"verdict": "PASS", "findings": [], "diff_sha": sha, "wf_run_id": "wf_pass"})
        self.write_journal("wf_pass")

    def complete(self):
        return self.run_hook("gate_task_completed.py", self.payload(
            "taskcompleted_impl", transcript_path=os.path.join(self.projects_dir(), S1 + ".jsonl")))

    def set_review(self, verdict, sha=None):
        self.set_run(review={"verdict": verdict, "findings": [], "diff_sha": sha or diff_hash(self.root)})

    def test_impl_closes_with_pass_and_approve_on_the_current_diff(self):
        self.set_review("APPROVE")
        self.assertExit(self.complete(), 0)

    def test_impl_without_a_review_is_refused(self):
        r = self.complete()
        self.assertExit(r, 2)
        self.assertIn("review APPROVE", r.stderr)

    def test_changes_requested_is_refused(self):
        self.set_review("CHANGES_REQUESTED")
        self.assertExit(self.complete(), 2)

    def test_an_approve_for_an_older_diff_is_refused(self):
        self.set_review("APPROVE", sha="0" * 64)
        r = self.complete()
        self.assertExit(r, 2)
        self.assertIn("review APPROVE", r.stderr)


APPROVE = '{"verdict":"APPROVE","findings":[],"refuted":[],"unverified":0,"capped":0,"capped_blocking":0}'
CHANGES = '{"verdict":"CHANGES_REQUESTED","findings":[],"refuted":[],"unverified":0,"capped":0,"capped_blocking":0}'


class LoopCapS5Test(SuperTeamCase):
    def setUp(self):
        super().setUp()
        self.set_council()
        self.max_rounds = rs.config()["max_rounds"]

    def review(self, result):
        self.assertExit(self.workflow("multi-agent-patterns:review", {"original_task": TASK, "decisions": BODY},
                                      tool_use_id="toolu_fixture_07"), 0)
        p = self.payload("userpromptsubmit_review_notification")
        p["prompt"] = p["prompt"].replace(APPROVE, result)
        r = self.run_hook("on_verdict.py", p)
        self.assertExit(r, 0)
        return self.context(r)

    def test_each_changes_requested_counts_and_the_cap_message_names_escalation(self):
        for n in range(1, self.max_rounds + 1):
            message = self.review(CHANGES)
            self.assertEqual(self.run_state()["loop_iterations"], n)
            self.assertIn("review loop {}/{}".format(n, self.max_rounds), message)
        self.assertIn("escalate to the human", message)

    def test_an_approve_does_not_count(self):
        self.review(APPROVE)
        self.assertEqual(self.run_state().get("loop_iterations", 0), 0)

    def test_below_the_cap_new_lanes_pass(self):
        self.set_run(loop_iterations=self.max_rounds - 1)
        self.assertExit(self.spawn(), 0)
        self.assertExit(self.lanes(), 0)

    def test_at_the_cap_new_lanes_are_refused(self):
        self.set_run(loop_iterations=self.max_rounds)
        for r in (self.spawn(), self.lanes()):
            self.assertExit(r, 2)
            self.assertIn("escalate to the human", r.stderr)
        self.assertIsNone(self.run_state().get("pending_lanes"))


class ScopeTest(SuperTeamCase):
    """R: the same calls in a parallel-lanes run behave as before Pattern 7."""
    pattern = "parallel-lanes"

    def test_lanes_without_a_council_still_pass(self):
        self.assertExit(self.spawn(), 0)
        self.assertExit(self.lanes(decisions="- anything"), 0)

    def test_a_decided_council_imposes_nothing_outside_super_team(self):
        from test_council_workflow import council_args
        self.set_council()
        self.set_run(loop_iterations=99)
        self.assertExit(self.spawn(decisions="- retyped"), 0)
        self.assertExit(self.workflow(COUNCIL, council_args()), 0)
        self.assertNotIn("council_attempts", self.run_state())

    def test_impl_without_a_review_still_closes(self):
        self.write("textkit/slug.py", "def slugify(text):\n    return text.lower()\n")
        self.set_run(verdict={"verdict": "PASS", "findings": [], "diff_sha": diff_hash(self.root), "wf_run_id": "wf_pass"})
        self.write_journal("wf_pass")
        self.assertExit(self.run_hook("gate_task_completed.py", self.payload(
            "taskcompleted_impl", transcript_path=os.path.join(self.projects_dir(), S1 + ".jsonl"))), 0)


class EntryTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()

    def test_the_skill_opens_a_super_team_run(self):
        p = self.payload("pretooluse_skill_build_verify")
        p["tool_input"]["skill"] = "multi-agent-patterns:super-team"
        r = self.run_hook("on_run_entry.py", p)
        self.assertExit(r, 0)
        self.assertEqual(self.run_state()["pattern"], "super-team")
        self.assertIn("run_ctl.py", self.context(r))
        head = git(self.root, "rev-parse", "HEAD")
        self.assertEqual(self.run_state()["base_sha"], head)
        self.assertIn('"diff_base": "{}"'.format(head), self.context(r))


VERIFY = "multi-agent-patterns:verify"
REVIEW = "multi-agent-patterns:review"
PASS = '{"verdict":"PASS","findings":[]}'


class DiffBaseTest(SuperTeamCase):
    """ADR-0007, guarantee B: in a super-team run, the final PASS and APPROVE cover base_sha..working tree,
    so the commits made between rounds are part of what was verified and reviewed."""

    def setUp(self):
        super().setUp()
        self.set_run(base_sha=self.base)
        self.set_council()

    def args(self, **extra):
        return dict({"original_task": TASK, "decisions": BODY}, **extra)

    def verify(self, **extra):
        return self.workflow(VERIFY, self.args(**extra), tool_use_id="toolu_fixture_06")

    def review(self, **extra):
        return self.workflow(REVIEW, self.args(**extra), tool_use_id="toolu_fixture_07")

    def notify(self, name, result):
        p = self.payload(name)
        if name == "userpromptsubmit_review_notification":
            p["prompt"] = p["prompt"].replace(APPROVE, result)
        r = self.run_hook("on_verdict.py", p)
        self.assertExit(r, 0)
        return r

    def two_rounds(self):
        """Round 1 leaves a bug and is committed (the lanes workflow needs a clean tree per round);
        round 2 changes another file and is not committed yet."""
        self.write("textkit/slug.py", "def slugify(text):\n    return 'round 1 bug'\n")
        git(self.root, "commit", "-qam", "super-team round 1")
        self.write("textkit/counts.py", "def word_freq(text):\n    return {'round': 2}\n")

    def complete(self):
        return self.run_hook("gate_task_completed.py", self.payload(
            "taskcompleted_impl", transcript_path=os.path.join(self.projects_dir(), S1 + ".jsonl")))

    def coordinator_title(self):
        r = subprocess.run([sys.executable, rs.RUN_CTL, "--root", self.root, "end", "--session", S1],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        path = r.stdout.split("Wrote ", 1)[1].split(". ", 1)[0]  # run_ctl end names the artifact (ADR-0007)
        with open(path) as f:
            return f.readline().strip()

    def test_verify_and_review_must_name_the_runs_base(self):
        for launch in (self.verify, self.review):
            for extra in ({}, {"diff_base": "a" * 40}):
                with self.subTest(launch=launch.__name__, extra=extra):
                    r = launch(**extra)
                    self.assertExit(r, 2)
                    self.assertIn(self.base, r.stderr)
            self.assertExit(launch(diff_base=self.base), 0)

    def test_the_launch_binds_to_the_base_not_to_head(self):
        self.two_rounds()
        self.assertExit(self.verify(diff_base=self.base), 0)
        self.assertEqual(self.run_state()["pending_verify"]["diff_sha"], diff_hash(self.root, self.base))
        self.assertNotEqual(diff_hash(self.root, self.base), diff_hash(self.root))

    def test_two_rounds_final_pass_and_approve_cover_round_one_and_close_the_run(self):
        self.two_rounds()
        whole = diff_hash(self.root, self.base)
        self.assertExit(self.verify(diff_base=self.base), 0)
        self.notify("userpromptsubmit_task_notification", PASS)
        self.assertExit(self.review(diff_base=self.base), 0)
        self.notify("userpromptsubmit_review_notification", APPROVE)
        run = self.run_state()
        self.assertEqual((run["verdict"]["verdict"], run["verdict"]["diff_sha"]), ("PASS", whole))
        self.assertEqual((run["review"]["verdict"], run["review"]["diff_sha"]), ("APPROVE", whole))
        # The bound change contains round 1's committed bug.
        self.assertIn("round 1 bug", git(self.root, "diff", self.base))
        self.set_run(verdict=dict(run["verdict"], wf_run_id="wf_pass"))
        self.write_journal("wf_pass")
        self.assertExit(self.complete(), 0)
        self.assertEqual(self.coordinator_title(), "# COORDINATOR: SHIP")

    def test_a_verdict_over_only_the_last_rounds_delta_satisfies_neither_s4_nor_ship(self):
        self.two_rounds()
        delta = diff_hash(self.root)  # HEAD..working tree: round 2 only
        self.set_run(verdict={"verdict": "PASS", "findings": [], "diff_sha": delta, "wf_run_id": "wf_pass", "round": 1},
                     review={"verdict": "APPROVE", "findings": [], "diff_sha": delta})
        self.write_journal("wf_pass")
        r = self.complete()
        self.assertExit(r, 2)
        self.assertIn("Stale verdict", r.stderr)
        self.assertEqual(self.coordinator_title(), "# COORDINATOR: IN PROGRESS")


class HeadScopeTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()

    """Outside super-team runs nothing changes: verify and review bind to HEAD and take no diff_base."""

    def verify(self, **extra):
        p = self.payload("pretooluse_workflow_verify")
        p["tool_input"]["args"].update(extra)
        return self.run_hook("on_run_entry.py", p)

    def test_a_plain_verify_run_binds_to_head(self):
        self.write("textkit/slug.py", "def slugify(text):\n    return text.lower()\n")
        self.assertExit(self.verify(), 0)
        self.assertEqual(self.run_state()["pending_verify"]["diff_sha"], diff_hash(self.root))

    def test_a_parallel_lanes_run_binds_to_head(self):
        self.start_run(pattern="parallel-lanes")
        self.write("textkit/slug.py", "def slugify(text):\n    return text.lower()\n")
        self.assertExit(self.verify(), 0)
        self.assertEqual(self.run_state()["pending_verify"]["diff_sha"], diff_hash(self.root))
        self.assertNotIn("base_sha", self.run_state())

    def test_a_diff_base_outside_super_team_is_refused(self):
        self.assertExit(self.verify(diff_base="a" * 40), 2)
        self.start_run(pattern="parallel-lanes")
        self.assertExit(self.verify(diff_base="a" * 40), 2)


class LaneProgressTest(SuperTeamCase):
    """Team lanes in COORDINATOR.md: a lane is completed once every [IMPL] task recorded for it has passed
    TaskCompleted. The lane is the completer (teammate_name) when it is a lane, otherwise the owner the lead
    set with TaskUpdate, since in team mode the lead usually completes the lanes' tasks (M3 layer (c) run)."""

    def setUp(self):
        super().setUp()
        self.set_council()
        self.set_run(owners={"lane-a": ["textkit/slug.py"], "lane-b": ["textkit/counts.py"]})
        self.write("textkit/slug.py", "def slugify(text):\n    return text.lower()\n")

    def approve(self):
        sha = diff_hash(self.root)
        self.set_run(verdict={"verdict": "PASS", "findings": [], "diff_sha": sha, "wf_run_id": "wf_pass"},
                     review={"verdict": "APPROVE", "findings": [], "diff_sha": sha})
        self.write_journal("wf_pass")

    def create(self, task_id, subject="[IMPL] Implement slugify"):
        p = self.payload("taskcreated_missing_original_task", task_id=task_id, task_subject=subject,
                         task_description=LANE_PROMPT.format(TASK, BODY))
        self.assertExit(self.run_hook("gate_handoff.py", p), 0)

    def assign(self, task_id, owner):
        p = self.payload("pretooluse_taskupdate_owner")
        p["tool_input"] = {"taskId": task_id, "owner": owner}
        self.assertExit(self.run_hook("on_task_update.py", p), 0)

    def complete(self, task_id, teammate=None, subject="[IMPL] Implement slugify"):
        p = self.payload("taskcompleted_impl", task_id=task_id, task_subject=subject,
                         transcript_path=os.path.join(self.projects_dir(), S1 + ".jsonl"))
        if teammate is None:
            p.pop("teammate_name")
            p.pop("agent_id")
            p.pop("agent_type")
        else:
            p["teammate_name"] = teammate
        return self.run_hook("gate_task_completed.py", p)

    def lane(self, name):
        from lib import super_team
        return super_team.lane_progress(self.run_state(), name)

    def test_a_lane_with_two_tasks_is_in_progress_until_both_complete(self):
        self.approve()
        for task_id in ("1", "2"):
            self.create(task_id)
            self.assign(task_id, "lane-a")
        self.assertEqual(self.lane("lane-a"), "in progress")
        self.assertExit(self.complete("1"), 0)
        self.assertEqual(self.lane("lane-a"), "in progress")
        self.assertExit(self.complete("2"), 0)
        self.assertEqual(self.lane("lane-a"), "completed")
        self.assertEqual(self.lane("lane-b"), "spawned")

    def test_a_task_completed_by_the_lead_marks_its_owner_lane(self):
        self.approve()
        self.create("1")
        self.assign("1", "lane-a")
        self.assertExit(self.complete("1", teammate=None), 0)
        self.assertEqual(self.lane("lane-a"), "completed")

    def test_a_task_completed_by_a_lane_teammate_marks_that_lane_without_an_owner_record(self):
        self.approve()
        self.create("1")
        self.assertExit(self.complete("1", teammate="lane-b"), 0)
        self.assertEqual(self.lane("lane-b"), "completed")

    def test_the_render_lists_a_completed_lane_as_done(self):
        from lib import coordinator
        self.approve()
        self.create("1")
        self.assign("1", "lane-a")
        self.assertExit(self.complete("1"), 0)
        out = coordinator.render(self.run_state(), diff_hash(self.root), rs.config()["max_rounds"])
        done = out.split("### Done")[1].split("### In Progress")[0]
        self.assertIn("- [x] Lane `lane-a`: completed", done)
        self.assertIn("| lane-a | textkit/slug.py | completed |", out)
        self.assertIn("- [ ] Lane `lane-b`: spawned", out)

    def test_a_blocked_completion_records_nothing(self):
        self.create("1")
        self.assign("1", "lane-a")
        self.assertExit(self.complete("1"), 2)  # no PASS yet
        self.assertEqual(self.lane("lane-a"), "in progress")

    def test_tasks_that_are_not_impl_or_owners_that_are_not_lanes_record_nothing(self):
        self.approve()
        self.create("1", subject="Write the notes")
        self.assign("1", "lane-a")
        self.create("2")
        self.assign("2", "team-lead")
        self.assertExit(self.complete("1", subject="Write the notes"), 0)
        self.assertExit(self.complete("2"), 0)
        self.assertEqual(self.run_state().get("lane_tasks") or {}, {"2": {"lane": None, "done": True}})
        self.assertEqual((self.lane("lane-a"), self.lane("lane-b")), ("spawned", "spawned"))


class LaneProgressScopeTest(LaneProgressTest):
    """R: outside a super-team run the task hooks record nothing."""
    pattern = "parallel-lanes"

    def test_nothing_is_recorded(self):
        self.approve()
        self.create("1")
        self.assign("1", "lane-a")
        self.assertExit(self.complete("1"), 0)
        self.assertNotIn("lane_tasks", self.run_state())

    test_a_lane_with_two_tasks_is_in_progress_until_both_complete = None
    test_a_task_completed_by_the_lead_marks_its_owner_lane = None
    test_a_task_completed_by_a_lane_teammate_marks_that_lane_without_an_owner_record = None
    test_the_render_lists_a_completed_lane_as_done = None
    test_a_blocked_completion_records_nothing = None
    test_tasks_that_are_not_impl_or_owners_that_are_not_lanes_record_nothing = None
