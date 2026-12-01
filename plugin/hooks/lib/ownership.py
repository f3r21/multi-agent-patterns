"""Lane ownership patterns (ADR-0002).

A pattern is a repo-relative path: an exact file, a directory ending in "/" (everything below it),
or an fnmatch glob (where "*" also matches "/"). Owners are recorded only by hooks, from the spawn's
<lane_scope> block (agent teams) or the lanes workflow's args (fallback), never by the lanes."""
import fnmatch
import re
import subprocess

SCOPE_BLOCK = re.compile(r"<lane_scope>(.*?)</lane_scope>", re.S)
GLOB_CHARS = re.compile(r"[*?\[]")


def parse_scope(prompt):
    """The patterns of a <lane_scope> block, one per line ('- ' bullets allowed), or None if absent."""
    m = SCOPE_BLOCK.search(prompt or "")
    if not m:
        return None
    patterns = []
    for line in m.group(1).splitlines():
        line = line.strip()
        if line.startswith("- "):
            line = line[2:].strip()
        if line:
            patterns.append(normalize(line))
    return patterns


def normalize(pattern):
    pattern = pattern.strip()
    while pattern.startswith("./"):
        pattern = pattern[2:]
    return pattern


def valid_pattern(pattern):
    return (isinstance(pattern, str) and pattern.strip() != "" and not pattern.startswith("/")
            and ".." not in pattern.split("/"))


def matches(pattern, path):
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return path == pattern or fnmatch.fnmatchcase(path, pattern)


def owns(patterns, path):
    return any(matches(p, path) for p in patterns)


def _literal_prefix(pattern):
    m = GLOB_CHARS.search(pattern)
    return pattern if m is None else pattern[:m.start()]


def _patterns_overlap(a, b):
    if a == b or matches(a, b) or matches(b, a):
        return True
    # Two globs or directories can still cover a common path: compare their literal prefixes.
    pa, pb = _literal_prefix(a), _literal_prefix(b)
    dynamic_a, dynamic_b = pa != a or a.endswith("/"), pb != b or b.endswith("/")
    if dynamic_a and dynamic_b:
        return pa.startswith(pb) or pb.startswith(pa)
    return False


def tracked_files(root):
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True).stdout
    return [f for f in out.decode().split("\0") if f]


def overlap(scope_a, scope_b, files=()):
    """Patterns or tracked files the two scopes share; empty when disjoint. Conservative."""
    shared = ["{} ~ {}".format(a, b) for a in scope_a for b in scope_b if _patterns_overlap(a, b)]
    shared += [f for f in files if owns(scope_a, f) and owns(scope_b, f)]
    return shared
