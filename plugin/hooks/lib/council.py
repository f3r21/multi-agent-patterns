"""Pattern 4: the blind council's hook side (ADR-0004).

launch_problem() runs at PreToolUse(Workflow) and records what the council was launched with.
process() runs at its notification: it re-derives the label -> seat mapping from the recorded seed,
re-validates every ballot, re-counts Borda and the tie-break, and records a decision only when all
of it matches what plugin/workflows/council.js reported. Labels and tally must match council.js."""

NAME = "council"
# Labels shown to voters. Not letters: a question often lists its options as A), B), C), and the smoke test
# (2026-12-12) saw "proposal A" taken for option B. LEGACY_LABELS is what plugin versions before 0.3.0 used;
# a result that carries them (a council launched before an update) is still re-counted with them.
LABELS = ("P1", "P2", "P3", "P4", "P5")
LEGACY_LABELS = ("A", "B", "C", "D", "E")
MASK = 0xFFFFFFFF
MODELS = ("opus", "sonnet", "haiku", "fable")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_SEATS = [{"model": "opus", "effort": "high", "stance": "pragmatist"},
                 {"model": "sonnet", "effort": "medium", "stance": "minimalist"},
                 {"model": "sonnet", "effort": "medium", "stance": "risk-first"}]
MIN_SEATS, MAX_SEATS, MAX_STANCE_CHARS = 2, 5, 200


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _valid_seat(seat):
    return (isinstance(seat, dict) and seat.get("model") in MODELS and seat.get("effort") in EFFORTS
            and _nonempty(seat.get("stance")) and len(seat["stance"]) <= MAX_STANCE_CHARS)


def launch_problem(args):
    """(launch record, problem): the same checks as council.js, so a bad launch never starts a run."""
    if not _nonempty(args.get("original_task")):
        return None, "args.original_task is required: the user request, verbatim"
    if not _nonempty(args.get("question")):
        return None, "args.question is required: the decision to make"
    seed = args.get("seed")
    if not isinstance(seed, int) or isinstance(seed, bool):
        return None, "args.seed must be an integer"
    if args.get("decisions") is not None and not isinstance(args["decisions"], str):
        return None, "args.decisions must be a string"
    seats = args.get("seats", DEFAULT_SEATS)
    if not (isinstance(seats, list) and MIN_SEATS <= len(seats) <= MAX_SEATS and all(_valid_seat(s) for s in seats)):
        return None, ("args.seats must be {} to {} {{model, effort, stance}} with model in {}, effort in {} and a "
                      "stance of at most {} characters".format(MIN_SEATS, MAX_SEATS, "/".join(MODELS),
                                                              "/".join(EFFORTS), MAX_STANCE_CHARS))
    return {"seed": seed, "seats": [{k: s[k] for k in ("model", "effort", "stance")} for s in seats],
            "original_task": args["original_task"], "decisions": args.get("decisions") or "",
            "question": args["question"]}, None


def _mulberry32(seed):
    """The PRNG of council.js, in unsigned 32-bit arithmetic."""
    state = [seed & MASK]

    def rand():
        state[0] = (state[0] + 0x6D2B79F5) & MASK
        t = state[0]
        t = ((t ^ (t >> 15)) * (t | 1)) & MASK
        t = (t ^ ((t + (((t ^ (t >> 7)) * (t | 61)) & MASK)) & MASK)) & MASK
        return ((t ^ (t >> 14)) & MASK) / 4294967296
    return rand


def shuffle(items, seed):
    """Fisher-Yates with _mulberry32, exactly as shuffle() in council.js."""
    out = list(items)
    rand = _mulberry32(seed)
    for i in range(len(out) - 1, 0, -1):
        j = int(rand() * (i + 1))
        out[i], out[j] = out[j], out[i]
    return out


def labels(seed, proposing, names=LABELS):
    """{label: seat}: the proposing seats, shuffled with the seed, get P1, P2, P3... in that order."""
    return {names[k]: seat for k, seat in enumerate(shuffle(proposing, seed))}


def label_scheme(result):
    """The label names a result uses: LEGACY_LABELS only when every mapping key is a legacy letter."""
    keys = list((result.get("mapping") or {}).keys()) if isinstance(result, dict) else []
    return LEGACY_LABELS if keys and all(k in LEGACY_LABELS for k in keys) else LABELS


MIN_BALLOTS = 2


