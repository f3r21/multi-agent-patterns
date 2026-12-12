"""Pattern 4 (ADR-0004): the hook side of the blind council.

lib/council.py re-derives the labels and re-counts the vote; it is checked against council.js on the
same scenarios (Node, stubbed agent()), so the two cannot drift apart silently. The hook scripts run
on synthetic payloads in the real format."""
import shutil
import unittest

import copy
import json
import os

from helpers import S1, HookTestCase, rs
from lib import council
from test_council_workflow import council_args, run_council, seats_n, three_proposals, votes, proposal


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class MatchesWorkflowTest(unittest.TestCase):
    def test_labels_match_the_workflow_for_any_seed_and_proposing_seats(self):
        for seed in (0, 1, 7, 123456, -5, 2 ** 31 + 3):
            for dead in (None, 0, 2):
                results = three_proposals()
                if dead is not None:
                    del results["propose:seat-{}".format(dead)]
                r = run_council(council_args(seed=seed), results)["result"]
                expected = {label: entry["seat"] for label, entry in r["mapping"].items()}
                self.assertEqual(council.labels(seed, r["proposing"]), expected, (seed, dead))

    def scenarios(self):
        """(args, stub results) covering every tally path of council.js."""
        four = {"propose:seat-{}".format(i): proposal("T{}".format(i)) for i in range(4)}
        four.update(votes(("T1", "T2", "T3"), ("T0", "T2", "T3"), ("T0", "T3", "T1"), ("T2", "T1", "T0")))
        tie = dict(three_proposals(), **votes(("T1", "T2"), ("T2", "T0"), ("T0", "T1")))
        dead_voter = three_proposals()
        del dead_voter["vote:seat-1"]
        no_quorum = three_proposals()
        del no_quorum["vote:seat-0"], no_quorum["vote:seat-1"]
        dead_proposer = three_proposals()
        del dead_proposer["propose:seat-1"]
        dead_proposer["vote:seat-1"] = {"rank_by_title": ["T2", "T0"]}
        out = [(council_args(), three_proposals()), (council_args(seats=seats_n(4)), four),
               (council_args(), dead_voter), (council_args(), no_quorum), (council_args(), dead_proposer)]
        out += [(council_args(seed=seed), tie) for seed in range(1, 6)]
        return out

    def test_tally_matches_the_workflow(self):
        for args, results in self.scenarios():
            r = run_council(args, results)["result"]
            ballots = [{"voter": b["voter"], "ranking": b["ranking"]} for b in r["ballots"]]
            seat_count = len(args.get("seats") or DEFAULT_SEATS)
            mine = council.tally(args["seed"], r["proposing"], ballots, voters=list(range(seat_count)))
            for key in ("ballots", "invalid_ballots", "scores", "first_places", "winner", "tie_break"):
                self.assertEqual(mine[key], r[key], (key, args["seed"]))



COUNCIL = "multi-agent-patterns:council"
LAUNCH_ID = "toolu_council_01"
DEFAULT_SEATS = [{"model": "opus", "effort": "high", "stance": "pragmatist"},
                 {"model": "sonnet", "effort": "medium", "stance": "minimalist"},
                 {"model": "sonnet", "effort": "medium", "stance": "risk-first"}]


