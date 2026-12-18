#!/usr/bin/env python3
"""G11 row 1888: the merge failed tick. FILE (--events) is a json list of collector events; every MERGE_FAILED event (key `name`, `type` also read) of a row at engine stage 4 (not rework) moves the KV row 4 -> 4R (rule T20)
and opens the rework job on the row, in ONE guarded write (KVLedger.move with fields: stage, sub_state rework and rework_job {head, lead, opened_at, closed_at: null}). The lead of the job is the row's `builder`;
that field is the only way the lead hears of the job (tools/rework_tick.py --kv reads it). The job and its checks (ticket, full-sha head, pr a number, one job per ticket and head) are rework_feed.feed_merge_failed's.

  python3 tools/merge_failed_tick.py --kv --events FILE [--apply]     (no --apply: dry, prints `would move <ticket> 4 -> 4R`, writes nothing)

Same event twice: the row is 4R after the first, the second finds it and writes 0. A move that writes no new rework_job (no builder, an open job kept) sets merge_failed_seen {at}; an event not after `at` moves nothing. An event whose pr is not the row's, or whose head is not gh_state.head_sha of the row's pr, is NOT CHECKED (plan and write time). A row at another stage is listed (`outside stage 4`, exit 0). A ticket-less event, no full-sha head, a pr that is not a number, a ticket with no KV row,
an unreadable rework_job: `NOT CHECKED: ...`, no move, exit 2. Row 2191 AP3: the row's owner must equal its builder; a row with no owner or no builder field is NOT CHECKED and is not moved (rc 2). A job that is already open on the row is kept (the move happens, no second record).
Exit: 0 done or nothing to do, 1 a write was refused or lost its compare-and-set (the row is unchanged, the next run takes it again), 2 anything NOT CHECKED or the KV not reachable (2 wins over 1).
No halving: this tool does not import merge_driver. The KV is opened with kv_ledger.cli_open('merge-failed-tick') (tower python); no KV = one line, exit 2, no fallback. Never calls GitHub.
Row 2389, only with --orders (merge_failed_run passes it): every MERGE_FAILED event whose ticket has a KV row with the same pr and the row's current head also gets ONE order (a say.sh-style line naming the row, the PR, the failing check and the head sha8) to the row's owner and to jarvis, once per ticket, pr, head and recipient
(kept in merge-failed-orders-seen.json beside the events file, never in the ledger). The orders write nothing to the KV and move nothing; the 4 -> 4R move above is as it was. Dry: `WOULD SEND to <lead>: <text>`. --apply: the sender is handed in, else builder_order:tower_sender
(or --order-sender MODULE:FUNC); a failed send is one `NOT CHECKED: merge-failed order not sent ...` line, exit 2, and is tried again at the next run. A row with no usable owner name, or an unreadable seen file (then nothing is sent), is NOT CHECKED.
LIMIT: not run against the live KV, whether the tower guard accepts the rework_job field, the real name of the Mergify queue check, and the live sender are NOT CHECKED."""
import argparse
import importlib
import json
import os
import re
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import held_row, kv_ledger, rework_feed  # noqa: E402
import kv_write_open  # noqa: E402
from bifrost.back_move import _one_line  # noqa: E402
import feed_events  # noqa: E402
import rework_tick  # noqa: E402
import exit_tick  # noqa: E402

NAME = "merge-failed-tick"
LEAD = "lead"      # stands in for the lead while an event is only checked, so a missing builder is told apart from a bad event


def _iso(now):
    return datetime.fromtimestamp(now, timezone.utc).isoformat()


def _when(v):
    """epoch seconds of a number or an ISO text, None when it is neither (then the time rule does not apply)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def _ev_time(ev):
    """The collector's `time` (ISO text with +04:00, collector.dubai); None when absent or unreadable."""
    return _when(ev.get("time")) if isinstance(ev, dict) else None


_HEX40 = re.compile(r"^[0-9a-f]{40}\Z")


def _recorded_head(row):
    """The row's head: gh_state.head_sha, only when str(gh_state.pr) equals str(row pr) and it is 40 lowercase hex. None = NOT CHECKED, never a fallback to another field."""
    g = row.get("gh_state") if isinstance(row, dict) else None
    if not isinstance(g, dict) or row.get("pr") is None or g.get("pr") is None or str(g["pr"]) != str(row["pr"]):
        return None
    h = g.get("head_sha")
    return h if isinstance(h, str) and _HEX40.match(h) else None


