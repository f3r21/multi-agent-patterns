"""plugin/workflows/council.js under Node with a stubbed agent() (no LLM), ADR-0004.

Same harness as test_lanes_workflow.py, with two additions. agent() enforces the schema's length and
count constraints like the real harness: it throws instead of returning an over-long value
(helpers.SCHEMA_STUB_JS). And for ballots: voters only see labels
assigned at run time, so a vote stub {"rank_by_title": [...]} is answered by reading the
<proposal label="X"> blocks of the vote prompt and ranking those labels in the given title order."""
import json
import os
import shutil
import unittest

from helpers import SCHEMA_STUB_JS, run_node
from test_lanes_workflow import WORKFLOWS

HARNESS = SCHEMA_STUB_JS + """
const body = require('fs').readFileSync(process.argv[1], 'utf8').replace('export const meta', 'const meta')
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const run = new AsyncFunction('args', 'agent', 'phase', 'log', 'parallel', 'pipeline', body)
const stub = JSON.parse(require('fs').readFileSync(0, 'utf8'))
// Like the workflow runtime: these throw, so a script that uses them fails here too.
Math.random = () => { throw new Error('Math.random() is not available in workflows') }
Date.now = () => { throw new Error('Date.now() is not available in workflows') }
const calls = []
const agent = async (prompt, opts) => {
  const rest = opts || {}
  calls.push({ prompt, ...rest })
  const r = stub.results[rest.label]
  if (r && r.rank_by_title) {
    const shown = {}
    for (const m of prompt.matchAll(/<proposal label="(P[1-5])">\\ntitle: (.*)/g)) shown[m[2]] = m[1]
    return { ranking: r.rank_by_title.filter(t => t in shown).map(t => shown[t]), reason: 'stub' }
  }
  return r === undefined ? null : harnessResult(rest.schema, r)
}
const parallel = thunks => Promise.all(thunks.map(t => Promise.resolve().then(t).catch(() => null)))
run(stub.args, agent, () => {}, () => {}, parallel, null)
  .then(r => console.log(JSON.stringify({ result: r, calls })))
  .catch(e => console.log(JSON.stringify({ error: e.message, calls })))
"""


def run_council(args, results):
    return run_node(HARNESS, os.path.join(WORKFLOWS, "council.js"), {"args": args, "results": results})


def council_args(**overrides):
    args = {"original_task": "Add a cache to textkit.", "decisions": "- stdlib only",
            "question": "Where should the cache live?", "seed": 7}
    args.update(overrides)
    return {k: v for k, v in args.items() if v is not None}


def proposal(title, approach="Do it simply.", tradeoffs="Some cost.", risks="Some risk."):
    return {"title": title, "approach": approach, "tradeoffs": tradeoffs, "risks": risks}


def calls_by_prefix(out, prefix):
    return [c for c in out["calls"] if c["label"].startswith(prefix)]


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ProposeTest(unittest.TestCase):
    def test_default_seats_propose_with_their_model_effort_and_own_stance_only(self):
        out = run_council(council_args(), three_proposals())
        proposers = calls_by_prefix(out, "propose:")
        self.assertEqual([c["label"] for c in proposers], ["propose:seat-0", "propose:seat-1", "propose:seat-2"])
        self.assertEqual([(c["model"], c["effort"]) for c in proposers],
                         [("opus", "high"), ("sonnet", "medium"), ("sonnet", "medium")])
        self.assertTrue(all(c["agentType"] == "multi-agent-patterns:council-seat" for c in proposers))
        stances = ["pragmatist", "minimalist", "risk-first"]
        for call, stance in zip(proposers, stances):
            self.assertIn("<original_task>\nAdd a cache to textkit.\n</original_task>", call["prompt"])
            self.assertIn("<decisions>\n- stdlib only\n</decisions>", call["prompt"])
            self.assertIn("Where should the cache live?", call["prompt"])
            self.assertIn(stance, call["prompt"])
            for other in stances:
                if other != stance:
                    self.assertNotIn(other, call["prompt"])

    def test_bad_args_are_refused_before_any_agent_runs(self):
        seat = {"model": "sonnet", "effort": "medium", "stance": "x"}
        for bad in (council_args(original_task=" "), council_args(question=None), council_args(seed="7"),
                    council_args(decisions=["a"]), council_args(seats=[seat]), council_args(seats=[seat] * 6),
                    council_args(seats=[seat, dict(seat, model="gpt")]),
                    council_args(seats=[seat, dict(seat, effort="huge")]),
                    council_args(seats=[seat, dict(seat, stance="s" * 201)])):
            out = run_council(bad, {})
            self.assertIn("error", out, bad)
            self.assertEqual(out["calls"], [], bad)

    def test_custom_seats_may_seat_fable(self):
        seats = [{"model": "fable", "effort": "max", "stance": "bold"},
                 {"model": "haiku", "effort": "low", "stance": "cheap"}]
        out = run_council(council_args(seats=seats), {"propose:seat-0": proposal("T0"), "propose:seat-1": proposal("T1")})
        self.assertEqual([(c["model"], c["effort"]) for c in calls_by_prefix(out, "propose:")],
                         [("fable", "max"), ("haiku", "low")])


