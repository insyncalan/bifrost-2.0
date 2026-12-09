#!/usr/bin/env python3
"""W9-4g: the daily drift job. One run = one day: it opens the ledger, reads the board, calls drift.run_daily and prints ONE line.

    python3 tools/drift_daily.py --db LEDGER [--day YYYY-MM-DD] [--board-json FILE] [--closed-log closed-by-hand.jsonl] [--merged-json FILE] [--apply]

It is Dum-E's job (the ledger's one writer): run_daily writes only the OUTBOX (one BOARD_SET order per ticket, field and day, so a retry never doubles). Without --apply it runs on a COPY of the ledger and the file is not touched.
Closed by hand: the list is drift.closed_by_hand(): the ledger's ISSUE_CLOSED / ISSUE_REOPENED events decide (the last one of a ticket); the feed's closed-by-hand.jsonl (--closed-log) only speaks for a ticket the ledger has no such event for.
A --closed-log that cannot be read is NOT CHECKED: the line says closed_log=not_read and "not_checked: closed log", the run is a dry run even with --apply (nothing is ordered, because a hand-closed ticket the ledger does not know could get a board fix), exit 2. Board: --board-json (a list of project items, as shadow_daily reads it) or the live Dum-E read of shadow_daily (requester 'shadow'); no board = exit 2.
--merged-json FILE (C15, row 1824): a list of merged PRs GitHub shows, [{ticket, pr, sha, merged_by, ts, title, approvals}]. Where the ledger has no MERGED for the ticket, the merge event goes through merge_event.drive_merge_events BEFORE run_daily; without --apply it is shadow (listed, nothing written; the run is on a copy anyway). With --apply (no shadow) the merge is written to the KV (kv_ledger.cli_open('drift-daily'; tower python) through merge_event.kv_writer: one compare-and-set write, KV stage 7 + gh_state; NOT sqlite); a KV that cannot be reached is one line, exit 2, nothing written, no fallback. A numbering-2 row, a stage the table cannot take to 5 or a guard refusal is not_checked and the rest go on; a second --apply writes 0 (the KV row is merged). The run_daily outbox orders stay in the ledger file. The board move "5 Merged" is not made by the KV write nor by this tool: tools/merge_tick.py --board-json sweeps it (NOT CHECKED here). The line adds merged=N merge_written=N merge_not_checked=N. A --merged-json that cannot be read is NOT CHECKED, exit 2.
GitHub events are not read here (github=not checked): the feed (W9-4e) takes them in. Exit 0 = ran, 2 = NOT CHECKED (no ledger, no board, a failed read, a closed log that cannot be read).
--kv: the live KV (bucket ITEMS, kv_ledger.cli_open('drift-daily'); tower python) instead of --db, READ ONLY: nothing is written to the ledger, no copy, no outbox order (the fixes are listed). --kv with --db is REFUSED (exit 2); --kv with --apply or --merged-json is NOT CHECKED (exit 2). A KV that cannot be reached: one line, exit 2, no fallback to --db.
In --kv the status of a ticket is its engine stage by name (kv_ledger.engine_view), the release is the row's `release` of a Released ticket. A key whose read failed, a stage outside 0..8 and a (stage, sub_state) pair outside the rules are NOT CHECKED (exit 2). The KV holds no ISSUE_CLOSED/ISSUE_REOPENED events: --closed-log alone speaks for closed by hand (without it: NOT CHECKED, exit 2).
--old-merged FILE (--kv): a json list of tickets whose PR GitHub shows merged, made by the caller from the GitHub merge events (the tool never calls GitHub). Checks: a ticket in the list whose row is below engine 5 (merge_missing), a row at engine 5/6 that is not in the list (merged_unconfirmed). Absent: 'NOT CHECKED: old_merged not given' for both, never a guess.
--print-cron [--python P] [--checkout C] (row 2033): prints the one cron line (the job's `at` from heartbeat.JOBS, python, this tool; no argument, no --apply) and nothing else; it installs and writes nothing.
LIMIT: the live board read and the cron are NOT CHECKED against the tower; the tests use fixtures."""
import argparse
import datetime
import os
import shutil
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import db, drift, heartbeat, kv_ledger, merge_event  # noqa: E402
import shadow_daily  # noqa: E402
from drift_hourly import planning_label  # noqa: E402  (row 2056: one label rule for the hourly and the daily compare)

DUBAI = datetime.timezone(datetime.timedelta(hours=4))