def _refuse_pr(row, pr):
    """PURE. Why an event of `pr` is not the row's, or None: compared as text, either one absent = refused."""
    if pr is None or row.get("pr") is None:
        return "the event pr or the row pr is missing, no move"
    if str(pr) != str(row["pr"]):
        return "the event is of pr %s, the row holds pr %s, no move" % (pr, row["pr"])
    return None


def _refuse(row, pr, head):
    """PURE. Why an event of `pr` and `head` is not the row's, or None when it is; the head must equal the recorded head exactly."""
    no = _refuse_pr(row, pr)
    if no:
        return no
    rec = _recorded_head(row)
    if rec is None:
        return "the row has no recorded head for its pr (gh_state), no move"
    if head != rec:
        return "the event head %s is not the row's head %s, no move" % (head[:8], rec[:8])
    return None


def _refuse_gate(row, ev):
    """PURE (row 2191 AP3). Why an event may not move the row, or None: the event has no readable time; the row is held or stopped (or its hold cannot be read); its owner is not a name, is missing, or is not the row's builder (builder missing = NOT CHECKED); the run_id is not one line of text or a whole number (it goes into the guard's reason)."""
    if _ev_time(ev) is None:
        return "the event time is missing or unreadable, no move"
    state, why = held_row.reading(row)
    if state != "free":
        return "the row is %s (%s), no move" % ("held or stopped" if state == "held" else "not readable for a hold", why)
    own, bld = row.get("owner"), kv_ledger.field_of(row, "builder")
    if own is not None and not isinstance(own, str):
        return "the row owner is not a name, no move"
    if not (isinstance(own, str) and own.strip()) or not (isinstance(bld, str) and bld.strip()):
        return "the row has no owner or no builder field, owner==builder NOT CHECKED, no move"
    if own != bld:
        return "the row owner %s is not its builder %s, no move" % (own[:40], bld[:40])
    rid = ev.get("run_id")
    if isinstance(rid, bool) or not (isinstance(rid, int) or (isinstance(rid, str) and rid.strip() and _one_line(rid))):
        return "the event run_id is not a whole number or one line of text, no move"
    return None


def _seen_says(row, evt):
    """PURE. What the row's merge_failed_seen says about an event at time `evt`: (why, not_checked). Only a row that holds the field is checked; an event not after `at` is already handled."""
    if "merge_failed_seen" not in row:
        return None, False
    s = row["merge_failed_seen"]
    at = _when(s.get("at")) if isinstance(s, dict) else None
    if at is None or evt is None:
        return "merge_failed_seen or the event time is missing or unreadable, no move", True
    if evt <= at:
        return "event not after merge_failed_seen, no move", False
    return None, False


def judge(rj, head, evt):
    """PURE. What the row's rework_job says about an event of `head` at time `evt`: (why, keep_job, not_checked). The open/closed rule is rework_tick.job_state (closed_at None, absent or "" = open).
    Same head closed = already handled, no move; same head open = move and keep the job. Another head: the event time or the job's opened_at missing or unreadable = NOT CHECKED, no move; an event before opened_at = no move;
    else move (a new job when the old one is closed, the open one kept)."""
    if not isinstance(rj, dict):
        return None, False, False
    state, bad = rework_tick.job_state(rj, "")
    if bad:
        return "the rework_job cannot be read, no move", False, True
    open_ = state == "open"
    if rj.get("head") == head:
        return (None, True, False) if open_ else ("closed rework job for head %s, no move" % head, False, False)
    opened = _when(rj.get("opened_at"))
    if evt is None or opened is None:
        return "the event time or the rework job opened_at is missing or unreadable, no move", False, True
    if evt < opened:
        return "event older than the rework job, no move", False, False
    return None, open_, False


