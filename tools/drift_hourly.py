#!/usr/bin/env python3
"""C11: the hourly board=ledger check. One run = one check: it opens a COPY of the ledger (the file is never touched), reads the board, calls drift.run_hourly and prints ONE summary line plus one ALERT line per alert.

    python3 tools/drift_hourly.py (--db LEDGER | --kv [--stale-declared-not-read]) [--board-json FILE]
    python3 tools/drift_hourly.py --print-cron --state-dir DIR --heartbeats FILE

It orders nothing (the daily tools/drift_daily.py repairs). Alerts: the board differs from the ledger (Status or Release), a BOARD_SET order pending over an hour, a BOARD_ALERT (a stage with no board Status text). Exit 0 = checked, clean; 1 = checked, ALERT printed (loud); 2 = NOT CHECKED (no ledger, no board, a failed read).
Dum-E sends the alert (the line is what the cron mail shows). --kv: the live KV (bucket ITEMS, kv_ledger.cli_open('drift-hourly'); tower python) instead of --db, READ ONLY. --kv with --db is REFUSED (exit 2, nothing opened). The status of a ticket is its engine stage by name (kv_ledger.engine_view), the release is the row's `release` of a Released ticket. A key whose read failed, a stage outside 0..8 and a (stage, sub_state) pair outside the rules are NOT CHECKED (exit 2). The KV holds no outbox: the stale BOARD_SET and the pending BOARD_ALERT checks are NOT CHECKED (stale=not_checked, one line), so a --kv run with no alert is exit 2 unless a person declared that part not read with --stale-declared-not-read (the summary says stale=declared_not_read and one line says so): then a run that read the board and every KV row, with 0 alerts and no other NOT CHECKED, is exit 0. The flag never hides an alert (exit 1) or another NOT CHECKED (exit 2, 2 wins); it is refused without --kv. --print-cron --state-dir DIR --heartbeats FILE [--python P] [--checkout C] [--logs-dir L] only prints the cron line (flock, timeout, BIFROST_HEARTBEATS); it installs and writes nothing. --board-json is read through exit_tick._load (a FIFO, a symlink, a folder, a file over 8 MB, bad UTF-8, NaN, nesting too deep: NOT CHECKED, exit 2). An alert with every read good is exit 1. A KV that cannot be reached: one line on stderr, exit 2, no fallback to --db.
LIMIT: the live board read and the cron line are NOT CHECKED against the tower; the tests use fixtures."""
import argparse
import datetime
import os
import shlex
import shutil
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import db, drift, kv_ledger  # noqa: E402
import exit_tick  # noqa: E402
import shadow_daily  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))


def kv_row_status(row, ticket):
    """PURE. (board Status text, engine stage) of a KV row by name; NotChecked for a stage outside 0..8 or a pair outside the rules. (Own copy of the drift_daily --kv rule: that branch is not on main.)"""
    st, _prov = kv_ledger.row_engine_stage(row, ticket)
    if st is None:
        raise kv_ledger.NotChecked("ticket %s: KV stage %r is not in 0..8" % (ticket, row.get("stage") if isinstance(row, dict) else None))
    return (drift.STATUS["4R"] if row.get("sub_state") == "rework" else drift.STATUS[str(st)]), st


CHECKOUT = os.path.join(HERE, "..")
DECLARED_STALE = "stale not read (declared by --stale-declared-not-read): BOARD_SET and BOARD_ALERT orders are not in the KV"
NC_OUTBOX = "NOT CHECKED: BOARD_SET and BOARD_ALERT orders are not in the KV"


def planning_label(x):
    """Row 2056: True for the board's planning labels in the Release column ("Active Sprint", "Backlog", "Bifrost Post Live", "Backlog - <name>"): the ledger holds no release for such a ticket."""
    x = x.strip() if isinstance(x, str) else ""
    return x in ("Active Sprint", "Backlog", "Bifrost Post Live") or (x.startswith("Backlog - ") and len(x) > len("Backlog - "))