def _count(diffs, kind):
    return sum(1 for d in diffs if d["kind"] == kind)


def line(day, out, closed_log, applied):      # closed_log: "none" (not asked), None (asked, not read) or the list of lines
    d = out["diffs"]
    return "drift %s board=%s fix=%d release_fix=%d board_only=%d closed_by_hand=%d orders=%d github=%s closed_log=%s not_checked=%d %s" % (
        day, out["board"].replace(" ", "_"), _count(d, "fix"), _count(d, "release_fix"), _count(d, "board_only"), _count(d, "closed_by_hand"), out["orders"], out["github"].replace(" ", "_"),
        "not_read" if closed_log is None else "ledger_only" if closed_log == "none" else "%d_lines" % len(closed_log), len(out["not_checked"]), "applied" if applied else "dry-run") + (" not_checked: closed log not read" if closed_log is None else "")


def kv_merged(kvl, ticket):
    """True when the KV row of `ticket` is at engine 5/6; a row that is missing or not readable is False (the writer then lists it as NOT CHECKED)."""
    try:
        got = kvl.get(str(ticket))
        return got is not None and kv_ledger.row_engine_stage(got[0], ticket)[0] in (5, 6)
    except kv_ledger.NotChecked:
        return False


def merge_step(con, rows, apply, now, kvl=None, write=None):
    """-> (the merge_event report, rows read). Dry (apply False): shadow, only a ticket with no MERGED/MERGED_EXTERNAL in the ledger copy `con` is taken, nothing is written.
    --apply (no shadow): the merge is written to the KV through merge_event.kv_writer(kvl) (write replaces it in tests); sqlite is not written; a ticket whose KV row is merged already is not taken; no KV = DriverError."""
    if apply and kvl is None and write is None:
        raise merge_event.DriverError("--apply needs the KV (kvl)")
    if apply:
        todo = [r for r in rows if isinstance(r, dict) and not (kvl is not None and kv_merged(kvl, r.get("ticket")))]
    else:
        todo = [r for r in rows if isinstance(r, dict) and not merge_event.ledger_has_merged(con, r.get("ticket"))]
    by_sha = {(r.get("pr"), r.get("sha")): r for r in todo}
    evs = [dict(r, merged_by=r.get("merged_by"), outside_pipeline=r.get("outside_pipeline") is True) for r in todo]
    return merge_event.drive_merge_events(evs, lambda e: by_sha.get((e.get("pr"), e.get("sha"))), live=apply, write=(write or merge_event.kv_writer(kvl)) if apply else None)


def kv_row_status(row, ticket):
    """PURE. (board Status text, engine stage) of a KV row by name; NotChecked for a stage outside 0..8 or a pair outside the rules."""
    st, _prov = kv_ledger.row_engine_stage(row, ticket)
    if st is None:
        raise kv_ledger.NotChecked("ticket %s: KV stage %r is not in 0..8" % (ticket, row.get("stage") if isinstance(row, dict) else None))
    return (drift.STATUS["4R"] if row.get("sub_state") == "rework" else drift.STATUS[str(st)]), st


