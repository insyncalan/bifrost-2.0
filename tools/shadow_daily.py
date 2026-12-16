#!/usr/bin/env python3
"""W9-2c: the daily shadow runner. One run = one day: it reads the engine's ledger and the board, compares them with the Keeper side, writes the day file and prints ONE verdict line.

    python3 tools/shadow_daily.py --kv [--day YYYY-MM-DD] [--keeper-json FILE] [--board-json FILE] [--state-dir DIR]

It writes NOTHING to the board and NOTHING to the ledger (the ledger is opened read-only); its only write is the day file in the state dir (reasons.json and drills.json are only read).
Exit 0 = the day is clean (explained differences only), 1 = an unexplained difference, 2 = NOT CHECKED (a side could not be read; the clean-day count restarts, as for a diff).
Inputs
  ledger      --db (or env BIFROST_DB): the engine's sqlite file. The live path on the tower is NOT CHECKED: the installer sets it.
  board       --board-json FILE (a list of project items, the fixture or a saved copy) or, without it, the live read: Dum-E READ project.items.list {project: 3} (requester 'shadow', a fresh key per run,
              ok only on done/noop), then the full list from the ISSUEBODY copy `project.items.3` (python ~/wo/dume_store.py get project.items.3). Kept: type 'Issue' of repository insyncalan/clark-plan.
              board[str(number)] = {"status": the Status text, "release": the Release text or None}. The 'shadow' requester is not in the allow file until the tower lead adds it: NOT CHECKED live.
  keeper side --keeper-json FILE {"tickets": {ticket: {"stage", "release"}}, "events": [ids] | null, "writes": [...] | null}. Events are compared by COUNT per day (github: ids only, ruled 28-11): the Keeper's ids are its own and need not equal the engine's. The engine side's events are those of the RUN DAY only (Dubai day of the event time, shadow.engine_side(..., day)), so the Keeper's ids must be that day's too. Nothing records Keeper's per-day events or writes today:
              null = NOT CHECKED, the day is not_checked (a made-up empty list would fake a clean day). No file = not_checked.
  state dir   --state-dir (default ~/wo/state/shadow): <day>.json = the compare_day result (+ "verdict"), reasons.json {"kind|key": reason} written BEFORE the run, drills.json [{"name","staged","day"}].
A day is recorded ONCE: an UNEXPLAINED day file is final (exit 2 "day already recorded as unexplained"); a not_checked day file is replaced only by a clean same-day re-run, and the day file then says "replaced": "not_checked at <time>".
Board read: one project Issue without a string Status makes the WHOLE board unreadable (None) and the day not_checked (kept on purpose: safe; the first live run is read by eye).
The streak and the drills seen are counted from the day files in the state dir, in date order. The Status texts of the board that are not a Status text of transitions.json are listed in the line (the first live run must be read by eye).
--kv: the live KV (bucket ITEMS, kv_ledger.cli_open('shadow-daily'); tower python) instead of --db, READ ONLY, and NO day file is written (the sqlite run is the one that records a day). --kv with --db is REFUSED (exit 2). The engine side is the rows' stage by name (kv_ledger.row_engine_stage; KV 7 = Merged, 8 = Released, sub_state refines 3..6; a 3..6 row with no sub_state is a provisional read), the release is the row's `release` of a Released ticket, the would-be writes are the fixes against the board.
  The KV holds NO event log: the github event COUNT is NOT CHECKED (the Keeper's events are not compared), so a KV day is never "clean": the line says NOT_CHECKED (or UNEXPLAINED when a stage/release/write differs) and the exit is 2 whenever a NOT CHECKED line exists (always, for the events). A key whose read failed, a stage outside 0..8, a (stage, sub_state) pair outside the rules and a Released row with no readable release are NOT CHECKED and left out of BOTH sides. The Keeper side and the board are still caller-supplied (--keeper-json, --board-json or the live Dum-E board read); absent = NOT CHECKED with the reason.
--print-cron [--python P] [--checkout C] (row 2033): prints the one cron line (the job's `at` from heartbeat.JOBS, python, this tool; no argument, no --apply) and nothing else; it installs and writes nothing.
LIMIT: the live board read and the allow rule are NOT CHECKED against the tower; the tests use fixtures and no network."""
import argparse
import pathlib
import re
import datetime
import json
import os
import sqlite3
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import drift, heartbeat, kv_ledger, shadow  # noqa: E402

PLAN_REPO = "insyncalan/clark-plan"
EVENTS_NC = "NOT CHECKED: events: the KV holds no event log, the github event count is not compared"
HOME = os.path.expanduser("~")