STANCES = ("pragmatist", "minimalist", "risk-first")
MODEL_WORDS = ("opus", "sonnet", "haiku", "fable", "claude")


def three_proposals(**seat_overrides):
    results = {"propose:seat-{}".format(i): proposal("T{}".format(i)) for i in range(3)}
    for i, prop in seat_overrides.items():
        results["propose:" + i.replace("_", "-")] = prop
    for i in range(3):
        results["vote:seat-{}".format(i)] = {"rank_by_title": ["T0", "T1", "T2"]}
    return results


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class VoteTest(unittest.TestCase):
    def test_each_voter_is_fresh_and_sees_only_the_other_proposals(self):
        out = run_council(council_args(), three_proposals())
        voters = calls_by_prefix(out, "vote:")
        self.assertEqual([c["label"] for c in voters], ["vote:seat-0", "vote:seat-1", "vote:seat-2"])
        self.assertEqual([(c["model"], c["effort"]) for c in voters],
                         [("opus", "high"), ("sonnet", "medium"), ("sonnet", "medium")])
        for i, call in enumerate(voters):
            titles = [t for t in ("T0", "T1", "T2") if "title: " + t in call["prompt"]]
            self.assertEqual(titles, [t for t in ("T0", "T1", "T2") if t != "T{}".format(i)])
            self.assertEqual(call["prompt"].count("<proposal label="), 2)

    def test_vote_prompts_carry_no_stance_and_no_model_name(self):
        leaky = proposal("T1", approach="As Opus, a pragmatist, I keep it in memory.",
                         risks="Claude Sonnet would call this risk-first thinking.")
        out = run_council(council_args(), three_proposals(seat_1=leaky))
        voters = calls_by_prefix(out, "vote:")
        for call in voters:
            lowered = call["prompt"].lower()
            for word in STANCES + MODEL_WORDS:
                self.assertNotIn(word, lowered, call["label"])
        shown = voters[0]["prompt"]
        self.assertIn("As [redacted], a [redacted], I keep it in memory.", shown)
        self.assertIn("[redacted] [redacted] would call this [redacted] thinking.", shown)
        self.assertEqual(out["result"]["redactions"], 5)

    def test_an_over_long_proposal_is_clipped_and_stays_on_the_ballot(self):
        results = three_proposals(seat_1=proposal("T1", approach="a" * 2000, risks="r" * 900))
        out = run_council(council_args(), results)
        self.assertEqual(out["result"]["proposing"], [0, 1, 2])
        [vote] = [c for c in calls_by_prefix(out, "vote:") if c["label"] != "vote:seat-1"][:1]
        self.assertIn("approach: " + "a" * 1499 + "…", vote["prompt"])
        [call] = [c for c in calls_by_prefix(out, "propose:") if c["label"] == "propose:seat-1"]
        self.assertTrue(all("maxLength" not in p for p in call["schema"]["properties"].values()))
        self.assertIn("1500", call["prompt"])

    def test_a_failed_seat_gets_one_fresh_agent_under_the_same_seat(self):
        results = three_proposals()
        del results["propose:seat-2"]
        results["propose:seat-2:retry"] = proposal("T2")
        out = run_council(council_args(), results)
        self.assertEqual([c["label"] for c in calls_by_prefix(out, "propose:")],
                         ["propose:seat-0", "propose:seat-1", "propose:seat-2", "propose:seat-2:retry"])
        retry = calls_by_prefix(out, "propose:seat-2")
        self.assertEqual(retry[0]["prompt"], retry[1]["prompt"])
        self.assertEqual(out["result"]["proposing"], [0, 1, 2])

    def test_a_dead_seat_still_votes_so_two_proposals_do_not_always_tie(self):
        results = three_proposals()
        del results["propose:seat-2"]
        results["vote:seat-2"] = {"rank_by_title": ["T1", "T0"]}
        out = run_council(council_args(), results)
        self.assertEqual([c["label"] for c in calls_by_prefix(out, "propose:")],
                         ["propose:seat-0", "propose:seat-1", "propose:seat-2", "propose:seat-2:retry"])
        votes = calls_by_prefix(out, "vote:")
        self.assertEqual([c["label"] for c in votes], ["vote:seat-0", "vote:seat-1", "vote:seat-2"])
        self.assertEqual([c["prompt"].count("<proposal label=") for c in votes], [1, 1, 2])
        res = out["result"]
        self.assertEqual(res["tie_break"], "none")  # seat 2 breaks the 1-1 on merit, not the seed
        self.assertEqual(res["titles"][res["winner"]], "T1")

    def test_fewer_than_two_proposals_means_no_vote(self):
        out = run_council(council_args(), {"propose:seat-0": proposal("T0")})
        self.assertEqual(calls_by_prefix(out, "vote:"), [])
        self.assertEqual(out["result"]["status"], "too_few_proposals")


