"""P11, the import of the cutover: the Active Sprint list becomes one TICKET_CREATED event per item, at 0 Backlog, written through Dum-E (bifrost/dume.py), the one
writer. Nothing else of a row is read: not its stage, its release, its verdict or its pull request ("The ledger is rebuilt. All items from the Active Sprint release
start as Backlog", the design). The list is checked against the ledger too (a ticket that has events of its own is refused), and checked whole first: one bad or repeated row, or a title that cannot be stored, and nothing is written. After the checks each row is its own write (no outer transaction): a refusal by the gateway while writing is reported in rejected, the rows before it stay written and the rows after it are still written; a second run completes the list; no input is known to reach this after the checks (NOT CHECKED), it needs a concurrent writer or a decider refusal. Each refusal adds one row to the table rejected, and a rerun adds another one. The event id is cutover:<row>, so a second run adds
nothing. Dry run unless --apply: it opens an EXISTING ledger read-only (mode=ro, not immutable: a live -wal is read, so the count is right), which in WAL mode may
leave an empty ledger.db-wal and the ledger.db-shm index (a refused --apply on an existing ledger opens it the same way and may leave the same two files); the dry run never changes the ledger bytes and writes no event (pinned in test_p11_cutover_fixes.py); with no ledger it makes none.

    python3 -m bifrost.cutover <ledger> <active-sprint.json> [--apply] [--now SECONDS] [--expect N]     exit 0 done, 1 the list is refused or the counts differ,
    2 cannot be run (or the list does not have the N rows that --expect says: nothing is written)

LIMIT: the list is a file given by the caller (a list of rows, or an object keyed by row); that it IS the Active Sprint list of the board is not checked here."""
import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.parse

from . import dume


MAX_DEPTH = 100                                                            # a list of rows is 2 levels deep; the same cap as the rule files (readapi.MAX_DEPTH)


def _too_deep(text):
    """True when [ and { are open more than MAX_DEPTH deep at some point. A plain scan, no recursion: it stands before json.loads, so the answer does not depend on
    the Python (3.12 raises RecursionError at about 100000 levels; 3.14 and 3.15 read 10000 levels and stop at a stack limit that differs from box to box)."""
    depth, i, n = 0, 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "[" or c == "{":
            depth += 1
            if depth > MAX_DEPTH:
                return True
        elif c == "]" or c == "}":
            depth -= 1
        i += 1
    return False


