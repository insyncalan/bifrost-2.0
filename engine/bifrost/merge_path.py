"""P7 merge path: collector events -> engine events for stage 4 (Ready to Merge). Pure functions, no I/O.
Mergify tests the PR on top of main (one combined run, on a draft PR's head) and merges exactly what it tested: with merge_method merge the merge commit is a NEW sha, but it has the tested head's tree (clark#2504, 27-11). A red or conflicting run is MERGE_FAILED (-> Rework);
a merge is MERGED with the merge sha. A merge of a sha Mergify did not pass is flagged outside_pipeline + sha_mismatch (recorded, never dropped)."""
import re
from datetime import datetime

INTERRUPTED_CODES = ("CHECKS_INTERRUPTED",)      # the only code seen so far (clark#2507, 27-11). It is what a red run on the draft gives AND what a reclaimed runner or a cancelled run gives. Any other code is recorded, nothing more.
COMBINED = "Tests passed"      # the one check that is the combined run; any other Mergify check (e.g. Summary) says nothing about the tested sha
FAILED_CODES = ("CHECKS_FAILED",)      # the real red of clark#2515 (27-11): the bot's payload lists the failing checks; the red of clark#2507 was CHECKS_INTERRUPTED. Any other code is recorded only.


def merge_failed(head_sha, reason, ticket=None, pr_files=None):
    """The engine event for a queue run that did not merge: reason is 'red' or 'conflict'. pr_files: the PR's files as the collector line recorded them (the rework step reads them back from the
    ledger); None is 'not read' (the collector then has a recorded request), never []."""
    return {"type": "MERGE_FAILED", "head_sha": head_sha, "reason": reason, "ticket": ticket, "pr_files": list(pr_files) if isinstance(pr_files, list) else None}


def _behind_tests_passed(check):
    """A check whose failure can stop 'Tests passed' on a Mergify draft: the Ubuntu matrix jobs (compile check, named tests, shards) and Plan. NOT Scan (it fails on every draft: Mergify's committer
    is not a no-reply address), NOT 'Screenshots (Argos, advisory)', NOT the bifrost-* guards, NOT macOS (never blocks, Alan 23-11). An unknown check name is not counted (nothing guessed)."""
    c = str(check or "")
    return c == "Plan" or c.startswith("ubuntu-")


def _failing_list_is_red(checks):
    """The bot's list of failing checks (a list of names) holds the gate itself or a check behind it. Scan, the advisory checks, the bifrost guards and macOS alone are not red; a list that is
    missing or not a list says nothing (nothing guessed)."""
    return isinstance(checks, list) and any(isinstance(c, str) and (c == COMBINED or _behind_tests_passed(c)) for c in checks)


def _utc(ts):
    return datetime.fromisoformat(re.sub(r"\.\d+", "", str(ts).strip().replace("Z", "+00:00")))


def _failed_in_window(events, pr, queued_at, left_at):
    """True when a check behind "Tests passed" on the draft of PR `pr` failed (conclusion failure; a cancelled job is not one; Scan and the advisory checks are not) inside the queue entry's window [queued_at, left_at]."""
    try:
        lo, hi = _utc(queued_at), _utc(left_at)
        return any(e.get("name") == "CI_RESULT" and e.get("result") == "fail" and _behind_tests_passed(e.get("check")) and not e.get("stale") and e.get("queue_pr") == pr and e.get("finished_utc") and lo <= _utc(e["finished_utc"]) <= hi
                   for e in events)
    except (ValueError, TypeError):
        return False      # a time that cannot be read is not a failure inside the window


def _draft_trees(events):
    """{draft head sha: draft tree} from the queue facts (MERGE_FACTS.queue, or a MERGED that carries it) whose combined run did not fail (conclusion success or not read). A queue fact without a
    head or a tree says nothing. The CI pass itself still has to be seen on that head."""
    out = {}
    for e in events:
        q = e.get("queue") if e.get("name") in ("MERGE_FACTS", "MERGED") else None
        if isinstance(q, dict) and q.get("head_sha") and q.get("tree") and q.get("conclusion") in (None, "success"):
            out[q["head_sha"]] = q["tree"]
    return out


def _other_run(merged, sha, owner, head_tree):
    """True when the passed run on `sha` cannot be the run that this MERGED merged: a different ticket (both known), or a known draft tree that is not the merged tree (both known). Unknown says nothing here."""
    t, o = merged.get("ticket"), owner.get(sha)
    if t and o and t != o:
        return True
    tree, dt = merged.get("tree"), head_tree.get(sha)
    return bool(tree and dt and tree != dt)


