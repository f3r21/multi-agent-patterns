#!/usr/bin/env python3
"""Fail when a change to the shipped plugin does not raise plugin.json's version.

Installs from the f3r21-agents marketplace update only when the version changes, so a merged fix that keeps
the old version never reaches an installed copy. Evals and hook tests ship inside plugin/ but change nothing at
run time, so they need no bump.

A new version also needs its "## [<version>]" heading in CHANGELOG.md, so every installed version has notes.

Usage: check_version_bump.py <base-ref>   (CI passes the pull request's base commit)"""
import json
import re
import subprocess
import sys

MANIFEST = "plugin/.claude-plugin/plugin.json"
CHANGELOG = "CHANGELOG.md"
EXEMPT = ("plugin/evals/", "plugin/hooks/tests/")


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def runtime_changes(paths):
    return [p for p in paths if p.startswith("plugin/") and not p.startswith(EXEMPT)]


def parse(version):
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version or "")
    if not m:
        raise ValueError("version {!r} is not MAJOR.MINOR.PATCH".format(version))
    return tuple(int(x) for x in m.groups())


def problem(changed, old, new):
    """None when the change is fine, else the reason."""
    if not runtime_changes(changed):
        return None
    if parse(new) > parse(old):
        return None
    return ("plugin/ changed ({}) but {} still says version {}; raise it (patch for a fix, minor for a feature) "
            "so installed copies update.".format(", ".join(runtime_changes(changed)[:5]), MANIFEST, new))


def changelog_problem(old, new, changelog):
    """None when the version is unchanged or CHANGELOG.md has its heading, else the reason."""
    if new == old or "## [{}]".format(new) in (changelog or ""):
        return None
    return "version {} -> {} has no \"## [{}]\" entry in {}; add its notes.".format(old, new, new, CHANGELOG)


def main(base):
    changed = git("diff", "--name-only", "{}...HEAD".format(base)).split()
    old = json.loads(git("show", "{}:{}".format(base, MANIFEST))).get("version")
    with open(MANIFEST) as f:
        new = json.load(f).get("version")
    try:
        with open(CHANGELOG) as f:
            changelog = f.read()
    except OSError:
        changelog = None
    reason = problem(changed, old, new) or changelog_problem(old, new, changelog)
    if reason:
        print("check_version_bump: " + reason, file=sys.stderr)
        return 1
    print("check_version_bump: ok (version {} -> {})".format(old, new))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