def tally(seed, proposing, ballots, names=LABELS, voters=None):
    """The vote as council.js counts it, from the hook's own label mapping. ballots: [{voter, ranking}].
    A ballot is valid only if it ranks every other label exactly once and never the voter's own; a
    proposing seat with no ballot (or two) counts as one invalid ballot. Borda: with k labels on a
    ballot the first gets k points. Ties: most first places, then the seeded order."""
    mapping = labels(seed, proposing, names)
    label_of = {seat: label for label, seat in mapping.items()}
    names = sorted(mapping)
    scores = {l: 0 for l in names}
    firsts = {l: 0 for l in names}
    records = []
    for seat in proposing if voters is None else voters:
        mine = [b for b in ballots if isinstance(b, dict) and b.get("voter") == seat]
        raw = mine[0].get("ranking") if len(mine) == 1 else None
        ranking = [str(l) for l in raw] if isinstance(raw, list) else None
        others = [l for l in names if l != label_of.get(seat)]
        valid = (ranking is not None and len(ranking) == len(others) and len(set(ranking)) == len(ranking)
                 and all(l in others for l in ranking))
        if valid:
            for k, l in enumerate(ranking):
                scores[l] += len(ranking) - k
            firsts[ranking[0]] += 1
        records.append({"voter": seat, "ranking": ranking, "valid": valid})
    valid_count = sum(1 for b in records if b["valid"])
    winner, tie_break = None, None
    if valid_count >= MIN_BALLOTS:
        top = max(scores.values())
        tied = [l for l in names if scores[l] == top]
        tie_break = "none"
        if len(tied) > 1:
            most = max(firsts[l] for l in tied)
            by_firsts = [l for l in tied if firsts[l] == most]
            if len(by_firsts) == 1:
                tie_break, tied = "first_places", by_firsts
            else:
                tie_break, tied = "seed", shuffle(sorted(by_firsts), seed)
        winner = tied[0]
    return {"mapping": mapping, "ballots": records, "invalid_ballots": len(records) - valid_count,
            "scores": scores, "first_places": firsts, "winner": winner, "tie_break": tie_break}


STATUSES = ("decided", "too_few_proposals", "no_quorum", "no_synthesis")
DECISION_CHARS = 1600  # must match council.js, which says why
RECOUNTED = ("ballots", "invalid_ballots", "scores", "first_places", "winner", "tie_break")
SEED_QUESTION = ("Council tied on Borda and first places; winner chosen by seed. "
                 "Confirm or pick another proposal.")
RELAUNCH = "No decision recorded; you may launch the council again."


def _strings(value):
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _schema_ok(result, seat_count):
    if not isinstance(result, dict) or result.get("status") not in STATUSES:
        return False
    proposing = result.get("proposing")
    if not (isinstance(proposing, list) and len(set(map(repr, proposing))) == len(proposing)
            and all(isinstance(s, int) and not isinstance(s, bool) and 0 <= s < seat_count for s in proposing)):
        return False
    if result["status"] == "too_few_proposals":
        return len(proposing) < 2
    return (len(proposing) >= 2 and isinstance(result.get("ballots"), list) and isinstance(result.get("mapping"), dict)
            and isinstance(result.get("scores"), dict) and isinstance(result.get("first_places"), dict))


def decision_problem(decision):
    """None for a usable decision; otherwise what is wrong with it. Length is in code points (len()), as
    council.js counts it with Array.from(): never bytes or UTF-16 units."""
    if decision is None:
        return "missing"
    if not isinstance(decision, str):
        return "not a string"
    if not decision.strip():
        return "empty"
    if len(decision) > DECISION_CHARS:
        return "over the {}-character cap ({} characters)".format(DECISION_CHARS, len(decision))
    return None


def _title(title):
    return " ".join(title.split()) if isinstance(title, str) and title.strip() else None


def decisions_block(previous, winner, decision, title=None):
    """The exact <decisions> block every later handoff copies (ADR-0004; required verbatim by ADR-0007).
    The winner is named by its title too, so a label is never read as one of the question's options."""
    head = "Council decision (proposal {}{}):".format(winner, ', "{}"'.format(_title(title)) if _title(title) else "")
    lines = ([previous.strip("\n")] if previous.strip() else []) + [head, decision.strip("\n")]
    return "<decisions>\n{}\n</decisions>".format("\n".join(lines))


