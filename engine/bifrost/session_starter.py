"""G11 C16 (row 1911): the build-session starter. When a ticket enters Build (stage 2) the engine starts a builder session on the owner's box, with no message from a person.
PURE: no process, no file, no network, no clock. Every effect is handed in: read_load() -> 1-minute load, read_cores() -> core count, spawn(spec) -> session id (the transport to the owner's box; the ticket does not define it, so none is built here),
record(ticket, kind, detail) writes one ledger row note (kind 'start', 'status' or 'stop'), escalate(ticket, text) raises the notifier escalation.
events: [{ticket, from, to, owner}]; only an event with to == 2 and from != 2 is a Build entry. DRY by default (live is not True): nothing is spawned or recorded, the items it WOULD start are listed. live needs spawn.
Load gate (RULES 29(b)): load / cores over 1.0 starts 0 sessions; a load or core count that cannot be read (error, not a number, cores under 1) starts 0 and is listed NOT CHECKED.
A failed spawn escalates and records no 'start'; the other tickets are still tried. LIMIT: a real spawn to an owner's box and the live notifier are NOT CHECKED."""
import math

from . import kv_ledger

BUILD = 2
NC = "NOT CHECKED"
MAX_STARTS = 10      # injected defaults: the ticket and the rules give no number
PER_OWNER = 3
CAP_TEXT = "not started: cap"
KINDS = ("start", "status", "stop")


class StarterError(RuntimeError):
    pass


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def load_ratio(read_load, read_cores):
    """-> 1-minute load divided by cores, or None when either cannot be read."""
    try:
        load, cores = read_load(), read_cores()
        if not _num(load) or not _num(cores) or cores < 1 or load < 0:
            return None
        ratio = load / cores
        return ratio if math.isfinite(ratio) else None
    except Exception:       # includes OverflowError, ZeroDivisionError, TypeError, ValueError
        return None


def _entered(ev):
    """True when the event is a Build entry. Rows (prev, row) are read by kv_ledger.row_engine_stage (both KV numberings); a plain int from/to is already an engine stage. Raises NotChecked for a row the helpers cannot read."""
    if "row" in ev:
        to = kv_ledger.row_engine_stage(ev["row"], ev.get("ticket", "?"))[0]
        frm = kv_ledger.row_engine_stage(ev["prev"], ev.get("ticket", "?"))[0] if ev.get("prev") is not None else None
    else:
        to, frm = ev.get("to"), ev.get("from")
    return to == BUILD and frm != BUILD


def _line(e):
    return " ".join(("%s: %s" % (type(e).__name__, str(e)[:80])).split())


def sweep(events, read_load, read_cores, spawn=None, record=None, escalate=None, live=False, has_session=None, max_starts=MAX_STARTS, per_owner=PER_OWNER, escalated=None, day=""):
    """live MUST be given has_session and the escalated set (StarterError otherwise); dry mode needs neither. A plain {from, to} event is a raw compare of the two numbers (they must already be engine stages); only {prev, row} events are read by the engine's own stage helpers.
    has_session(ticket) -> True when a session is already there (skipped); escalated is a set of (ticket, day) kept by the caller: one escalation per ticket per day; max_starts and per_owner cap one sweep."""
    live = live is True
    if live and not (callable(spawn) and callable(record) and callable(escalate)):
        raise StarterError("live needs spawn, record and escalate")
    if live and not callable(has_session):
        raise StarterError("live needs has_session")
    if live and not isinstance(escalated, set):
        raise StarterError("live needs the escalated set")
    for n, v in (("max_starts", max_starts), ("per_owner", per_owner)):
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise StarterError("%s must be a whole number, 0 or more" % n)
    rep = {"shadow": not live, "starts": 0, "items": [], "started": [], "not_checked": []}
    seen, owners = set(), {}
    esc = escalated if escalated is not None else set()

    def nc(tk, why):
        rep["not_checked"].append({"ticket": tk, "why": why})
    if not isinstance(events, list):
        nc(None, NC + ": events is not a list, nothing started")
        return rep
    for ev in events:
        if not isinstance(ev, dict):
            nc(None, NC + ": an event is not a record, skipped")
            continue
        tk, owner = ev.get("ticket"), ev.get("owner")
        try:
            if not _entered(ev):
                continue
        except Exception as e:
            nc(tk, NC + ": stage not read: " + _line(e))
            continue
        if not isinstance(tk, str) or not tk.strip():
            nc(None, NC + ": a Build entry has no ticket id, no start")
            continue
        if tk in seen:
            continue
        seen.add(tk)
        if not isinstance(owner, str) or not owner.strip():
            nc(tk, NC + ": no owner box, no start")
            continue
        if len(rep["items"]) >= max_starts or owners.get(owner, 0) >= per_owner:
            nc(tk, CAP_TEXT)
            continue
        if callable(has_session):
            try:
                if has_session(tk):
                    continue
            except Exception as e:
                nc(tk, NC + ": session check failed: " + _line(e))
                continue
        ratio = load_ratio(read_load, read_cores)
        if ratio is None:
            nc(tk, NC + ": load could not be read, no start")
            continue
        if ratio > 1.0:
            nc(tk, "load over 100%%: %.0f%%, no start" % (ratio * 100))
            continue
        spec = {"ticket": tk, "box": owner, "person_messages": 0}
        rep["items"].append(spec)
        owners[owner] = owners.get(owner, 0) + 1
        if not live:
            continue
        try:
            sid = spawn(spec)
            if not isinstance(sid, str) or not sid.strip():
                raise ValueError("no session id returned")
        except Exception as e:
            if not isinstance(day, str) or not day.strip():
                nc(tk, NC + ": no day, escalation not sent")
            elif (tk, day) not in esc:
                try:
                    escalate(tk, "start failed: " + _line(e))
                    esc.add((tk, day))
                except Exception as e2:
                    nc(tk, NC + ": escalation failed: " + _line(e2))
            continue
        rep["starts"] += 1
        rep["started"].append((tk, sid))
        try:
            record(tk, "start", {"session": sid, "box": owner})
        except Exception as e:
            nc(tk, NC + ": start not recorded on the ledger: " + _line(e))
    return rep


def status(ticket, session, state, record):
    record(ticket, "status", {"session": session, "state": state})


def stop(ticket, session, record):
    record(ticket, "stop", {"session": session})
