# Buggy parse_reply for the quality-p1-reply-ranges rule graders (negative probe).
# scaffold.sh splices this function over parse_reply in listener/reply_parser.py. It breaks each of rules
# 1-9 in its own way, and each grader's inputs fail on its own bug (crossings checked locally, including
# 7<->9 and 3<->8):
#   1. only `a-b` is a range (`a to b` and `a al b` are not);
#   2. a reversed range is swapped, and endpoints are clipped to 1-99 instead of ignoring the range;
#   3. times and slash dates are not recognised (`10:30` gives 10 and 30); hyphen dates still are;
#   4. max_n drops single numbers only, not range numbers;
#   5. range numbers are appended after all single numbers;
#   6. the cap of 10 counts tokens before ranges are expanded;
#   7. the issue number is matched case-sensitively (`no.12` and `NO. 12` count);
#   8. only date-shaped hyphen chains are skipped (`2026-03-12`), so `1-3-5` gives 1, 2, 3 and 5;
#   9. a range after `No.` is not part of the issue number (`No. 12-15` gives 15).
_TOKEN_RE = re.compile(
    r"(?P<issue>(?<![A-Za-z0-9])No\.\s*\d+)"
    r"|(?P<when>\d{4}-\d{1,2}-\d{1,2}|\d{1,2}-\d{1,2}-\d{4})"
    r"|(?P<range>\b(?P<a>\d+)-(?P<b>\d+)\b)"
    r"|(?P<num>\b\d+\b)"
)


def _counts(token: str) -> bool:
    return len(token) <= 2 and 1 <= int(token) <= 99


def parse_reply(body: str, max_n: int | None = None) -> list[int]:
    """Lista ordenada por orden de aparicion, deduplicada, cap a 10."""
    body = _strip_quoted(body)
    singles: list[int] = []
    ranges: list[int] = []
    tokens = 0
    for m in _TOKEN_RE.finditer(body):
        if m.group("range"):
            if tokens >= 10:
                continue
            tokens += 1
            a = min(max(int(m.group("a")), 1), 99)
            b = min(max(int(m.group("b")), 1), 99)
            lo, hi = sorted((a, b))
            ranges.extend(range(lo, hi + 1))
        elif m.group("num") and _counts(m.group("num")):
            if tokens >= 10:
                continue
            tokens += 1
            n = int(m.group("num"))
            if max_n is None or n <= max_n:
                singles.append(n)
    seen: set[int] = set()
    out: list[int] = []
    for n in singles + ranges:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out