def plan(rows, events, now):
    """PURE. rows = {ticket: KV row dict}, events = collector events in order. Nothing is written, `rows` is not changed (events of a ticket chain on a working copy).
    -> {moves: [{ticket, run_id, head, lead, job}], outside: [text], already: int, ignored: int, not_checked: [text]}; job is the rework_job record or None (no builder, or a job already open)."""
    out = dict(moves=[], outside=[], already=0, ignored=0, not_checked=[])
    work = {str(t): r for t, r in rows.items()}
    for ev in sorted(events, key=lambda e: (_ev_time(e) is None, _ev_time(e) or 0)):      # oldest first, stable; no time = after the timed ones, file order
        if not isinstance(ev, dict) or "MERGE_FAILED" not in (ev.get("type"), ev.get("name")):
            out["ignored"] += 1
            continue
        chk = rework_feed.feed_merge_failed([ev], lambda t: LEAD)
        if not chk["jobs"]:      # no ticket, no full-sha head or a pr that is not a number: no move
            out["not_checked"] += ["NOT CHECKED: %s%s" % ("ticket %s: " % x["ticket"] if x["ticket"] else "", x["why"]) for x in chk["not_checked"]]
            continue
        t = chk["jobs"][0]["ticket"]
        row = work.get(t)
        if row is None:
            out["not_checked"].append("NOT CHECKED: ticket %s: MERGE_FAILED has no KV row" % t)
            continue
        try:
            state = feed_events._state_of(row, t)
            opened, bad = rework_tick.open_jobs_kv({t: row})
            if t in bad:
                out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, bad[t]))
                continue
            p = kv_ledger.plan_move(row, t, "4R") if state == "4" else None
        except kv_ledger.NotChecked as x:
            out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, x))
            continue
        if state == "4R":
            out["already"] += 1
            continue
        if state != "4":
            out["outside"].append("outside stage 4: ticket %s is at stage %s, MERGE_FAILED moves nothing" % (t, state))
            continue
        hd = chk["jobs"][0]["head"]
        no = _refuse_gate(row, ev)      # row 2191 AP3: event time, hold, stopped, owner type and run_id are checked before any move
        if no:
            out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, no))
            continue
        no = _refuse_pr(row, ev.get("pr"))
        if no:
            out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, no))
            continue
        why, nc = _seen_says(row, _ev_time(ev))
        if nc:
            out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, why))
            continue
        if why:
            out["outside"].append("already handled: ticket %s: %s" % (t, why))
            continue
        why, keep, nc = judge(row.get("rework_job"), hd, _ev_time(ev))
        if nc:
            out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, why))
            continue
        if why:
            out["outside"].append("already handled: ticket %s: %s" % (t, why) if why.startswith("closed") else "ticket %s: %s" % (t, why))
            continue
        no = _refuse(row, ev.get("pr"), hd)
        if no:
            out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, no))
            continue
        builder = kv_ledger.field_of(row, "builder")
        rep = rework_feed.feed_merge_failed([ev], lambda x: builder, open_jobs=opened)
        job = None
        if rep["jobs"] and not keep:
            job = {"head": rep["jobs"][0]["head"], "lead": rep["jobs"][0]["lead"], "opened_at": _iso(now), "closed_at": None}
        out["not_checked"] += ["NOT CHECKED: ticket %s: %s" % (x["ticket"], x["why"]) for x in rep["not_checked"]]
        seen = None if job else {"at": _iso(now)}      # a move that writes no new rework_job remembers the event it handled
        work[t] = dict(p["new"], **({"rework_job": job} if job else {"merge_failed_seen": seen}))
        out["moves"].append(dict(ticket=t, run_id=ev.get("run_id"), time=_ev_time(ev), head=chk["jobs"][0]["head"], pr=ev.get("pr"), seen=seen, lead=job["lead"] if job else None, job=job))
    return out


SEEN = "merge-failed-orders-seen.json"      # row 2389: beside the events file; {ticket|pr|head|lead: sent-at}
RECIPIENT = "jarvis"
ORDER_MAX = 900      # the tower send cuts at 900 characters


def _lead_name(v):
    """The row owner as one lead name (no space, no control character, not empty), else None: never trimmed, never guessed."""
    return v if isinstance(v, str) and v and v == v.strip() and v.isprintable() and not any(c.isspace() for c in v) else None


