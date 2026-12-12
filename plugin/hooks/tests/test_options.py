"""User options from /config (plugin.json userConfig), read by the hooks as CLAUDE_PLUGIN_OPTION_<KEY>.

An unset, empty or invalid value keeps the config.json default. ttl_hours and max_rounds are frozen into a run
when it starts, so run_ctl.py (which Claude runs through Bash, without the option variables) and every hook
apply the same values for the whole run."""
import json
import os
import time
import unittest
from unittest import mock

from helpers import HOOKS, S1, HookTestCase
from lib import run_state as rs

PLUGIN_JSON = os.path.join(os.path.dirname(HOOKS), ".claude-plugin", "plugin.json")


def env(**options):
    return mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_OPTION_" + k.upper(): v for k, v in options.items()})


class ConfigTest(unittest.TestCase):
    def test_defaults_without_options(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            cfg = rs.config()
        self.assertEqual((cfg["ttl_hours"], cfg["max_rounds"], cfg["sandbox_check"], cfg["routing_hint"]),
                         (12, 3, "warn", True))

    # Positive: valid values override the defaults.
    def test_valid_options_override(self):
        with env(ttl_hours="2.5", max_rounds="5", sandbox_check="strict", routing_hint="false"):
            cfg = rs.config()
        self.assertEqual((cfg["ttl_hours"], cfg["max_rounds"], cfg["sandbox_check"], cfg["routing_hint"]),
                         (2.5, 5, "strict", False))

    def test_a_whole_number_written_as_a_float_is_accepted(self):
        with env(max_rounds="4.0"):
            self.assertEqual(rs.config()["max_rounds"], 4)

    # Negative: invalid or empty values keep the defaults.
    def test_invalid_options_keep_defaults(self):
        for key, raw in (("ttl_hours", "0"), ("ttl_hours", "abc"), ("max_rounds", "0"), ("max_rounds", "2.5"),
                         ("sandbox_check", "off"), ("routing_hint", "maybe"), ("max_rounds", "")):
            with open(os.path.join(HOOKS, "config.json")) as f:
                default = json.load(f)[key]
            with self.subTest(key=key, raw=raw), env(**{key: raw}):
                self.assertEqual(rs.config()[key], default)

    def test_every_option_is_declared_in_user_config(self):
        with open(PLUGIN_JSON) as f:
            declared = json.load(f)["userConfig"]
        self.assertEqual(set(declared), set(rs.OPTIONS))


class RunSettingsTest(HookTestCase):
    # Positive: the values at start are frozen into the run and win over a later change of the option.
    def test_settings_are_frozen_at_run_start(self):
        with env(max_rounds="5", ttl_hours="1"):
            run = self.start_run()
        self.assertEqual(run["settings"], {"ttl_hours": 1.0, "max_rounds": 5})
        with env(max_rounds="2"):
            self.assertEqual(rs.run_setting(self.run_state(), "max_rounds"), 5)

    def test_frozen_ttl_decides_liveness(self):
        with env(ttl_hours="1"):
            self.start_run()
        rs.update(self.root, S1, lambda r: r.update(started_at=time.time() - 2 * 3600))
        self.assertFalse(rs.is_live(self.run_state()))  # 2 h old > 1 h frozen, though the default is 12 h

    # Negative: a run recorded before settings existed falls back to the current config.
    def test_run_without_settings_uses_config(self):
        self.start_run()
        rs.update(self.root, S1, lambda r: r.pop("settings"))
        with env(max_rounds="7"):
            self.assertEqual(rs.run_setting(self.run_state(), "max_rounds"), 7)


class RoutingHintTest(HookTestCase):
    def session_start(self, **env_overrides):
        p = self.payload("sessionstart_fork", source="startup")
        return self.run_hook("on_session_start.py", p, env=env_overrides)

    # Positive: by default the startup rule is injected.
    def test_rule_injected_by_default(self):
        r = self.session_start()
        self.assertExit(r, 0)
        self.assertIn("multi-agent-patterns:multi-agent-patterns", self.context(r))

    # Negative: with the option off, nothing is injected.
    def test_rule_off(self):
        r = self.session_start(CLAUDE_PLUGIN_OPTION_ROUTING_HINT="false")
        self.assertExit(r, 0)
        self.assertEqual(r.stdout.strip(), "")
