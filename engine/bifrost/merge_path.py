"""W6-0, the merge path with Mergify batching (design v2.0, "Merge path: Mergify batching"; plan W6-0). The queue tests ready PRs once on one combined run and merges
each PR on that run's green. A red batch is split: the group is halved and each half tested again, until the failing PR stands alone; it gets MERGE_FAILED (Rework),
the rest get MERGED. A batch of one is a single PR. Mergify does this on GitHub; this module is the engine-side model the fixture test holds Mergify's events to.
Pure: `combined_ok(prs)` is the combined CI run on those PRs together (True = green); nothing here runs CI, calls GitHub or writes the ledger.
Any queued PRs are batched here, with no disjoint filter (the design: only disjoint PRs batch, and Mergify does the combining). The events are {"type", "pr"}, not the
ledger envelope: ticket, event id, head and time come with the W3 wrapper. -> {"events": [{"type": "MERGED" | "MERGE_FAILED", "pr": n}] in queue order, "runs": number of combined runs}.
LIMIT: a PR entry that is None or unhashable is not refused up front (the caller passes PR numbers); each run tests its group on top of what already merged; Mergify's real splitting order and the exact config keys are NOT CHECKED here (the app on
bifrost-2.0, the plan tier and the engine check name are not checked)."""


def run_queue(prs, combined_ok):
    prs = list(prs)
    if len(set(prs)) != len(prs):
        raise ValueError("a PR is in the queue twice")
    out, runs = {}, [0]

    def settle(group):
        if not group:
            return
        runs[0] += 1
        if combined_ok(group):
            for pr in group:
                out[pr] = "MERGED"
        elif len(group) == 1:
            out[group[0]] = "MERGE_FAILED"
        else:
            mid = len(group) // 2
            settle(group[:mid])
            settle(group[mid:])
    settle(prs)
    return {"events": [{"type": out[pr], "pr": pr} for pr in prs], "runs": runs[0]}
