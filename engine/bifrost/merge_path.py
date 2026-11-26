"""P7 merge path: collector events -> engine events for stage 4 (Ready to Merge). Pure functions, no I/O.
Mergify tests the PR on top of main (one combined run) and merges exactly the sha it tested. A red or conflicting run is MERGE_FAILED (-> Rework);
a merge is MERGED with the merge sha. A merge of a sha Mergify did not pass is flagged outside_pipeline + sha_mismatch (recorded, never dropped)."""


COMBINED = "Tests passed"      # the one check that is the combined run; any other Mergify check (e.g. Summary) says nothing about the tested sha


def merge_failed(head_sha, reason, ticket=None):
    """The engine event for a queue run that did not merge: reason is 'red' or 'conflict'."""
    return {"type": "MERGE_FAILED", "head_sha": head_sha, "reason": reason, "ticket": ticket}


def engine_events(events):
    """Collector events (P9a) in order -> engine events. Only the two the transition list has rows for here: MERGE_FAILED and MERGED."""
    passed, out = set(), []
    for e in events:
        n = e.get("name")
        if n == "MERGIFY_RESULT" and e.get("check") == COMBINED and not e.get("stale"):
            if e["result"] == "pass":
                passed.add(e["head_sha"])
            elif e["result"] == "fail":
                passed.discard(e["head_sha"])
                out.append(merge_failed(e["head_sha"], "red", e.get("ticket")))
        elif n == "MERGED":
            tested = e["head_sha"] in passed
            out.append({"type": "MERGED", "ticket": e.get("ticket"), "head_sha": e["head_sha"], "merge_sha": e.get("evidence"), "tested_sha": e["head_sha"] if tested else None,
                        "actor": e.get("actor"), "time": e.get("time"), "outside_pipeline": bool(e.get("outside_pipeline")) or not tested, "sha_mismatch": not tested})
    return out