def board_from_items(items, unique=False):
    """The project items (a list) -> {str(number): {"status", "release"}}; None when the list or an item is not readable (with unique=True also when two cards hold one issue). Only Issues of the plan repo are tickets."""
    if not isinstance(items, list):
        return None
    out = {}
    for it in items:
        if not isinstance(it, dict):
            return None
        c = it.get("content") if isinstance(it.get("content"), dict) else {}
        if it.get("type") != "Issue" or c.get("repository") != PLAN_REPO:
            continue
        n = c.get("number")
        if not isinstance(n, int) or isinstance(n, bool) or not isinstance(it.get("status"), str):
            return None
        rel = it.get("release")
        if rel is not None and not isinstance(rel, str):
            return None
        if unique and str(n) in out:      # row 2194: unique=True (drift_hourly): two cards for one issue are NOT CHECKED, the last must not silently win
            return None
        out[str(n)] = {"status": it["status"], "release": rel or None}
    return out


def read_board_live(now, run=subprocess.run, unique=False):
    """Dum-E READ project.items.list, then the full list from the ISSUEBODY copy. None when any step failed (never a guess)."""
    try:
        sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
        import dume_client
        key = "shadow:items:%s" % now.strftime("%Y%m%d:%H%M")
        res = dume_client.send("project.items.list", "plan", "", {"project": 3}, "shadow", key)
        if not dume_client.ok(res):
            return None
        r = run([sys.executable, os.path.join(HOME, "wo", "dume_store.py"), "get", "project.items.3"], capture_output=True, text=True, timeout=120)
        doc = json.loads(r.stdout)
        return board_from_items(json.loads(doc["body"]), unique)
    except Exception:      # noqa: BLE001  (an unreadable board is not_checked)
        return None


def open_ledger(path):
    """Read-only handle on the engine's sqlite file; None when it is not there or not a ledger."""
    if not path or not os.path.isfile(path):
        return None
    try:
        con = sqlite3.connect(pathlib.Path(path).resolve().as_uri() + "?mode=ro", uri=True)      # as_uri: a path with ? or # is quoted, not read as a URI part
        con.row_factory = sqlite3.Row
        con.execute("SELECT 1 FROM ticket_state LIMIT 1")
        return con
    except sqlite3.Error:
        return None


def _open_regular(path):
    """open a text file only if it is a regular file (a FIFO would block the open forever; a symlink is refused): the repo helper exit_tick.open_regular. Raises OSError."""
    import exit_tick
    return open(exit_tick.open_regular(path, os.O_RDONLY))


def duplicate_cards(items):
    """{ticket} with more than one Issue card of the plan repo on the items list (a set: empty = none, so `if duplicate_cards(items)` is the row 2194 check of drift_hourly; the board dict keeps one card: such a ticket gets no order, row 2183: merge_tick uses it too). Anything unreadable (an item that is not a dict, a bool or non-int number) is skipped, never an error."""
    seen, dup = set(), set()
    for it in items if isinstance(items, list) else []:
        c = it.get("content") if isinstance(it, dict) and isinstance(it.get("content"), dict) else {}
        if isinstance(it, dict) and it.get("type") == "Issue" and c.get("repository") == PLAN_REPO and isinstance(c.get("number"), int) and not isinstance(c.get("number"), bool):
            (dup if str(c["number"]) in seen else seen).add(str(c["number"]))
    return dup


def _safe(x):
    """row 2193: one printable line (a newline in a board Status text must not forge a second summary line): the repo helper exit_tick.safe_line"""
    import exit_tick
    t = exit_tick.safe_line(x)
    t = re.sub("[\x80-\x9f\u2028\u2029]", lambda m: ("\\x%02x" if ord(m.group()) < 256 else "\\u%04x") % ord(m.group()), t)      # row 2279: the C1 controls (U+0085 is a line break to some readers) and U+2028 / U+2029 are escaped too
    return t if len(t) <= 500 else t[:497] + "..."      # row 2279: one short line, never the whole of a long board text


def load_json(path, default=None):
    try:
        with _open_regular(path) as f:
            return json.load(f)
    except (OSError, ValueError, RecursionError, MemoryError):      # row 2183: a file nested too deep is NOT CHECKED for that file, never a crash
        return default


def keeper_side(path):
    """The Keeper side from its file. A missing file, junk or a null events/writes -> None (the compare then says not_checked)."""
    side = load_json(path) if path else None
    return side if isinstance(side, dict) else None


