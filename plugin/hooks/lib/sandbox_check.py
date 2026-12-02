"""Check, at run start, that the Claude Code sandbox protects the run's control files (ADR-0008,
docs/research/m2-sandbox-spike.md).

The M2 spike showed that sandbox.filesystem.denyWrite stops every Bash route into .team/ and the
project settings, for the lead, teammates and workflow agents, but only if the sandbox is on, an
agent cannot retry outside it, and no excludedCommands entry exists (one reopened every path).

The check reads the settings files Claude Code reads (managed, user, project, local). It cannot see
--settings or other command-line overrides. Only the denyWrite forms the spike tested count as
coverage: ".team" or ".team/**", and the two exact settings paths, written in the project or local
settings (where relative paths resolve to the project root). Anything else, "./.team" included,
does not count."""
import glob
import json
import os
import sys

TEAM_FORMS = (".team", ".team/**")
SETTINGS_FILES = (".claude/settings.json", ".claude/settings.local.json")
PRECEDENCE = ("managed", "local", "project", "user")  # highest first, for scalar values


def managed_paths():
    base = ("/Library/Application Support/ClaudeCode" if sys.platform == "darwin" else "/etc/claude-code")
    return [os.path.join(base, "managed-settings.json")] + sorted(glob.glob(os.path.join(base, "managed-settings.d", "*.json")))


def default_sources(root):
    user_dir = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return ([("managed", p) for p in managed_paths()]
            + [("user", os.path.join(user_dir, "settings.json")),
               ("project", os.path.join(root, ".claude", "settings.json")),
               ("local", os.path.join(root, ".claude", "settings.local.json"))])


def _load(path):
    """(settings dict or None, problem or None)."""
    if not os.path.isfile(path):
        return None, None
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return None, "unreadable settings file {}: {}".format(path, e)
    return (data, None) if isinstance(data, dict) else (None, "settings file {} is not an object".format(path))


def _strings(value):
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def evaluate(root, sources=None):
    """{"ok": bool, "missing": [reasons]}."""
    loaded, missing = [], []
    for scope, path in default_sources(root) if sources is None else sources:
        data, problem = _load(path)
        if problem:
            missing.append(problem)
        if data is not None:
            loaded.append((scope, data.get("sandbox") if isinstance(data.get("sandbox"), dict) else {}))

    def scalar(key):
        for scope in PRECEDENCE:
            for s, sandbox in loaded:
                if s == scope and key in sandbox:
                    return sandbox[key]
        return None

    def fs_list(key, scopes):
        out = []
        for s, sandbox in loaded:
            fs = sandbox.get("filesystem") if isinstance(sandbox.get("filesystem"), dict) else {}
            if s in scopes:
                out += _strings(fs.get(key))
        return out

    if scalar("enabled") is not True:
        missing.append("sandbox.enabled is not true")
    if scalar("allowUnsandboxedCommands") is not False:
        missing.append("sandbox.allowUnsandboxedCommands is not false (an agent could retry a denied command "
                       "outside the sandbox)")
    excluded = [c for s, sandbox in loaded for c in _strings(sandbox.get("excludedCommands"))]
    if excluded:
        missing.append("sandbox.excludedCommands is set ({}): an excluded command runs outside the sandbox and "
                       "can write every path".format(", ".join(excluded[:5])))
    deny = set(fs_list("denyWrite", ("project", "local")))
    if not deny.intersection(TEAM_FORMS):
        missing.append('sandbox.filesystem.denyWrite in the project settings does not cover .team '
                       '(write ".team" or ".team/**")')
    for path in SETTINGS_FILES:
        if path not in deny:
            missing.append('sandbox.filesystem.denyWrite in the project settings does not cover "{}"'.format(path))
    reopened = [p for p in fs_list("allowWrite", PRECEDENCE) if ".team" in p or ".claude/settings" in p]
    if reopened:
        missing.append("sandbox.filesystem.allowWrite reopens {}".format(", ".join(reopened[:5])))
    return {"ok": not missing, "missing": missing}


def message(check, mode):
    head = ("Pattern run not started (sandbox_check: strict)" if mode == "strict" else
            "multi-agent-patterns: this pattern run is not protected by the sandbox")
    return ("{}: {}. Bash can then write the run's control files (.team/) and the project settings. Add to "
            ".claude/settings.json: {{\"sandbox\": {{\"enabled\": true, \"allowUnsandboxedCommands\": false, "
            "\"filesystem\": {{\"denyWrite\": [\".team\", \".claude/settings.json\", \".claude/settings.local.json\"]}}}}}} "
            "and no excludedCommands.".format(head, "; ".join(check["missing"])))
