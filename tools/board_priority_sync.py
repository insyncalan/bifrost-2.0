#!/usr/bin/env python3
"""board_priority_sync (row 2244): the board Priority column (P0..P3) becomes the KV row field p, and the board Rank field (when an item has one) the row field rank. Dry by default.

    python3 tools/board_priority_sync.py [--apply] [--max-age SECONDS]

Reads ONLY the stored project items (store key project.items.3, read the way tools/board_read.py reads it: fetched_at INSIDE the file, STORE_SLACK, never the file's mtime, here at most --max-age seconds old, default 600). No gh call, no Dum-E request.
Writes ONLY with --apply, and only through KVLedger.set_p_rank (ledger_guard.write, compare-and-set); ledger_guard.py is not touched. A row is written only when p or rank differs from what the row holds (a second run writes 0).
NOT CHECKED, nothing written for it: a Priority that is not exactly P0 P1 P2 P3 (missing, lower case, text, list, None, int, bool, empty: never guessed or case-folded); a rank that is not an int of 0 or more; two cards of one ticket that disagree; a stale or unreadable store copy (then for every ticket). A ticket with no KV row is reported "missing" and never created.
A failed write (guard refusal, bucket error) keeps the old row, is reported once with its words, is not retried; the other rows are still processed. Rank is set only when the item carries a rank field, otherwise the row's rank is left as it is.
Last line: `board-priority-sync mode=<dry|apply> planned=<n> written=<n> same=<n> missing=<n> not_checked=<n> failed=<n>`. Exit 0 = clean, 2 = anything NOT CHECKED or failed (a missing row alone is exit 0).
LIMIT: not run against the live store or the live KV (NOT CHECKED); installing a cron is Wanda's step, this file installs nothing."""
import argparse
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import kv_ledger  # noqa: E402
import board_read  # noqa: E402
import shadow_daily  # noqa: E402

BY = "board-priority-sync"
CMD = "board-priority-sync"
MAX_AGE = 600
MAX_LINE = 200
STALE = "NOT CHECKED: the store copy of project.items.3 is not shown fresh, nothing written"


class NotChecked(Exception):
    pass


def default_store_read():
    """The stored copy of project.items.3 as bytes (dume_store.py get; a read of the store, not a Dum-E request)."""
    import subprocess
    r = subprocess.run(board_read.store_argv(), capture_output=True, timeout=120)
    if r.returncode != 0 or not isinstance(r.stdout, bytes):
        raise NotChecked("NOT CHECKED: board items: the store copy could not be read (exit %s)" % r.returncode)
    return r.stdout


def read_items(store_read, clock, max_age):
    """-> the stored items list. Raises NotChecked(line): board_read.read_items's own checks, with the age measured from now (no request is sent)."""
    try:
        out = store_read()
    except NotChecked:
        raise
    except Exception as e:      # noqa: BLE001  (an unreadable store is NOT CHECKED)
        raise NotChecked("NOT CHECKED: board items: the store copy could not be read (%s)" % type(e).__name__)
    if not isinstance(out, bytes) or len(out) > board_read.MAX_STDOUT:
        raise NotChecked("NOT CHECKED: board items: the store copy is not bytes or is over %d bytes" % board_read.MAX_STDOUT)
    try:
        doc = board_read.parse(out.decode("utf-8"))
    except ValueError:
        raise NotChecked("NOT CHECKED: board items: the store copy is not json")
    if not isinstance(doc, dict):
        raise NotChecked("NOT CHECKED: board items: the store copy is not an object")
    now = clock()
    f = doc.get("fetched_at")
    if isinstance(f, bool) or not isinstance(f, (int, float)) or not math.isfinite(f) or f < now - max_age - board_read.STORE_SLACK or f > now + board_read.STORE_SLACK:
        raise NotChecked(STALE)
    body = doc.get("body")
    if not isinstance(body, str):
        raise NotChecked("NOT CHECKED: board items: the store body is not text")
    try:
        items = board_read.parse(body)
    except ValueError:
        raise NotChecked("NOT CHECKED: board items: the store body is not json")
    if not isinstance(items, list) or len(items) > board_read.MAX_ITEMS or board_read.too_deep(items):
        raise NotChecked("NOT CHECKED: board items: not a list, or too big or nested too deep")
    return items


def _short(e):
    t = " ".join(str(e).split()) or type(e).__name__
    return t if len(t) <= MAX_LINE else t[:MAX_LINE] + "..."