def kv_hourly(rows, board):
    """PURE. The hourly check over rows = {ticket: KV row dict}, board = {ticket: {"status", "release"}} or None (not read).
    -> {"board", "diffs", "stale": "not checked", "alerts": [{"to", "why"}], "not_checked": [text], "read_failed": 0}. Nothing is written; every NOT CHECKED is a line of out["not_checked"]."""
    out = {"board": "not checked", "diffs": [], "stale": "not checked", "alerts": [], "not_checked": [], "read_failed": 0}
    want, want_rel, skip, released = {}, {}, set(), set()
    for t, r in sorted(rows.items(), key=lambda kv: (len(str(kv[0])), str(kv[0]))):
        try:
            want[t], stage = kv_row_status(r, t)
            if stage == 6:
                released.add(t)
        except kv_ledger.NotChecked as e:
            out["not_checked"].append("NOT CHECKED: %s" % e)
            out["read_failed"] += 1
            skip.add(t)
            continue
        if stage == 6:
            rel = drift.norm_release(r.get("release"))
            if rel is None or rel == drift.UNREAD:
                out["not_checked"].append("NOT CHECKED: ticket %s: no readable release in its KV row" % t)
                skip.add(t)
                continue
            want_rel[t] = rel
        elif stage == 5 and drift.norm_release(r.get("release")) not in (None, drift.UNREAD, "none"):
            want_rel[t] = drift.norm_release(r.get("release"))  # Alan 06-12 via Wanda M48914: same rule as drift_daily kv_drift (#974): a Merged row's board Release is its ledger release
        else:
            want_rel[t] = None
    if board is not None and not isinstance(board, dict):
        out["not_checked"].append("NOT CHECKED: the board read is not a dict")
        board = None
    if board is None:
        out["not_checked"].append("NOT CHECKED: the board could not be read")
    else:
        for t, b in sorted(board.items(), key=lambda kv: str(kv[0])):
            if not isinstance(b, dict) or not isinstance(b.get("status"), str):
                out["not_checked"].append("NOT CHECKED: ticket %s: the board entry has no status text" % t)
                skip.add(str(t))
            elif "release" not in b or drift.norm_release(b["release"]) == drift.UNREAD:
                out["not_checked"].append("NOT CHECKED: ticket %s: the board entry has no readable Release" % t)
                skip.add(str(t))
        board = {t: b for t, b in board.items() if str(t) not in skip}
        out["board"] = "checked"
        if not rows and board:
            out["not_checked"].append("NOT CHECKED: the KV holds 0 rows but the board has %d cards: a wrong or emptied bucket (row 2194)" % len(board))
            out["read_failed"] += 1
        rel_board = {t: (dict(b, release=None) if want_rel.get(t, "x") is None and planning_label(b["release"]) else b) for t, b in board.items()}      # row 2056: a planning label on an unreleased ticket is no release
        out["diffs"] = drift.compare({t: v for t, v in want.items() if t not in skip and not (t in released and t not in board)}, board) + drift.compare_release({t: v for t, v in want_rel.items() if t not in skip}, rel_board)
        for d in out["diffs"]:
            if d["kind"] == "board_only":
                continue      # on the board, not in the KV: listed, not a Status difference of a ledger ticket
            field = "Release" if d["kind"] == "release_fix" else "Status"
            out["alerts"].append({"to": list(drift.ALERT_TO), "why": "board differs from ledger: ticket %s %s board %r ledger %r" % (d["ticket"], field, d["board"], d["ledger"])})
    out["not_checked"].append(NC_OUTBOX)
    return out


def run_kv(kvl, board):
    """I/O wrapper: the one read is kvl.rows(); keys it could not read come back as NOT CHECKED lines. Writes nothing."""
    rows = kvl.rows()
    out = kv_hourly(rows, board)
    fl = kvl.failed_lines()
    out["not_checked"] = fl + out["not_checked"]
    out["read_failed"] += len(fl)
    return out


def cron_lines(a):
    """PURE. The comment and the one cron line (read only: no --db, no --board-json, no write flag). Every path is shell-quoted."""
    logs = a.logs_dir or os.path.join(a.state_dir, "logs")
    tool = os.path.join(a.checkout or CHECKOUT, "tools", "drift_hourly.py")
    lock = os.path.join(a.state_dir, "drift-hourly.cron.lock")
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "25 * * * * BIFROST_HEARTBEATS=%s flock -n %s timeout -k 10 120 %s %s --kv --stale-declared-not-read >> %s 2>&1" % (shlex.quote(a.heartbeats), shlex.quote(lock), shlex.quote(a.python), shlex.quote(tool), shlex.quote(os.path.join(logs, "drift-hourly.out")))]


def read_board_file(path):
    """The board items file through the safe reader (regular file, at most 8 MB, bad UTF-8 and deep nesting are ValueError); None = NOT CHECKED. KeyboardInterrupt and SystemExit pass."""
    try:
        items = exit_tick._load(path)
        if shadow_daily.duplicate_cards(items):      # row 2194: two cards for one issue are NOT CHECKED
            return None
        return shadow_daily.board_from_items(items)
    except (OSError, ValueError):
        return None


