"""G11 C16 (row 1911): the build-session starter. When a ticket enters Build (stage 2) the engine starts a builder session on the owner's box, with no message from a person.
PURE: no process, no file, no network, no clock. Every effect is handed in: read_load() -> 1-minute load, read_cores() -> core count, spawn(spec) -> session id (the transport to the owner's box; the ticket does not define it, so none is built here),
record(ticket, kind, detail) writes one ledger row note (kind 'start', 'status' or 'stop'), escalate(ticket, text) raises the notifier escalation.
events: [{ticket, from, to, owner}]; only an event with to == 2 and from != 2 is a Build entry. DRY by default (live is not True): nothing is spawned or recorded, the items it WOULD start are listed. live needs spawn.
Load gate (RULES 29(b)): load / cores over 1.0 starts 0 sessions; a load or core count that cannot be read (error, not a number, cores under 1) starts 0 and is listed NOT CHECKED.
A failed spawn escalates and records no 'start'; the other tickets are still tried. LIMIT: a real spawn to an owner's box and the live notifier are NOT CHECKED."""
import math

BUILD = 2
NC = "NOT CHECKED"
KINDS = ("start", "status", "stop")


class StarterError(RuntimeError):
    pass


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def load_ratio(read_load, read_cores):
    """-> 1-minute load divided by cores, or None when either cannot be read."""
    try:
        load, cores = read_load(), read_cores()
    except Exception:
        return None
    if not _num(load) or not _num(cores) or cores < 1 or load < 0:
        return None
    return load / cores


def sweep(events, read_load, read_cores, spawn=None, record=None, escalate=None, live=False):
    live = live is True
    if live and not (callable(spawn) and callable(record) and callable(escalate)):
        raise StarterError("live needs spawn, record and escalate")
    rep = {"shadow": not live, "starts": 0, "items": [], "started": [], "not_checked": []}
    seen = set()
    for ev in events:
        if not isinstance(ev, dict) or ev.get("to") != BUILD or ev.get("from") == BUILD:
            continue
        tk, owner = ev.get("ticket"), ev.get("owner")
        if not tk or tk in seen:
            continue
        seen.add(tk)
        if not isinstance(owner, str) or not owner.strip():
            rep["not_checked"].append({"ticket": tk, "why": NC + ": no owner box, no start"})
            continue
        ratio = load_ratio(read_load, read_cores)
        if ratio is None:
            rep["not_checked"].append({"ticket": tk, "why": NC + ": load could not be read, no start"})
            continue
        if ratio > 1.0:
            rep["not_checked"].append({"ticket": tk, "why": "load over 100%%: %.0f%%, no start" % (ratio * 100)})
            continue
        spec = {"ticket": tk, "box": owner, "person_messages": 0}
        rep["items"].append(spec)
        if not live:
            continue
        try:
            sid = spawn(spec)
        except Exception as e:
            escalate(tk, "start failed: %s: %s" % (type(e).__name__, str(e)[:80]))
            continue
        record(tk, "start", {"session": sid, "box": owner})
        rep["starts"] += 1
        rep["started"].append((tk, sid))
    return rep


def status(ticket, session, state, record):
    record(ticket, "status", {"session": session, "state": state})


def stop(ticket, session, record):
    record(ticket, "stop", {"session": session})
