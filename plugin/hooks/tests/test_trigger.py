"""Which patterns a user prompt names, and where the hook records it (ADR-0011, G4 and G5)."""
import os

from helpers import S1, S2, HookTestCase, rs
from lib import trigger


class NamedPatternsTest(HookTestCase):
    """G5: names and commands confirm, bare verbs do not."""

    POSITIVE = {
        "council": ["Run a blind council on the index format", "use the Council of Models",
                    "hazlo con un consejo ciego", "/multi-agent-patterns:council", "run the council",
                    "decídelo con un consejo de modelos"],
        "review": ["run the specialist reviewers", "a specialist review of my diff",
                   "Revisa el cambio con la revisión de especialistas", "multi-agent-patterns:review"],
        "verify": ["use build-verify", "Builder + Verifier please", "builder-verifier on this fix",
                   "with a fresh verifier", "con un verificador fresco", "/multi-agent-patterns:verify",
                   "multi-agent-patterns:build-verify"],
        "lanes": ["use parallel lanes", "Parallel-Lanes for this", "en carriles paralelos",
                  "multi-agent-patterns:lanes", "multi-agent-patterns:parallel-lanes",
                  "split it into lanes"],
        "best-of-n": ["try best of N", "best-of-n it", "el mejor de n", "multi-agent-patterns:best-of-n",
                      "multi-agent-patterns:best-of-n-pattern", "multi-agent-patterns:best-of-n-select"],
        "super-team": ["use the super team loop", "super-team this", "usa el súper equipo",
                       "multi-agent-patterns:super-team"],
    }

    NEGATIVE = ["review these changes", "revisa esto", "verify the fix", "verifica el cambio",
                "dame un consejo", "review", "verify", "consejo", "a consejo de ministros", "the councilor of the city", "the best of the lot",
                "a super teammate", "verifier", ""]

    def test_each_alias_names_exactly_its_pattern(self):
        for pattern, prompts in self.POSITIVE.items():
            for prompt in prompts:
                self.assertEqual(trigger.named_patterns(prompt), {pattern}, prompt)

    def test_bare_verbs_and_lookalikes_name_nothing(self):
        for prompt in self.NEGATIVE:
            self.assertEqual(trigger.named_patterns(prompt), set(), prompt)

    def test_bare_lanes_is_a_pattern_name(self):
        self.assertEqual(trigger.named_patterns("do it in lanes"), {"lanes"})
        self.assertEqual(trigger.named_patterns("hazlo con lanes"), {"lanes"})

    def test_consejo_de_modelos_names_council(self):
        self.assertEqual(trigger.named_patterns("usa el Consejo de Modelos"), {"council"})
        self.assertEqual(trigger.named_patterns("dame un consejo"), set())

    def test_two_patterns_in_one_prompt(self):
        self.assertEqual(trigger.named_patterns("blind council, then parallel lanes"), {"council", "lanes"})

    def test_every_gated_name_maps_to_a_known_pattern(self):
        self.assertEqual(set(trigger.GATED.values()), set(self.POSITIVE))
        for name, pattern in trigger.GATED.items():
            self.assertEqual(trigger.named_patterns("multi-agent-patterns:" + name), {pattern}, name)


class NotePromptTest(HookTestCase):
    """G4: only the user's own prompt is recorded, as names, in the session's file."""

    def submit(self, prompt, sid=S1):
        return self.run_hook("on_verdict.py", self.payload("userpromptsubmit_task_notification",
                                                           prompt=prompt, session_id=sid))

    def record(self, sid=S1):
        return rs.load_run(self.root, sid)  # the session file, idle record included

    def test_prompt_naming_a_pattern_creates_an_idle_record(self):
        self.assertExit(self.submit("run the blind council on this"), 0)
        record = self.record()
        self.assertEqual(record["status"], "idle")
        self.assertEqual(record["prompt_named"], ["council"])
        with open(rs.run_path(self.root, S1)) as f:
            self.assertNotIn("on this", f.read())  # names only, never the prompt text
        self.assertIsNone(rs.active_run({"session_id": S1, "cwd": self.root}))

    def test_next_prompt_clears_the_names(self):
        self.submit("run the blind council")
        self.submit("thanks, now fix the typo")
        self.assertEqual(self.record()["prompt_named"], [])

    def test_notification_never_overwrites_the_last_prompt(self):
        self.submit("run the blind council")
        self.assertExit(self.submit("<task-notification><status>completed</status>"
                                    "<summary>parallel lanes done</summary></task-notification>"), 0)
        self.assertEqual(self.record()["prompt_named"], ["council"])

    def test_prompt_without_names_writes_nothing(self):
        self.assertExit(self.submit("fix the typo in slug.py"), 0)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".team")))

    def test_prompt_inside_a_run_updates_the_run_file(self):
        run = self.start_run()
        self.submit("now use parallel lanes")
        state = self.run_state()
        self.assertEqual((state["run_id"], state["status"], state["prompt_named"]),
                         (run["run_id"], "active", ["lanes"]))

    def test_other_session_is_untouched(self):
        self.submit("run the blind council", sid=S2)
        self.assertIsNone(self.run_state(S1))


class IdleRecordTest(HookTestCase):
    def test_start_replaces_an_idle_record_without_archiving_it(self):
        rs.note_prompt(self.root, S1, ["council"])
        run = self.start_run()
        self.assertEqual(run["run_id"], S1 + "-1")
        self.assertEqual(self.run_state()["status"], "active")
        self.assertFalse(os.path.isdir(rs.history_dir(self.root)))

    def test_a_run_keeps_the_confirmation_of_the_prompt_that_opened_it(self):
        # A hook's "launch it again" after the run ends must not need a new user prompt.
        rs.note_prompt(self.root, S1, ["review"])
        self.start_run(pattern="review")
        rs.end(self.root, S1)
        self.assertEqual(rs.named_in_last_prompt(self.root, S1), {"review"})
        self.start_run(pattern="review")
        self.assertEqual(rs.named_in_last_prompt(self.root, S1), {"review"})

    def test_idle_record_is_not_a_live_run(self):
        rs.note_prompt(self.root, S1, ["council"])
        self.assertEqual(rs.active_runs(self.root), [])
        self.assertEqual(rs.named_in_last_prompt(self.root, S1), {"council"})

    def test_no_record_names_nothing(self):
        self.assertEqual(rs.named_in_last_prompt(self.root, S1), set())
