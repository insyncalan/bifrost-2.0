#!/usr/bin/env python3
"""W9-2c: the daily shadow runner. One run = one day: it reads the engine's ledger and the board, compares them with the Keeper side, writes the day file and prints ONE verdict line.

    python3 tools/shadow_daily.py --db LEDGER [--day YYYY-MM-DD] [--keeper-json FILE] [--board-json FILE] [--state-dir DIR]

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
LIMIT: the live board read and the allow rule are NOT CHECKED against the tower; the tests use fixtures and no network."""
import argparse
import pathlib
import datetime
import json
import os
import sqlite3
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import drift, shadow  # noqa: E402

PLAN_REPO = "insyncalan/clark-plan"
HOME = os.path.expanduser("~")


def board_from_items(items):
    """The project items (a list) -> {str(number): {"status", "release"}}; None when the list or an item is not readable. Only Issues of the plan repo are tickets."""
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
        out[str(n)] = {"status": it["status"], "release": rel or None}
    return out


def read_board_live(now, run=subprocess.run):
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
        return board_from_items(json.loads(doc["body"]))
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


def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def keeper_side(path):
    """The Keeper side from its file. A missing file, junk or a null events/writes -> None (the compare then says not_checked)."""
    side = load_json(path) if path else None
    return side if isinstance(side, dict) else None


def history(state_dir, day):
    """The day results in the state dir before `day`, in date order."""
    out = []
    try:
        names = sorted(n for n in os.listdir(state_dir) if n.endswith(".json") and n[:-5] < day and n[:4].isdigit())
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
    if result["status"] == "not_checked" and not why:
        why = ["a side with a null or unreadable events/writes/tickets"]
    results = history(args.state_dir, day) + [result]
    drills = load_json(os.path.join(args.state_dir, "drills.json"), [])
    st = shadow.status(results, drills if isinstance(drills, list) else [])
    odd = sorted({b["status"] for b in (board or {}).values() if b["status"] not in drift.STATUS.values()})
    unexplained = sum(1 for d in result["diffs"] if d["explained"] is None)
    line = "shadow %s %s diffs=%d unexplained=%d streak=%d/%d drills_missing=%s%s%s" % (
        day, result["status"].upper(), len(result["diffs"]), unexplained, st["streak"], st["needed"], ",".join(st["drills_missing"]) or "none",
        (" not_read=" + ",".join(why)) if why else "", (" unknown_status=" + "|".join(odd)) if odd else "")
    result = dict(result, verdict=line, status_of_shadow=st)
    os.makedirs(args.state_dir, exist_ok=True)
    old = load_json(os.path.join(args.state_dir, day + ".json"))
    result = dict(result, recorded_at=now.strftime("%H:%M"))
    if isinstance(old, dict) and old.get("status") == "not_checked" and result["status"] == "clean":
        result["replaced"] = "not_checked at %s" % (old.get("recorded_at") or "unknown time")      # ruling: a blip must not cost the day, so ONE clean same-day re-run replaces a not_checked day (and says so)
    elif isinstance(old, dict) and old.get("status") in ("unexplained", "not_checked") and (old.get("status"), old.get("diffs")) != (result["status"], result["diffs"]):
        print("shadow %s NOT_RECORDED day already recorded as %s" % (day, old["status"]))      # a day is recorded ONCE: an unexplained day is final, a not_checked day only gives way to a clean re-run (an identical re-run and a clean day are allowed)
        return 2
    tmp = os.path.join(args.state_dir, day + ".json.tmp")
    with open(tmp, "w") as f:
        json.dump(result, f, indent=1, sort_keys=True)
    os.replace(tmp, os.path.join(args.state_dir, day + ".json"))
    print(line)
    return {"clean": 0, "unexplained": 1}.get(result["status"], 2)


def main(argv=None):
    ap = argparse.ArgumentParser(description="W9-2c daily shadow runner")
    ap.add_argument("--db", default=os.environ.get("BIFROST_DB"))
    ap.add_argument("--day")
    ap.add_argument("--keeper-json")
    ap.add_argument("--board-json")
    ap.add_argument("--state-dir", default=os.path.join(HOME, "wo", "state", "shadow"))
    try:
        return run(ap.parse_args(argv))
    except SystemExit:
        raise
    except Exception as e:      # noqa: BLE001  (a crash is NOT CHECKED, never a clean or a diff)
        print("shadow NOT_CHECKED crash: %s" % type(e).__name__)
        return 2


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("shadow_daily", main, os.environ.get("BIFROST_HEARTBEATS")))
