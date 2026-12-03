"""G11 row NEW-N11a: every sweep rung flag becomes one message per recipient. PURE: no clock, no KV, no outbox, no sender, no GitHub; it sends nothing (the sender wiring is row NEW-N11b).
messages(rep, rows, data) -> (messages, not_checked lines).
rep = the report of sweep_runner.run; rows = {ticket: KV row} (the row's owner gets the job rungs); data = {ticket: the intake_check gather data {"flags": [...]}}.
message = {flag, ticket, to, reason, deadline, key, once}; the text a person reads is notifier._text(ticket, reason, deadline). The recipients of an escalate rung are the names in sweep.json, never named here.
A rung with a fail action and no entry in FLAGS is NOT CHECKED, and a test fails when sweep.json and FLAGS differ. A fact not read gives no message."""
import re

DEADLINE = "before the next sweep"
MAX = 300
INTAKE = "intake"
_CTRL = re.compile(r"[\x00-\x20\x7f-\x9f]+")


def flag_id(stage, hour):
    """The key of a rung as in sweep.json: stage:hour, or stage:from<N>/every<M> for a repeating rung."""
    if isinstance(hour, dict):
        return "%s:from%s/every%s" % (stage, hour.get("from"), hour.get("every"))
    return "%s:%s" % (stage, hour)


# id -> (who, reason with {h} = the real hour, key). who: "owner" (a job rung), "escalate" (the rung's list), "intake" (one message per distinct intake flag).
FLAGS = {
    flag_id(0, {"every": 1, "from": 0}): (INTAKE, None, None),
    flag_id(1, {"every": 1, "from": 0}): (INTAKE, None, None),
    flag_id(2, 1): ("owner", "sweep flag branch: Build hour 1, the ticket has no branch", "sweep-branch"),
    flag_id(2, 5): ("escalate", "sweep flag BUILD_STOPPED: Build hour 5, no movement, the ticket is red", "sweep-build-stopped"),
    flag_id(3, 2): ("escalate", "sweep flag QA hour 2: a blocking check has no result", "sweep-qa-2"),
    flag_id(3, 3): ("escalate", "sweep flag QA_TIMEOUT: QA hour 3, a blocking check has no result", "sweep-qa-timeout"),
    flag_id(4, 2): ("escalate", "sweep flag Ready to Merge hour 2: still in the stage", "sweep-rtm-2"),
    flag_id(4, 4): ("escalate", "sweep flag Ready to Merge hour 4: still in the stage", "sweep-rtm-4"),
    flag_id(4, 6): ("escalate", "sweep flag Ready to Merge hour 6: still in the stage", "sweep-rtm-6"),
    flag_id("4R", 2): ("escalate", "sweep flag Rework hour 2: still in the stage", "sweep-rework-2"),
    flag_id("4R", 4): ("escalate", "sweep flag Rework hour 4: still in the stage", "sweep-rework-4"),
    flag_id(5, 0): ("escalate", "sweep flag Merged hour 0: the done check did not pass", "sweep-merged-0"),
    flag_id(5, {"every": 1, "from": 1}): ("escalate", "sweep flag Merged hour {h}: not in a cut yet", "sweep-merged-cut"),
}
INTAKE_FLAGS = ("a", "b", "c")


def _nc(why):
    return "NOT CHECKED: sweep flags: %s" % why


def _clean(x):
    return _CTRL.sub(" ", str(x)).strip()[:MAX].strip()


def _msg(fid, ticket, to, reason, key, once):
    return {"flag": fid, "ticket": ticket, "to": to, "reason": reason, "deadline": DEADLINE, "key": key, "once": once}


def _item(item, rows, data, out, nc):
    if not isinstance(item, dict):
        nc.append(_nc("an item is not a dict"))
        return
    if item.get("result") != "fail":
        return
    rung = item.get("rung")
    fail = rung.get("action") if isinstance(rung, dict) else None
    fail = fail.get("fail") if isinstance(fail, dict) else None
    if not isinstance(fail, dict) or "stage" not in rung or "hour" not in rung:
        nc.append(_nc("a failed item has no rung with a fail action"))
        return
    ticket = _clean(item.get("ticket"))
    if not ticket or item.get("ticket") is None:
        nc.append(_nc("a failed item has no ticket"))
        return
    fid = flag_id(rung["stage"], rung["hour"])
    entry = FLAGS.get(fid)
    if entry is None:
        nc.append(_nc("%s rung %s has a fail action and no entry in FLAGS" % (ticket, fid)))
        return
    who, reason, key = entry
    row = rows.get(item.get("ticket"))
    row = row if isinstance(row, dict) else rows.get(ticket)
    owner = row.get("owner") if isinstance(row, dict) else None
    owner = _clean(owner) if isinstance(owner, str) and owner.strip() else None
    once = fail.get("once") is True
    if who == INTAKE:
        d = data.get(item.get("ticket"))
        d = d if isinstance(d, dict) else data.get(ticket)
        flags = d.get("flags") if isinstance(d, dict) else None
        if not isinstance(flags, list):
            nc.append(_nc("%s intake item failed and its gathered flags are not a list" % ticket))
            return
        seen = set()
        for f in flags:
            letter = f.get("flag") if isinstance(f, dict) else None
            why = f.get("why") if isinstance(f, dict) else None
            if letter not in INTAKE_FLAGS or not isinstance(why, str) or not _clean(why):
                nc.append(_nc("%s an intake flag has no letter a, b or c or no text why" % ticket))
                continue
            if letter in seen:
                continue
            seen.add(letter)
            out.append(_msg("%s:%s" % (fid, letter), ticket, owner, "sweep flag intake (%s) at stage %s: %s" % (letter, _clean(item.get("stage")), _clean(why)), "sweep-intake-" + letter, once))
        return
    text = reason.replace("{h}", _clean(item.get("hour")))
    if who == "owner":
        out.append(_msg(fid, ticket, owner, text, key, once))
        return
    names = fail.get("escalate")
    if not isinstance(names, list):
        nc.append(_nc("%s rung %s has no escalate list" % (ticket, fid)))
        return
    for name in (n.strip() for n in names if isinstance(n, str) and n.strip()):
        out.append(_msg(fid, ticket, name, text, key, once))


