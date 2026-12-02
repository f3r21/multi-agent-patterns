"""plugin/workflows/best-of-n.js and best-of-n-select.js under Node with a stubbed agent() (no LLM).

Same harness as test_lanes_workflow.py. The hook's own scoring (lib/best_of_n.score) is checked against
the workflow's on the same fixture, so the two cannot drift apart silently."""
import json
import shutil
import unittest

from test_lanes_workflow import BASE, run_workflow
from lib import best_of_n as bon
from lib.worktrees import worktree_path

LABELS = ["c111111", "c222222", "c333333"]
LEAKS = ("opus", "sonnet", "haiku", "fable", "cand-good", "cand-bad", "candidate:", "#0", "index")


def gen_args(**overrides):
    args = {"original_task": "Make slugify lowercase.", "decisions": "- keep the signature", "base_sha": BASE,
            "seed": 7, "test_command": "python3 -m unittest discover -s tests",
            "case_command": "PYTHONPATH=. python3 {case}"}
    args.update(overrides)
    return {k: v for k, v in args.items() if v is not None}


def sel_args(**overrides):
    args = dict(gen_args(), candidates=[{"label": l, "sha": "b" * 40, "lines": n} for l, n in zip(LABELS, (9, 3, 5))],
                cases=["test_a.py", "test_b.py"], cases_source="user", cases_sha="d" * 64)
    args.update(overrides)
    return args