def engine_events(events):
    """Collector events (P9a) in order -> engine events. Only the ones the transition list has rows for here: MERGE_FAILED (a red combined run or a conflict) and MERGED."""
    passed, trees, out = set(), {}, []      # trees: {tree of a passed combined run: its head sha}
    owner, head_tree = {}, {}      # owner: {passed head: ticket of the run}; head_tree: {passed head: its tree, when known} (P7-04: a merge is judged against its own run)
    drafts = _draft_trees(events)
    for e in events:
        n = e.get("name")
        if n == "MERGIFY_RESULT" and e.get("check") == COMBINED and not e.get("stale"):
            if e["result"] == "pass":
                passed.add(e["head_sha"])
                tree = e.get("tree") or drafts.get(e["head_sha"])      # the check carries no tree: the draft's own tree comes from the queue facts
                owner[e["head_sha"]] = e.get("ticket")
                if tree:
                    trees[tree] = e["head_sha"]
                    head_tree[e["head_sha"]] = tree
            elif e["result"] == "fail":
                passed.discard(e["head_sha"])
                trees = {t: h for t, h in trees.items() if h != e["head_sha"]}
                out.append(merge_failed(e["head_sha"], "red", e.get("ticket"), e.get("pr_files")))
        elif n == "MERGE_DEQUEUED" and e.get("dequeue_code") in FAILED_CODES:      # the bot's own list of failing checks (clark#2515, 27-11): red when one of them stops "Tests passed"
            if _failing_list_is_red(e.get("dequeue_checks")):
                passed.discard(e["head_sha"])
                trees = {t: h for t, h in trees.items() if h != e["head_sha"]}      # P7-04: a pass taken back never vouches by tree either
                out.append(merge_failed(e["head_sha"], "red", e.get("ticket"), e.get("pr_files")))
        elif n == "MERGE_DEQUEUED":      # the bot comment says the PR left the queue (a red run on the draft never reports a failed "Tests passed" there)
            if e.get("dequeue_code") in INTERRUPTED_CODES:
                passed.discard(e["head_sha"])
                trees = {t: h for t, h in trees.items() if h != e["head_sha"]}      # P7-04: same
                if _failed_in_window(events, e.get("pr"), e.get("queued_at"), e.get("left_at")):      # a failed check on its draft inside this entry: red -> Rework
                    out.append(merge_failed(e["head_sha"], "red", e.get("ticket"), e.get("pr_files")))
                else:      # nothing failed: an interruption says nothing about the PR (Mergify): stays in stage 4, queued again, no Rework
                    out.append({"type": "MERGE_INTERRUPTED", "ticket": e.get("ticket"), "head_sha": e["head_sha"], "pr": e.get("pr"), "dequeue_code": e.get("dequeue_code"),
                                "left_at": e.get("left_at"), "evidence": e.get("evidence")})
        elif n == "MERGE_CONFLICT":
            passed.discard(e["head_sha"])
            trees = {t: h for t, h in trees.items() if h != e["head_sha"]}
            out.append(merge_failed(e["head_sha"], "conflict", e.get("ticket"), e.get("pr_files")))
        elif n == "MERGED":
            tested_sha = e["head_sha"] if e["head_sha"] in passed else trees.get(e.get("tree")) if e.get("tree") else None      # same sha, or the same tree (a tree not read is not a pass)
            if tested_sha is not None and _other_run(e, tested_sha, owner, head_tree):      # P7-04: the passed run is another ticket's, or its tree is not the merged tree
                tested_sha = None
            tested = tested_sha is not None
            out.append({"type": "MERGED", "ticket": e.get("ticket"), "head_sha": e["head_sha"], "merge_sha": e.get("evidence"), "tested_sha": tested_sha,
                        "actor": e.get("actor"), "time": e.get("time"), "outside_pipeline": bool(e.get("outside_pipeline")) or not tested, "sha_mismatch": not tested})
    return out


def queue_order(ticket, pr, head_sha, state, held):
    """The engine's order to Dum-E: put the `queue` label on the PR. One per (ticket, head): `held` holds the keys already ordered, so the same head is never ordered twice
    and a fixed head (after Rework) is. Only a ticket in stage 4 that is not on hold gets one. -> order dict or None."""
    key = "queue:%s:%s" % (ticket, head_sha)
    if state.get("state") != "4" or state.get("work") != "active" or key in held:
        return None
    return {"kind": "QUEUE_LABEL", "ticket": ticket, "pr": pr, "head_sha": head_sha, "label": "queue", "key": key}


def requeue_order(interrupted, state, held):
    """The engine's order after a MERGE_INTERRUPTED: queue the PR again as it is (Mergify: tick the 'queue again' box in its comment; shown to work on clark#2507, 27-11 12:37; the label
    `queue` is still on the PR). One per interruption (head + when it left), so a later interruption of the same head is ordered again. Only a ticket in stage 4 that is not on hold gets one."""
    key = "queue-again:%s:%s:%s" % (interrupted.get("ticket"), interrupted.get("head_sha"), interrupted.get("left_at"))
    if state.get("state") != "4" or state.get("work") != "active" or key in held:
        return None
    return {"kind": "QUEUE_AGAIN", "ticket": interrupted.get("ticket"), "pr": interrupted.get("pr"), "head_sha": interrupted.get("head_sha"), "key": key}
