"""P7 merge path: collector events -> engine events for stage 4 (Ready to Merge). Pure functions, no I/O.
Mergify tests the PR on top of main (one combined run, on a draft PR's head) and merges exactly what it tested: with merge_method merge the merge commit is a NEW sha, but it has the tested head's tree (clark#2504, 27-11). A red or conflicting run is MERGE_FAILED (-> Rework);
a merge is MERGED with the merge sha. A merge of a sha Mergify did not pass is flagged outside_pipeline + sha_mismatch (recorded, never dropped)."""


RED_DEQUEUE_CODES = ("CHECKS_INTERRUPTED",)      # the only code seen so far (clark#2507, 27-11): a red run on the draft. Any other code is recorded, not called red.
COMBINED = "Tests passed"      # the one check that is the combined run; any other Mergify check (e.g. Summary) says nothing about the tested sha


def merge_failed(head_sha, reason, ticket=None):
    """The engine event for a queue run that did not merge: reason is 'red' or 'conflict'."""
    return {"type": "MERGE_FAILED", "head_sha": head_sha, "reason": reason, "ticket": ticket}


def engine_events(events):
    """Collector events (P9a) in order -> engine events. Only the ones the transition list has rows for here: MERGE_FAILED (a red combined run or a conflict) and MERGED."""
    passed, trees, out = set(), {}, []      # trees: {tree of a passed combined run: its head sha}
    for e in events:
        n = e.get("name")
        if n == "MERGIFY_RESULT" and e.get("check") == COMBINED and not e.get("stale"):
            if e["result"] == "pass":
                passed.add(e["head_sha"])
                if e.get("tree"):
                    trees[e["tree"]] = e["head_sha"]
            elif e["result"] == "fail":
                passed.discard(e["head_sha"])
                trees = {t: h for t, h in trees.items() if h != e["head_sha"]}
                out.append(merge_failed(e["head_sha"], "red", e.get("ticket")))
        elif n == "MERGE_DEQUEUED":      # the bot comment says the PR left the queue: a red run on the draft never reports a failed "Tests passed" there
            if e.get("dequeue_code") in RED_DEQUEUE_CODES:
                passed.discard(e["head_sha"])
                out.append(merge_failed(e["head_sha"], "red", e.get("ticket")))
        elif n == "MERGE_CONFLICT":
            passed.discard(e["head_sha"])
            trees = {t: h for t, h in trees.items() if h != e["head_sha"]}
            out.append(merge_failed(e["head_sha"], "conflict", e.get("ticket")))
        elif n == "MERGED":
            tested_sha = e["head_sha"] if e["head_sha"] in passed else trees.get(e.get("tree")) if e.get("tree") else None      # same sha, or the same tree (a tree not read is not a pass)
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
