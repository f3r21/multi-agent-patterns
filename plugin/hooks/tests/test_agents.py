"""Agent frontmatter (ADR-0001, ADR-0003, ADR-0005): the read-only agents deny every file-writing tool.

The harness enforces disallowedTools; this test only checks that the plugin asks for it. A Bash write is
still possible for agents that keep Bash, which each ADR lists under "Not guaranteed"."""
import os
import unittest

from helpers import HOOKS

AGENTS = os.path.join(os.path.dirname(HOOKS), "agents")
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def frontmatter(name):
    with open(os.path.join(AGENTS, name + ".md")) as f:
        head = f.read().split("---")[1]
    fields = {}
    for line in head.strip().splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def tool_list(value):
    return {t.strip() for t in (value or "").split(",") if t.strip()}


class ReadOnlyAgentsTest(unittest.TestCase):
    READ_ONLY = ("verifier", "security-reviewer", "simplicity-reviewer", "edge-case-reviewer", "finding-verifier",
                 "bon-evaluator", "bon-judge", "council-seat", "council-synthesizer")

    def test_every_read_only_agent_denies_the_write_tools(self):
        for name in self.READ_ONLY:
            with self.subTest(agent=name):
                fields = frontmatter(name)
                self.assertTrue(WRITE_TOOLS <= tool_list(fields.get("disallowedTools")))
                self.assertFalse(WRITE_TOOLS & tool_list(fields.get("tools")))

    def test_the_best_of_n_judge_runs_on_opus(self):
        """ADR-0003: the tie-break judge's model is fixed, not chosen by the lead."""
        self.assertEqual(frontmatter("bon-judge").get("model"), "opus")
        self.assertNotEqual(frontmatter("bon-evaluator").get("model"), None)

    def test_every_agent_in_the_plugin_is_checked(self):
        shipped = {f[:-3] for f in os.listdir(AGENTS) if f.endswith(".md")}
        self.assertEqual(shipped, set(self.READ_ONLY))
