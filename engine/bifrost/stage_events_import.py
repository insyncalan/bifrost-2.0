"""stage_events_import: the AP7 runner of row 1879: the one-time import of the feed's movements.jsonl into the engine event log, with a store that is AWAITED (import_lines of stage_events calls a sync append: with the JetStream appenders it reports 'written' and stores nothing).
  python3 stage_events_import.py --movements FILE --swap TS (--dry | --apply) [--window-s 1200]
Which lines go in (ruling 01-12; row 1879 AP7 pairing fix 12-12): every line with t BEFORE the guard swap (TS, epoch seconds: when ledger_guard began to publish) that has NO pair among the log's own events (same rule as below: a move already in the log under a revision key is not imported again), plus the lines from TS to TS + 1200 s that have NO pair among the log's own events (a pair = same row, same to, feed t from 60 s before to 1200 s after the event's ts, imported events not counted): the feed saw them at most 20 minutes after the guard did, so a paired one is already in the log. A later line is not imported.
Steps, one after the other, any failure stops with exit 1 and the reason: (1) the appender must be a coroutine function (a sync one is refused: it would store nothing); (2) the log is read (a read failure = NOT CHECKED, exit 2); (3) --dry reports the counts and writes nothing; (4) --apply writes, reads the log back and checks that every imported key is in it, then runs the SAME lines again and checks 0 written, all duplicate; (5) 'bad' lines (not an object with t, row, from, to, or not JSON) must be 0, else exit 1 before any write; a publish that failed is exit 1.
Exit: 0 done, 1 refused or failed, 2 not checked. LIMIT: tested with a fake JetStream only; the real stream is NOT CHECKED. The swap time is the caller's word (the tower, from the guard patch install)."""
import asyncio
import inspect
import io
import json
import sys

try:
    from . import regfile
    from . import stage_events as se
except ImportError:
    import regfile
    import stage_events as se      # the tower copies the modules flat next to each other

WINDOW_S = 1200


def _paired(ln, own):
    """a feed line and a log event of its own (not imported) are ONE move: same row and same to, and for a line with a from, the feed t from 60 s before to 1200 s after the event's ts (as stage_events.compare). Row 1879 (PM ruling): a first-seen line (from None) pairs with any own event of the same row and to, NO time window: the feed stamped it when it first saw the row, not when the row moved."""
    if ln["from"] is None:
        return any(e["ticket"] == str(ln["row"]) and e["to"] == ln["to"] for e in own)
    return any(e["ticket"] == str(ln["row"]) and e["to"] == ln["to"] and e["ts"] - se.FEED_BEFORE_S <= ln["t"] <= e["ts"] + se.FEED_AFTER_S for e in own)


def select(lines, swap_ts, events, window_s=WINDOW_S):
    """PURE. -> (chosen lines, {'before': n, 'unpaired': n, 'paired': n, 'later': n, 'bad': n}). lines = parsed movements.jsonl objects (or None for a line that was not JSON)."""
    own = [e for e in events if e.get("basis") != se.IMPORT_BASIS]
    chosen, c = [], {"before": 0, "unpaired": 0, "paired": 0, "later": 0, "bad": 0}
    for ln in lines:
        if se.import_event(ln) is None:
            c["bad"] += 1
        elif ln["t"] < swap_ts:
            if _paired(ln, own):      # row 1879 AP7: a line whose move is already in the log under a revision key is not imported again
                c["paired"] += 1
            else:
                c["before"] += 1
                chosen.append(ln)
        elif ln["t"] <= swap_ts + window_s:
            if _paired(ln, own):
                c["paired"] += 1
            else:
                c["unpaired"] += 1
                chosen.append(ln)
        else:
            c["later"] += 1
    return chosen, c