def _real_date(v):
    """row 2279: True for a real calendar date YYYY-MM-DD (2026-13-45 is not one)"""
    try:
        datetime.date.fromisoformat(v)
        return True
    except ValueError:
        return False


def _sweep_orphans(state_dir, day, now=None):
    """row 2279: a run killed between the temp write and the rename leaves <day>.json.<pid>.tmp. Remove such a file of THIS day when it is older than 1 hour (a younger one may belong to a run that overlaps); nothing else is touched. Errors are ignored."""
    import stat
    now = time.time() if now is None else now
    try:
        names = os.listdir(state_dir)
    except OSError:
        return
    for n in names:
        if not re.fullmatch(re.escape(day) + r"\.json\.[0-9]+\.tmp", n):
            continue
        p = os.path.join(state_dir, n)
        try:
            st = os.lstat(p)
            if stat.S_ISREG(st.st_mode) and now - st.st_mtime > 3600:
                os.remove(p)
        except OSError:
            pass


def history(state_dir, day):
    """The day results in the state dir before `day`, in date order."""
    out = []
    try:
        names = sorted(n for n in os.listdir(state_dir) if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.json", n) and _real_date(n[:-5]) and n[:-5] < day)      # row 2193: only a regular <YYYY-MM-DD>.json counts (a copy file does not)
    except OSError:
        return out
    for n in names:
        r = load_json(os.path.join(state_dir, n))
        if isinstance(r, dict) and r.get("status") in ("clean", "unexplained", "not_checked") and isinstance(r.get("day"), str):
            out.append(r)
    return fill_gaps(out, day)


def fill_gaps(results, day):
    """A day with no file is a day not checked: one not_checked entry per missing date between the day files and up to `day`, so the streak counts consecutive dates only."""
    out, one = [], datetime.timedelta(days=1)
    try:
        for r in results:
            d = datetime.date.fromisoformat(r["day"])
            while out and datetime.date.fromisoformat(out[-1]["day"]) + one < d:
                out.append({"day": (datetime.date.fromisoformat(out[-1]["day"]) + one).isoformat(), "status": "not_checked", "diffs": [], "missing": True})
            out.append(r)
        end = datetime.date.fromisoformat(day)
        while out and datetime.date.fromisoformat(out[-1]["day"]) + one < end:
            out.append({"day": (datetime.date.fromisoformat(out[-1]["day"]) + one).isoformat(), "status": "not_checked", "diffs": [], "missing": True})
    except ValueError:
        return results      # a day name that is not a date: keep the files as they are
    return out


def kv_engine_side(rows, board):
    """PURE. The engine side from rows = {ticket: KV row dict}: -> {"tickets", "writes", "skip": set, "not_checked": [text]}. A row outside the rules or a Released row with no readable release is in `skip` and not_checked (never guessed). Writes are the fixes against `board` (a dict; None -> no writes)."""
    tickets, want, skip, nc = {}, {}, set(), []
    for t, r in sorted(rows.items(), key=lambda kv: (len(str(kv[0])), str(kv[0]))):
        if not isinstance(r, dict):
            nc.append("NOT CHECKED: ticket %s: the KV row is not a dict" % t)      # row 2193: said, as event_writers_tick does
            skip.add(str(t))
            continue
        try:
            st = kv_ledger.row_engine_stage(r, t)[0]
        except kv_ledger.NotChecked as e:
            nc.append("NOT CHECKED: %s" % e)
            skip.add(str(t))
            continue
        text = drift.STATUS["4R"] if r.get("sub_state") == "rework" else drift.STATUS[str(st)]
        rel = None
        if st == 6:
            rel = drift.norm_release(r.get("release"))
            if rel is None or rel == drift.UNREAD:
                nc.append("NOT CHECKED: ticket %s: no readable release in its KV row" % t)
                skip.add(str(t))
                continue
        tickets[str(t)] = {"stage": text, "release": rel}
        want[str(t)] = text
    writes = [{"ticket": d["ticket"], "field": "status", "value": d["ledger"]} for d in drift.compare(want, board) if d["kind"] == "fix"] if isinstance(board, dict) else []
    return {"tickets": tickets, "writes": writes, "skip": skip, "not_checked": nc}


def kv_day(day, rows, board, keeper, explained=None):
    """PURE. The day over KV rows: -> {"day", "status": "unexplained"|"not_checked", "diffs", "not_checked": [text]}. Never "clean": the KV has no event log, the events are NOT CHECKED and are left out of the compare on both sides."""
    side = kv_engine_side(rows, board)
    nc = [EVENTS_NC] + side["not_checked"]
    if board is None:
        nc.append("NOT CHECKED: board not read")
    if not isinstance(keeper, dict) or not isinstance(keeper.get("tickets"), dict):
        nc.append("NOT CHECKED: keeper side not read")
        return {"day": day, "status": "not_checked", "diffs": [], "not_checked": nc}
    k = dict(keeper, events=[], tickets={t: v for t, v in keeper["tickets"].items() if str(t) not in side["skip"]})
    res = shadow.compare_day(day, {"tickets": side["tickets"], "events": [], "writes": side["writes"]} if board is not None else None, k, explained)
    if res["status"] == "not_checked" and board is not None:
        nc.append("NOT CHECKED: keeper side has a null or unreadable tickets/writes")
    return {"day": day, "status": "unexplained" if res["status"] == "unexplained" else "not_checked", "diffs": res["diffs"], "not_checked": nc}


def run_kv(kvl, day, board, keeper, explained):
    """I/O wrapper: the one read is kvl.rows(); keys it could not read come back as NOT CHECKED lines. Writes nothing."""
    rows = kvl.rows()
    out = kv_day(day, rows, board, keeper, explained)
    out["not_checked"] = kvl.failed_lines() + out["not_checked"]
    return out


def main_kv(a):
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=4)))
    day = a.day or now.strftime("%Y-%m-%d")
    board = board_from_items(load_json(a.board_json)) if a.board_json else read_board_live(now)
    keeper = keeper_side(a.keeper_json)
    reasons = load_json(os.path.join(a.state_dir, "reasons.json"), {})
    explained = {tuple(k.split("|", 1)): v for k, v in reasons.items() if isinstance(k, str) and "|" in k} if isinstance(reasons, dict) else {}
    kvl = kv_ledger.cli_open("shadow-daily")
    if kvl is None:
        return 2
    try:
        out = run_kv(kvl, day, board, keeper, explained)
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    drills = load_json(os.path.join(a.state_dir, "drills.json"), [])
    st = shadow.status(history(a.state_dir, day) + [{"day": day, "status": out["status"], "diffs": out["diffs"]}], drills if isinstance(drills, list) else [])
    why = [n for n, v in (("board", board), ("keeper side", keeper)) if v is None]
    odd = sorted({b["status"] for b in (board or {}).values() if b["status"] not in drift.STATUS.values()})
    print(_safe("shadow %s kv %s diffs=%d unexplained=%d streak=%d/%d drills_missing=%s%s%s not_checked=%d read-only" % (
        day, out["status"].upper(), len(out["diffs"]), sum(1 for d in out["diffs"] if d["explained"] is None), st["streak"], st["needed"], ",".join(st["drills_missing"]) or "none",
        (" not_read=" + ",".join(why)) if why else "", (" unknown_status=" + "|".join(odd)) if odd else "", len(out["not_checked"]))))
    for x in out["not_checked"]:
        print(_safe(x))
    return 2


