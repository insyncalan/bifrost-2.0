"""Two-lead READY gate and no-partial-epic gate (P8-17, P8-18): decides, from plain data, whether the leads' statements allow a cut at one sha.

    gate(snapshot, sha) -> {"ok", "reason", "ready_leads", "not_ready", "resolution", "epics_open"}
    ready_from_ledger(db_path) -> (ready, resolutions): the leads' statements as the ledger holds them

Rules (P8-17, P8-18): a cut needs TWO distinct leads who each said READY with evidence on the SAME sha the cut would tag (the last statement of a
lead on that sha counts). A lead who said NOT READY on that sha is a disagreement: it needs a recorded resolution on that sha, a command that was run there (its
exit code decides: 0 goes on, anything else stops). An epic with a sub-ticket that is not merged stops the cut. Missing or malformed data is NOT CHECKED, never a pass.

Snapshot keys read: "ready" [{lead, sha, evidence, ready: true|false}], "resolutions" [{sha, command, exit}], "epics" [{epic, title, parts: [{row, merged: true|false}]}].
The statements are events in the ledger (CUT_READY, CUT_READY_RESOLVED, EPIC_SPLIT, written through the ledger gateway at the split); ready_from_ledger and epics_from_ledger read them, read only.
An epic (a split ticket) is named 'Epic - <x> Features <original ticket description>' (x = its number of sub-tickets), has at least 2 parts (the sub-tickets), and goes to a cut only whole: any part not merged stops the cut.

LIMIT: the gate trusts the lead names in the statements (it does not prove who is a lead); the ledger writer is what keeps them honest."""
import json
import pathlib
import re
import sqlite3

KIND_READY, KIND_RESOLVED, KIND_EPIC = "CUT_READY", "CUT_READY_RESOLVED", "EPIC_SPLIT"
EPIC_TITLE = re.compile(r"Epic - ([1-9][0-9]*) Features \S.*", re.DOTALL)      # 'Epic - <x> Features <original ticket description>', x = the number of sub-tickets (ruled 28-11 00:12, 'Features' always)


def _text(v):
    return v.strip() if isinstance(v, str) and v.strip() else ""


def _whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _refuse(reason, **more):
    return dict({"ok": False, "reason": reason, "ready_leads": [], "not_ready": [], "resolution": None, "epics_open": []}, **more)


def _named(e):
    """'Epic - <x> Features <description>' with x equal to the real number of sub-tickets, and at least 2 of them."""
    m = EPIC_TITLE.fullmatch(e["title"]) if isinstance(e.get("title"), str) else None
    return bool(m) and len(e["parts"]) >= 2 and int(m.group(1)) == len(e["parts"])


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
    badly = [str(e.get("epic")) for e in epics if not _named(e)]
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
    if badly:
        out["reason"] = "epic(s) %s are not named 'Epic - <x> Features <description>' with x = their number of sub-tickets, or have fewer than 2 sub-tickets: no cut" % ", ".join(badly)
        return out
    if open_epics:
        out["reason"] = "epic(s) %s have a sub-ticket that is not merged: no cut" % ", ".join(open_epics)
        return out
    out.update(ok=True, reason="READY with evidence from %s on %s%s" % (" and ".join(ready_leads), sha, "; disagreement resolved by `%s` (exit 0)" % out["resolution"]["command"] if out["resolution"] else ""))
    return out


class EpicsNotChecked(ValueError):
    """The live ledger has epics the shadow does not: the epics are NOT CHECKED, never a pass."""


def _live_keys(live_epics):
    """(count, keys or None) of what the caller read from the live ledger: a count (whole, not negative) or a list of epic row numbers."""
    if isinstance(live_epics, (list, tuple, set, frozenset)):
        if not all(isinstance(x, (str, int)) and not isinstance(x, bool) and str(x).strip() for x in live_epics):
            raise ValueError("live_epics: every epic must be a row number")
        keys = {str(x).strip() for x in live_epics}
        return len(keys), keys
    if not _whole(live_epics) or live_epics < 0:
        raise ValueError("live_epics must be a count (0 or more) or a list of epic row numbers, got %r" % (live_epics,))
    return live_epics, None


def epics_from_ledger(db_path, merged_rows, live_epics=None):
    """[{epic, title, parts: [{row, merged}]}] from the EPIC_SPLIT events of a ledger (the last event of an epic is its whole list of sub-tickets). `merged_rows`: the row ids that are
    merged (text). Read only; a missing ledger or table raises, and so does an EPIC_SPLIT event that names no epic (the caller says NOT CHECKED).
    An epic is the ticket column (its row number, as text); a body epic that differs from it as text raises, naming the rowid. `live_epics`: what the caller read from the LIVE ledger, a count or a list of
    epic row numbers (None = not known, not compared): when the live ledger has more epics than the shadow (or an epic the shadow lacks) EpicsNotChecked is raised."""
    live_n, live_keys = (None, None) if live_epics is None else _live_keys(live_epics)
    con = sqlite3.connect(pathlib.Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT rowid, ticket, body FROM event_log WHERE kind = ? ORDER BY rowid", (KIND_EPIC,)).fetchall()
    finally:
        con.close()
    last = {}
    for rowid, ticket, body in rows:
        b = json.loads(body)
        key = str(ticket).strip() if ticket is not None else ""             # an epic is the ticket its EPIC_SPLIT events are written on; the body's epic only when the column is blank
        body_epic = str(b.get("epic")).strip() if b.get("epic") is not None else ""
        if key and body_epic and key != body_epic:
            raise ValueError("EPIC_SPLIT event (rowid %s): ticket %r and body epic %r differ: the epic row is unknown" % (rowid, key, body_epic))
        if not key:
            key = body_epic
        if not key:
            raise ValueError("EPIC_SPLIT event (rowid %s) has no ticket and no epic in its body: its epic is unknown, not merged into another" % rowid)
        last[key] = b
    if live_n is not None and (live_n > len(last) or (live_keys is not None and not live_keys <= set(last))):
        raise EpicsNotChecked("epics NOT CHECKED: live ledger has %d epics, the shadow has %d" % (live_n, len(last)))
    merged = {str(r) for r in merged_rows}
    return [{"epic": k, "title": b.get("title"), "parts": [{"row": str(r), "merged": str(r) in merged} for r in (b.get("parts") if isinstance(b.get("parts"), list) else [])]}
            for k, b in last.items()]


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
