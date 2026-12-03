"""The run-start sandbox check (ADR-0008, docs/research/m2-sandbox-spike.md)."""
import json
import os
import shutil

from helpers import HOOKS, S1, HookTestCase, rs
from lib import sandbox_check

GOOD = {"sandbox": {"enabled": True, "allowUnsandboxedCommands": False,
                    "filesystem": {"denyWrite": [".team", ".claude/settings.json", ".claude/settings.local.json"]}}}


class EvaluateTest(HookTestCase):
    """Each condition alone, with explicit settings sources (no machine-wide files)."""

    def settings(self, name, data):
        path = os.path.join(os.path.dirname(self.root), name + ".json")
        with open(path, "w") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        return path

    def evaluate(self, **scopes):
        return sandbox_check.evaluate(self.root, [(scope, self.settings(scope, data)) for scope, data in scopes.items()])

    def variant(self, **changes):
        data = json.loads(json.dumps(GOOD))
        sandbox = data["sandbox"]
        for key, value in changes.items():
            if key in ("denyWrite", "allowWrite"):
                sandbox["filesystem"][key] = value
            elif value is None:
                sandbox.pop(key, None)
            else:
                sandbox[key] = value
        return data

    def test_tested_configuration_is_ok(self):
        self.assertEqual(self.evaluate(project=GOOD), {"ok": True, "missing": []})
        glob_form = self.variant(denyWrite=[".team/**", ".claude/settings.json", ".claude/settings.local.json"])
        self.assertTrue(self.evaluate(project=glob_form)["ok"])

    def test_each_missing_condition_is_reported(self):
        cases = {
            "sandbox.enabled": self.variant(enabled=False),
            "allowUnsandboxedCommands": self.variant(allowUnsandboxedCommands=None),
            "excludedCommands": self.variant(excludedCommands=["bash bypasses.sh"]),
            "does not cover .team": self.variant(denyWrite=[".claude/settings.json", ".claude/settings.local.json"]),
            '".claude/settings.local.json"': self.variant(denyWrite=[".team", ".claude/settings.json"]),
            "allowWrite reopens": self.variant(allowWrite=[".team/runs"]),
        }
        for needle, data in cases.items():
            with self.subTest(needle):
                check = self.evaluate(project=data)
                self.assertFalse(check["ok"])
                text = " ".join(check["missing"])
                self.assertIn(needle, text)

    def test_untested_forms_do_not_count(self):
        for form in ("./.team", "/abs/.team", ".team/*", "**/.team"):
            with self.subTest(form):
                check = self.evaluate(project=self.variant(denyWrite=[form, ".claude/settings.json", ".claude/settings.local.json"]))
                self.assertFalse(check["ok"])

    def test_scalars_follow_precedence_and_deny_counts_only_from_project_or_local(self):
        user = {"sandbox": {"enabled": True, "allowUnsandboxedCommands": False,
                            "filesystem": {"denyWrite": [".team", ".claude/settings.json", ".claude/settings.local.json"]}}}
        self.assertFalse(self.evaluate(user=user)["ok"])  # the user scope's relative deny is not tested coverage
        project = {"sandbox": {"filesystem": GOOD["sandbox"]["filesystem"]}}
        self.assertTrue(self.evaluate(user=user, project=project)["ok"])
        self.assertFalse(self.evaluate(user=user, project=project, local={"sandbox": {"enabled": False}})["ok"])
        self.assertFalse(self.evaluate(project=GOOD, managed={"sandbox": {"excludedCommands": ["git"]}})["ok"])

    def test_deny_can_be_split_between_project_and_local(self):
        project = self.variant(denyWrite=[".team"])
        local = {"sandbox": {"filesystem": {"denyWrite": [".claude/settings.json", ".claude/settings.local.json"]}}}
        self.assertTrue(self.evaluate(project=project, local=local)["ok"])

    def test_unreadable_settings_file_is_reported(self):
        check = self.evaluate(project="{not json")
        self.assertIn("unreadable settings file", " ".join(check["missing"]))


class RunStartTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()

    def write_settings(self, data):
        self.write(".claude/settings.json", json.dumps(data))

    def start(self, hooks=HOOKS):
        return self.run_hook("on_run_entry.py", self.payload("pretooluse_skill_build_verify"), hooks=hooks)

    def test_unprotected_run_starts_with_a_warning_for_the_user_and_records_it(self):
        r = self.start()
        self.assertExit(r, 0)
        out = json.loads(r.stdout)
        self.assertIn("not protected by the sandbox", out["systemMessage"])
        self.assertNotIn("sandbox", out["hookSpecificOutput"]["additionalContext"])  # never steers the model
        run = self.run_state()
        self.assertEqual((run["status"], run["sandbox"]["ok"], run["sandbox"]["mode"]), ("active", False, "warn"))

    def test_project_configuration_gaps_are_named(self):
        self.write_settings(GOOD)
        self.start()
        missing = " ".join(self.run_state()["sandbox"]["missing"])
        self.assertNotIn("denyWrite", missing)

    @staticmethod
    def machine_managed_settings():
        return any(os.path.exists(p) for p in sandbox_check.managed_paths())

    def test_protected_run_starts_without_a_warning(self):
        if self.machine_managed_settings():
            self.skipTest("managed settings on this machine can change the result")
        self.write_settings(GOOD)
        r = self.start()
        self.assertNotIn("systemMessage", json.loads(r.stdout))
        self.assertEqual(self.run_state()["sandbox"], {"ok": True, "missing": [], "mode": "warn"})

    def strict_hooks(self):
        copy = os.path.join(os.path.dirname(self.root), "hooks-strict")
        shutil.copytree(HOOKS, copy, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        with open(os.path.join(copy, "config.json")) as f:
            cfg = json.load(f)
        cfg["sandbox_check"] = "strict"
        with open(os.path.join(copy, "config.json"), "w") as f:
            json.dump(cfg, f)
        return copy

    def test_strict_mode_refuses_an_unprotected_run(self):
        r = self.start(hooks=self.strict_hooks())
        self.assertExit(r, 2)
        self.assertIn("sandbox_check: strict", r.stderr)
        self.assertIsNone(self.run_state())

    def test_strict_mode_starts_a_protected_run(self):
        if self.machine_managed_settings():
            self.skipTest("managed settings on this machine can change the result")
        self.write_settings(GOOD)
        self.assertExit(self.start(hooks=self.strict_hooks()), 0)
        self.assertEqual(self.run_state()["sandbox"]["mode"], "strict")

    def test_check_runs_only_when_a_run_starts(self):
        rs.start(self.root, S1, "build-verify", self.root)
        r = self.start()
        self.assertEqual(r.stdout.strip(), "")


class ReminderTest(HookTestCase):
    def setUp(self):
        super().setUp()
        self.confirm()

    """The run-start warning is drawn under the Skill/Workflow call that opened the run, where it is easy to miss
    (M3 layer (c) run). on_verdict.py repeats it once, as systemMessage only, at the run's next prompt."""

    def start(self):
        return self.run_hook("on_run_entry.py", self.payload("pretooluse_skill_build_verify"))

    def prompt(self, text="go on"):
        p = self.payload("userpromptsubmit_review_notification", prompt=text)
        r = self.run_hook("on_verdict.py", p)
        self.assertExit(r, 0)
        return json.loads(r.stdout) if r.stdout.strip() else {}

    def test_the_next_prompt_repeats_it_once_for_the_user_only(self):
        self.start()
        out = self.prompt()
        self.assertIn("not protected by the sandbox", out["systemMessage"])
        self.assertNotIn("hookSpecificOutput", out)  # never steers the model
        self.assertEqual(self.prompt(), {})
        self.assertTrue(self.run_state()["sandbox_reminded"])

    def test_a_protected_run_or_no_run_adds_nothing(self):
        self.assertEqual(self.prompt(), {})
        self.assertIsNone(self.run_state())
        if RunStartTest.machine_managed_settings():
            self.skipTest("managed settings on this machine can change the result")
        self.write(".claude/settings.json", json.dumps(GOOD))
        self.start()
        self.assertEqual(self.prompt(), {})

    def test_a_workflow_notification_carries_both_its_result_and_the_reminder(self):
        self.start()
        launch = self.payload("pretooluse_workflow_review")
        self.assertExit(self.run_hook("on_run_entry.py", launch), 0)
        r = self.run_hook("on_verdict.py", self.payload("userpromptsubmit_review_notification"))
        self.assertExit(r, 0)
        out = json.loads(r.stdout)
        self.assertIn("Review APPROVE recorded", out["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("sandbox", out["hookSpecificOutput"]["additionalContext"])
        self.assertIn("not protected by the sandbox", out["systemMessage"])
        self.assertEqual(self.run_state()["review"]["verdict"], "APPROVE")
