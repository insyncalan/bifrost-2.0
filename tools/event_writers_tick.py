#!/usr/bin/env python3
"""Row 2025 (G11, N7f): the scheduled caller of bifrost/event_writers.tick (BUILD_ROUND_LIMIT_HIT and QA_TIMEOUT). DRY by default.

    python3 tools/event_writers_tick.py --db LEDGER.db [--apply --live-file FILE]
    python3 tools/event_writers_tick.py --print-cron --db LEDGER.db [--python PATH] [--checkout DIR] [--logs-dir DIR]

Dry: the ledger is opened read-only, tick(live=False) runs, one `would write <EVENT> <ticket>` line per due event, then ONE summary line
    event_writers_tick live=<0|1> round_limit=<n> qa_timeout=<n> not_written=<n>
and the file is not changed. --apply needs --live-file FILE, a regular file a person made (no symlink, FIFO or folder); without it REFUSED, exit 2, nothing opened for writing.
With it the ledger (it must exist) is opened with db.migrate and tick(live=True) writes each event once (`wrote <EVENT> <ticket>`); a second run writes 0.
Exit 0 = done or nothing due, 2 = anything NOT CHECKED (a not_written entry, a --db that is missing, a FIFO, a folder, a symlink, not sqlite or not a ledger), REFUSED or a usage error. Never a traceback.
ONE LEDGER (ruling 30-11): the KV is the only ledger; this tool writes the SQLITE ledger. Whether a sqlite event reaches a KV row is NOT CHECKED, so there is no --kv mode and no crontab --apply line (R2, WO-M42342).
--print-cron only PRINTS two lines (the mkdir comment and the dry crontab line at minute 49 under flock and `timeout -k 10 600`); it installs nothing and never carries --apply.
NOT CHECKED: the tower python and the tower ledger path; no real KV, GitHub, wo.py, crontab or clock is used in the tests."""
import argparse
import os
import shlex
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import exit_tick  # noqa: E402  (open_regular, safe_line: the one copy)
import shadow_daily  # noqa: E402  (open_ledger: the read-only opener of a ledger file)
from bifrost import db, event_writers  # noqa: E402

CRON_MINUTE = 49      # not 7, 11, 14, 17, 20, 31, 37, 43
CRON_TIMEOUT = "timeout -k 10 600"
KV_REFUSED = "REFUSED: this tool has no --kv mode: the events are written to the sqlite ledger (--db)"
SWITCH_REFUSED = "REFUSED: --apply needs --live-file FILE and that file must exist"
EVENTS = (("round_limit", "BUILD_ROUND_LIMIT_HIT"), ("qa_timeout", "QA_TIMEOUT"))


def check_regular(path):
    """-> None, or the reason a --db or --live-file path is not a regular file (opened and closed at once: a FIFO cannot hang this)"""
    try:
        os.close(exit_tick.open_regular(path, os.O_RDONLY))
    except OSError as e:
        return "not a regular file that can be read (%s)" % (type(e).__name__)
    return None


def cron_lines(a):
    logs = a.logs_dir or os.path.join(os.path.dirname(os.path.abspath(a.db)), "logs")
    lock = os.path.join(os.path.dirname(os.path.abspath(a.db)), "event-writers-tick.cron.lock")
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "event_writers_tick.py")
    cmd = "%s %s --db %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.db))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "%d * * * * %s flock -n %s %s >> %s 2>&1" % (CRON_MINUTE, CRON_TIMEOUT, shlex.quote(lock), cmd, shlex.quote(os.path.join(logs, "event-writers-tick.out")))]


def main(argv=None, out=print, now=None):
    """a crash that is not a named case is NOT CHECKED, exit 2: never a traceback (KeyboardInterrupt and SystemExit pass)"""
    raw, out = out, (lambda x: raw(exit_tick.safe_line(x)))
    args = list(sys.argv[1:] if argv is None else argv)
    if any(x == "--kv" or x.startswith("--kv=") for x in args):
        out(KV_REFUSED)
        return 2
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--live-file")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--checkout")
    ap.add_argument("--logs-dir")
    try:
        a = ap.parse_args(args)
    except SystemExit:
        return 2
    if a.print_cron:
        if a.apply:
            out("REFUSED: --print-cron never takes --apply")
            return 2
        for ln in cron_lines(a):
            out(ln)
        return 0
    if a.apply and not (a.live_file and check_regular(a.live_file) is None):
        out(SWITCH_REFUSED)
        return 2
    why = check_regular(a.db)
    if why:
        out("NOT CHECKED: --db %s: %s" % (a.db, why))
        return 2
    con = None
    try:
        if a.apply:
            con = db.migrate(db.connect(a.db))
        else:
            con = shadow_daily.open_ledger(a.db)
            if con is None:
                out("NOT CHECKED: --db %s: not a sqlite ledger file" % a.db)
                return 2
        rep = event_writers.tick(con, int(now if now is not None else time.time()), live=a.apply)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: --db %s: %s" % (a.db, type(e).__name__))
        return 2
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:      # noqa: BLE001
                pass
    verb = "wrote" if rep["live"] else "would write"
    for key, name in EVENTS:
        for t in rep[key]:
            out("%s %s %s" % (verb, name, t))
    for n in rep["not_written"]:
        out("NOT CHECKED: %s: %s: %s" % (n["ticket"], n["event"], str(n["why"]).replace("NOT CHECKED: ", "", 1)))
    out("event_writers_tick live=%d round_limit=%d qa_timeout=%d not_written=%d" % (1 if rep["live"] else 0, len(rep["round_limit"]), len(rep["qa_timeout"]), len(rep["not_written"])))
    return 2 if rep["not_written"] else 0


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("event_writers_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