class CouncilHookCase(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()

    def launch(self, args, tool_use_id=LAUNCH_ID):
        p = self.payload("pretooluse_workflow_review", session_id=S1, tool_use_id=tool_use_id)
        p["tool_input"] = {"name": COUNCIL, "args": args}
        return self.run_hook("on_run_entry.py", p)


class LaunchTest(CouncilHookCase):
    def test_a_valid_launch_opens_a_run_and_records_what_the_council_was_launched_with(self):
        self.assertExit(self.launch(council_args()), 0)
        run = self.run_state()
        self.assertEqual((run["pattern"], run["status"]), ("council", "active"))
        self.assertEqual(run["pending_council"], {
            "tool_use_id": LAUNCH_ID, "seed": 7, "seats": DEFAULT_SEATS, "original_task": "Add a cache to textkit.",
            "decisions": "- stdlib only", "question": "Where should the cache live?"})

    def test_a_launch_inside_a_pattern_run_keeps_that_run(self):
        self.start_run(pattern="parallel-lanes")
        self.assertExit(self.launch(council_args()), 0)
        self.assertEqual(self.run_state()["pattern"], "parallel-lanes")
        self.assertEqual(self.run_state()["pending_council"]["tool_use_id"], LAUNCH_ID)

    def test_bad_args_are_refused_and_open_no_run(self):
        seat = {"model": "sonnet", "effort": "medium", "stance": "x"}
        for bad in (council_args(original_task=" "), council_args(question=None), council_args(seed="7"),
                    council_args(seed=True), council_args(decisions=["a"]), council_args(seats=[seat]),
                    council_args(seats=[seat] * 6), council_args(seats=[seat, dict(seat, model="gpt")]),
                    council_args(seats=[seat, dict(seat, effort="huge")]),
                    council_args(seats=[seat, dict(seat, stance="s" * 201)])):
            r = self.launch(bad)
            self.assertExit(r, 2)
            self.assertIn("council not launched", r.stderr)
            self.assertIsNone(self.run_state(), bad)



SYNTH = {"decision": "Keep the cache in textkit/cache.py.", "dissent": ["T1 wanted no cache."],
         "open_questions": ["Should the cache be bounded?"]}
SEED_QUESTION = ("Council tied on Borda and first places; winner chosen by seed. "
                 "Confirm or pick another proposal.")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class NotificationTest(CouncilHookCase):
    def council_result(self, results=None, **args):
        stub = dict(three_proposals(), synthesize=SYNTH) if results is None else results
        return run_council(council_args(**args), stub)["result"]

    def notify(self, result, tool_use_id=LAUNCH_ID, status="completed"):
        p = self.payload("userpromptsubmit_review_notification")
        p["prompt"] = (p["prompt"]
                       .replace("toolu_fixture_07", tool_use_id)
                       .replace('{"verdict":"APPROVE","findings":[],"refuted":[],"unverified":0,"capped":0,"capped_blocking":0}',
                                json.dumps(result))
                       .replace("<status>completed</status>", "<status>{}</status>".format(status)))
        return self.run_hook("on_verdict.py", p)

    def decide(self, result=None, **args):
        self.assertExit(self.launch(council_args(**args)), 0)
        result = result or self.council_result(**args)
        r = self.notify(result)
        self.assertExit(r, 0)
        return r, result

    def artifacts(self, run_id):
        d = os.path.join(self.root, ".team", "runs", "artifacts", run_id)
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def ended_run(self):
        """The ephemeral council run ends at its notification and moves to history at the next start."""
        run = self.run_state()
        self.assertEqual(run["status"], "ended")
        return run

    def test_a_seat_without_a_proposal_votes_and_its_ballot_is_recounted(self):
        results = dict(three_proposals(), synthesize=SYNTH)
        del results["propose:seat-1"]
        results["vote:seat-1"] = {"rank_by_title": ["T2", "T0"]}
        result = self.council_result(results)
        self.assertEqual(len(result["mapping"]), 2)
        self.assertExit(self.launch(council_args()), 0)
        r = self.notify(result)
        rec = self.ended_run()["council"]
        self.assertEqual((rec["status"], rec["tie_break"], rec["invalid_ballots"]), ("decided", "none", 0))
        self.assertEqual(result["titles"][rec["winner"]], "T2")
        self.assertIn('"T2"', self.context(r))

    def test_a_matching_result_is_recorded_as_the_decision(self):
        r, result = self.decide()
        run = self.ended_run()
        self.assertIn("has ended on its own", self.context(r))
        rec = run["council"]
        self.assertEqual(rec["status"], "decided")
        self.assertEqual((rec["winner"], rec["tie_break"], rec["scores"]),
                         (result["winner"], "none", result["scores"]))
        self.assertEqual(rec["mapping"][rec["winner"]]["seat"], 0)
        self.assertEqual((rec["decision"], rec["dissent"], rec["open_questions"]),
                         (SYNTH["decision"], SYNTH["dissent"], SYNTH["open_questions"]))
        self.assertEqual(rec["original_task"], "Add a cache to textkit.")
        self.assertIsNone(run["pending_council"])
        self.assertEqual(self.artifacts(run["run_id"]), ["council.decided.tie-none.json"])

    def test_inside_a_pattern_run_the_decision_is_recorded_and_the_run_stays_active(self):
        self.start_run(pattern="parallel-lanes")
        self.decide()
        run = self.run_state()
        self.assertEqual((run["pattern"], run["status"]), ("parallel-lanes", "active"))
        self.assertEqual(run["council"]["status"], "decided")
        self.assertIsNone(run["pending_council"])

    def test_the_exact_decisions_block_is_handed_back(self):
        r, result = self.decide()
        # The winner is named by title too, so its label is never read as one of the question's options.
        block = ("<decisions>\n- stdlib only\nCouncil decision (proposal {}, \"{}\"):\nKeep the cache in textkit/cache.py.\n"
                 "</decisions>".format(result["winner"], result["titles"][result["winner"]]))
        self.assertEqual(self.run_state()["council"]["decisions_block"], block)
        self.assertIn(block, self.context(r))
        self.assertIn("verbatim", self.context(r))
        self.assertIn("not the question's options", self.context(r))
        self.assertTrue(result["winner"].startswith("P"))

    def test_without_earlier_decisions_the_block_holds_only_the_council_decision(self):
        r, result = self.decide(decisions=None)
        self.assertEqual(self.run_state()["council"]["decisions_block"],
                         "<decisions>\nCouncil decision (proposal {}, \"{}\"):\nKeep the cache in textkit/cache.py.\n"
                         "</decisions>".format(result["winner"], result["titles"][result["winner"]]))

    def forged(self, change):
        result = self.council_result()
        forged = copy.deepcopy(result)
        change(forged)
        return forged

    def assertRejected(self, forged, reason):
        r, _ = self.decide(forged)
        rec = self.ended_run()["council"]
        self.assertEqual(rec["status"], "rejected")
        self.assertIn(reason, rec["reason"])
        self.assertNotIn("decision", rec)
        self.assertNotIn("decisions_block", rec)
        self.assertNotIn("<decisions>", self.context(r))
        self.assertIn("No decision recorded", self.context(r))
        self.assertTrue(self.artifacts(self.run_state()["run_id"])[0].startswith("council.rejected"))

    def test_a_winner_that_differs_from_the_recount_is_rejected(self):
        def change(r):
            r["winner"] = next(l for l in r["scores"] if l != r["winner"])
        self.assertRejected(self.forged(change), "winner")

    def test_forged_scores_are_rejected(self):
        def change(r):
            r["scores"][r["winner"]] += 5
        self.assertRejected(self.forged(change), "scores")

    def test_a_ballot_marked_valid_that_names_the_voters_own_label_is_rejected(self):
        def change(r):
            own = {e["seat"]: l for l, e in r["mapping"].items()}
            b = r["ballots"][0]
            b["ranking"] = [own[b["voter"]]] + b["ranking"][1:]
        self.assertRejected(self.forged(change), "ballots")

    def test_a_mapping_that_differs_from_the_seed_is_rejected(self):
        def change(r):
            a, b = sorted(r["mapping"])[:2]
            r["mapping"][a], r["mapping"][b] = r["mapping"][b], r["mapping"][a]
        self.assertRejected(self.forged(change), "mapping")

    def test_decided_without_a_decision_is_rejected(self):
        def change(r):
            r["decision"] = " "
        self.assertRejected(self.forged(change), "decision")

    def test_an_off_schema_result_is_rejected(self):
        self.assertRejected({"winner": "P1"}, "schema")

    def test_a_notification_for_another_launch_is_ignored(self):
        self.assertExit(self.launch(council_args()), 0)
        self.assertExit(self.notify(self.council_result(), tool_use_id="toolu_other"), 0)
        run = self.run_state()
        self.assertEqual(run["status"], "active")
        self.assertNotIn("council", run)
        self.assertEqual(run["pending_council"]["tool_use_id"], LAUNCH_ID)

    def test_a_council_that_did_not_complete_records_no_decision(self):
        self.assertExit(self.launch(council_args()), 0)
        r = self.notify(self.council_result(), status="failed")
        self.assertExit(r, 0)
        rec = self.ended_run()["council"]
        self.assertEqual(rec["status"], "not_completed")
        self.assertNotIn("decision", rec)
        self.assertIn("launch the council again", self.context(r))

    def test_failed_councils_record_no_decision_and_say_it_may_be_relaunched(self):
        no_quorum = three_proposals()
        del no_quorum["vote:seat-0"], no_quorum["vote:seat-1"]
        cases = {"no_quorum": no_quorum, "too_few_proposals": {"propose:seat-0": proposal("T0")},
                 "no_synthesis": three_proposals()}
        for status, stub in cases.items():
            with self.subTest(status=status):
                result = self.council_result(stub)
                self.assertEqual(result["status"], status)
                r, _ = self.decide(result)
                rec = self.ended_run()["council"]
                self.assertEqual(rec["status"], status)
                self.assertNotIn("decision", rec)
                self.assertIn("launch the council again", self.context(r))

    def test_a_seed_tie_adds_an_open_question_for_the_human(self):
        stub = dict(three_proposals(), synthesize=SYNTH, **votes(("T1", "T2"), ("T2", "T0"), ("T0", "T1")))
        r, result = self.decide(self.council_result(stub))
        self.assertEqual(result["tie_break"], "seed")
        rec = self.run_state()["council"]
        self.assertEqual(rec["open_questions"], SYNTH["open_questions"] + [SEED_QUESTION])
        self.assertIn(SEED_QUESTION, self.context(r))

    def test_no_seed_question_when_scores_or_first_places_decide(self):
        four = {"propose:seat-{}".format(i): proposal("T{}".format(i)) for i in range(4)}
        four.update(votes(("T1", "T2", "T3"), ("T0", "T2", "T3"), ("T0", "T3", "T1"), ("T2", "T1", "T0")),
                    synthesize=SYNTH)
        for tie_break, stub, args in (("none", None, {}), ("first_places", four, {"seats": seats_n(4)})):
            with self.subTest(tie_break=tie_break):
                result = self.council_result(stub, **args)
                self.assertEqual(result["tie_break"], tie_break)
                self.decide(result, **args)
                self.assertEqual(self.run_state()["council"]["open_questions"], SYNTH["open_questions"])



@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TruncatedResultTest(CouncilHookCase):
    """The notification cuts <result> at ~8000 chars; the hook reads the full result from the workflow
    record, as for verify and review (ADR-0009)."""
    LAUNCH = "toolu_fixture_07"  # the id of the launched-workflow fixture
    SUFFIX = "\n... (truncated 4182 chars, full result in /tmp/tasks/wfixture02.output)"

    def launch_council(self):
        self.assertExit(self.launch(council_args(), tool_use_id=self.LAUNCH), 0)
        p = self.payload("posttooluse_workflow_review_launched")
        p["tool_input"] = {"name": COUNCIL, "args": council_args()}
        self.assertExit(self.run_hook("on_workflow_launched.py", p), 0)

    def write_record(self, result):
        d = os.path.join(self.projects_dir(), S1, "workflows")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "wf_fixture-0002.json"), "w") as f:
            json.dump({"runId": "wf_fixture-0002", "taskId": "wfixture02", "status": "completed", "result": result}, f)

    def notify_truncated(self, result):
        p = self.payload("userpromptsubmit_review_notification",
                         transcript_path=os.path.join(self.projects_dir(), S1 + ".jsonl"))
        full = '{"verdict":"APPROVE","findings":[],"refuted":[],"unverified":0,"capped":0,"capped_blocking":0}'
        p["prompt"] = p["prompt"].replace(full, json.dumps(result)[:300] + self.SUFFIX)
        r = self.run_hook("on_verdict.py", p)
        self.assertExit(r, 0)
        return r

    def test_a_truncated_result_is_read_from_the_workflow_record(self):
        result = run_council(council_args(), dict(three_proposals(), synthesize=SYNTH))["result"]
        self.launch_council()
        self.write_record(result)
        r = self.notify_truncated(result)
        rec = self.run_state()["council"]
        self.assertEqual((rec["status"], rec["winner"]), ("decided", result["winner"]))
        self.assertIn(rec["decisions_block"], self.context(r))

    def test_a_truncated_result_without_a_record_is_rejected_for_that_reason(self):
        result = run_council(council_args(), dict(three_proposals(), synthesize=SYNTH))["result"]
        self.launch_council()
        r = self.notify_truncated(result)
        rec = self.run_state()["council"]
        self.assertEqual(rec["status"], "rejected")
        self.assertEqual(rec["reason"], "result truncated and workflow record unavailable")
        self.assertNotIn("schema", self.context(r))
        self.assertIn("result truncated and workflow record unavailable", self.context(r))