def main_kv(a, now, stamp, read_board):
    board = read_board_file(a.board_json) if a.board_json else (read_board or (lambda t: shadow_daily.read_board_live(t, unique=True)))(datetime.datetime.fromtimestamp(now, DUBAI))
    if board is None:
        print("drift_hourly %s not_checked (the board could not be read)" % stamp)
        return 2
    kvl = kv_ledger.cli_open("drift-hourly")
    if kvl is None:
        return 2
    try:
        out = run_kv(kvl, board)
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    declared = a.stale_declared_not_read
    others = [x for x in out["not_checked"] if x != NC_OUTBOX]
    only_stale = declared and not others      # the declared line is the only NOT CHECKED
    shown = others if only_stale else out["not_checked"]
    print("drift_hourly %s kv board=%s diffs=%d stale=%s alerts=%d not_checked=%d read-only" % (stamp, out["board"].replace(" ", "_"), len(out["diffs"]), "declared_not_read" if declared else "not_checked", len(out["alerts"]), len(others) if declared else len(out["not_checked"])))
    for al in out["alerts"]:
        print("ALERT to=%s %s" % (",".join(al["to"]), al["why"]))
    if only_stale:
        print(DECLARED_STALE)
    for x in shown:
        print(x)
    if out["board"] != "checked" or out["read_failed"]:
        return 2
    if declared and others:
        return 2      # another NOT CHECKED wins over an alert
    if out["alerts"]:
        return 1
    return 0 if only_stale else 2      # the outbox is never checked in --kv: a clean 0 only when a person declared it not read


def main(argv=None, read_board=None, clock=None):
    ap = argparse.ArgumentParser(description="C11: the hourly board=ledger check")
    ap.add_argument("--db")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; read only; tower python only")
    ap.add_argument("--board-json")
    ap.add_argument("--stale-declared-not-read", action="store_true", help="with --kv: a person declares the stale BOARD_SET/BOARD_ALERT part not read; a clean run is then exit 0")
    ap.add_argument("--print-cron", action="store_true", help="print the cron line (installs and writes nothing)")
    ap.add_argument("--state-dir")
    ap.add_argument("--heartbeats")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--checkout")
    ap.add_argument("--logs-dir")
    a = ap.parse_args(argv)
    if a.print_cron:
        if not a.state_dir or not a.heartbeats:
            print("REFUSED: --print-cron needs --state-dir and --heartbeats")
            return 2
        for ln in cron_lines(a):
            print(ln)
        return 0
    if a.stale_declared_not_read and not a.kv:
        print("REFUSED: --stale-declared-not-read needs --kv")
        return 2
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if not a.kv and not a.db:
        ap.error("--db is required (or --kv)")
    now = int(clock()) if clock else int(datetime.datetime.now(DUBAI).timestamp())
    stamp = datetime.datetime.fromtimestamp(now, DUBAI).strftime("%Y-%m-%d %H:%M")
    if a.kv:
        return main_kv(a, now, stamp, read_board)
    if not os.path.isfile(a.db):
        print("drift_hourly %s not_checked (the ledger file is not there)" % stamp)
        return 2
    board = read_board_file(a.board_json) if a.board_json else (read_board or (lambda t: shadow_daily.read_board_live(t, unique=True)))(datetime.datetime.fromtimestamp(now, DUBAI))
    if board is None:
        print("drift_hourly %s not_checked (the board could not be read)" % stamp)
        return 2
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "copy.db")
        shutil.copyfile(a.db, path)
        try:
            con = db.migrate(db.connect(path))
            try:
                out = drift.run_hourly(con, board, now)
            finally:
                con.close()
        except sqlite3.Error as e:
            print("drift_hourly %s not_checked (the ledger could not be used: %s)" % (stamp, e))
            return 2
    print("drift_hourly %s board=%s diffs=%d stale=%d alerts=%d not_checked=%d" % (stamp, out["board"].replace(" ", "_"), len(out["diffs"]), len(out["stale"]), len(out["alerts"]), len(out["not_checked"])))
    for al in out["alerts"]:
        print("ALERT to=%s %s" % (",".join(al["to"]), al["why"]))
    for x in out["not_checked"]:      # row 2194: every NOT CHECKED but the board read (said by board=not_checked) is a printed line (printable, capped)
        if x.get("item") != "board":
            print("NOT CHECKED: %s: %s" % (ascii(str(x.get("item")))[:80], ascii(str(x.get("why")))[:200]))
    return 2 if out["not_checked"] and not out["alerts"] else 1 if out["alerts"] else 2 if out["board"] != "checked" else 0      # a board that was not checked is never exit 0


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("drift_hourly", main, os.environ.get("BIFROST_HEARTBEATS")))
