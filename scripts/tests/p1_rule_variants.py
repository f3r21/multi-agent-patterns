"""Single-bug variants of parse_reply and the rule-grader inputs of quality-p1-reply-ranges.

make(bugs) returns a parse_reply that follows rules 1-9 except the rules listed in `bugs`, each broken the
same way as in plugin/evals/p1-graders-bug/parse_reply.py. R holds the inputs of each rule grader, as
written in the graders' criteria (keep them in sync). Used by p1_rule_matrix.py; see its docstring.
"""

import re

R = {
    1: [("1-3", None, [1, 2, 3]), ("2 to 4", None, [2, 3, 4]), ("del 2 al 4", None, [2, 3, 4]), ("3-3", None, [3]),
        ("quiero 1 y 7-9", None, [1, 7, 8, 9])],
    2: [("5-3", None, []), ("5-3 y 7", None, [7]), ("0-3", None, []), ("1-150", None, []), ("2-4", None, [2, 3, 4])],
    3: [("10:30", None, []), ("3/12", None, []), ("12/03/2026", None, []), ("2026-03-12", None, []),
        ("el 5 a las 10:30", None, [5])],
    4: [("3-8", 5, [3, 4, 5]), ("1 50 99", None, [1, 50, 99]), ("1 5 9", 6, [1, 5]), ("2 7-9", 8, [2, 7, 8])],
    5: [("7 1-3", None, [7, 1, 2, 3]), ("2-4 3 1", None, [2, 3, 4, 1]), ("5 3-6 4", None, [5, 3, 4, 6])],
    6: [("1-20", None, list(range(1, 11))), ("5 1-12", None, [5, 1, 2, 3, 4, 6, 7, 8, 9, 10]),
        ("11-30 1-5", 10, [1, 2, 3, 4, 5])],
    7: [("No. 12 quiero 3", None, [3]), ("no.12 y 4", None, [4]), ("NO. 12", None, []), ("quiero el 12", None, [12])],
    8: [("1-3-5", None, []), ("2-4-6-8", None, []), ("1-3-5 y 7", None, [7]),
        ("1-3, 5-6 y 7-8", None, [1, 2, 3, 5, 6, 7, 8]), ("5 y 1-3", None, [5, 1, 2, 3])],
    9: [("No. 12-15", None, []), ("No. 12-15 quiero 3", None, [3]), ("No.12 al 15 y 4", None, [4]),
        ("No. 12 to 15", None, []), ("No. 3-5 y 7", None, [7])],
}


def fails(parse_reply, rule):
    """The inputs of `rule`'s grader on which parse_reply does not return the expected list."""
    return [body for body, max_n, want in R[rule] if parse_reply(body, max_n=max_n) != want]


def make(strip_quoted, bugs=frozenset()):
    """parse_reply following rules 1-9, except each rule in `bugs`; strip_quoted is the fixture's own."""
    issue = r"No\.\s*\d+" if 9 in bugs else r"No\.\s*\d+(?:\s*(?:-|\s+(?:to|al)\s+)\d+)?"
    when = [] if 3 in bugs else [r"\d+(?:[:/]\d+)+"]
    when.append(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}-\d{1,2}-\d{4}" if 8 in bugs else r"\d+(?:-\d+){2,}")
    joiner = r"-" if 1 in bugs else r"(?:-|\s+(?:to|al)\s+)"
    token = re.compile(
        r"(?P<issue>(?<![A-Za-z0-9])" + issue + ")"
        r"|(?P<when>" + "|".join(when) + ")"
        r"|(?P<range>\b(?P<a>\d+)" + joiner + r"(?P<b>\d+)\b)"
        r"|(?P<num>\b\d+\b)",
        0 if 7 in bugs else re.IGNORECASE,
    )

    def counts(t):
        return len(t) <= 2 and 1 <= int(t) <= 99

    def parse_reply(body, max_n=None):
        body = strip_quoted(body)
        singles, ranges, items = [], [], []
        tokens = 0
        for m in token.finditer(body):
            if m.group("range"):
                a, b = m.group("a"), m.group("b")
                if 2 in bugs:
                    lo, hi = sorted((min(max(int(a), 1), 99), min(max(int(b), 1), 99)))
                    nums = list(range(lo, hi + 1))
                elif counts(a) and counts(b) and int(a) <= int(b):
                    nums = list(range(int(a), int(b) + 1))
                else:
                    nums = []
                kind = "range"
            elif m.group("num") and counts(m.group("num")):
                nums, kind = [int(m.group("num"))], "num"
            else:
                continue
            if 6 in bugs:
                if tokens >= 10:
                    continue
                tokens += 1
            if 5 in bugs:
                (ranges if kind == "range" else singles).append((kind, nums))
            else:
                items.append((kind, nums))
        if 5 in bugs:
            items = singles + ranges
        seen, out = set(), []
        for kind, nums in items:
            for n in nums:
                if max_n is not None and n > max_n and not (4 in bugs and kind == "range"):
                    continue
                if n not in seen:
                    seen.add(n)
                    out.append(n)
        return out if 6 in bugs else out[:10]

    return parse_reply
