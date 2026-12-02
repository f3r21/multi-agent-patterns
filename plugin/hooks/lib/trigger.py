"""Which plugin patterns a user prompt names (ADR-0011).

A pattern counts as named by its name in English or Spanish, or by its command
multi-agent-patterns:<name>. Matching ignores case and accents, treats hyphens, spaces and '+' alike,
and needs word boundaries. "council" and "lanes" are pattern names; a bare verb or word ("review",
"verify", "consejo") names nothing."""
import re
import unicodedata

PREFIX = "multi-agent-patterns:"

# Plugin workflow or skill name -> the pattern whose confirmation it needs.
GATED = {
    "verify": "verify", "build-verify": "verify",
    "review": "review",
    "lanes": "lanes", "parallel-lanes": "lanes",
    "best-of-n": "best-of-n", "best-of-n-select": "best-of-n", "best-of-n-pattern": "best-of-n",
    "council": "council",
    "super-team": "super-team",
}
# Plugin skills that launch nothing: they open no run and are never gated.
NO_RUN = ("multi-agent-patterns", "fleet")

ALIASES = {
    "council": ["council", "blind council", "council of models", "consejo ciego", "consejo de modelos"],
    "review": ["specialist review", "specialist reviews", "specialist reviewers",
               "revisión de especialistas", "revisores especialistas"],
    "verify": ["build-verify", "builder + verifier", "fresh verifier", "verificador fresco"],
    "lanes": ["lanes", "parallel lanes", "carriles paralelos"],
    "best-of-n": ["best of n", "mejor de n"],
    "super-team": ["super team", "súper equipo"],
}


def normalize(text):
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[\s+\-]+", " ", text).strip()


def _patterns():
    out = []
    for pattern, aliases in ALIASES.items():
        names = aliases + [PREFIX + n for n, p in GATED.items() if p == pattern]
        for alias in names:
            out.append((pattern, re.compile(r"(?<![a-z0-9]){}(?![a-z0-9])".format(re.escape(normalize(alias))))))
    return out


_COMPILED = _patterns()


def named_patterns(prompt):
    text = normalize(prompt or "")
    return {pattern for pattern, rx in _COMPILED if rx.search(text)}
