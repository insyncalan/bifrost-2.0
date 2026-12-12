"""P2 (row 1808, plan C5 + goal G11): the sweep runner. Each sweep it walks every ticket that is not on the skip list, once, finds the engine/rules/sweep.json rung for its stage and hour, and
reports the rung's gather, act and verify. An hour with no rung is logged "waiting" and nothing else happens. Hours count from the stage clock events in sweep.json (the latest event of the stage's clock list), never from the time of the last commit.
Behaviour lives in sweep.json: no hour or stage constant here. SHADOW first (plan O8): unless live is exactly True nothing is written; the report lists the writes it would make. Pure: no clock (the caller passes now), no GitHub, no ledger read.
A gather that was not read (None), a verdict that was not given, or a ticket with no clock start is NOT CHECKED, listed, never a pass.

tickets: {ticket: {"stage": int|"4R", "events": [{"event": str, "ts": int}], "entered": int|None (stage 0 has no clock event), "closed_by_hand": bool}}
gather(name, ticket) -> data or None (not read); verify(name, ticket, data) -> True|False|None; writer.write(item) is called only when live is True.
held: an optional set of held tickets (empty by default; the controls hold): no rung, listed under "held".
A live run with no writer is refused (DriverError); a write that raises is listed in not_checked and the other writes still happen.
-> {"shadow", "visits": [ticket], "items": [{ticket, stage, hour, rung|None, log, result, would}], "writes": [...], "not_checked": [{ticket, why}]}"""
import json
from pathlib import Path

SWEEP_PATH = Path(__file__).resolve().parent.parent / "rules" / "sweep.json"
HOUR = 3600
class DriverError(RuntimeError):
    pass


MAX_STAMP = 10 ** 11      # the bound of tools/sweep_tick._stamp
NO_DATA = ("none",)          # a gather named "none" needs no data and counts as read


def load(path=None):
    return json.loads(Path(path or SWEEP_PATH).read_text())


def entered_why(ent, now=None):
    """Row 2233. None when `ent` is a whole number of 0 or more (no bool) not after `now`, else why not. The same rule as tools/sweep_tick.entered_why, here so the runner needs no tool."""
    if ent is None:
        return "the row has no entered, no clock"
    if not isinstance(ent, int) or isinstance(ent, bool) or ent < 0 or ent >= MAX_STAMP:
        return "the row's entered is not a whole number of 0 up to the limit, no clock"
    if isinstance(now, int) and not isinstance(now, bool) and ent > now:
        return "the row's entered (%d) is after now (%d), no clock" % (ent, now)
    return None


def hour_of(sweep, t, now):
    """Whole hours since the stage clock started, or None (not checked). The clock is the latest event of the stage's list in sweep.json; a stage whose list is empty counts from t["entered"]."""
    names = sweep["clocks"].get(str(t.get("stage")))
    if names is None:
        return None
    ts = [e["ts"] for e in t.get("events") or [] if isinstance(e, dict) and e.get("event") in names and isinstance(e.get("ts"), int)]
    start = max(ts) if ts else (t.get("entered") if not names else None)
    if not isinstance(start, int) or isinstance(start, bool) or not isinstance(now, int) or now < start:
        return None
    return (now - start) // HOUR


def applies(rung_hour, hour):
    if isinstance(rung_hour, dict):
        return hour >= rung_hour["from"] and (hour - rung_hour["from"]) % rung_hour["every"] == 0
    return rung_hour == hour


def rungs_for(sweep, stage, hour):
    return [r for r in sweep["rungs"] if r["stage"] == stage and applies(r["hour"], hour)]


def run(tickets, now, gather, verify=None, sweep=None, writer=None, live=False, held=(), reason_of=None):
    sweep = sweep if sweep is not None else load()
    live = live is True
    if live and not callable(getattr(writer, "write", None)):
        raise DriverError("live needs a writer with write(item)")      # never a report that says shadow=False and wrote nothing
    rep = {"shadow": not live, "visits": [], "items": [], "writes": [], "not_checked": [], "held": []}
    skip = sweep.get("skip", [])
    if not isinstance(skip, (list, tuple)) or not all(isinstance(k, str) for k in skip):
        raise DriverError("sweep.json skip is not a list of names")      # row 2190: a string would be read as a set of letters
    skip = set(skip)
    for ticket in sorted(tickets):
        t = tickets[ticket]
        if ticket in held:
            rep["held"].append(ticket)                  # a held ticket: no visit, no gather, no write
            continue
        if any(t.get(k) is True for k in skip):
            continue                                    # on the skip list: no rung at any stage
        why = entered_why(t.get("entered"), now)
        if why:
            rep["not_checked"].append({"ticket": ticket, "why": why})      # row 2233: no valid entered = NOT CHECKED, no visit, no gather, no order
            continue
        rep["visits"].append(ticket)
        hour = hour_of(sweep, t, now)
        if hour is None:
            rep["not_checked"].append({"ticket": ticket, "why": "no stage clock start for stage %s" % (t.get("stage"),)})
            continue
        found = rungs_for(sweep, t.get("stage"), hour)
        if not found:
            rep["items"].append({"ticket": ticket, "stage": t.get("stage"), "hour": hour, "rung": None, "log": "waiting", "result": None, "would": []})
            continue
        for r in found:
            data = {} if r["gather"] in NO_DATA else gather(r["gather"], ticket)
            item = {"ticket": ticket, "stage": t.get("stage"), "hour": hour, "rung": r, "log": None, "result": "not checked", "would": []}
            ok = None if data is None else (True if r["verify"] == "always" else (verify(r["verify"], ticket, data) if verify else None))
            if data is None or ok is None:
                kind, name = ("gather", r["gather"]) if data is None else ("verify", r["verify"])
                text = "gather %s was not read" % name if data is None else "no verdict for %s" % name
                if callable(reason_of):      # row 2326: the reason after the old text (the old text stays the prefix); no reason given = said so
                    text += ": " + (reason_of(kind, name, ticket) or "reason not known")
                rep["not_checked"].append({"ticket": ticket, "why": text})
            else:
                item["result"] = "pass" if ok else "fail"
                act = r["action"]
                if r["act"] != "none":
                    item["would"].append({"act": r["act"]})
                if "log" in act:
                    item["would"].append({"log": act["log"]})
                if not ok and "fail" in act:
                    item["would"].append({"fail": act["fail"]})
            rep["items"].append(item)
            for w in item["would"]:
                rep["writes"].append({"ticket": ticket, **w})
    if live:
        for w in rep["writes"]:
            try:
                writer.write(w)
            except Exception as e:                                       # one failed write is listed, the rest are still written
                rep["not_checked"].append({"ticket": w.get("ticket"), "why": "write %s failed: %s" % (sorted(k for k in w if k != "ticket"), e)})
    return rep