RUN3 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "council")


class Run3RegressionTest(CouncilHookCase):
    """council-mechanics run 3 (2026-12-02), recorded with the letter labels of versions before 0.3.0 (so it also
    covers label_scheme()): the workflow decided with a 1200-character decision, but the
    task-notification escapes < and > inside <result> (`<root>` arrived as `&lt;root&gt;`), so the hook
    read 1206 characters and rejected the council. Fixtures: the real workflow record and notification."""
    LAUNCH = "toolu_01PGXZqeYS131DgRMwraJ8Hu"

    def setUp(self):
        super().setUp()
        with open(os.path.join(RUN3, "run3-record.json")) as f:
            self.record = json.load(f)
        with open(os.path.join(RUN3, "run3-notification.txt")) as f:
            self.notification = f.read()
        self.assertEqual(len(self.record["result"]["decision"]), 1200)
        self.assertIn("&lt;root&gt;", self.notification)

    def launch_run3(self):
        self.assertExit(self.launch(self.record["args"], tool_use_id=self.LAUNCH), 0)
        p = self.payload("posttooluse_workflow_review_launched", tool_use_id=self.LAUNCH)
        p["tool_input"] = {"name": COUNCIL, "args": self.record["args"]}
        p["tool_response"].update(taskId=self.record["taskId"], runId=self.record["runId"])
        self.assertExit(self.run_hook("on_workflow_launched.py", p), 0)

    def notify_run3(self, with_record):
        if with_record:
            d = os.path.join(self.projects_dir(), S1, "workflows")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, self.record["runId"] + ".json"), "w") as f:
                json.dump(self.record, f)
        p = self.payload("userpromptsubmit_review_notification",
                         transcript_path=os.path.join(self.projects_dir(), S1 + ".jsonl"))
        p["prompt"] = self.notification
        r = self.run_hook("on_verdict.py", p)
        self.assertExit(r, 0)
        return r

    def assertDecidedExactly(self, r):
        rec = self.run_state()["council"]
        self.assertEqual(rec["status"], "decided", rec.get("reason"))
        self.assertEqual(rec["decision"], self.record["result"]["decision"])
        self.assertIn("`<root>/.index.json`", rec["decisions_block"])
        self.assertNotIn("&lt;", rec["decisions_block"])
        self.assertIn(rec["decisions_block"], self.context(r))

    def test_the_workflow_record_is_read_first_and_the_decision_is_exact(self):
        self.launch_run3()
        # Make the notification's copy differ, so only a hook that reads the record first passes.
        self.notification = self.notification.replace("rejected separately.", "rejected later.")
        self.assertNotEqual(self.notification.count("rejected later."), 0)
        self.assertDecidedExactly(self.notify_run3(with_record=True))

    def test_without_the_record_the_notification_is_unescaped(self):
        self.launch_run3()
        self.assertDecidedExactly(self.notify_run3(with_record=False))