def order_text(ticket, pr, check, head, run_id):
    """The one line of a fix order: names the row, the PR, the failing check and the head sha8."""
    chk = " ".join(str(check or "a required check").split())[:120]
    return ("Jarvis (merge failed): row %s PR %s was dequeued by Mergify, check '%s' failed on head %s (run %s). Fix it on the same branch, push, and tell Jarvis the new head."
            % (ticket, pr, chk, head[:8], run_id))[:ORDER_MAX]


def _digits(v):
    """True for an int (not bool) or a str of ASCII digits only."""
    return (type(v) is int and v >= 0) or (type(v) is str and v.isascii() and v.isdigit())


ORDER_MAX_AGE = 24 * 3600      # an event older than a day gets no order (the events file keeps 500 old ones)


def plan_orders(rows, events, now):
    """PURE (row 2389). -> {orders: [{key, to, text, ticket}], not_checked: [text]}: one order per MERGE_FAILED event of the last day whose ticket has a row still at stage 4 or 4R, not held or stopped, with the same pr and the row's CURRENT head (an event of an older head is not ordered),
    to the row's owner and to jarvis. A row whose owner is not one lead name is NOT CHECKED (no order to it). Nothing is read or written; the same event twice is one order (the key)."""
    out = dict(orders=[], not_checked=[])
    keys = set()
    for ev in events:
        if not isinstance(ev, dict) or "MERGE_FAILED" not in (ev.get("type"), ev.get("name")):
            continue
        chk = rework_feed.feed_merge_failed([ev], lambda t: LEAD)
        if not chk["jobs"]:
            continue      # the tick's own plan already says why (no ticket, no full head, pr not a number)
        t, head = chk["jobs"][0]["ticket"], chk["jobs"][0]["head"]
        row = {str(k): v for k, v in rows.items()}.get(t)
        if not isinstance(row, dict) or _refuse(row, ev.get("pr"), head):
            continue
        evt = _ev_time(ev)
        if evt is None or now - evt > ORDER_MAX_AGE or held_row.reading(row)[0] != "free":
            continue      # no readable time, an old failure, a held or stopped row: no order (the move above says NOT CHECKED for a bad time)
        try:
            if feed_events._state_of(row, t) not in ("4", "4R"):
                continue      # merged, queued for release or earlier: the PR is not waiting on a fix
        except kv_ledger.NotChecked:
            continue
        owner = _lead_name(row.get("owner"))
        if owner is None:
            out["not_checked"].append("NOT CHECKED: ticket %s: merge-failed order not sent, the row has no usable owner name" % t)
            continue
        if not all(_digits(ev.get(k)) for k in ("pr", "run_id")):
            out["not_checked"].append("NOT CHECKED: ticket %s: merge-failed order not sent, the event pr or run_id is not digits only" % t)
            continue      # a line break or other text in these would make a multi-line or false order
        text = order_text(t, ev.get("pr"), ev.get("check"), head, ev.get("run_id"))
        for to in dict.fromkeys((owner, RECIPIENT)):
            key = "%s|%s|%s|%s" % (t, ev.get("pr"), head, to)
            if key not in keys:
                keys.add(key)
                out["orders"].append(dict(key=key, to=to, text=text, ticket=t))
    return out


def _seen(path):
    """-> {key: at}; {} when there is no file; raises ValueError when it is there and not a readable json object (nothing is sent then)."""
    if not os.path.lexists(path):
        return {}
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):      # a FIFO, folder or link is never opened (a FIFO would block the run)
            raise ValueError("not a regular file")
        with open(path) as f:
            v = json.load(f)
    except (OSError, ValueError, RecursionError, MemoryError) as e:
        raise ValueError(str(e)[:80]) from e
    if not isinstance(v, dict):
        raise ValueError("not a json object")
    return v


def _save_seen(path, seen):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(seen, f, sort_keys=True)
    os.replace(tmp, path)