def shown_order(call):
    import re
    return re.findall(r'<proposal label="(P[1-5])">', call["prompt"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class LabelTest(unittest.TestCase):
    def test_the_same_seed_gives_the_same_labels(self):
        a = run_council(council_args(seed=3), three_proposals())["result"]["mapping"]
        b = run_council(council_args(seed=3), three_proposals())["result"]["mapping"]
        self.assertEqual(a, b)
        self.assertEqual(sorted(a), ["P1", "P2", "P3"])
        self.assertEqual(sorted(e["seat"] for e in a.values()), [0, 1, 2])

    def test_other_seeds_give_other_labels(self):
        mappings = {json.dumps(run_council(council_args(seed=s), three_proposals())["result"]["mapping"], sort_keys=True)
                    for s in range(1, 9)}
        self.assertGreater(len(mappings), 1)

    def test_voters_see_the_other_proposals_in_rotated_orders(self):
        seats = [{"model": "sonnet", "effort": "low", "stance": "s{}".format(i)} for i in range(4)]
        results = {"propose:seat-{}".format(i): proposal("T{}".format(i)) for i in range(4)}
        out = run_council(council_args(seats=seats), results)
        orders = [shown_order(c) for c in calls_by_prefix(out, "vote:")]
        self.assertEqual(len(orders), 4)
        self.assertEqual(len({tuple(o) for o in orders}), 4)
        self.assertGreater(len({o[0] for o in orders}), 1)


def seat_of(result, label):
    return result["mapping"][label]["seat"]


def by_seat(result, field):
    return {seat_of(result, label): value for label, value in result[field].items()}


def votes(*rankings):
    """One rank_by_title stub per seat, in seat order."""
    return {"vote:seat-{}".format(i): {"rank_by_title": list(r)} for i, r in enumerate(rankings)}


def seats_n(n):
    return [{"model": "sonnet", "effort": "low", "stance": "s{}".format(i)} for i in range(n)]


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TallyTest(unittest.TestCase):
    def test_borda_over_the_other_proposals(self):
        out = run_council(council_args(), three_proposals())
        r = out["result"]
        # Every voter prefers T0 > T1 > T2 among what it sees: seat 0 gives T1 2, T2 1; seat 1 gives T0 2, T2 1;
        # seat 2 gives T0 2, T1 1.
        self.assertEqual(by_seat(r, "scores"), {0: 4, 1: 3, 2: 2})
        self.assertEqual(seat_of(r, r["winner"]), 0)
        self.assertEqual(r["tie_break"], "none")
        self.assertEqual(r["invalid_ballots"], 0)

    def test_a_tie_on_points_goes_to_most_first_places(self):
        results = {"propose:seat-{}".format(i): proposal("T{}".format(i)) for i in range(4)}
        results.update(votes(("T1", "T2", "T3"), ("T0", "T2", "T3"), ("T0", "T3", "T1"), ("T2", "T1", "T0")))
        r = run_council(council_args(seats=seats_n(4)), results)["result"]
        self.assertEqual(by_seat(r, "scores"), {0: 7, 1: 6, 2: 7, 3: 4})
        self.assertEqual(by_seat(r, "first_places"), {0: 2, 1: 1, 2: 1, 3: 0})
        self.assertEqual(seat_of(r, r["winner"]), 0)
        self.assertEqual(r["tie_break"], "first_places")

    def test_a_full_tie_goes_to_the_seeded_order_and_says_so(self):
        results = three_proposals()
        results.update(votes(("T1", "T2"), ("T2", "T0"), ("T0", "T1")))
        winners = set()
        for seed in range(1, 9):
            r = run_council(council_args(seed=seed), results)["result"]
            self.assertEqual(by_seat(r, "scores"), {0: 3, 1: 3, 2: 3})
            self.assertEqual(r["tie_break"], "seed")
            again = run_council(council_args(seed=seed), results)["result"]
            self.assertEqual(seat_of(again, again["winner"]), seat_of(r, r["winner"]))
            winners.add(seat_of(r, r["winner"]))
        self.assertGreater(len(winners), 1)

    def raw_ballots(self, rankings_by_seat):
        """Ballots given as seat lists, translated to this seed's labels (labels are seed-stable, see LabelTest)."""
        mapping = run_council(council_args(), three_proposals())["result"]["mapping"]
        label = {e["seat"]: l for l, e in mapping.items()}
        results = three_proposals()
        for seat, ranking in rankings_by_seat.items():
            results["vote:seat-{}".format(seat)] = {"ranking": [label[s] for s in ranking], "reason": "raw"}
        return results

    def test_a_ballot_naming_the_voters_own_proposal_is_invalid_and_not_counted(self):
        r = run_council(council_args(), self.raw_ballots({0: [0, 1]}))["result"]
        self.assertEqual(r["invalid_ballots"], 1)
        self.assertEqual([b["valid"] for b in sorted(r["ballots"], key=lambda b: b["voter"])], [False, True, True])
        # Only seats 1 and 2 count: seat 1 gives T0 2, T2 1; seat 2 gives T0 2, T1 1.
        self.assertEqual(by_seat(r, "scores"), {0: 4, 1: 1, 2: 1})

    def test_incomplete_or_repeated_ballots_are_invalid(self):
        r = run_council(council_args(), self.raw_ballots({0: [1], 1: [2, 2]}))["result"]
        self.assertEqual(r["invalid_ballots"], 2)

    def test_fewer_than_two_valid_ballots_means_no_decision(self):
        results = self.raw_ballots({0: [0, 1], 1: [1, 0]})
        out = run_council(council_args(), results)
        self.assertEqual(out["result"]["status"], "no_quorum")
        self.assertIsNone(out["result"]["winner"])
        self.assertEqual(calls_by_prefix(out, "synthesize"), [])

    def test_a_dead_voter_casts_an_invalid_ballot(self):
        results = three_proposals()
        del results["vote:seat-2"]
        r = run_council(council_args(), results)["result"]
        self.assertEqual(r["invalid_ballots"], 1)



SYNTH = {"decision": "Keep the cache in textkit/cache.py.", "dissent": ["T1 wanted no cache."],
         "open_questions": ["Should the cache be bounded?"]}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class SynthesizeTest(unittest.TestCase):
    def test_the_synthesizer_gets_the_winner_the_scores_and_the_dissent(self):
        results = dict(three_proposals(), synthesize=SYNTH)
        results["propose:seat-0"] = proposal("T0", approach="Put it in cache.py.", risks="Unbounded growth.")
        results["propose:seat-1"] = proposal("T1", risks="Slower lookups.")
        out = run_council(council_args(), results)
        [call] = calls_by_prefix(out, "synthesize")
        self.assertEqual(call["agentType"], "multi-agent-patterns:council-synthesizer")
        self.assertEqual(call["effort"], "medium")
        self.assertNotIn("model", call)
        prompt = call["prompt"]
        self.assertIn("<original_task>\nAdd a cache to textkit.\n</original_task>", prompt)
        self.assertIn("approach: Put it in cache.py.", prompt)
        self.assertIn("T1", prompt)
        self.assertIn("Slower lookups.", prompt)
        self.assertNotIn("approach: Do it simply.", prompt)  # losing approaches are dissent, not material
        for word in STANCES + MODEL_WORDS:
            self.assertNotIn(word, prompt.lower())
        r = out["result"]
        self.assertEqual(r["status"], "decided")
        self.assertEqual((r["decision"], r["dissent"], r["open_questions"]),
                         (SYNTH["decision"], SYNTH["dissent"], SYNTH["open_questions"]))
        self.assertEqual(r["titles"], {label: "T{}".format(seat_of(r, label)) for label in r["titles"]})

    def test_a_dead_synthesizer_leaves_no_decision(self):
        out = run_council(council_args(), three_proposals())
        self.assertEqual(out["result"]["status"], "no_synthesis")
        self.assertIsNone(out["result"]["decision"])

    def test_the_caps_live_in_code_not_in_the_synthesizer_schema(self):
        # The harness enforces schema caps itself and throws after 5 retries (run wf_45c234f9-11e),
        # so a cap in the schema would skip the shorten-retry below and kill the workflow.
        out = run_council(council_args(), dict(three_proposals(), synthesize=SYNTH))
        [call] = calls_by_prefix(out, "synthesize")  # a decision within the cap needs no retry
        props = call["schema"]["properties"]
        self.assertNotIn("maxLength", props["decision"])
        for key in ("dissent", "open_questions"):
            self.assertEqual(props[key], {"type": "string"})  # no array: the first call kept breaking JSON there
        self.assertIn("about 900 characters", call["prompt"])
        self.assertIn("1600", call["prompt"])
        self.assertIn("one point per line", call["prompt"])
        self.assertEqual(out["result"]["status"], "decided")

    def test_long_dissent_and_open_questions_are_clipped_in_code(self):
        synth = dict(SYNTH, dissent=["d" * 400] * 7, open_questions=["q" * 400] * 7)
        r = run_council(council_args(), dict(three_proposals(), synthesize=synth))["result"]
        self.assertEqual(r["status"], "decided")
        for key in ("dissent", "open_questions"):
            self.assertEqual(len(r[key]), 5)
            self.assertTrue(all(len(t) == 300 for t in r[key]))

    def test_dissent_and_open_questions_as_text_become_lists(self):
        synth = dict(SYNTH, dissent="- P2 cuts exactly.\n\n* P3 drops stop words.\n", open_questions="")
        r = run_council(council_args(), dict(three_proposals(), synthesize=synth))["result"]
        self.assertEqual(r["status"], "decided")
        self.assertEqual((r["dissent"], r["open_questions"]), (["P2 cuts exactly.", "P3 drops stop words."], []))

    def test_an_over_long_decision_is_asked_once_to_shorten_never_truncated(self):
        long, short = "L" * 1700, "S" * 900
        results = dict(three_proposals(), synthesize=dict(SYNTH, decision=long),
                       **{"synthesize:retry": dict(SYNTH, decision=short)})
        out = run_council(council_args(), results)
        calls = calls_by_prefix(out, "synthesize")
        self.assertEqual([c["label"] for c in calls], ["synthesize", "synthesize:retry"])
        retry = calls[1]
        self.assertIn("1600", retry["prompt"])
        self.assertIn("winning proposal", retry["prompt"])
        self.assertIn(long, retry["prompt"])
        self.assertEqual((retry["agentType"], retry["effort"]), ("multi-agent-patterns:council-synthesizer", "medium"))
        r = out["result"]
        self.assertEqual((r["status"], r["decision"]), ("decided", short))

    def test_an_over_long_decision_twice_leaves_no_decision(self):
        long = "L" * 1700
        results = dict(three_proposals(), synthesize=dict(SYNTH, decision=long),
                       **{"synthesize:retry": dict(SYNTH, decision=long)})
        r = run_council(council_args(), results)["result"]
        self.assertEqual((r["status"], r["decision"]), ("no_synthesis", None))

    def test_the_result_fits_in_the_notification(self):
        big = "x " * 2000
        seats = seats_n(5)
        results = {"propose:seat-{}".format(i): proposal("T{} ".format(i) + big, big, big, big) for i in range(5)}
        shown_titles = [("T{} ".format(i) + big)[:119] + "…" for i in range(5)]  # clipped to 120 characters
        results.update({"vote:seat-{}".format(i): {"rank_by_title": shown_titles} for i in range(5)})
        results["synthesize"] = {"decision": "d" * 1600, "dissent": [big] * 20, "open_questions": [big] * 20}
        r = run_council(council_args(seats=seats), results)["result"]
        self.assertEqual(r["status"], "decided")
        self.assertLess(len(json.dumps(r)), 7000)
        self.assertLessEqual(len(r["decision"]), 1600)
        self.assertLessEqual(len(r["dissent"]), 5)


if __name__ == "__main__":
    unittest.main()
