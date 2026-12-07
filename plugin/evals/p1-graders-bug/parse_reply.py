# Buggy parse_reply for the quality-p1-reply-ranges rule graders (negative probe).
# scaffold.sh splices this function over parse_reply in listener/reply_parser.py. It breaks each of rules
# 1-7 in its own way, and each grader's inputs touch only its own bug:
#   1. only `a-b` is a range (`a to b` and `a al b` are not);
#   2. a reversed range is swapped, and endpoints are clipped to 1-99 instead of ignoring the range;
#   3. times and dates are not recognised (`10:30` gives 10 and 30, `2026-03-12` gives 3..12);
#   4. max_n drops single numbers only, not range numbers;
#   5. range numbers are appended after all single numbers;
#   6. the cap of 10 counts tokens before ranges are expanded;
#   7. the issue number `No. 12` is not removed.
_RANGE_RE = re.compile(r"\b(\d+)-(\d+)\b")
_NUM_RE = re.compile(r"\b(\d+)\b")


def parse_reply(body: str, max_n: int | None = None) -> list[int]:
    """Lista ordenada por orden de aparicion, deduplicada, cap a 10."""
    body = _strip_quoted(body)
    ranges: list[int] = []
    tokens = 0
    for m in _RANGE_RE.finditer(body):
        if tokens >= 10:
            break
        tokens += 1
        a, b = sorted((min(max(int(m.group(1)), 1), 99), min(max(int(m.group(2)), 1), 99)))
        ranges.extend(range(a, b + 1))
    singles: list[int] = []
    for m in _NUM_RE.finditer(_RANGE_RE.sub(" ", body)):
        if tokens >= 10:
            break
        n = int(m.group(1))
        if len(m.group(1)) <= 2 and 1 <= n <= 99 and (max_n is None or n <= max_n):
            tokens += 1
            singles.append(n)
    seen: set[int] = set()
    out: list[int] = []
    for n in singles + ranges:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out
