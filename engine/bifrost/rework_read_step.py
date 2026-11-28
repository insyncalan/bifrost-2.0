"""P7-06 tick step 'rework read': the order for the fresh reader to read ONLY the fix diff (rework.fix_read_order), once per (ticket, PR head).
Trigger: each PR_HEAD_CHANGED of the ledger (P9a-12: pr, head_sha = the new head) of a ticket in Rework (ticket_state work_state 'active', stage 4, sub_state 'rework'; any other ticket gives no order
and no line). failed_head = head_sha of the ticket's NEWEST MERGE_FAILED; only a PR_HEAD_CHANGED written AFTER that MERGE_FAILED counts (an earlier head change is not a fix of it), and a new head equal to
the failed head gives no order (fix_read_order returns None). The order is recorded as one ledger event of kind READ_FIX_DIFF (the order's own fields plus head_sha), event id source 'rework-read' + ticket + head,
and a READ_FIX_DIFF already held for that (ticket, head) holds it: a second tick adds nothing, a new head is a new order. A MERGE_FAILED with no head: NOT CHECKED, nothing recorded, tried again at the next tick.
fix_files: a PR_HEAD_CHANGED names no files (the diff is not read yet), so the order's `files` is [] (the reader takes the files from the diff failed_head..head). NOT DONE here: listing the fix files and
checking them against the PR files; rework.check_fix does that on the REWORK_FIX_RECORDED. Offline, recorded facts only; this step reads nothing from GitHub and starts no reader."""
import json

from . import dume, rework, sweep


def _read(ledger):
    con = sweep.open_read_only(ledger)
    try:
        ready = {t for (t,) in con.execute("SELECT ticket FROM ticket_state WHERE work_state = 'active' AND stage = 4 AND sub_state = 'rework'")}
        failed = {}
        for i, t, b in con.execute("SELECT id, ticket, body FROM event_log WHERE kind = 'MERGE_FAILED' ORDER BY id"):
            failed[t] = (i, json.loads(b))                             # the newest one wins
        facts = [(i, t, json.loads(b)) for i, t, b in con.execute("SELECT id, ticket, body FROM event_log WHERE kind = 'PR_HEAD_CHANGED' ORDER BY id") if t in ready]
        done = {(t, json.loads(b).get("head_sha")) for t, b in con.execute("SELECT ticket, body FROM event_log WHERE kind = 'READ_FIX_DIFF'")}
        return facts, failed, done
    finally:
        con.close()


def rework_read_step(ledger, now):
    """-> None when nothing is to do, else {"exit", "ordered": n, ["said"]}."""
    facts, failed, done = _read(ledger)
    todo, seen = [], set()
    for i, t, f in facts:
        key = (t, f.get("head_sha"))
        if key in done or key in seen:
            continue
        mf = failed.get(t)
        if mf is not None and i < mf[0]:
            continue                                                   # a head change from before the failure is not a fix of it
        seen.add(key)
        todo.append((t, f, mf))
    if not todo:
        return None
    ordered, said = 0, []
    gw = dume.Gateway(ledger, now=lambda: now)
    try:
        for t, f, mf in todo:
            if not mf or not mf[1].get("head_sha"):
                said.append("NOT CHECKED: ticket %s has no MERGE_FAILED with a head: fix-diff read not ordered" % t)
                continue
            order = rework.fix_read_order(t, f.get("pr"), mf[1]["head_sha"], f.get("head_sha"), [])
            if order is None:
                continue
            got = gw.append({"ticket": t, "seq": gw.last_seq(t) + 1, "source": "rework-read", "source_id": "%s:%s" % (t, f.get("head_sha")),
                             "event": dict(order, head_sha=f.get("head_sha")), "stage": 4, "actor": "dume-bot", "role": "Engine", "ts": now})
            if got["status"] in ("accepted", "duplicate"):
                ordered += got["status"] == "accepted"
            else:
                said.append("ticket %s: read order not recorded: %s" % (t, str(got.get("reason"))[:150]))
    finally:
        gw.close()
    if not ordered and not said:
        return None
    return {"exit": 2 if any(not s.startswith("NOT CHECKED") for s in said) else 0, "ordered": ordered, **({"said": "; ".join(said)[:500]} if said else {})}