def wanted(items):
    """-> (want, problems): want {ticket text: {"p":..., "rank":...}} for tickets whose every card is readable and agrees; problems [(ticket text or None, reason)] for the rest (no write for them)."""
    cards, problems, order = {}, [], []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            problems.append((None, "item %d is not an object" % i))
            continue
        c = it.get("content") if isinstance(it.get("content"), dict) else {}
        n = c.get("number")
        if it.get("type") != "Issue" or c.get("repository") != shadow_daily.PLAN_REPO or not isinstance(n, int) or isinstance(n, bool):
            continue      # not a ticket of the plan repo
        t = str(n)
        if t not in cards:
            cards[t] = []
            order.append(t)
        cards[t].append(it)
    want = {}
    for t in sorted(order, key=lambda s: (len(s), s)):
        got = []
        try:
            for it in cards[t]:
                f = {}
                try:
                    f["p"] = kv_ledger.check_p(it.get("priority"))
                except kv_ledger.Refused as e:
                    raise NotChecked("Priority: %s" % _short(e))
                if "rank" in it:
                    try:
                        f["rank"] = kv_ledger.check_rank(it["rank"])
                    except kv_ledger.Refused as e:
                        raise NotChecked("rank: %s" % _short(e))
                got.append(f)
            if any(g != got[0] or {k: type(v) for k, v in g.items()} != {k: type(v) for k, v in got[0].items()} for g in got):
                raise NotChecked("two cards with different Priority or rank")
        except NotChecked as e:
            problems.append((t, str(e)))
            continue
        want[t] = got[0]
    return want, problems


def same(a, b):
    return type(a) is type(b) and a == b


def main(argv=None, out=print, store_read=None, opener=None, clock=None):
    import time
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write (default: dry, 0 writes)")
    ap.add_argument("--max-age", type=int, default=MAX_AGE, help="oldest fetched_at accepted, in seconds (default %d)" % MAX_AGE)
    a = ap.parse_args(argv)
    clock = clock or time.time
    n = dict(planned=0, written=0, same=0, missing=0, not_checked=0, failed=0)
    mode = "apply" if a.apply else "dry"

    def end():
        out("board-priority-sync mode=%s planned=%d written=%d same=%d missing=%d not_checked=%d failed=%d" % ((mode,) + tuple(n[k] for k in ("planned", "written", "same", "missing", "not_checked", "failed"))))
        return 2 if n["not_checked"] or n["failed"] else 0

    try:
        items = read_items(store_read or default_store_read, clock, a.max_age)
    except NotChecked as e:
        out(str(e))
        n["not_checked"] += 1
        return end()
    want, problems = wanted(items)
    for t, why in problems:
        out("NOT CHECKED: %s%s, nothing written" % ("ticket %s: " % t if t else "", why))
        n["not_checked"] += 1
    if not want:
        return end()
    opener = opener or kv_ledger.cli_open
    kvl = opener(BY)
    if kvl is None:      # open_live printed its one NOT CHECKED line
        n["not_checked"] += 1
        return end()
    try:
        for t, f in want.items():
            try:
                got = kvl.get(t)
                if got is None:
                    out("NOT CHECKED: missing ticket %s: no row in the KV, nothing created" % t)
                    n["missing"] += 1
                    continue
                if not isinstance(got[0], dict):
                    raise kv_ledger.NotChecked("NOT CHECKED: ticket %s: the KV row is not an object" % t)
                if all(k in got[0] and same(got[0][k], v) for k, v in f.items()):
                    n["same"] += 1
                    continue
                n["planned"] += 1
                desc = "p %s%s" % (f["p"], " rank %d" % f["rank"] if "rank" in f else "")
                if not a.apply:
                    out("plan ticket %s: %s (dry, nothing written)" % (t, desc))
                    continue
                res = kvl.set_p_rank(t, cmd=CMD, reason="board Priority (row 2244)", apply=True, **f)
                if res.get("applied"):
                    out("wrote ticket %s: %s" % (t, desc))
                    n["written"] += 1
                else:
                    n["same"] += 1
                    n["planned"] -= 1
            except kv_ledger.NotChecked as e:
                out(str(e) if str(e).startswith("NOT CHECKED") else "NOT CHECKED: ticket %s: %s" % (t, _short(e)))
                n["not_checked"] += 1
            except Exception as e:      # noqa: BLE001  (a refusal or a failed write: reported once, never retried, the old row stays)
                out("FAILED ticket %s: nothing written: %s" % (t, _short(e)))
                n["failed"] += 1
    finally:
        close = getattr(kvl, "close", None)
        if close:
            try:
                close()
            except Exception:      # noqa: BLE001
                pass
    return end()


if __name__ == "__main__":
    sys.exit(main())
