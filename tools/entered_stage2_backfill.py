"""entered_stage2_backfill (row 2309): one-time backfill of `entered` on stage 2 KV rows that have none. DRY by default; apply is Jarvis's word.
SOURCE OF THE TIME: the ENGINE_EVENTS stage event of the row's CURRENT stage, as bifrost.stage_events.read_events returns it (oldest first; ts = the time of the KV write that moved the row in; written by ledger_guard.write -> stage_events.event_of). The LATEST stage event of the row must be a move INTO its current stage (to == 2); its `ts` is the time. No such event, or a ts that is not a whole number above 0 and not after now (the sweep rule, bifrost.sweep_runner.entered_why) = NOT CHECKED with the reason; a time is never guessed, never now, never copied from another row.
A row with a valid `entered` is not listed and never written. Rows not at stage 2 (stage_numbering 2) are ignored.
WRITE PATH: one request per row to the Dum-E queue, op ledger.entered, payload exactly {entered, if_rev}, key tick-entered_backfill-<row>-<rev>, through the injected sender; never ledger.correct, never a direct KV or ledger write. The row is read again just before each send; a row whose revision or entered changed since the plan is NOT CHECKED and skipped. No sender = QueueUnreachable, nothing written.
Exit: 0 when every row is planned or sent; 2 when any row is NOT CHECKED or the queue is unreachable."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import kv_ledger, stage_queue, sweep_runner  # noqa: E402

OP = "ledger.entered"
BY = "entered-backfill"
STAGE = 2


def _time_why(ts, now):
    if isinstance(ts, bool) or not isinstance(ts, int) or ts <= 0:
        return "the event time is not a whole number above 0"
    return sweep_runner.entered_why(ts, now)


def _row_ok(r):
    return isinstance(r, dict) and kv_ledger.numbering_of(r) == 2 and r.get("stage") == STAGE and not isinstance(r.get("stage"), bool)


def plan(rows, events, now, revs=None):
    """PURE. -> one entry per stage 2 row WITHOUT a valid entered, in ticket order: {ticket, stage, sub_state, rev, entered, event, nc}. entered/event are set, or entered is None and nc says why (NOT CHECKED)."""
    out = []
    if not isinstance(rows, dict):
        return [dict(ticket="?", stage=None, sub_state=None, rev=None, entered=None, event=None, nc="rows is not an object")]
    evs = [e for e in (events or []) if isinstance(e, dict)] if isinstance(events, list) else []
    for t in sorted(rows, key=str):
        r = rows[t]
        if not isinstance(r, dict):
            out.append(dict(ticket=str(t), stage=None, sub_state=None, rev=None, entered=None, event=None, nc="row is not a mapping"))
            continue
        if not _row_ok(r) or sweep_runner.entered_why(r.get("entered"), now) is None:
            continue
        e = dict(ticket=str(t), stage=STAGE, sub_state=r.get("sub_state"), rev=(revs or {}).get(t), entered=None, event=None, nc=None)
        mine = [x for x in evs if str(x.get("ticket")) == str(t)]
        if not mine:
            e["nc"] = "no stage event for the row's current stage %d" % STAGE
        elif mine[-1].get("to") != STAGE or isinstance(mine[-1].get("to"), bool):
            e["nc"] = "the latest stage event of the row moved it to %r, not into stage %d" % (mine[-1].get("to"), STAGE)
        else:
            why = _time_why(mine[-1].get("ts"), now)
            if why:
                e["nc"] = "event time %r: %s" % (mine[-1].get("ts"), why)
            else:
                e["entered"], e["event"] = mine[-1]["ts"], "ENGINE_EVENTS.stage.%s source_rev %s" % (t, mine[-1].get("source_rev"))
        out.append(e)
    return out


def lines(p):
    """The dry plan, one line per entry."""
    return [("%s stage %s: entered %d from %s" % (e["ticket"], e["stage"], e["entered"], e["event"])) if e["entered"] is not None
            else "NOT CHECKED: %s stage %s: %s" % (e["ticket"], e["stage"], e["nc"]) for e in p]


def apply(p, ledger, sender=None, now=None):
    """I/O. For each planned entry (entered not None): read the row again, then send ONE ledger.entered request. -> [{ticket, sent, why}] in plan order. No sender: QueueUnreachable before anything is read."""
    send = sender or ledger.stage_sender
    if send is None:
        raise kv_ledger.QueueUnreachable()
    now = ledger.clock() if now is None else now
    res = []
    for e in p:
        if e.get("entered") is None:
            continue
        t, why = e["ticket"], None
        got = ledger.get(t)
        if got is None:
            why = "the row is gone"
        elif not _row_ok(got[0]):
            why = "the row is no longer at stage %d" % STAGE
        elif sweep_runner.entered_why(got[0].get("entered"), now) is None:
            why = "the row has an entered now, left as it is"
        elif e.get("rev") is not None and e["rev"] != got[1]:
            why = "the row changed since the plan (revision %s, now %s)" % (e["rev"], got[1])
        elif _time_why(e["entered"], now):
            why = "the planned time is not valid now"
        if why:
            res.append(dict(ticket=t, sent=False, why="NOT CHECKED: " + why))
            continue
        req = {"op": OP, "row": t, "payload": {"entered": e["entered"], "if_rev": got[1]}, "key": stage_queue.make_key("entered_backfill", t, got[1]), "by": ledger.by,
               "reason": "entered backfill from %s" % e["event"]}
        stage_queue.send(send, req)
        res.append(dict(ticket=t, sent=True, why="sent"))
    return res


def parser():
    ap = argparse.ArgumentParser(description="row 2309: backfill `entered` on stage 2 rows from the row's own stage event. DRY by default: prints one line per row, writes nothing. --apply sends one Dum-E ledger.entered request per planned row; apply is Jarvis's word, after the dry plan.")
    ap.add_argument("--rows-file", help="{ticket: row} from a json file instead of the KV (dry only)")
    ap.add_argument("--events-file", help="stage events (a json list, stage_events.read_events shape) instead of the ENGINE_EVENTS stream (dry only)")
    ap.add_argument("--apply", action="store_true", help="send the planned requests through the Dum-E queue")
    return ap


def live_source(args):
    """-> (rows, revs, events, ledger) of the live KV and ENGINE_EVENTS. NOT CHECKED here: never run against the tower from this repo; the Dum-E sender is tower wiring."""
    from bifrost import stage_events, stage_events_store
    k = kv_ledger.open_live(BY)
    rows = k.rows()
    revs = {t: (k.get(t) or (None, None))[1] for t in rows}
    events, why = stage_events.read_events(stage_events_store.open_reader())
    if events is None:
        raise kv_ledger.NotChecked("NOT CHECKED: the stage event log could not be read (%s)" % why)
    return rows, revs, events, k


def file_source(args):
    rows = json.load(open(args.rows_file))
    events = json.load(open(args.events_file)) if args.events_file else None
    return rows, {}, events, None


def main(argv=None, source=None, out=None, now=None):
    out = out or sys.stdout.write
    args = parser().parse_args(argv)
    emit = lambda s: out(s + "\n")  # noqa: E731
    try:
        rows, revs, events, ledger = (source or (file_source if args.rows_file else live_source))(args)
    except kv_ledger.NotChecked as e:
        emit(str(e)); return 2
    now = now if now is not None else (ledger.clock() if ledger is not None else __import__("time").time().__int__())
    p = plan(rows, events, now, revs)
    emit("%s: %d stage 2 rows without a valid entered" % ("APPLY" if args.apply else "DRY (writes nothing)", len(p)))
    for s in lines(p):
        emit(s)
    nc = sum(1 for e in p if e["entered"] is None)
    if not args.apply:
        emit("planned=%d not_checked=%d" % (len(p) - nc, nc)); return 2 if nc else 0
    if ledger is None:
        emit(kv_ledger.QUEUE_UNREACHABLE); return 2
    try:
        res = apply(p, ledger, now=now)
    except kv_ledger.NotChecked as e:
        emit(str(e)); return 2
    for r in res:
        emit("%s: %s" % (r["ticket"], r["why"]))
    skipped = sum(1 for r in res if not r["sent"])
    emit("sent=%d skipped=%d not_checked=%d" % (len(res) - skipped, skipped, nc))
    return 2 if (nc or skipped) else 0


if __name__ == "__main__":
    sys.exit(main())
