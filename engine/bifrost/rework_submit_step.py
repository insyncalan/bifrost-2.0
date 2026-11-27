"""P7-06 tick step 'rework submit': each REWORK_FIX_RECORDED event of the ledger (written by the collector: ticket, pr, fixed_head, fix_files, proofs {honesty, named_tests, affected_tests -> the sha each
ran on}, read_head) goes through rework.submit_on_head and the result is recorded as one REWORK_SUBMITTED event. failed_head and pr_files are read from the NEWEST MERGE_FAILED of that ticket
(the fact may omit them). Gated on ticket_state: only a ticket with work_state 'active', stage 4 and sub_state 'rework' (4R) is submitted; any other ticket (hold, escalated, other stage, not in Rework, no row) gives no event and no line. Offline, recorded facts only. Once per (ticket, fixed_head): the event id is source 'rework-submit' + ticket + fixed_head, and a REWORK_SUBMITTED for that head holds it.
A fact with no MERGE_FAILED (or one without a failed head) is NOT CHECKED: nothing is recorded, it is tried again at the next tick. Nothing to do: no step line."""
import json

from . import dume, rework, sweep


def _read(ledger):
    con = sweep.open_read_only(ledger)
    try:
        ready = {t for (t,) in con.execute("SELECT ticket FROM ticket_state WHERE work_state = 'active' AND stage = 4 AND sub_state = 'rework'")}   # the gate: active, stage 4, Rework (4R)
        facts = [(t, json.loads(b)) for t, b in con.execute("SELECT ticket, body FROM event_log WHERE kind = 'REWORK_FIX_RECORDED' ORDER BY id") if t in ready]
        failed = {}
        for t, b in con.execute("SELECT ticket, body FROM event_log WHERE kind = 'MERGE_FAILED' ORDER BY id"):
            failed[t] = json.loads(b)                                  # the newest one wins
        done = {(t, json.loads(b).get("head_sha")) for t, b in con.execute("SELECT ticket, body FROM event_log WHERE kind = 'REWORK_SUBMITTED'")}
        return facts, failed, done
    finally:
        con.close()


def rework_submit_step(ledger, now):
    """-> None when nothing is to do, else {"exit", "submitted": n, ["said"]}."""
    facts, failed, done = _read(ledger)
    todo = []
    for t, f in facts:
        key = (t, f.get("fixed_head"))
        if key not in done and key not in {(x[0], x[1].get("fixed_head")) for x in todo}:
            todo.append((t, f))
    if not todo:
        return None
    submitted, said = 0, []
    gw = dume.Gateway(ledger, now=lambda: now)
    try:
        for t, f in todo:
            mf = failed.get(t)
            if not mf or not mf.get("head_sha"):
                said.append("NOT CHECKED: ticket %s has no MERGE_FAILED with a head: REWORK_FIX_RECORDED not submitted" % t)
                continue
            ev = rework.submit_on_head(t, mf["head_sha"], f.get("fixed_head"), mf.get("pr_files") or [], f.get("fix_files") or [], f.get("proofs"), f.get("read_head"))
            got = gw.append({"ticket": t, "seq": gw.last_seq(t) + 1, "source": "rework-submit", "source_id": "%s:%s" % (t, f.get("fixed_head")),
                             "event": {"kind": "REWORK_SUBMITTED", "ticket": t, "pr": f.get("pr"), "result": ev["result"], "reasons": ev["reasons"], "head_sha": ev["head_sha"], "failed_head": mf["head_sha"]},
                             "stage": 4, "actor": "dume-bot", "role": "Engine", "ts": now})
            if got["status"] in ("accepted", "duplicate"):
                submitted += got["status"] == "accepted"
            else:
                said.append("ticket %s: result not recorded: %s" % (t, str(got.get("reason"))[:150]))
    finally:
        gw.close()
    if not submitted and not said:
        return None
    return {"exit": 2 if any(not s.startswith("NOT CHECKED") for s in said) else 0, "submitted": submitted, **({"said": "; ".join(said)[:500]} if said else {})}