def run(args, now=None, read_board=None):
    now = now or datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=4)))      # Dubai
    day = args.day or now.strftime("%Y-%m-%d")
    con = open_ledger(args.db)
    if args.board_json:
        board = board_from_items(load_json(args.board_json))
    else:
        board = (read_board or read_board_live)(now)
    engine = shadow.engine_side(con, board, day) if con is not None and board is not None else None
    keeper = keeper_side(args.keeper_json)
    reasons = load_json(os.path.join(args.state_dir, "reasons.json"), {})
    explained = {tuple(k.split("|", 1)): v for k, v in reasons.items() if isinstance(k, str) and "|" in k} if isinstance(reasons, dict) else {}
    result = shadow.compare_day(day, engine, keeper, explained)
    why = [n for n, v in (("ledger", con), ("board", board), ("keeper side", keeper)) if v is None]
    empty = []      # row 2193: an input that holds nothing proves nothing: never CLEAN (a real difference stays unexplained)
    if engine is not None and not engine["tickets"]:
        empty.append("empty ledger")
    if board is not None and not board:
        empty.append("empty board")
    if keeper is not None and isinstance(keeper.get("tickets"), dict) and not keeper["tickets"]:
        empty.append("empty keeper side")
    if empty and result["status"] == "clean":
        result = dict(result, status="not_checked")
        why = empty
    if result["status"] == "not_checked" and not why:
        why = ["a side with a null or unreadable events/writes/tickets"]
    results = history(args.state_dir, day) + [result]
    drills = load_json(os.path.join(args.state_dir, "drills.json"), [])
    st = shadow.status(results, drills if isinstance(drills, list) else [])
    odd = sorted({b["status"] for b in (board or {}).values() if b["status"] not in drift.STATUS.values()})
    unexplained = sum(1 for d in result["diffs"] if d["explained"] is None)
    line = _safe("shadow %s %s diffs=%d unexplained=%d streak=%d/%d drills_missing=%s%s%s" % (
        day, result["status"].upper(), len(result["diffs"]), unexplained, st["streak"], st["needed"], ",".join(st["drills_missing"]) or "none",
        (" not_read=" + ",".join(why)) if why else "", (" unknown_status=" + "|".join(odd)) if odd else ""))
    result = dict(result, verdict=line, status_of_shadow=st)
    os.makedirs(args.state_dir, exist_ok=True)
    day_path = os.path.join(args.state_dir, day + ".json")
    old = load_json(day_path)
    if os.path.lexists(day_path) and not isinstance(old, dict):
        print("shadow %s NOT_RECORDED day file exists but cannot be read" % day)      # row 2193: a cut-short day file is never silently rebuilt as CLEAN
        return 2
    result = dict(result, recorded_at=now.strftime("%H:%M"))
    if isinstance(old, dict) and old.get("status") == "not_checked" and result["status"] == "clean":
        result["replaced"] = "not_checked at %s" % (old.get("recorded_at") or "unknown time")      # ruling: a blip must not cost the day, so ONE clean same-day re-run replaces a not_checked day (and says so)
    elif isinstance(old, dict) and old.get("status") == "clean" and result["status"] == "not_checked":
        print("shadow %s NOT_RECORDED day already recorded as clean, this run was not_checked (%s)" % (day, ",".join(why) or "a side unreadable"))      # row 2193: a clean day is not overwritten by a transient failure
        return 2
    elif isinstance(old, dict) and old.get("status") in ("unexplained", "not_checked") and (old.get("status"), old.get("diffs")) != (result["status"], result["diffs"]):
        print("shadow %s NOT_RECORDED day already recorded as %s" % (day, old["status"]))      # a day is recorded ONCE: an unexplained day is final, a not_checked day only gives way to a clean re-run (an identical re-run and a clean day are allowed)
        return 2
    _sweep_orphans(args.state_dir, day)
    tmp = os.path.join(args.state_dir, "%s.json.%d.tmp" % (day, os.getpid()))      # row 2193: the pid, so two overlapping runs never share a temp file
    with open(tmp, "w") as f:
        json.dump(result, f, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(args.state_dir, day + ".json"))
    print(line)
    return {"clean": 0, "unexplained": 1}.get(result["status"], 2)


