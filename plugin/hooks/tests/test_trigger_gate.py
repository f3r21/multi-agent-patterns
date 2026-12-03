"""Confirmation gate of on_run_entry.py (ADR-0011, G2): outside an active run, a plugin pattern Workflow or
pattern Skill is refused unless the user's latest prompt names that pattern."""
import os
import re

from helpers import S1, HookTestCase, rs, trigger
from test_council import COUNCIL, council_args
from test_lanes import LANES, git


class GateTest(HookTestCase):
    def submit(self, prompt):
        return self.run_hook("on_verdict.py", self.payload("userpromptsubmit_task_notification", prompt=prompt))

    def verify(self, **overrides):
        return self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_verify", **overrides))

    def skill(self, name):
        p = self.payload("pretooluse_skill_build_verify")
        p["tool_input"] = {"skill": "multi-agent-patterns:" + name}
        return self.run_hook("on_run_entry.py", p)

    def assertRefused(self, result, *fragments):
        self.assertExit(result, 2)
        for fragment in fragments:
            self.assertIn(fragment, result.stderr)

    def test_unnamed_workflow_outside_a_run_is_refused_before_any_side_effect(self):
        self.submit("fix slugify so the tests pass")
        r = self.verify()
        self.assertRefused(r, "verify not launched", "build-verify", "multi-agent-patterns:verify")
        self.assertIsNone(self.run_state())  # no run opened

    def test_unnamed_pattern_skill_outside_a_run_is_refused(self):
        self.assertRefused(self.skill("super-team"), "super-team not launched")
        self.assertIsNone(self.run_state())

    def test_inside_an_active_run_nothing_is_gated(self):
        self.start_run(pattern="super-team")
        self.assertExit(self.verify(), 0)

    def test_spanish_name_confirms(self):
        self.submit("hazlo con un verificador fresco")
        self.assertExit(self.verify(), 0)
        self.assertEqual(self.run_state()["status"], "active")

    def test_bare_verb_does_not_confirm(self):
        self.submit("verify the fix, please")
        self.assertRefused(self.verify(), "verify not launched")

    def test_name_of_another_pattern_does_not_confirm(self):
        self.submit("run the blind council")
        self.assertRefused(self.verify(), "verify not launched")

    def test_no_run_skills_pass_unnamed_and_open_no_run(self):
        for name in ("multi-agent-patterns", "fleet"):
            self.assertExit(self.skill(name), 0)
            self.assertIsNone(self.run_state())

    def test_typed_command_is_recorded_before_the_skill_launches_the_workflow(self):
        self.submit("/multi-agent-patterns:council decide the index format")
        p = self.payload("pretooluse_workflow_review", tool_use_id="toolu_council_01")
        p["tool_input"] = {"name": COUNCIL, "args": council_args()}
        self.assertExit(self.run_hook("on_run_entry.py", p), 0)
        self.assertEqual(self.run_state()["pattern"], "council")

    def test_corrupt_record_is_refused_with_how_to_unblock_and_left_untouched(self):
        path = rs.run_path(self.root, S1)
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write("{not json")
        self.assertRefused(self.verify(), path, "delete", "multi-agent-patterns:verify")
        with open(path) as f:
            self.assertEqual(f.read(), "{not json")

    def test_missing_session_id_is_refused(self):
        p = self.payload("pretooluse_workflow_verify")
        del p["session_id"]
        self.assertRefused(self.run_hook("on_run_entry.py", p), "verify not launched")

    def test_non_plugin_workflow_is_not_gated(self):
        p = self.payload("pretooluse_workflow_verify")
        p["tool_input"] = {"name": "my-own-workflow", "args": {}}
        self.assertExit(self.run_hook("on_run_entry.py", p), 0)


class RecommenderTest(HookTestCase):
    """G1: the recommender opens no run, and what follows it still needs the user's word."""

    def test_recommender_passes_without_a_run_and_an_unconfirmed_launch_after_it_is_refused(self):
        p = self.payload("pretooluse_skill_build_verify")
        p["tool_input"] = {"skill": "multi-agent-patterns:multi-agent-patterns"}
        self.assertExit(self.run_hook("on_run_entry.py", p), 0)
        self.assertIsNone(self.run_state())
        r = self.run_hook("on_run_entry.py", self.payload("pretooluse_workflow_verify"))
        self.assertExit(r, 2)
        self.assertIn("verify not launched", r.stderr)
        self.assertIsNone(self.run_state())


class SkillPhraseTest(HookTestCase):
    """G6: every launch phrase the recommender hands the user confirms exactly its pattern."""

    SKILL_MD = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                            "skills", "multi-agent-patterns", "SKILL.md")
    PHRASE = re.compile(r'^- ([a-z-]+): To run it, reply: "([^"]+)"$', re.M)

    def phrases(self):
        with open(self.SKILL_MD, encoding="utf-8") as f:
            return self.PHRASE.findall(f.read())

    def test_every_phrase_names_exactly_its_pattern(self):
        found = self.phrases()
        self.assertEqual({p for p, _ in found}, {"lanes", "verify", "best-of-n", "council", "review"})
        for pattern, phrase in found:
            with self.subTest(phrase=phrase):
                self.assertEqual(trigger.named_patterns(phrase), {pattern})

    def test_each_pattern_has_an_english_and_a_spanish_phrase(self):
        found = self.phrases()
        for pattern in {p for p, _ in found}:
            self.assertEqual(sum(1 for p, _ in found if p == pattern), 2, pattern)


class LanesGateTest(HookTestCase):
    """G2: a refused lanes launch creates no worktree."""

    def setUp(self):
        super().setUp()
        self.write("textkit/counts.py", "def word_freq(text):\n    return {}\n")
        self.write(".gitignore", ".team/\n.claude/worktrees/\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "two modules")
        self.base = git(self.root, "rev-parse", "HEAD")

    def launch(self):
        p = self.payload("pretooluse_workflow_review")
        p["tool_input"] = {"name": LANES, "args": {
            "original_task": "Implement slugify and word_freq.", "decisions": "- none", "base_sha": self.base,
            "lanes": [{"name": "lane-a", "scope": ["textkit/slug.py"], "task": "slugify"},
                      {"name": "lane-b", "scope": ["textkit/counts.py"], "task": "word_freq"}]}}
        return self.run_hook("on_run_entry.py", p)

    def worktrees(self):
        return len(git(self.root, "worktree", "list").splitlines())

    def test_unconfirmed_launch_creates_no_worktree(self):
        r = self.launch()
        self.assertExit(r, 2)
        self.assertIn("lanes not launched", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude", "worktrees")))
        self.assertEqual(self.worktrees(), 1)

    def test_confirmed_launch_creates_them(self):
        self.confirm("lanes")
        self.assertExit(self.launch(), 0)
        self.assertEqual(self.worktrees(), 3)


class NotePromptFailureTest(HookTestCase):
    def test_unreadable_record_is_reported_on_stderr_not_silently_skipped(self):
        path = rs.run_path(self.root, S1)
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write("{not json")
        r = self.run_hook("on_verdict.py", self.payload("userpromptsubmit_task_notification",
                                                        prompt="run the blind council"))
        self.assertExit(r, 0)
        self.assertIn(path, r.stderr)