def kv_drift(rows, board, day, closed=None, old_merged=None):
    """PURE. The drift over rows = {ticket: KV row dict}, board = {ticket: {"status", "release"}}, closed = the feed's closed-by-hand lines (list) or None, old_merged = list of tickets merged on GitHub or None (not given).
    -> {"board", "diffs", "not_checked": [text], "merge": {...}}. Nothing is written; every NOT CHECKED is a line of out["not_checked"]."""
    out = {"board": "not checked", "diffs": [], "not_checked": [], "merge_missing": [], "merged_unconfirmed": []}
    want, want_rel, stage, skip = {}, {}, {}, set()
    for t, r in sorted(rows.items(), key=lambda kv: (len(str(kv[0])), str(kv[0]))):
        try:
            want[t], stage[t] = kv_row_status(r, t)
        except kv_ledger.NotChecked as e:
            out["not_checked"].append("NOT CHECKED: %s" % e)
            skip.add(t)
            continue
        if stage[t] == 6:
            rel = drift.norm_release(r.get("release"))
            if rel is None or rel == drift.UNREAD:
                out["not_checked"].append("NOT CHECKED: ticket %s: no readable release in its KV row" % t)
                skip.add(t)
                continue
            want_rel[t] = rel
        elif stage[t] == 5 and drift.norm_release(r.get("release")) not in (None, drift.UNREAD, "none"):
            want_rel[t] = drift.norm_release(r.get("release"))  # Alan 06-12 14:0x via Wanda M48914: a Merged row's board Release is its ledger release (v1.6 Bifrost 2.0 = 1.6)
        else:
            want_rel[t] = None
    if board is not None and not isinstance(board, dict):
        out["not_checked"].append("NOT CHECKED: the board read is not a dict")
        board = None
    if board is not None:
        for t, b in sorted(board.items(), key=lambda kv: str(kv[0])):
            if not isinstance(b, dict) or not isinstance(b.get("status"), str):
                out["not_checked"].append("NOT CHECKED: ticket %s: the board entry has no status text" % t)
                skip.add(str(t))
            elif "release" not in b or drift.norm_release(b["release"]) == drift.UNREAD:
                out["not_checked"].append("NOT CHECKED: ticket %s: the board entry has no readable Release" % t)
                skip.add(str(t))
        board = {t: b for t, b in board.items() if str(t) not in skip}
        hand = {}
        for rec in closed or ():
            if isinstance(rec, dict) and isinstance(rec.get("ticket"), str) and rec["ticket"] in stage and stage[rec["ticket"]] < 5 and rec["ticket"] not in skip:
                hand[rec["ticket"]] = {"actor": rec.get("actor"), "time": rec.get("time"), "evidence": rec.get("evidence")}
        board_c = {t: b for t, b in board.items() if t not in hand}
        out["board"] = "checked"
        released_off = {t for t in want if stage.get(t) == 6 and t not in board_c}  # Alan 06-12 16:1x via Wanda M48978: a Released ticket whose card is not in the board read is an archived card: skipped
        out["diffs"] = drift.compare({t: v for t, v in want.items() if t not in skip and t not in hand and t not in released_off}, board_c)
        rel_board = {t: (dict(b, release=None) if want_rel.get(t, "x") is None and planning_label(b["release"]) else b) for t, b in board_c.items()}      # row 2056: a planning label on an unreleased ticket is no release
        out["diffs"] += drift.compare_release({t: v for t, v in want_rel.items() if t not in skip and t not in hand}, rel_board)
        out["diffs"] += [{"ticket": t, "ledger": want.get(t), "board": (board.get(t) or {}).get("status"), "kind": "closed_by_hand", **v} for t, v in sorted(hand.items())]
        if closed is None:
            out["not_checked"].append("NOT CHECKED: closed by hand: ISSUE_CLOSED/ISSUE_REOPENED events are not in the KV and no --closed-log was given")
    if old_merged is None:
        out["not_checked"].append("NOT CHECKED: old_merged not given (merge_missing and merged_unconfirmed not checked)")
    else:
        om = {str(x) for x in old_merged}
        out["merge_missing"] = sorted((t for t in om if t in stage and stage[t] < 5), key=lambda x: (len(x), x))
        out["merged_unconfirmed"] = sorted((t for t, s in stage.items() if s in (5, 6) and t not in om), key=lambda x: (len(x), x))
    return out


def kv_line(day, out, closed_log, old_merged):
    d = out["diffs"]
    return "drift %s kv board=%s fix=%d release_fix=%d board_only=%d closed_by_hand=%d merge_missing=%s merged_unconfirmed=%s closed_log=%s not_checked=%d read-only" % (
        day, out["board"].replace(" ", "_"), _count(d, "fix"), _count(d, "release_fix"), _count(d, "board_only"), _count(d, "closed_by_hand"),
        "not_checked" if old_merged is None else len(out["merge_missing"]), "not_checked" if old_merged is None else len(out["merged_unconfirmed"]),
        "not_read" if closed_log is None else "ledger_only" if closed_log == "none" else "%d_lines" % len(closed_log), len(out["not_checked"]))


def run_kv(kvl, board, day, closed=None, old_merged=None):
    """I/O wrapper: the one read is kvl.rows(); keys it could not read come back as NOT CHECKED lines. Writes nothing."""
    rows = kvl.rows()
    out = kv_drift(rows, board, day, closed, old_merged)
    out["not_checked"] = kvl.failed_lines() + out["not_checked"]
    return out


