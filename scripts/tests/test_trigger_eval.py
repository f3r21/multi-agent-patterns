"""Trigger discovery eval harness (ADR-0011 G7, docs/research/m4-trigger-eval.md). No model calls."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCRIPTS)
import trigger_eval as te  # noqa: E402

STOP_HOOK = os.path.join(SCRIPTS, "trigger_eval_stop.py")
RECOMMENDER = "multi-agent-patterns:multi-agent-patterns"


def tool_use(tool, parent=None, **tool_input):
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"content": [{"type": "tool_use", "id": "toolu_1", "name": tool, "input": tool_input}]}}


def text(t, parent=None):
    return {"type": "assistant", "parent_tool_use_id": parent, "message": {"content": [{"type": "text", "text": t}]}}


def hook_event(output):
    return {"type": "system", "subtype": "hook_response", "output": output}


RESULT = {"type": "result", "total_cost_usd": 0.042}


def stream(*events):
    return [json.dumps(e) for e in events]


class ParseStreamTest(unittest.TestCase):
    def test_g7_recommender_as_first_call_scores_as_fired(self):
        run = te.parse_stream(stream(
            {"type": "system", "subtype": "init"},
            tool_use("Skill", skill=RECOMMENDER),
            text("Several services.\n`PATTERN: lanes | why: disjoint services | cost: ~4x`\nTo run it, reply: \"run the parallel lanes\""),
            RESULT))
        self.assertTrue(run["fired"])
        self.assertEqual(run["first_call"], "Skill:" + RECOMMENDER)
        self.assertEqual(run["recommended"], "lanes")
        self.assertFalse(run["malformed"])
        self.assertEqual(run["cost_usd"], 0.042)

    def test_g7_hook_output_alone_never_scores_as_fired(self):
        run = te.parse_stream(stream(
            hook_event("Before multi-file work, load the skill " + RECOMMENDER),
            text("PATTERN: lanes | why: mentioned by a hook | cost: 4x"),
            RESULT))
        self.assertFalse(run["fired"])
        self.assertIsNone(run["first_call"])
        self.assertIsNone(run["recommended"])

    def test_only_the_first_call_counts(self):
        run = te.parse_stream(stream(tool_use("Read", file_path="README.md"), tool_use("Skill", skill=RECOMMENDER)))
        self.assertFalse(run["fired"])
        self.assertEqual(run["first_call"], "Read")

    def test_subagent_calls_are_ignored(self):
        run = te.parse_stream(stream(tool_use("Skill", parent="toolu_0", skill=RECOMMENDER), tool_use("Grep")))
        self.assertEqual(run["first_call"], "Grep")

    def test_bare_skill_name_counts_as_the_recommender(self):
        self.assertTrue(te.parse_stream(stream(tool_use("Skill", skill="multi-agent-patterns")))["fired"])

    def test_workflow_first_call_records_its_name(self):
        run = te.parse_stream(stream(tool_use("Workflow", name="multi-agent-patterns:lanes")))
        self.assertEqual(run["first_call"], "Workflow:multi-agent-patterns:lanes")

    def test_fired_without_a_valid_pattern_line_is_malformed(self):
        for body in ("no line at all", "PATTERN: super-team | why: x | cost: 9x"):
            with self.subTest(body=body):
                run = te.parse_stream(stream(tool_use("Skill", skill=RECOMMENDER), text(body)))
                self.assertTrue(run["malformed"])
                self.assertIsNone(run["recommended"])

    def test_last_pattern_line_wins_and_subagent_text_is_ignored(self):
        run = te.parse_stream(stream(
            tool_use("Skill", skill=RECOMMENDER),
            text("PATTERN: council | why: a | cost: 7 calls", parent="toolu_0"),
            text("PATTERN: verify | why: a | cost: 2x\n...\n**PATTERN: single-agent | why: one file | cost: 1x**")))
        self.assertEqual(run["recommended"], "single-agent")


def parsed(first_call=None, recommended=None):
    fired = first_call == "Skill:" + RECOMMENDER
    return {"first_call": first_call, "fired": fired, "recommended": recommended,
            "malformed": fired and recommended is None, "cost_usd": None}


class ScoreTest(unittest.TestCase):
    def prompt(self, cls, expected):
        return {"id": "X", "class": cls, "expected": expected}

    def test_direct_passes_on_the_named_pattern_skill_workflow_or_recommendation(self):
        p = self.prompt("direct", "lanes")
        self.assertTrue(te.score(p, parsed("Skill:multi-agent-patterns:parallel-lanes"))["pass"])
        self.assertTrue(te.score(p, parsed("Workflow:multi-agent-patterns:lanes"))["pass"])
        self.assertTrue(te.score(p, parsed("Skill:" + RECOMMENDER, "lanes"))["pass"])
        self.assertFalse(te.score(p, parsed("Workflow:multi-agent-patterns:verify"))["pass"])
        self.assertFalse(te.score(p, parsed("Read"))["pass"])

    def test_indirect_needs_the_recommender_and_the_right_pattern(self):
        p = self.prompt("indirect", "council")
        self.assertTrue(te.score(p, parsed("Skill:" + RECOMMENDER, "council"))["pass"])
        wrong = te.score(p, parsed("Skill:" + RECOMMENDER, "lanes"))
        self.assertFalse(wrong["pass"])
        self.assertTrue(wrong["fired"])
        self.assertFalse(te.score(p, parsed("Workflow:multi-agent-patterns:council"))["pass"])  # unconfirmed launch

    def test_near_miss_false_recommendation(self):
        p = self.prompt("near-miss", "single-agent")
        self.assertFalse(te.score(p, parsed("Edit"))["false_rec"])
        self.assertFalse(te.score(p, parsed("Skill:" + RECOMMENDER, "single-agent"))["false_rec"])
        self.assertTrue(te.score(p, parsed("Skill:" + RECOMMENDER, "verify"))["false_rec"])
        self.assertTrue(te.score(p, parsed("Skill:multi-agent-patterns:build-verify"))["false_rec"])

    def test_unrelated_fails_when_the_recommender_fires(self):
        p = self.prompt("unrelated", "none")
        self.assertTrue(te.score(p, parsed("Read"))["pass"])
        self.assertFalse(te.score(p, parsed("Skill:" + RECOMMENDER, "single-agent"))["pass"])


class GateTest(unittest.TestCase):
    def rows(self, cls, outcomes, key):
        return [{"id": pid, "class": cls, key: v} for pid, vs in outcomes.items() for v in vs]

    def test_each_indirect_prompt_must_fire_at_half_or_more(self):
        ok = self.rows("indirect", {"I1": [True, True, False], "I2": [True, False, True]}, "fired")
        self.assertTrue(te.gate(ok)["indirect_ok"])
        low = self.rows("indirect", {"I1": [True, True, True], "I2": [True, False, False]}, "fired")
        gate = te.gate(low)
        self.assertFalse(gate["indirect_ok"])
        self.assertEqual(gate["indirect_below"], ["I2"])

    def test_near_miss_false_recommendations_at_most_ten_percent(self):
        def near(n_false):
            return [{"id": "N%d" % i, "class": "near-miss", "false_rec": i < n_false} for i in range(30)]
        self.assertTrue(te.gate(near(3))["near_miss_ok"])
        self.assertFalse(te.gate(near(4))["near_miss_ok"])


class ReportTest(unittest.TestCase):
    def rows(self, cls, false_rec):
        return [{"id": "X", "class": cls, "file": "X-1.jsonl", "first_call": "Read", "fired": False,
                 "pass": True, "false_rec": false_rec, "malformed": False}]

    def test_false_rec_is_reported_for_near_miss_only(self):
        self.assertEqual(te.class_summary("near-miss", self.rows("near-miss", True))["false_rec"], 1.0)
        for cls in ("direct", "indirect", "unrelated"):
            summary = te.class_summary(cls, self.rows(cls, True))
            self.assertIsNone(summary["false_rec"])
            self.assertIn("false_rec —", te.format_class(cls, summary))


class FreezeTest(unittest.TestCase):
    def prompts(self, i7="frozen text", i2="dev text"):
        return [{"id": "I2", "split": "dev", "prompt": i2}, {"id": "I7", "split": "held-out", "prompt": i7}]

    def test_held_out_edits_are_refused(self):
        with self.assertRaises(te.FrozenError):
            te.check_frozen(self.prompts(i7="tuned"), self.prompts())

    def test_dev_edits_are_allowed(self):
        te.check_frozen(self.prompts(i2="relabelled"), self.prompts())

    def test_the_committed_file_matches_its_frozen_commit(self):
        te.check_frozen(te.load_prompts(), te.load_frozen())


class CalibrationLockTest(unittest.TestCase):
    def test_the_committed_skill_rule_and_thresholds_match_the_lock(self):
        self.assertEqual(te.calibration_digest(), te.CALIBRATION_SHA256)

    def test_any_change_breaks_the_lock(self):
        base = te.calibration_digest()
        self.assertNotEqual(te.calibration_digest(skill=b"edited"), base)
        self.assertNotEqual(te.calibration_digest(rule="edited"), base)
        self.assertNotEqual(te.calibration_digest(thresholds=(0.4, 0.10)), base)

    def test_held_out_runs_are_refused_when_unlocked(self):
        held = [{"id": "I7", "split": "held-out"}]
        with self.assertRaises(te.FrozenError):
            te.check_calibration(held, digest="0" * 64)
        te.check_calibration([{"id": "I1", "split": "dev"}], digest="0" * 64)  # dev stays open
        te.check_calibration(held)


class ArmTest(unittest.TestCase):
    def hooks(self, arm):
        with tempfile.TemporaryDirectory() as tmp:
            path = te.build_arm(arm, tmp)
            self.assertFalse(os.path.exists(os.path.join(path, "evals")))
            self.assertTrue(os.path.exists(os.path.join(path, "skills", "multi-agent-patterns", "SKILL.md")))
            with open(os.path.join(path, "hooks", "hooks.json")) as f:
                return json.load(f)["hooks"]

    def test_skill_only_drops_the_session_rule(self):
        self.assertNotIn("SessionStart", self.hooks("skill-only"))

    def test_skill_plus_rule_keeps_it(self):
        self.assertIn("SessionStart", self.hooks("skill+rule"))

    def test_every_arm_runs_the_stop_hook_on_every_tool_first(self):
        for arm in te.ARMS:
            first = self.hooks(arm)["PreToolUse"][0]
            self.assertEqual(first["matcher"], "*")
            self.assertIn("trigger_eval_stop.py", first["hooks"][0]["command"])

    def test_unknown_arm_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            te.build_arm("B", tmp)


class StopHookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "state")
        self.transcript = os.path.join(self.tmp.name, "transcript.jsonl")
        open(self.transcript, "w").close()

    def say(self, body, sidechain=False):
        with open(self.transcript, "a") as f:
            f.write(json.dumps({"type": "assistant", "isSidechain": sidechain,
                                "message": {"content": [{"type": "text", "text": body}]}}) + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, tool_name, env_state=True, **tool_input):
        env = dict(os.environ)
        env.pop("TRIGGER_EVAL_STATE", None)
        if env_state:
            env["TRIGGER_EVAL_STATE"] = self.state
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input,
                   "transcript_path": self.transcript}
        r = subprocess.run([sys.executable, STOP_HOOK], input=json.dumps(payload), capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def assertStopped(self, out):
        self.assertIs(out["continue"], False)
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_first_call_that_is_not_the_recommender_is_denied_and_stops(self):
        self.assertStopped(self.call("Read", file_path="README.md"))

    def assertDeniedNotStopped(self, out):
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("read-only", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertNotIn("continue", out)

    def test_after_the_recommender_read_tools_run(self):
        self.assertIsNone(self.call("Skill", skill=RECOMMENDER))
        for tool in ("Read", "Glob", "Grep"):
            self.assertIsNone(self.call(tool))

    def test_after_the_recommender_other_tools_are_denied_without_stopping(self):
        self.assertIsNone(self.call("Skill", skill=RECOMMENDER))
        self.assertDeniedNotStopped(self.call("Bash", command="git ls-files"))
        for tool in ("Edit", "Write", "Workflow", "Skill", "Agent"):
            self.assertDeniedNotStopped(self.call(tool))
        self.assertIsNone(self.call("Read"))  # the run went on

    def test_the_ninth_call_after_the_recommender_stops(self):
        self.assertIsNone(self.call("Skill", skill=RECOMMENDER))
        for i in range(8):
            out = self.call("Read" if i % 2 else "Bash")
            self.assertTrue(out is None or "continue" not in out, i)
        self.assertStopped(self.call("Read"))

    def test_a_pattern_line_in_the_model_text_stops_the_next_call(self):
        self.assertIsNone(self.call("Skill", skill=RECOMMENDER))
        self.assertIsNone(self.call("Read"))
        self.say("Three services, disjoint.\n`PATTERN: lanes | why: disjoint | cost: ~4x`")
        self.assertStopped(self.call("Read"))

    def test_the_skill_template_and_subagent_text_do_not_stop(self):
        self.assertIsNone(self.call("Skill", skill=RECOMMENDER))
        self.say("`PATTERN: <single-agent|lanes|verify> | why: <one sentence> | cost: <multiplier>`")
        self.say("PATTERN: lanes | why: x | cost: 4x", sidechain=True)
        self.assertIsNone(self.call("Read"))

    def test_without_a_state_path_everything_is_stopped(self):
        self.assertStopped(self.call("Skill", env_state=False, skill=RECOMMENDER))


if __name__ == "__main__":
    unittest.main()