def report(passes, visible=True):
    return {"visible_pass": visible, "cases": [{"id": c, "pass": c in passes, "excerpt": "out " + c}
                                               for c in ("test_a.py", "test_b.py")]}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class GenerateWorkflowTest(unittest.TestCase):
    def test_same_prompt_per_candidate_in_the_hook_worktree_with_the_given_models(self):
        out = run_workflow("best-of-n.js", gen_args(models=["opus", "sonnet"], hidden_tests=["hidden/t.py"]),
                           {"candidate:0": {"summary": "done"}})
        calls = out["calls"]
        self.assertEqual([c["label"] for c in calls], ["candidate:0", "candidate:1"])  # no case-writer
        self.assertEqual([c["model"] for c in calls], ["opus", "sonnet"])
        self.assertTrue(all("isolation" not in c for c in calls))
        paths = [worktree_path(BASE, "cand-0"), worktree_path(BASE, "cand-1")]
        self.assertIn(paths[0], calls[0]["prompt"])
        self.assertEqual(calls[0]["prompt"].replace(paths[0], "X"), calls[1]["prompt"].replace(paths[1], "X"))
        self.assertIn("<original_task>\nMake slugify lowercase.\n</original_task>", calls[0]["prompt"])
        self.assertEqual(out["result"]["candidates"][1]["summary"], "the candidate agent returned no result")
        self.assertIsNone(out["result"]["cases"])

    def test_default_models_and_case_writer_without_hidden_tests(self):
        cases = [{"name": "test_a.py", "content": "x"}]
        out = run_workflow("best-of-n.js", gen_args(), {"case-writer": {"cases": cases}})
        self.assertEqual([c.get("model") for c in out["calls"]], ["opus", "sonnet", "sonnet", None])
        self.assertEqual(out["calls"][3]["label"], "case-writer")
        self.assertNotIn(worktree_path(BASE, "cand-0"), out["calls"][3]["prompt"])
        self.assertEqual(out["result"]["cases"], cases)

    def test_refusals(self):
        cases = {
            "original_task": gen_args(original_task=" "),
            "base_sha": gen_args(base_sha="HEAD"),
            "seed": gen_args(seed="7"),
            "test_command": gen_args(test_command=None),
            "case_command": gen_args(case_command="python3 x"),
            "models": gen_args(models=["gpt"]),
        }
        for needle, args in cases.items():
            with self.subTest(needle):
                out = run_workflow("best-of-n.js", args, {})
                self.assertIn(needle, out["error"])
                self.assertEqual(out["calls"], [])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SelectWorkflowTest(unittest.TestCase):
    def run_select(self, reports, judge=None, **overrides):
        results = {"evaluate:" + l: r for l, r in reports.items()}
        if judge is not None:
            results["judge"] = judge
        args = sel_args(**overrides)
        return args, run_workflow("best-of-n-select.js", args, results)

    def test_cases_decide_without_the_judge_and_agree_with_the_hook(self):
        reports = {LABELS[0]: report(["test_a.py", "test_b.py"]), LABELS[1]: report(["test_a.py"]),
                   LABELS[2]: report(["test_a.py"])}
        args, out = self.run_select(reports, judge={"winner": LABELS[1], "reason": "x"})
        result = out["result"]
        self.assertEqual((result["winner"], result["decided_by"]), (LABELS[0], "cases"))
        self.assertNotIn("judge", [c["label"] for c in out["calls"]])
        self.assertEqual((result["discriminating_cases"], result["warning"]), (1, None))
        self.assertAlmostEqual(result["tie_rate"], 1 / 3, places=3)
        facts = bon.score(args, result)
        self.assertEqual(facts["allowed"], [LABELS[0]])
        self.assertEqual(facts["tie_rate"], result["tie_rate"])
        self.assertEqual(facts["scores"], {c["label"]: c["score"] for c in result["candidates"]})

    def test_evaluator_and_judge_are_the_read_only_plugin_agents_and_prompts_are_blind(self):
        reports = {l: report(["test_a.py"]) for l in LABELS}
        _, out = self.run_select(reports, judge={"winner": LABELS[2], "reason": "clearest"})
        types = {c["label"]: c.get("agentType") for c in out["calls"]}
        self.assertEqual({types["evaluate:" + l] for l in LABELS}, {"multi-agent-patterns:bon-evaluator"})
        self.assertEqual(types["judge"], "multi-agent-patterns:bon-judge")
        for call in out["calls"]:
            for leak in LEAKS:
                self.assertNotIn(leak, call["prompt"], call["label"])
        evaluator = next(c for c in out["calls"] if c["label"] == "evaluate:" + LABELS[0])["prompt"]
        self.assertIn(worktree_path(BASE, "eval-" + LABELS[0]), evaluator)
        self.assertIn("PYTHONPATH=. python3 ../map-{}-cases/test_b.py".format(BASE[:12]), evaluator)
        self.assertNotIn(LABELS[1], evaluator)
        result = out["result"]
        self.assertEqual((result["winner"], result["decided_by"], result["judge_reason"]), (LABELS[2], "judge", "clearest"))
        self.assertEqual(result["warning"], "evaluator did not discriminate")

    def test_shuffle_is_seeded(self):
        reports = {l: report(["test_a.py"]) for l in LABELS}
        orders = []
        for seed in (7, 7, 8, 9, 10):
            _, out = self.run_select(reports, judge={"winner": LABELS[0], "reason": "x"}, seed=seed)
            prompt = next(c for c in out["calls"] if c["label"] == "judge")["prompt"]
            orders.append(tuple(sorted(LABELS, key=prompt.index)))
        self.assertEqual(orders[0], orders[1])
        self.assertGreater(len(set(orders)), 1)

    def test_dead_judge_falls_back_to_fewest_lines(self):
        reports = {l: report(["test_a.py"]) for l in LABELS}
        _, out = self.run_select(reports)
        self.assertEqual((out["result"]["winner"], out["result"]["decided_by"]), (LABELS[1], "lines"))

    def test_ineligible_and_dead_evaluators(self):
        reports = {LABELS[0]: report(["test_a.py", "test_b.py"], visible=False), LABELS[1]: report([])}
        args, out = self.run_select(reports)
        result = out["result"]
        self.assertEqual((result["winner"], result["decided_by"]), (LABELS[1], "cases"))
        dead = next(c for c in result["candidates"] if c["label"] == LABELS[2])
        self.assertEqual((dead["visible_pass"], dead["failed"]["test_a.py"]), (False, "not reported"))
        self.assertEqual(bon.score(args, result)["allowed"], [LABELS[1]])

    def test_no_eligible_candidate_no_winner(self):
        _, out = self.run_select({l: report(["test_a.py"], visible=False) for l in LABELS})
        self.assertEqual((out["result"]["winner"], out["result"]["decided_by"]), (None, "none"))

    def test_generated_case_failed_by_all_is_suspect_user_case_is_not(self):
        reports = {LABELS[0]: report(["test_a.py"]), LABELS[1]: report([]), LABELS[2]: report([])}
        args, out = self.run_select(reports, cases_source="generated")
        self.assertEqual(out["result"]["suspect_cases"], ["test_b.py"])
        self.assertEqual(bon.score(args, out["result"])["suspect_cases"], ["test_b.py"])
        _, out = self.run_select(reports)
        self.assertEqual(out["result"]["suspect_cases"], [])
        self.assertEqual(out["result"]["cases_source"], "user")

    def test_refusals(self):
        for label, args in {"original_task": sel_args(original_task=""), "args": sel_args(cases_source="x"),
                            "label": sel_args(candidates=[{"label": "opus", "sha": "b" * 40, "lines": 1}])}.items():
            with self.subTest(label):
                out = run_workflow("best-of-n-select.js", args, {})
                self.assertIn("best-of-n-select", out["error"])
                self.assertEqual(out["calls"], [])


if __name__ == "__main__":
    unittest.main()
