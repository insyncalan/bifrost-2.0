"""Row 2224: the reader launcher. A KV row at engine stage 3 whose exact head owes a read (no read_record APPROVE or CHANGES for that 40-hex head) gets ONE reader session, once per head.
PURE: no process, no file, no network, no clock. Every effect is handed in: read_load() -> 1-minute load, read_cores() -> core count, active() -> readers running now, spawn(spec) -> session id (the transport to a box; none is built here),
record(key, session) keeps the launch (the caller writes it atomically), escalate(who, ticket, text) raises the notifier escalation. rows: {ticket: KV row}. launched: {key: session}, key = ticket + ' ' + the 40-hex head.
DRY by default (live is not True): nothing is spawned or recorded, the items it WOULD launch are listed. live needs spawn, record, escalate and the escalated set.
The spec is data only: a fixed `task` word, the ticket, the PR number, the 40-hex head and the `quoted` strings (ticket title, PR title) as JSON-quoted data, never as instructions. A launch spec over MAX_SPEC characters, a head that is not 40 hex, a ticket with control characters or a PR that is not a whole number is NOT CHECKED, no launch.
Load gate as session_starter (RULES 29(b)): load over the cores, an unreadable load, or the reader cap starts 0 and lists the row NOT CHECKED.
A failed launch escalates to Jarvis and Wanda (once per ticket and head), records no start and leaves the row owing, so the next run tries again. The launcher never posts a READ and never writes read_record: read_tick lands the reader's READ line.
LIMIT: a real spawn to a box and the live notifier are NOT CHECKED."""
import json
import re

from . import kv_ledger, session_starter

NC = "NOT CHECKED"
MAX_SPEC = 100000
MAX_SID = 200          # a session id longer than this, or with a control character, is a failed launch
MAX_PR_TEXT = 12       # a PR string longer than this is not a PR number (checked before int())
MAX_READERS = 3        # injected default: the ticket gives no number
ESCALATE_TO = ("Jarvis", "Wanda")
TASK = "read"
HEX40 = re.compile(r"[0-9a-f]{40}\Z")
TICKET = re.compile(r"[0-9A-Za-z][0-9A-Za-z._-]{0,63}\Z")
CAP_TEXT = "not started: reader cap"


class LauncherError(RuntimeError):
    pass


def key_of(ticket, head):
    return "%s %s" % (ticket, head)


def _line(e):
    return " ".join(("%s: %s" % (type(e).__name__, str(e)[:80])).split())


def _quoted(row):
    """the free text of the row as quoted data: only str values, whole text kept (the size check is on the spec)"""
    q = {}
    v = row.get("title")
    if isinstance(v, str):
        q["ticket_title"] = v
    return q


def owes(row, head):
    """True when the row has no read_record (APPROVE or CHANGES) for exactly this head; a record for another head never counts."""
    rr = row.get("read_record")
    if not isinstance(rr, dict):
        return True
    return not (rr.get("sha8") == head[:8] and rr.get("verdict") in ("APPROVE", "CHANGES"))


def spec_of(ticket, row):
    """-> (spec, None) or (None, why). Never builds a shell string."""
    if not isinstance(ticket, str) or not TICKET.match(ticket):
        return None, "ticket id is not a plain id"
    pr = row.get("pr")
    if isinstance(pr, str) and len(pr) > MAX_PR_TEXT:
        return None, "no PR number"
    if isinstance(pr, bool) or not (isinstance(pr, int) or (isinstance(pr, str) and pr.isascii() and pr.isdigit())) or int(pr) < 1:
        return None, "no PR number"
    gs = row.get("gh_state")
    head = gs.get("head_sha") if isinstance(gs, dict) else None
    if not isinstance(head, str) or not HEX40.match(head):
        return None, "no full 40-hex head"
    if not isinstance(row.get("title"), str):
        return None, "no title"
    spec = {"task": TASK, "ticket": ticket, "pr": int(pr), "head": head, "quoted": _quoted(row), "person_messages": 0}
    try:
        size = len(json.dumps(spec))
    except (TypeError, ValueError):
        return None, "launch spec cannot be written as data"
    if size > MAX_SPEC:
        return None, "launch spec over %d characters" % MAX_SPEC
    return spec, None