def load(path):
    """The rows of the list file, as written. Nested deeper than MAX_DEPTH: ValueError (exit 2), not a traceback and not a read that depends on the Python."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        if _too_deep(text):
            raise RecursionError
        data = json.loads(text)
    except RecursionError:                                         # the scan, or a reader that overflows first
        raise ValueError(f"NOT CHECKED: the list is nested too deep: {path}") from None
    if isinstance(data, dict):
        data = [dict(v, row=v.get("row", k)) if isinstance(v, dict) else v for k, v in data.items()]
    if not isinstance(data, list):
        raise ValueError("the list must be a list of rows or an object keyed by row")
    return data


def envelopes(rows, ts):
    """-> (one envelope per row, in the order of the list; the refused rows as (place in the list, reason))."""
    out, bad, seen = [], [], set()
    for n, row in enumerate(rows):
        ticket = str(row.get("row", "")).strip() if isinstance(row, dict) and not isinstance(row.get("row"), bool) else ""
        if not (ticket.isascii() and ticket.isdigit()) or (len(ticket) > 1 and ticket.startswith("0")):
            bad.append((n, "the row has no number"))
        elif ticket in seen:
            bad.append((n, f"row {ticket} is in the list twice"))
        else:
            seen.add(ticket)
            title = row.get("title")
            why = _unstorable(title)
            if why:
                bad.append((ticket, f"the title cannot be stored ({why})"))      # the whole list is refused, so nothing is written (the gateway would refuse this row only, after the rows before it)
                continue
            out.append({"ticket": ticket, "seq": 1, "source": "cutover", "source_id": ticket, "stage": 0, "actor": "cutover", "role": "Engine", "ts": int(ts),
                        "event": {"kind": "TICKET_CREATED", "active_sprint": True, "title": title if isinstance(title, str) else None}})
    return out, bad


def _unstorable(title):
    """The error name when a title cannot be written as UTF-8 (a lone surrogate), else None. Another title than text is stored as none."""
    if isinstance(title, str):
        try:
            title.encode("utf-8")
        except UnicodeError as e:
            return type(e).__name__
    return None


def run(path, rows, ts, apply=True):
    """-> {"rows", "created", "duplicate", "rejected", "in_ledger", "rebuild_equals_live"}. Checked whole first: one bad or repeated row, or a title that cannot be stored, and nothing is written, and no ledger is made. A gateway refusal while writing is reported in rejected, the rows before it stay written, a second run completes the list (and adds one more row to the table rejected for a refusal that happens again)."""
    envs, bad = envelopes(rows, ts)
    bad += _taken(path, envs)
    got = {"rows": len(rows), "created": 0, "duplicate": 0, "rejected": bad, "in_ledger": None, "rebuild_equals_live": None}
    if bad or not apply:
        return got
    gw = dume.Gateway(path, now=lambda: int(ts))
    try:
        for env in envs:
            if _created(gw, env["ticket"]):                            # there from an earlier run (it may have moved on since): nothing is sent again
                got["duplicate"] += 1
                continue
            res = gw.append(env)
            if res["status"] == "accepted":
                got["created"] += 1
            else:
                got["rejected"].append((env["ticket"], res.get("reason")))
        got["in_ledger"] = sum(1 for env in envs if _created(gw, env["ticket"]))
        got["rebuild_equals_live"] = gw.self_check() == []
    finally:
        gw.close()
    return got


def _taken(path, envs):
    """The rows whose ticket has events in the ledger but none from the cutover: their seq 1 would conflict. Read only; no ledger yet is no conflict."""
    if not os.path.exists(path):
        return []
    con = sqlite3.connect("file:" + urllib.parse.quote(os.path.abspath(path)) + "?mode=ro", uri=True)      # escaped: ? # % in the path are the path
    try:
        return [(env["ticket"], "the ticket has events in the ledger that are not the cutover's")
                for env in envs
                if con.execute("SELECT 1 FROM event_log WHERE ticket = ? AND NOT EXISTS (SELECT 1 FROM event_log WHERE ticket = ? AND source = 'cutover' AND source_id = ?)",
                               (env["ticket"], env["ticket"], env["ticket"])).fetchone()]
    finally:
        con.close()


def _created(gw, ticket):
    return gw.con.execute("SELECT 1 FROM event_log WHERE ticket = ? AND source = 'cutover' AND source_id = ?", (ticket, ticket)).fetchone() is not None


def main(argv=None, out=sys.stdout):
    ap = argparse.ArgumentParser(prog="python3 -m bifrost.cutover")
    ap.add_argument("ledger")
    ap.add_argument("list")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--now", type=int)
    ap.add_argument("--expect", type=int, help="the number of rows the plan list says; a list with another number is refused (exit 2) and nothing is written")
    a = ap.parse_args(argv)
    try:
        rows = load(a.list)
        if a.expect is not None and a.expect != len(rows):
            print(f"cutover cannot be run: expected {a.expect} rows, the list has {len(rows)}", file=out)
            return 2
        got = run(a.ledger, rows, a.now if a.now is not None else time.time(), apply=a.apply)
    except (OSError, ValueError, dume.sqlite3.Error) as e:
        print(f"cutover cannot be run: {type(e).__name__}: {e}", file=out)
        return 2
    for where, why in got["rejected"]:
        print(f"refused: {where}: {why}", file=out)
    if not a.apply:
        print(f"dry run: {got['rows']} rows, {len(got['rejected'])} refused, nothing written", file=out)
        return 1 if got["rejected"] else 0
    print(f"{got['rows']} rows in the list, {got['in_ledger']} in the ledger ({got['created']} created, {got['duplicate']} there before); "
          f"rebuild equals live: {'yes' if got['rebuild_equals_live'] else 'NO' if got['rebuild_equals_live'] is False else 'not checked'}", file=out)
    return 0 if not got["rejected"] and got["in_ledger"] == got["rows"] and got["rebuild_equals_live"] else 1


if __name__ == "__main__":
    sys.exit(main())
