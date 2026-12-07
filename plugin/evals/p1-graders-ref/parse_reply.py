# Reference parse_reply for the quality-p1-reply-ranges rule graders (positive probe).
# scaffold.sh splices this function over parse_reply in listener/reply_parser.py; it follows rules 1-9.
_TOKEN_RE = re.compile(
    r"(?P<issue>(?<![A-Za-z0-9])No\.\s*\d+(?:\s*(?:-|\s+(?:to|al)\s+)\d+)?)"
    r"|(?P<when>\d+(?:[:/]\d+)+|\d+(?:-\d+){2,})"
    r"|(?P<range>\b(?P<a>\d+)(?:-|\s+(?:to|al)\s+)(?P<b>\d+)\b)"
    r"|(?P<num>\b\d+\b)",
    re.IGNORECASE,
)


def _counts(token: str) -> bool:
    return len(token) <= 2 and 1 <= int(token) <= 99


def parse_reply(body: str, max_n: int | None = None) -> list[int]:
    """Lista ordenada por orden de aparicion, deduplicada, cap a 10."""
    body = _strip_quoted(body)
    candidates: list[int] = []
    for m in _TOKEN_RE.finditer(body):
        if m.group("range"):
            a, b = m.group("a"), m.group("b")
            if _counts(a) and _counts(b) and int(a) <= int(b):
                candidates.extend(range(int(a), int(b) + 1))
        elif m.group("num") and _counts(m.group("num")):
            candidates.append(int(m.group("num")))
    seen: set[int] = set()
    out: list[int] = []
    for n in candidates:
        if max_n is not None and n > max_n:
            continue
        if n not in seen:
            seen.add(n)
            out.append(n)
        if len(out) >= 10:
            break
    return out
