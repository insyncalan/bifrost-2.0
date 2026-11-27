"""P7-02, the tick step that orders the `queue` label: for each ticket in stage 4 (active, not Rework) with a PR number and a head sha, merge_path.queue_order gives the order and this step
records it, once per (ticket, head), as one QUEUE_LABEL_ORDERED event that carries the Dum-E request (gh_dume.DumeGh.label_add_request). Nothing is sent: no network, no gh. Dum-E's sender
takes the request from the ledger (not built here).
The PR and head of a ticket: the head is the newest head the ledger holds for the ticket, the PR number the newest `pr` an event of the ticket carries. A ticket without both gets no order."""
import json

from . import dume, gh_dume, merge_path, sweep


def _ready(ledger):
    """-> [(ticket, pr, head, state)] of the tickets in stage 4, in ticket order. Read-only."""
    con = sweep.open_read_only(ledger)
    try:
        out = []
        for t, stage, work, sub in con.execute("SELECT ticket, stage, work_state, sub_state FROM ticket_state WHERE stage = 4 ORDER BY ticket").fetchall():
            head = con.execute("SELECT head FROM event_log WHERE ticket = ? AND head IS NOT NULL ORDER BY id DESC LIMIT 1", (t,)).fetchone()
            pr = None
            for (b,) in con.execute("SELECT body FROM event_log WHERE ticket = ? ORDER BY id DESC", (t,)):
                v = json.loads(b).get("pr")
                if type(v) is int and v > 0:
                    pr = v
                    break
            if head and pr:
                out.append((t, pr, head[0], {"state": "4R" if sub == "rework" else str(stage), "work": work}))
        held = {json.loads(b).get("order_key") for (b,) in con.execute("SELECT body FROM event_log WHERE kind = 'QUEUE_LABEL_ORDERED'")}
        return out, held
    finally:
        con.close()


def step(ledger, now, gh_repo):
    ready, held = _ready(ledger)
    orders = []
    for t, pr, head, st in ready:
        o = merge_path.queue_order(t, pr, head, st, held)
        if o:
            held.add(o["key"])
            orders.append(o)
    if not orders:
        return None
    if not gh_repo:
        return {"exit": 2, "orders": len(orders), "said": "NOT CHECKED: no --gh-repo given: %d queue label order(s) not recorded" % len(orders)}
    said, gw, gh = [], dume.Gateway(ledger, now=lambda: now), gh_dume.DumeGh(None)
    try:
        for o in orders:
            req = gh.label_add_request(gh_repo, o["pr"], o["key"])
            got = gw.append({"ticket": o["ticket"], "seq": gw.last_seq(o["ticket"]) + 1, "source": "engine", "source_id": "%s:%d" % (o["key"], now),
                             "event": {"kind": "QUEUE_LABEL_ORDERED", "ticket": o["ticket"], "order_key": o["key"], "pr": o["pr"], "head_sha": o["head_sha"], "label": o["label"], "request": req},
                             "stage": 4, "head": o["head_sha"], "actor": "dume-bot", "role": "Engine", "ts": now})
            if got["status"] not in ("accepted", "duplicate"):
                said.append("PR %s: order not recorded: %s" % (o["pr"], str(got.get("reason"))[:150]))
    finally:
        gw.close()
    return {"exit": 2 if said else 0, "orders": len(orders), **({"said": "; ".join(said)[:500]} if said else {})}
