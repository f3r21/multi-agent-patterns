"""Pattern 7: the super-team state machine (ADR-0007).

The existing hooks call these checks only when the run's pattern is super-team. Each returns None when
the step is allowed, otherwise the reason to block it. The single cap is max_rounds (config.json)."""
import re

PATTERN = "super-team"
ESCALATE = "stop and escalate to the human"


def active(run):
    return (run or {}).get("pattern") == PATTERN


def decided(run):
    return ((run or {}).get("council") or {}).get("status") == "decided"


def diff_base(run):
    """What verdicts are bound to: in a super-team run, its base_sha (HEAD when the run opened), so commits
    made between rounds stay in the verified and reviewed change; HEAD everywhere else."""
    return ((run or {}).get("base_sha") or "HEAD") if active(run) else "HEAD"


def diff_base_problem(run, args):
    """verify and review must read the same change the hook hashes. In a super-team run args.diff_base must
    be the run's base_sha; anywhere else it is refused, because the hook binds the verdict to HEAD."""
    given = args.get("diff_base")
    if not active(run):
        return None if given is None else "args.diff_base is only for super-team runs; leave it out"
    wanted = run.get("base_sha")
    if wanted and given != wanted:
        return ('in a super-team run, pass "diff_base": "{}" (the run\'s base commit), so the whole run is '
                "verified and reviewed, commits between rounds included".format(wanted))
    return None


def lanes_problem(run, max_rounds):
    """S1 (order) and S5 (loop cap) for a lane spawn or a lanes launch."""
    if not decided(run):
        return ("lanes start only after a decided council (Pattern 7). Launch multi-agent-patterns:council "
                "first and wait for its decision.")
    loops = int(run.get("loop_iterations") or 0)
    if loops >= max_rounds:
        return ("the review loop reached max_rounds ({}/{}): no new lanes. {}.".format(loops, max_rounds, ESCALATE))
    return None


DECISIONS = re.compile(r"<decisions>(.*?)</decisions>", re.S)
# Workflows that wrap args.decisions in <decisions> themselves (lanes.js, verify.js, review.js).
DECISIONS_ARG = ("lanes", "verify", "review")


def _lines(text):
    """Lines without trailing whitespace (spaces, tabs, \r), and without blank lines at either end."""
    lines = [line.rstrip() for line in text.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return lines


def body(run):
    """The lines of the council's <decisions> block between its tags (lib/council.decisions_block)."""
    block = run["council"]["decisions_block"]
    return _lines(block[len("<decisions>"):-len("</decisions>")])


def contains(text, wanted):
    """True if `wanted` appears in `text` as a contiguous run of whole lines, after _lines()."""
    lines = _lines(text)
    return any(lines[i:i + len(wanted)] == wanted for i in range(len(lines) - len(wanted) + 1))


def decisions_problem(run, contents):
    """S2: after a decided council, one of `contents` (the text of a <decisions> element, or
    args.decisions) must carry the council's decision verbatim."""
    if not decided(run):
        return None
    wanted = body(run)
    if any(isinstance(c, str) and contains(c, wanted) for c in contents):
        return None
    return ("the council's decision must be handed on verbatim inside <decisions> (Pattern 7). Copy the block "
            "the hook gave you when the council decided; do not retype or edit it. Only trailing whitespace may "
            "differ, and other decisions may come before or after it.")


def handoff_problem(run, text):
    """S2 for an Agent prompt or a task description."""
    return decisions_problem(run, DECISIONS.findall(text))


def loop_message(loops, max_rounds):
    """What the lead is told after a review CHANGES_REQUESTED (S5)."""
    if loops >= max_rounds:
        return "Super-team review loop {}/{}: max_rounds reached, no new lanes; {}.".format(loops, max_rounds, ESCALATE)
    return "Super-team review loop {}/{}: fix the findings with new lanes, then verify and review again.".format(
        loops, max_rounds)


def review_problem(run, current):
    """S4: an [IMPL] task also needs a review APPROVE bound to the current diff hash."""
    review = run.get("review") or {}
    if review.get("verdict") == "APPROVE" and review.get("diff_sha") == current:
        return None
    found = "no review" if not review else "{} for diff {}".format(review.get("verdict"), str(review.get("diff_sha"))[:12])
    return ("[IMPL] tasks in a super-team run need a review APPROVE for the current diff {} ({}). Launch "
            "multi-agent-patterns:review on the verified diff.".format(current[:12], found))


def council_problem(run, max_rounds):
    """S3: a decided council is frozen; a failed one may be launched again, up to max_rounds launches."""
    if decided(run):
        return ("the council already decided and its decision is frozen for this run (Pattern 7). Hand on its "
                "<decisions> block; if the decision is wrong, {}.".format(ESCALATE))
    attempts = int(run.get("council_attempts") or 0)
    if attempts >= max_rounds:
        return "{} council launches without a decision (max_rounds {}): {}.".format(attempts, max_rounds, ESCALATE)
    return None


def count_council(run, original_task):
    """At an accepted council launch: count it, and keep the first original_task for COORDINATOR.md."""
    run["council_attempts"] = int(run.get("council_attempts") or 0) + 1
    run.setdefault("original_task", original_task)
    return run


def workflow_problem(run, name, args, max_rounds):
    """The super-team gates at PreToolUse(Workflow) for this plugin's workflow `name`."""
    if name == "council":
        return council_problem(run, max_rounds)
    if name == "lanes":
        problem = lanes_problem(run, max_rounds)
        if problem:
            return problem
    if name in ("verify", "review"):
        problem = diff_base_problem(run, args)
        if problem:
            return problem
    if name in DECISIONS_ARG:
        return decisions_problem(run, [args.get("decisions")])
    return None


# Team lanes (COORDINATOR.md): run["lane_tasks"] = {task_id: {"lane": name or None, "done": bool}}, written only by
# hooks. In team mode the lead usually completes the lanes' tasks, and TaskCompleted names the completer, not the
# task's owner, so the owner the lead sets with TaskUpdate is recorded too (M3 layer (c) run).
IMPL = "[IMPL]"


def _lane_tasks(run):
    return run.setdefault("lane_tasks", {})


def note_impl_task(run, task_id):
    """TaskCreated: register an [IMPL] task, with no lane yet."""
    _lane_tasks(run).setdefault(str(task_id), {"lane": None, "done": False})


def assign_task(run, task_id, owner):
    """PreToolUse(TaskUpdate): a registered [IMPL] task given to a lane belongs to that lane."""
    task = (run.get("lane_tasks") or {}).get(str(task_id))
    if task is not None and owner in (run.get("owners") or {}):
        task["lane"] = owner


def complete_task(run, task_id, teammate):
    """TaskCompleted, after every gate passed: the completer's lane if it is a lane, else the recorded owner."""
    task = _lane_tasks(run).setdefault(str(task_id), {"lane": None, "done": False})
    if teammate in (run.get("owners") or {}):
        task["lane"] = teammate
    task["done"] = True


def lane_progress(run, name):
    """completed once every [IMPL] task recorded for the lane is done; in progress while any is open."""
    tasks = [t for t in ((run or {}).get("lane_tasks") or {}).values() if t.get("lane") == name]
    if not tasks:
        return "spawned"
    return "completed" if all(t.get("done") for t in tasks) else "in progress"