def main_kv(a, now, day, read_board):
    if a.apply or a.merged_json:
        print("not checked: --kv is read only: no --apply, no --merged-json (use --old-merged)", file=sys.stderr)
        return 2
    try:
        old_merged = shadow_daily.load_json(a.old_merged) if a.old_merged else None
        if a.old_merged and not (isinstance(old_merged, list) and all(isinstance(x, (str, int)) for x in old_merged)):
            raise ValueError("not a list of tickets")
    except Exception:
        print("drift %s not_checked (the old_merged list could not be read)" % day)
        return 2
    board = shadow_daily.board_from_items(shadow_daily.load_json(a.board_json)) if a.board_json else (read_board or shadow_daily.read_board_live)(now)
    if board is None:
        print("drift %s not_checked (the board could not be read)" % day)
        return 2
    closed = drift.read_closed_log(a.closed_log) if a.closed_log else "none"
    kvl = kv_ledger.cli_open("drift-daily")
    if kvl is None:
        return 2
    try:
        out = run_kv(kvl, board, day, None if closed == "none" else closed or [], old_merged)
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    print(kv_line(day, out, closed, old_merged) + (" not_checked: closed log not read" if closed is None else ""))
    for x in out["not_checked"]:
        print(x)
    for t in out["merge_missing"]:
        print("merge_missing: ticket %s merged on GitHub, the KV row is below Merged" % t)
    for t in out["merged_unconfirmed"]:
        print("merged_unconfirmed: ticket %s is Merged/Released in the KV, not in old_merged" % t)
    return 2 if closed is None or out["not_checked"] else 0


def main(argv=None, read_board=None, clock=None):
    rc = heartbeat.print_cron_if_asked("drift_daily", argv, CHECKOUT)      # row 2033
    if rc is not None:
        return rc
    ap = argparse.ArgumentParser(description="W9-4g: the daily drift job")
    ap.add_argument("--db")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; read only; tower python only")
    ap.add_argument("--old-merged", dest="old_merged", help="with --kv: json list of tickets whose PR GitHub shows merged")
    ap.add_argument("--day")
    ap.add_argument("--board-json")
    ap.add_argument("--closed-log")
    ap.add_argument("--merged-json")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if not a.kv and not a.db:
        ap.error("--db is required (or --kv)")
    now = clock() if clock else datetime.datetime.now(DUBAI)
    day = a.day or now.strftime("%Y-%m-%d")
    if a.kv:
        return main_kv(a, now, day, read_board)
    if a.old_merged:
        print("drift %s not_checked (--old-merged is for --kv)" % day)
        return 2
    if not os.path.isfile(a.db):
        print("drift %s not_checked (the ledger file is not there)" % day)
        return 2
    board = shadow_daily.board_from_items(shadow_daily.load_json(a.board_json)) if a.board_json else (read_board or shadow_daily.read_board_live)(now)
    if board is None:
        print("drift %s not_checked (the board could not be read)" % day)
        return 2
    merged = None
    if a.merged_json:
        try:
            merged = shadow_daily.load_json(a.merged_json)
        except Exception:
            merged = None
        if not isinstance(merged, list):
            print("drift %s not_checked (the merged list could not be read)" % day)
            return 2
    closed = drift.read_closed_log(a.closed_log) if a.closed_log else "none"
    apply = a.apply and closed is not None      # no fallback list: write nothing
    kvl = None
    if apply and merged is not None:      # the merge goes to the KV, never to sqlite; no KV = nothing written, exit 2, no fallback
        kvl = kv_ledger.cli_open("drift-daily")
        if kvl is None:
            return 2
    try:
        return _run_db(a, board, merged, closed, apply, kvl, now, day)
    finally:
        if kvl is not None:
            kvl.close()


def _run_db(a, board, merged, closed, apply, kvl, now, day):
    with tempfile.TemporaryDirectory() as d:
        path = a.db
        if not apply:
            path = os.path.join(d, "copy.db")
            shutil.copyfile(a.db, path)
        try:
            con = db.migrate(db.connect(path))
            try:
                mrep = merge_step(con, merged, apply, int(now.timestamp()), kvl=kvl) if merged is not None else None
                out = drift.run_daily(con, board, None, day, int(now.timestamp()), closed=None if closed == "none" else closed or [])
            finally:
                con.close()
        except sqlite3.Error as e:
            print("drift %s not_checked (the ledger could not be used: %s)" % (day, e))
            return 2
    extra = "" if mrep is None else " merged=%d merge_written=%d merge_not_checked=%d" % (len(mrep["checked"]), mrep["writes"], len(mrep["not_checked"]))
    print(line(day, out, closed, apply) + extra)
    return 2 if closed is None else 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("drift_daily", main, os.environ.get("BIFROST_HEARTBEATS")))