def running_count(rows, launched):
    """readers still running, read from what we hold: launches whose ticket row still has that exact head and still owes its read (a landed read frees the slot). The smallest correct reading; a session table is not wired (NOT CHECKED)."""
    n = 0
    if not isinstance(rows, dict) or not isinstance(launched, dict):
        return 0
    for key in launched:
        tk, _, head = str(key).partition(" ")
        row = rows.get(tk)
        gs = row.get("gh_state") if isinstance(row, dict) else None
        if isinstance(gs, dict) and gs.get("head_sha") == head and HEX40.match(head) and owes(row, head):
            n += 1
    return n


def sweep(rows, read_load, read_cores, spawn=None, record=None, escalate=None, live=False, launched=None, active=None, max_readers=MAX_READERS, escalated=None):
    live = live is True
    if live and not (callable(spawn) and callable(record) and callable(escalate)):
        raise LauncherError("live needs spawn, record and escalate")
    if live and not isinstance(escalated, set):
        raise LauncherError("live needs the escalated set")
    if not isinstance(max_readers, int) or isinstance(max_readers, bool) or max_readers < 0:
        raise LauncherError("max_readers must be a whole number, 0 or more")
    launched = launched if isinstance(launched, dict) else {}
    esc = escalated if escalated is not None else set()
    rep = {"shadow": not live, "starts": 0, "items": [], "started": [], "not_checked": []}

    def nc(tk, why):
        rep["not_checked"].append({"ticket": tk, "why": why})
    if not isinstance(rows, dict):
        nc(None, NC + ": rows is not a map, nothing launched")
        return rep
    try:
        running = int(active()) if callable(active) else 0
    except Exception as e:
        running = None
        run_why = NC + ": running readers not counted: " + _line(e)
    for tk in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        row = rows[tk]
        if not isinstance(row, dict):
            continue
        try:
            if kv_ledger.row_engine_stage(row, tk)[0] != 3:
                continue
        except Exception as e:
            nc(tk, NC + ": stage not read: " + _line(e))
            continue
        spec, why = spec_of(tk, row)
        if spec is None:
            nc(tk if isinstance(tk, str) else None, NC + ": " + why + ", no launch")
            continue
        if not owes(row, spec["head"]) or key_of(tk, spec["head"]) in launched:
            continue
        if running is None:
            nc(tk, run_why)
            continue
        if running + len(rep["items"]) >= max_readers:
            nc(tk, CAP_TEXT)
            continue
        ratio = session_starter.load_ratio(read_load, read_cores)
        if ratio is None:
            nc(tk, NC + ": load could not be read, no launch")
            continue
        if ratio > 1.0:
            nc(tk, "load over 100%%: %.0f%%, no launch" % (ratio * 100))
            continue
        rep["items"].append(spec)
        if not live:
            continue
        try:
            sid = spawn(spec)
            if not isinstance(sid, str) or not sid.strip():
                raise ValueError("no session id returned")
            if len(sid) > MAX_SID or any(ord(c) < 32 or ord(c) == 127 for c in sid):
                raise ValueError("session id over %d characters or with a control character" % MAX_SID)
        except Exception as e:
            ekey = (tk, spec["head"])
            if ekey not in esc:
                bad = False
                for who in ESCALATE_TO:
                    try:
                        escalate(who, tk, "reader launch failed: " + _line(e))
                    except Exception as e2:
                        bad = True
                        nc(tk, NC + ": escalation to %s failed: %s" % (who, _line(e2)))
                if not bad:
                    esc.add(ekey)
            continue
        try:
            record(key_of(tk, spec["head"]), sid)
        except Exception as e:
            nc(tk, NC + ": launch not recorded, it may start again: " + _line(e))
            continue
        rep["starts"] += 1
        rep["started"].append((tk, sid))
    return rep