def _day(v):
    """--day: exactly YYYY-MM-DD and a real date; anything else is an argparse usage error (exit 2), before any file name is built."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v):
        raise argparse.ArgumentTypeError("not a date YYYY-MM-DD")
    try:
        datetime.date.fromisoformat(v)
    except ValueError:
        raise argparse.ArgumentTypeError("not a date YYYY-MM-DD") from None
    return v


DB_RETIRED = "REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing opened, nothing written"      # row 2358, the row 2336 text


def main(argv=None):
    rc = heartbeat.print_cron_if_asked("shadow_daily", argv, CHECKOUT)      # row 2033
    if rc is not None:
        return rc
    ap = argparse.ArgumentParser(description="W9-2c daily shadow runner")
    ap.add_argument("--db")      # BIFROST_DB is the default of the sqlite path only: with --kv it is not read
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; read only; tower python only")
    ap.add_argument("--day", type=_day)      # row 2044 AP2: the day goes into a state file name
    ap.add_argument("--keeper-json")
    ap.add_argument("--board-json")
    ap.add_argument("--state-dir", default=os.path.join(HOME, "wo", "state", "shadow"))
    try:
        a = ap.parse_args(argv)
        if a.kv:
            rc = kv_ledger.refuse_cli(True, a.db)
            return main_kv(a) if rc is None else rc
        print(DB_RETIRED if a.db else "NOT CHECKED: --kv is required (the SQLite --db path is retired, row 2336)", file=sys.stderr)
        return 2
    except SystemExit:
        raise
    except Exception as e:      # noqa: BLE001  (a crash is NOT CHECKED, never a clean or a diff)
        print("shadow NOT_CHECKED crash: %s" % type(e).__name__)
        return 2


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("shadow_daily", main, os.environ.get("BIFROST_HEARTBEATS")))