class DecisionLengthTest(unittest.TestCase):
    """The hook counts code points, as council.js does with Array.from: never bytes or UTF-16 units."""
    def pending(self):
        return council.launch_problem(council_args())[0]

    def result_with(self, decision):
        r = run_council(council_args(), dict(three_proposals(), synthesize=dict(SYNTH, decision="x")))["result"]
        return dict(r, decision=decision)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_1600_code_points_pass_whatever_their_bytes(self):
        for decision in ("a" * 1600, "é" * 1600, "😀" * 1600, "a" * 1599 + "…"):
            record, _ = council.process(self.pending(), True, self.result_with(decision), "completed")
            self.assertEqual(record["status"], "decided", (len(decision.encode()), record.get("reason")))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_reason_says_what_is_wrong_with_the_decision_and_keeps_its_length(self):
        cases = {None: ("missing", None), "  ": ("empty", 2), "a" * 1601: ("over the 1600-character cap (1601 characters)", 1601)}
        for decision, (reason, length) in cases.items():
            with self.subTest(decision=None if decision is None else len(decision)):
                result = self.result_with(decision)
                if decision is None:
                    del result["decision"]
                record, message = council.process(self.pending(), True, result, "completed")
                self.assertEqual(record["status"], "rejected")
                self.assertIn("decision " + reason, record["reason"])
                self.assertEqual(record.get("decision_length"), length)
                self.assertIn(reason, message)


if __name__ == "__main__":
    unittest.main()