def messages(rep, rows, data):
    """-> (messages, not_checked). Never a traceback on a bad shape; KeyboardInterrupt propagates."""
    if not isinstance(rep, dict) or not isinstance(rep.get("items"), list) or not isinstance(rows, dict) or not isinstance(data, dict):
        return [], [_nc("rep, rows or data is not the expected shape")]
    out, nc = [], []
    for item in rep["items"]:
        try:
            _item(item, rows, data, out, nc)
        except Exception as e:
            nc.append(_nc("an item could not be read (%s)" % type(e).__name__))
    return out, nc


# N11c: the red marker orders (PURE: no clock, no file, no KV; the tool queues them).
RED_EVENT = "BUILD_STOPPED"
BUILD_STAGE = 2
MAX_TS = 4102444800      # 2100-01-01: a larger clock ts is not read
_DIGITS = re.compile(r"[0-9]+")


def _ncm(why):
    return "NOT CHECKED: %s" % why


def _clock(sweep, t):
    """The latest ts of the stage clock events (the ts hour_of used), or None."""
    names = sweep["clocks"].get(str(t.get("stage"))) or []
    ts = [e["ts"] for e in t.get("events") or [] if isinstance(e, dict) and e.get("event") in names and isinstance(e.get("ts"), int)]
    return max(ts) if ts else None


def _red_items(rep, tickets, sweep, out, nc):
    for item in rep["items"]:
        try:
            if not isinstance(item, dict):
                nc.append(_ncm("a sweep item is not an object (marker orders)"))
                continue
            rung = item.get("rung")
            fail = (rung.get("action") or {}).get("fail") if isinstance(rung, dict) and isinstance(rung.get("action"), dict) else None
            if item.get("result") != "fail" or rung.get("stage") != BUILD_STAGE or not isinstance(fail, dict) or fail.get("event") != RED_EVENT:
                continue
            tid = item.get("ticket")
            if not isinstance(tid, str) or not _DIGITS.fullmatch(tid) or not tid.isascii():
                nc.append(_ncm("ticket %s: not a ticket number (no marker order)" % _clean(tid)))
                continue
            t = tickets.get(tid)
            ts = _clock(sweep, t) if isinstance(t, dict) else None
            if ts is None:
                nc.append(_ncm("ticket %s: no stage clock for the marker order" % tid))
            elif isinstance(ts, bool) or not 0 <= ts <= MAX_TS:
                nc.append(_ncm("ticket %s: the stage clock ts is out of range (no marker order)" % tid))
            else:
                out.append({"ticket": tid, "value": "red", "seq": ts})
        except Exception as e:
            nc.append(_ncm("a sweep item could not be read for the marker order (%s)" % type(e).__name__))


def _last_markers(outbox_rows, nc):
    """{ticket: (id, value)} of the newest marker order per ticket."""
    import json
    last = {}
    for r in outbox_rows:
        try:
            if not isinstance(r, dict) or isinstance(r.get("id"), bool) or not isinstance(r.get("id"), int):
                nc.append(_ncm("an outbox row is not an object with a whole id (marker orders)"))
                continue
            if r.get("kind", "BOARD_SET") != "BOARD_SET":
                continue
            p = r.get("payload")
            p = json.loads(p) if isinstance(p, (str, bytes)) else p
            if not isinstance(p, dict):
                nc.append(_ncm("outbox row %s: the order is not an object (marker orders)" % r["id"]))
                continue
            if p.get("field") != "marker" or p.get("value") not in ("red", "clear"):
                continue
            tid = str(r.get("ticket"))
            if tid not in last or r["id"] > last[tid][0]:
                last[tid] = (r["id"], p["value"])
        except ValueError:
            nc.append(_ncm("outbox row %s: the order is not JSON (marker orders)" % r.get("id")))
    return last


def marker_orders(rep, tickets, outbox_rows, sweep=None):
    """PURE. -> (orders, not_checked). orders = [{ticket, value, seq}]: ONE red per failed Build BUILD_STOPPED rung (seq = the latest stage clock ts) and ONE clear per ticket whose newest marker order in outbox_rows
    ({id, ticket, payload, kind?}) is red and whose stage is no longer 2 (seq = that row's id). Any other rung, a pass, a not checked, a missing clock or a bad value: no order. KeyboardInterrupt and SystemExit propagate."""
    if not isinstance(rep, dict) or not isinstance(rep.get("items"), list) or not isinstance(tickets, dict) or not isinstance(outbox_rows, list):
        return [], [_ncm("marker orders: rep, tickets or outbox rows are not the expected shape")]
    if sweep is None:
        from . import sweep_runner
        sweep = sweep_runner.load()
    out, nc = [], []
    _red_items(rep, tickets, sweep, out, nc)
    for tid, (rid, value) in sorted(_last_markers(outbox_rows, nc).items()):
        t = tickets.get(tid)
        if value == "red" and isinstance(t, dict) and t.get("stage") != BUILD_STAGE and _DIGITS.fullmatch(tid):
            out.append({"ticket": tid, "value": "clear", "seq": rid})
    return out, nc