async def run(store, reader, lines, swap_ts, apply=False, window_s=WINDOW_S):
    """-> (exit code, report dict). store.append must be a coroutine function; reader.read_all() -> [(subject, payload)]."""
    rep = {"swap": swap_ts, "apply": bool(apply)}
    if not inspect.iscoroutinefunction(getattr(store, "append", None)):
        return 1, dict(rep, why="REFUSED: the appender's append is not a coroutine function: it would store nothing")
    if not se._stamp(swap_ts):
        return 1, dict(rep, why="REFUSED: no usable swap time")
    evs, why = await asyncio.to_thread(se.read_events, reader)      # the live reader runs its own event loop: in a thread
    if evs is None:
        return 2, dict(rep, why="NOT CHECKED: " + why)
    chosen, c = select(lines, swap_ts, evs, window_s)
    rep.update(c, chosen=len(chosen), log_before=len(evs))
    if c["bad"]:
        return 1, dict(rep, why="REFUSED: %d bad line(s): nothing was written" % c["bad"])
    if not apply:
        return 0, dict(rep, why="dry run: nothing written")
    r1 = await _import(store, chosen)
    rep.update(written=r1["written"], duplicate=r1["duplicate"], flagged=r1["flagged"])
    if r1["flagged"]:
        return 1, dict(rep, why="FAILED: %d publish(es) flagged, first: %s" % (len(r1["flagged"]), r1["flagged"][0]))
    after, why = await asyncio.to_thread(se.read_events, reader)
    if after is None:
        return 2, dict(rep, why="NOT CHECKED: read back failed: " + why)
    have = {se.key_of(e) for e in after}
    want = {se.key_of(se.import_event(ln)) for ln in chosen}
    missing = len(want - have)
    rep["read_back_missing"] = missing
    if missing:
        return 1, dict(rep, why="FAILED: %d imported event(s) are not in the log when read back" % missing)
    r2 = await _import(store, chosen)
    rep.update(second_written=r2["written"], second_duplicate=r2["duplicate"])
    if r2["written"] or r2["duplicate"] != len(chosen) or r2["flagged"]:
        return 1, dict(rep, why="FAILED: the second run was not all duplicate")
    return 0, dict(rep, why="done")


async def _import(store, lines):
    rep = {"written": 0, "duplicate": 0, "flagged": []}
    for ln in lines:
        r = await se.arecord(store, se.import_event(ln))
        if r in ("written", "duplicate"):
            rep[r] += 1
        else:
            rep["flagged"].append(r)
    return rep


def read_lines(path):
    out = []
    text = regfile.read_regular_text(path)      # opened once, never blocks on a FIFO; a non-regular file is OSError, over 8 MB is ValueError
    with io.StringIO(text, newline=None) as f:      # newline=None: the same line splitting as the text-mode open() it replaces
        for ln in f:
            if not ln.strip():
                continue
            try:
                out.append(json.loads(ln))
            except ValueError:
                out.append(None)
    return out


def main(argv=None, store=None, reader=None):
    a = list(sys.argv[1:] if argv is None else argv)

    def opt(name, default=None):
        return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default
    mode = [m for m in ("--dry", "--apply") if m in a]
    try:
        path, swap = opt("--movements"), float(opt("--swap", "x"))
        window = float(opt("--window-s", WINDOW_S))
    except ValueError:
        path, swap, window = None, None, WINDOW_S
    if len(mode) != 1 or not path or swap is None or not se._stamp(swap):
        print("usage: stage_events_import.py --movements FILE --swap TS (--dry | --apply) [--window-s N]")
        return 2
    try:
        lines = read_lines(path)
    except (OSError, ValueError) as e:
        print("NOT CHECKED: movements file not read: %s" % type(e).__name__)
        return 2
    if store is None or reader is None:
        try:
            from . import stage_events_store as st
        except ImportError:
            import stage_events_store as st
        store, reader = st.LazyAppender(), st.open_reader()
    code, rep = asyncio.run(run(store, reader, lines, swap, apply=(mode[0] == "--apply"), window_s=window))
    print(json.dumps(rep, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