TRUNCATED = "result truncated and workflow record unavailable"


def process(pending, completed, result, status_text, truncated=False):
    """(record, message) for a council notification. Only a result that matches the hook's own recount,
    in every recounted field, becomes a decision. `truncated`: the notification cut <result> and the
    caller found no workflow record to read the full result from (ADR-0009)."""
    if not completed:
        return {"status": "not_completed"}, "Council did not complete (status: {}). {}".format(status_text, RELAUNCH)
    if result is None and truncated:
        return {"status": "rejected", "reason": TRUNCATED}, "Council result rejected: {}. {}".format(TRUNCATED, RELAUNCH)
    seats = pending["seats"]
    if not _schema_ok(result, len(seats)):
        return ({"status": "rejected", "reason": "the result does not match the council schema"},
                "Council result rejected: it does not match the council schema. " + RELAUNCH)
    if result["status"] == "too_few_proposals":
        return ({"status": "too_few_proposals", "proposing": result["proposing"]},
                "Council: fewer than 2 seats proposed. " + RELAUNCH)
    scheme = label_scheme(result)
    # Since 0.3.0 every seat votes (a seat without a proposal on all of them); before, only proposing seats.
    voters = list(range(len(seats))) if scheme is LABELS else None
    recount = tally(pending["seed"], result["proposing"], result["ballots"], scheme, voters)
    wrong = [] if {l: e.get("seat") if isinstance(e, dict) else None for l, e in result["mapping"].items()} \
        == recount["mapping"] else ["mapping"]
    wrong += [k for k in RECOUNTED if result.get(k) != recount[k]]
    decision = result.get("decision")
    problem = decision_problem(decision)
    expected = "no_quorum" if recount["winner"] is None else "decided" if problem is None else "no_synthesis"
    if result["status"] == "decided" and problem:
        wrong.append("decision " + problem)
    elif result["status"] != expected:
        wrong.append("status (the recount gives {})".format(expected))
    if result["status"] == "decided" and not (_strings(result.get("dissent")) and _strings(result.get("open_questions"))):
        wrong.append("dissent/open_questions")
    if wrong:
        reason = "{} differ(s) from the hook's recount".format(", ".join(wrong))
        rejected = {"status": "rejected", "reason": reason, "reported_winner": result.get("winner"),
                    "decision_length": len(decision) if isinstance(decision, str) else None}
        return rejected, "Council result rejected: {}. {}".format(reason, RELAUNCH)
    facts = {k: recount[k] for k in ("scores", "first_places", "winner", "tie_break", "invalid_ballots")}
    facts["mapping"] = {l: dict(seats[s], seat=s) for l, s in recount["mapping"].items()}
    if expected != "decided":
        why = "fewer than 2 valid ballots" if expected == "no_quorum" else "the synthesizer returned no decision"
        return dict(facts, status=expected), "Council: {} ({}). {}".format(expected, why, RELAUNCH)
    questions = list(result["open_questions"])
    if recount["tie_break"] == "seed":
        # No real consensus: the human confirms, so Pattern 7 cannot report SHIP on a coin flip.
        questions.append(SEED_QUESTION)
    titles = result.get("titles") if isinstance(result.get("titles"), dict) else {}
    title = _title(titles.get(recount["winner"]))
    block = decisions_block(pending.get("decisions") or "", recount["winner"], decision, title)
    record = dict(facts, status="decided", decision=decision, dissent=list(result["dissent"]),
                  open_questions=questions, titles=result.get("titles"), original_task=pending["original_task"],
                  question=pending["question"], decisions_block=block)
    win = facts["mapping"][recount["winner"]]
    message = ("Council decided: proposal {}{} (seat {}, {}/{}), Borda {}, tie-break {}.{} Proposal labels are "
               "the council's own, not the question's options. Use this block verbatim "
               "as the <decisions> of every later handoff; do not retype or edit it:\n{}".format(
                   recount["winner"], ' "{}"'.format(title) if title else "", win["seat"], win["model"], win["effort"],
                   ", ".join("{} {}".format(l, p) for l, p in sorted(recount["scores"].items())),
                   recount["tie_break"],
                   " Open questions for the human: {}".format(" | ".join(questions)) if questions else "", block))
    return record, message


def artifact_name(record):
    tie = record.get("tie_break")
    return "council.{}{}.json".format(record["status"], ".tie-" + tie if record["status"] == "decided" else "")