def send_orders(orders, seen_path, sender, apply, now, out):
    """Row 2389: send each order not yet in the seen file; -> list of NOT CHECKED lines. Dry (apply False): print `WOULD SEND`, send nothing, remember nothing. A send counts only when the sender returns exactly True
    (or {"ok": True}); the seen file is saved after each good send, so a crash repeats at most the one in flight."""
    bad = []
    try:
        seen = _seen(seen_path)
    except ValueError as e:
        return ["NOT CHECKED: merge-failed orders not sent: the seen file is not readable (%s)" % e] if orders else []
    for o in orders:
        if o["key"] in seen:
            continue
        if not apply:
            out("WOULD SEND to %s: %s" % (o["to"], o["text"]))
            continue
        try:
            got = sender(o["to"], o["text"], o["key"])
            if not (got is True or (isinstance(got, dict) and got.get("ok") is True and not got.get("error"))):
                raise RuntimeError("the sender did not say it was sent")
        except Exception as e:      # noqa: BLE001  (a failed send is tried again at the next run)
            bad.append("NOT CHECKED: merge-failed order not sent to %s for row %s (%s)" % (o["to"], o["ticket"], str(e)[:100]))
            continue
        seen[o["key"]] = _iso(now)
        try:
            _save_seen(seen_path, seen)
        except OSError as e:
            bad.append("NOT CHECKED: merge-failed orders sent but the seen file cannot be written (%s): they may repeat" % type(e).__name__)
        out("sent merge-failed order to %s for row %s" % (o["to"], o["ticket"]))
    return bad


def run(kvl, events, apply=False, now=None, orders=False):
    """I/O: one read (kvl.rows()), then the plan; with apply=True ONE kvl.move per planned row (stage, sub_state and rework_job in one guarded write). A move that raises is listed and the rest go on.
    -> plan dict plus applied: [ticket], failed: [text]."""
    now = int(time.time()) if now is None else now
    rows = kvl.rows()
    out = plan(rows, events, now)
    out["not_checked"] = kvl.failed_lines() + out["not_checked"]
    ords = plan_orders(rows, events, now) if orders else dict(orders=[], not_checked=[])
    out["orders"], out["not_checked"] = ords["orders"], out["not_checked"] + ords["not_checked"]
    out["applied"], out["failed"] = [], []
    if apply is True:
        stopped = False
        for m in out["moves"]:
            t = m["ticket"]
            if stopped:      # row 2276: the queue was unreachable on an earlier ticket; this one was never tried: NOT CHECKED, never applied
                out["not_checked"].append("NOT CHECKED: ticket %s not tried: the queue stopped the run, nothing written" % t)
                continue
            try:
                got = kvl.get(t)       # decide at write time, from this read and not from the earlier rows()
                seen = rows.get(t) if t in rows else rows.get(str(t))
                fresh = got[0] if got else None
                if (not isinstance(fresh, dict) or feed_events._state_of(fresh, t) != "4" or fresh.get("rework_job") != seen.get("rework_job")
                        or (fresh.get("stage"), fresh.get("sub_state")) != (seen.get("stage"), seen.get("sub_state"))):
                    out["not_checked"].append("NOT CHECKED: ticket %s: row changed since the read, nothing written" % t)
                    continue
                fb, sb = kv_ledger.field_of(fresh, "builder"), kv_ledger.field_of(seen, "builder")
                if fb != sb:
                    out["not_checked"].append("NOT CHECKED: ticket %s: builder changed since the read, nothing written" % t)
                    continue
                if any(kv_ledger.field_of(fresh, f) != kv_ledger.field_of(seen, f) for f in ("pr", "gh_state")):
                    out["not_checked"].append("NOT CHECKED: ticket %s: pr changed since the read, nothing written" % t)
                    continue
                no = _refuse(fresh, m.get("pr"), m["head"])
                if no:
                    out["not_checked"].append("NOT CHECKED: ticket %s: %s, nothing written" % (t, no))
                    continue
                if fresh.get("merge_failed_seen") != seen.get("merge_failed_seen"):
                    out["not_checked"].append("NOT CHECKED: ticket %s: merge_failed_seen changed since the read, nothing written" % t)
                    continue
                job = dict(m["job"], lead=fb) if m["job"] and fb else None      # the lead is the FRESH row's builder
                rj = fresh.get("rework_job")
                why, keep, nc = judge(rj, m["head"], m.get("time"))
                if nc:
                    out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, why))
                    continue
                if why:
                    out["outside"].append("already handled: ticket %s: %s" % (t, why) if why.startswith("closed") else "ticket %s: %s" % (t, why))
                    continue
                if keep:
                    job = None
                    out["outside"].append("ticket %s: an open rework_job is on the row, kept, no new job" % t)
                m["job"], m["lead"] = job, job["lead"] if job else None
                fields = {"rework_job": job} if job else {"merge_failed_seen": {"at": _iso(now)}}
                res = kvl.move(t, "4R", "merge-failed-tick", "MERGE_FAILED run %s" % m["run_id"], apply=True, fields=fields, if_rev=got[1])
                if res.get("applied") is True:
                    out["applied"].append(t)
                else:
                    out["not_checked"].append("NOT CHECKED: ticket %s: move returned not applied, 0 writes" % t)
            except kv_ledger.QueueUnreachable:      # row 2276: the queue is down for every ticket: one line, the run stops, nothing falls back to a direct write
                out["not_checked"].append(kv_ledger.QUEUE_UNREACHABLE)
                stopped = True
            except kv_ledger.NotChecked as e:
                out["not_checked"].append("NOT CHECKED: ticket %s: row changed since the read, nothing written (%s)" % (t, str(e)[:100]))
            except Exception as e:      # noqa: BLE001  (a refused or lost write leaves the row as it was; the next run takes it again)
                out["failed"].append("write of ticket %s failed: %s: %s" % (t, type(e).__name__, str(e)[:100]))
    return out


