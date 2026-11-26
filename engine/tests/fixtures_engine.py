"""Engine fixtures (item 1.8): legal, illegal and duplicate submissions for fictional tickets. No clock, no network.
A shadow engine follows each ticket so the generator mostly picks events that fit the ticket's stage (and some that do not)."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import common as eng  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402

REQ = ["Tests passed", "bifrost-point-map", "bifrost-closes-guard", "bifrost-test-exists", "nocards"]
POINTS = ["AP1", "AP2", "AP3"]


def _sha(rnd):
    return "".join(rnd.choice("0123456789abcdef") for _ in range(40))


def make_stream(seed=1, tickets=20, steps=110, engine=None):
    """-> a list of submissions: dicts ticket, event, signed_by, order_ref, ts (about tickets * steps of them)."""
    rnd = random.Random(seed)
    engine = engine or XEngine()
    out, ts = [], 1_700_000_000
    shadow = {}
    heads = {}
    for n in range(tickets):
        t = f"T{1000 + n}"
        shadow[t] = None
        heads[t] = _sha(rnd)
        out.append(dict(ticket=t, event={"kind": "CREATED", "hash": f"v{n:04d}a", "points": list(POINTS), "author_actor": f"pm-{n % 3}"}, signed_by="Head", order_ref=f"ORD-{t}-0", ts=ts))
        ts += 1
        shadow[t] = engine.decide(None, "Head", out[-1]["event"], ts)
    for step in range(1, steps):
        for n in range(tickets):
            t = f"T{1000 + n}"
            ts += rnd.randint(1, 900)
            s = shadow[t]
            ev, by = _pick(rnd, s, t, heads, n, step)
            sub = dict(ticket=t, event=ev, signed_by=by, order_ref=f"ORD-{t}-{step}", ts=ts)
            out.append(sub)
            if rnd.random() < 0.03 and len(out) > 5:                   # a retry of an earlier order (4.3): the same order_ref again
                dup = dict(rnd.choice(out[-5:]))
                out.append(dup)
            try:
                shadow[t] = engine.decide(s, by, ev, ts)
            except eng.Rejected:
                pass
    return out


def _pick(rnd, s, t, heads, n, step):
    """One event for this ticket's current state; about one in eight is deliberately wrong."""
    s = view(s)
    stage, pr = s["stage"], s["pr"]
    h = pr["head"] if pr else heads[t]
    if rnd.random() < 0.125:                                           # hostile or stray
        return rnd.choice([
            ({"kind": "MERGED", "head": _sha(rnd), "merge_sha": _sha(rnd)}, "Head"),
            ({"kind": "READ_APPROVE", "head": h, "actor": "x", "points": POINTS}, "CI"),
            ({"kind": "BUILDER_ASSIGNED", "builder": "fde-1", "points_hash": "stale"}, "Head"),
            ({"kind": "REVIEW_APPROVE", "hash": "stale", "actor": "fde-9", "lint_ok": True}, "FDE"),
            ({"kind": "SET_STAGE", "stage": 8}, "Head"),
            ({"kind": "DONE_CHECK", "head8": "deadbeef"}, "Product Manager"),
            ({"kind": "CLOSE", "kind_": "x"}, "Head"),
        ])
    if rnd.random() < 0.05:
        return rnd.choice([({"kind": "HOLD", "reason": "test"}, "Head"), ({"kind": "RESUME"}, "Head"), ({"kind": "PIN", "reason": "x", "expires": 4_000_000_000}, "Human"),
                           ({"kind": "UNPIN"}, "Human"), ({"kind": "STUCK_ALERT", "level": "alert"}, "CI"),
                           ({"kind": "BODY_EDITED", "hash": f"v{n:04d}{step}"}, "FDE"), ({"kind": "SCOPE_CHANGE"}, "Human")])
    body = s["body_hash"]
    if stage == 0:
        lint = s["lint"]
        if not lint or lint["hash"] != body:
            return {"kind": "REVIEW_APPROVE", "hash": body, "actor": f"fde-{n % 4}", "lint_ok": True}, "FDE"
        return {"kind": "READY_SIGNED", "hash": body}, "Product Manager"
    if stage == 1:
        return {"kind": "BUILDER_ASSIGNED", "builder": f"fde-{n % 5}", "points_hash": body}, "Head"
    if stage == 2:
        if not pr or pr["state"] != "open":
            heads[t] = _sha(rnd)
            return {"kind": "PR_OPENED", "pr": 2000 + n * 10 + step % 7, "head": heads[t], "size": rnd.choice([120, 300, 500, 900])}, "FDE"
        if not s["map"]:
            return {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}}, "FDE"
        return {"kind": "CI_SCAN_GREEN", "head": pr["head"]}, "CI"
    if stage == 3:
        miss = [c for c in REQ if (s["checks"].get(c) or {}).get("head") != pr["head"] or s["checks"][c]["result"] != "green"]
        if "needs a size_reason" in (s["blocked_by"] or ""):
            return {"kind": "SIZE_REASON", "reason": "one change"}, "FDE"
        if miss:
            kind = rnd.choice(["CHECK_GREEN"] * 6 + ["CHECK_RED", "CHECK_SKIPPED"])
            return {"kind": kind, "name": miss[0], "head": pr["head"]}, "CI"
        return {"kind": "NEW_COMMIT", "head": _sha(rnd), "pure_merge_of_main": rnd.random() < 0.5}, "CI"
    if stage == 4:
        pts = POINTS if rnd.random() < 0.8 else POINTS[:2]
        kind = "READ_APPROVE" if rnd.random() < 0.85 else "READ_CHANGES"
        actor = f"reader-{n % 6}" if rnd.random() < 0.9 else s["builder"]["actor"]
        return {"kind": kind, "head": pr["head"], "actor": actor, "points": pts}, "FDE"
    if stage == 5:                                                   # 24-11 fold: old 5 (waiting for Scan and a clean merge state) and old 6 (ready) are one stage
        if s["blocked_by"] is None:
            return {"kind": "MERGED", "head": pr["head"], "merge_sha": _sha(rnd)}, "Head"
        if (s["checks"].get("Scan") or {}).get("head") != pr["head"]:
            return {"kind": "CHECK_GREEN", "name": "Scan", "head": pr["head"]}, "CI"
        return {"kind": "MERGE_STATE", "state": rnd.choice(["clean", "clean", "dirty"])}, "CI"
    if stage == 6:                                                   # Merged (renumber 24-11: was 7): done-check, tag observed, tag check
        if not s["done"]:
            # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
            return {"kind": "DONE_CHECK", "head8": s["merged"]["head"][:8], "acceptance_verified_sha": s["merged"]["head"]}, "Product Manager"
        if not s["tag"]:
            return {"kind": "TAG_OBSERVED", "name": rnd.choice(["v1.3.9", "v1.3.9-rc1"])}, "CI"
        return {"kind": "TAG_CHECK", "passed": rnd.random() < 0.8}, "Head"
    return {"kind": "STUCK_CHECK"}, "CI"
