"""Two-lead READY gate and no-partial-epic gate (P8-17, P8-18): decides, from plain data, whether the leads' statements allow a cut at one sha.

    gate(snapshot, sha) -> {"ok", "reason", "ready_leads", "not_ready", "resolution", "epics_open"}
    ready_from_ledger(db_path) -> (ready, resolutions): the leads' statements as the ledger holds them

Rules (P8-17, P8-18): a cut needs TWO distinct leads who each said READY with evidence on the SAME sha the cut would tag (the last statement of a
lead on that sha counts). A lead who said NOT READY on that sha is a disagreement: it needs a recorded resolution on that sha, a command that was run there (its
exit code decides: 0 goes on, anything else stops). An epic with a sub-ticket that is not merged stops the cut. Missing or malformed data is NOT CHECKED, never a pass.

Snapshot keys read: "ready" [{lead, sha, evidence, ready: true|false}], "resolutions" [{sha, command, exit}], "epics" [{epic, parts: [{row, merged: true|false}]}].
The statements are events in the ledger (CUT_READY, CUT_READY_RESOLVED, written through the ledger gateway); ready_from_ledger reads them, read only.

LIMIT: the gate trusts the lead names in the statements (it does not prove who is a lead); the ledger writer is what keeps them honest."""
import json
import pathlib
import sqlite3

KIND_READY, KIND_RESOLVED = "CUT_READY", "CUT_READY_RESOLVED"


def _text(v):
    return v.strip() if isinstance(v, str) and v.strip() else ""


def _whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _refuse(reason, **more):
    return dict({"ok": False, "reason": reason, "ready_leads": [], "not_ready": [], "resolution": None, "epics_open": []}, **more)


def gate(snapshot, sha):
    ready, resolutions, epics = snapshot.get("ready"), snapshot.get("resolutions", []), snapshot.get("epics")
    if not _text(sha):
        return _refuse("NOT CHECKED: no sha to ask about")
    if not isinstance(ready, list) or not all(isinstance(r, dict) for r in ready):
        return _refuse("NOT CHECKED: the leads' READY statements are missing or not a list: no cut")
    if not isinstance(resolutions, list) or not all(isinstance(r, dict) for r in resolutions):
        return _refuse("NOT CHECKED: the resolutions are not a list: no cut")
    if not isinstance(epics, list) or not all(isinstance(e, dict) and isinstance(e.get("parts"), list) and all(isinstance(p, dict) for p in e["parts"]) for e in epics):
        return _refuse("NOT CHECKED: the epics and their parts are missing or malformed: no cut")
    last = {}
    for r in ready:
        lead = _text(r.get("lead")).casefold()
        if lead and _text(r.get("sha")) == sha and isinstance(r.get("ready"), bool):
            last[lead] = r                                           # the last statement of a lead on this sha counts
    ready_leads = sorted(k for k, r in last.items() if r["ready"] and _text(r.get("evidence")))
    not_ready = sorted(k for k, r in last.items() if not r["ready"])
    open_epics = [str(e.get("epic")) for e in epics if any(p.get("merged") is not True for p in e["parts"])]
    out = {"ok": False, "reason": "", "ready_leads": ready_leads, "not_ready": not_ready, "resolution": None, "epics_open": open_epics}
    if len(ready_leads) < 2:
        out["reason"] = "READY with evidence from %d distinct lead(s) on %s, need 2: no cut" % (len(ready_leads), sha)
        return out
    if not_ready:
        res = [r for r in resolutions if _text(r.get("sha")) == sha and _text(r.get("command")) and _whole(r.get("exit"))]
        if not res:
            out["reason"] = "disagreement on %s (NOT READY from %s) with no recorded resolution (a command run on the sha decides): no cut" % (sha, ", ".join(not_ready))
            return out
        out["resolution"] = res[-1]
        if res[-1]["exit"] != 0:
            out["reason"] = "disagreement on %s resolved by a command that exited %d: no cut" % (sha, res[-1]["exit"])
            return out
    if open_epics:
        out["reason"] = "epic(s) %s have a sub-ticket that is not merged: no cut" % ", ".join(open_epics)
        return out
    out.update(ok=True, reason="READY with evidence from %s on %s%s" % (" and ".join(ready_leads), sha, "; disagreement resolved by `%s` (exit 0)" % out["resolution"]["command"] if out["resolution"] else ""))
    return out


def ready_from_ledger(db_path):
    """(ready, resolutions) from the event_log of a ledger, oldest first. Read only; a missing ledger or table raises (the caller says NOT CHECKED)."""
    con = sqlite3.connect(pathlib.Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT kind, body FROM event_log WHERE kind IN (?, ?) ORDER BY rowid", (KIND_READY, KIND_RESOLVED)).fetchall()
    finally:
        con.close()
    ready, resolutions = [], []
    for kind, body in rows:
        b = json.loads(body)
        (ready if kind == KIND_READY else resolutions).append(b)
    return ready, resolutions