def main(argv=None, opener=None, out=print, clock=time.time, sender=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--events")
    ap.add_argument("--apply", action="store_true", help="write the moves and send the orders (default: dry)")
    ap.add_argument("--orders", action="store_true", help="also send the fix orders (row 2389); without it the tick is as it was")
    ap.add_argument("--order-sender", help="MODULE:FUNC of the order sender (default builder_order:tower_sender); only loaded with --apply")
    a = ap.parse_args(argv)
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    try:
        if not a.events:
            raise KeyError("--events not given")
        events = exit_tick._load(a.events)
        if not isinstance(events, list):
            raise ValueError("not a list of events")
    except KeyError:
        out("NOT CHECKED: --events not given (the tool never polls GitHub)")
        return 2
    except (OSError, ValueError):
        out("NOT CHECKED: the events file could not be read")
        return 2
    if a.orders and a.apply and sender is None:
        try:
            mod, _, fn = (a.order_sender or "builder_order:tower_sender").partition(":")
            sender = getattr(importlib.import_module(mod), fn)
        except (ImportError, AttributeError, ValueError):
            sender = None      # said once below, only when there is an order to send
    kvl = (opener or (kv_write_open.open_for_write if a.apply else kv_ledger.cli_open))(NAME)      # row 2361: --apply moves stages: the Dum-E stage_sender
    if kvl is None:
        return 2
    try:
        res = run(kvl, events, a.apply, int(clock()), a.orders)
    except kv_ledger.NotChecked as x:
        out(str(x))
        return 2
    finally:
        kvl.close()
    seen_path = os.path.join(os.path.dirname(os.path.abspath(a.events)), SEEN)
    if not a.orders:
        pass
    elif a.apply and sender is None:
        if res["orders"]:
            res["not_checked"].append("NOT CHECKED: merge-failed orders not sent: the order sender could not be loaded")
    else:
        res["not_checked"] += send_orders(res["orders"], seen_path, sender, a.apply, int(clock()), out)
    out("merge failed tick moves=%d applied=%d already=%d outside=%d ignored=%d failed=%d not_checked=%d moved=%d %s" % (
        len(res["moves"]), len(res["applied"]), res["already"], len(res["outside"]), res["ignored"], len(res["failed"]), len(res["not_checked"]), len(res["applied"]), "applied" if a.apply else "dry-run"))
    for x in res["not_checked"] + res["outside"] + res["failed"]:
        out(x)
    for m in res["moves"]:
        job = "job to %s, head %s" % (m["lead"], m["head"][:8]) if m["job"] else "no job record"
        if a.apply:
            out("%s ticket %s 4 -> 4R (%s)" % ("moved" if m["ticket"] in res["applied"] else "NOT moved", m["ticket"], job))
        else:
            out("would move %s 4 -> 4R (%s)" % (m["ticket"], job))
    return 2 if res["not_checked"] else 1 if res["failed"] else 0


if __name__ == "__main__":
    import os  # noqa: E402
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("merge_failed_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
