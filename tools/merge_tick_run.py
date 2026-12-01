#!/usr/bin/env python3
"""merge_tick_run: the one hourly entry that turns a poll into KV merge records and a board sweep (G11 row R1, plan row 1886). It decides nothing about WHICH pr merges (the queue label and the merge queue do that); it records merges that already happened.

    python3 tools/merge_tick_run.py --repo OWNER/NAME --state-dir DIR [--plan-repo OWNER/NAME] [--requester NAME] [--board-json FILE] [--options FILE] [--status-field ID] [--send]
    python3 tools/merge_tick_run.py --print-cron --repo OWNER/NAME --state-dir DIR [--python PATH] [--logs-dir DIR] [--checkout DIR]

One run: (1) lock (a held lock = one line, exit 0, nothing done); (2) tools/poll_events.main with its state in DIR/poll.json: each event line is put into DIR/merge-events.json (a json list, dedup on event_id, newest 500 kept, atomic tmp + os.replace) AT THE MOMENT it is printed, i.e. before poll_events saves its own state, so a crash never loses an event;
(3) tools/merge_tick.main --kv --events DIR/merge-events.json [--board-json ...] (the pending list is offered every run: a merge already on the KV writes 0, a merge the KV refused is offered again); (4) one run line:
    merge-tick-run <ts Dubai> poll=<status> events=<n> written=<n> sweep_orders=<n> sent=<n> exit=<code>
The board sweep is DRY unless --send is given or the send file exists (default DIR/merge-tick.send). The field id and the option ids are never in this file: --status-field and --options (default DIR/board-options.json); the items list is DIR/items.json (--board-json), filled by whoever reads the board (this tool never calls the board).
There is NO send file and no way to send except the explicit --send flag; the printed cron line never carries --send (sending is a decision typed into the crontab by a person). A send problem (--send with no --status-field, an options file that is missing, empty or not a json object) NEVER stops the merge recording: the run still polls and records merges, skips only the board sweep, prints "REFUSED: sweep not sent ..." and exits 2.
--print-cron only PRINTS two lines, a comment line with the `mkdir -p LOGS` to run once by hand and the hourly crontab line (logs default DIR/logs); it installs nothing, opens nothing, writes nothing. A normal run creates DIR/logs (os.makedirs, exist_ok) and nothing else outside DIR; --logs-dir is never created by the runner.
An empty first poll writes no event and never touches an existing pending file; it says "poll returned no events" and records 0.
Exit 0 = ok (or lock held), 1 = REFUSED before anything is polled or written (bad arguments, --state-dir not a folder), 2 = anything NOT CHECKED (poll failed or gap, board items not read, the KV not reachable, a merge refused). A part that fails is NOT CHECKED for that part only; the others still run.
LIMIT: not run against the live KV, the live poll or the live board (NOT CHECKED here); the tower python, crontab and timezone are NOT CHECKED."""
import argparse
import contextlib
import datetime
import fcntl
import io
import json
import os
import re
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
import merge_tick  # noqa: E402
import poll_events  # noqa: E402
import shadow_daily  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
KEEP = 500          # newest events kept in the pending file
CRON_MINUTE = 7     # the feed uses 3,8,13,...: this one is off its minutes


def atomic_write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, sort_keys=True)
    os.replace(tmp, path)


def _key(e):
    return e.get("event_id") if isinstance(e, dict) and e.get("event_id") is not None else json.dumps(e, sort_keys=True)


def load_pending(path):
    """-> the list, [] when the file is not there yet; raises ValueError when it is there and not a json list (never overwritten then)."""
    if not os.path.isfile(path):
        return []
    with open(path) as f:
        v = json.load(f)
    if not isinstance(v, list):
        raise ValueError("not a list")
    return v


def add_event(pending, ev):
    """dedup on the event id (a repeat replaces nothing); keep the newest KEEP. True when it was new."""
    if any(_key(x) == _key(ev) for x in pending):
        return False
    pending.append(ev)
    del pending[:-KEEP]
    return True


def logs_dir(a):
    return a.logs_dir or os.path.join(a.state_dir, "logs")


def cron_lines(a):
    """-> [comment line with the one-time mkdir, the crontab line]."""
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs_dir(a)), cron_line(a)]


def cron_line(a):
    lock = os.path.join(a.state_dir, "merge-tick.cron.lock")
    logs = logs_dir(a)
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "merge_tick_run.py")
    cmd = "%s %s --repo %s --state-dir %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.repo), shlex.quote(a.state_dir))
    return "%d * * * * flock -n %s %s >> %s 2>&1" % (CRON_MINUTE, shlex.quote(lock), cmd, shlex.quote(os.path.join(logs, "merge-tick.out")))


def counters(text):
    w = re.search(r"merge tick written=(\d+)", text)
    s = re.search(r"board sweep (?:send|dry-run) orders=(\d+) sent=(\d+)", text)
    return (w.group(1) if w else "-", s.group(1) if s else "-", s.group(2) if s else "-")


def main(argv=None, fetch=None, opener=None, client=None, out=print, now=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True, help="the repo whose events are polled")
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--plan-repo")
    ap.add_argument("--requester", default="poller")
    ap.add_argument("--board-json", help="default STATE/items.json")
    ap.add_argument("--options", help="default STATE/board-options.json")
    ap.add_argument("--status-field", type=int)
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 1
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    sd = a.state_dir
    pend_p, board_p = os.path.join(sd, "merge-events.json"), a.board_json or os.path.join(sd, "items.json")
    opt_p = a.options or os.path.join(sd, "board-options.json")
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 1
    if not a.logs_dir:
        os.makedirs(os.path.join(sd, "logs"), exist_ok=True)      # the default logs dir only; --logs-dir is never created here
    lock = open(os.path.join(sd, "merge-tick.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        out("merge-tick-run busy: another run holds the lock, nothing done")
        lock.close()
        return 0
    try:
        return _run(a, a.send, pend_p, board_p, opt_p, fetch, opener, client, out, now)
    finally:
        lock.close()


def _run(a, send, pend_p, board_p, opt_p, fetch, opener, client, out, now):
    sd = a.state_dir
    rc = 0
    sweep_on = True
    if send:      # a send problem never stops the merge recording: it only switches the sweep off
        opts = shadow_daily.load_json(opt_p) if os.path.isfile(opt_p) else None
        if a.status_field is None or not isinstance(opts, dict) or not opts:
            out("REFUSED: sweep not sent: --send needs --status-field and a readable, non-empty options file %s (merges are still recorded, board sweep skipped, NOT CHECKED)" % opt_p)
            sweep_on, rc = False, 2
    try:
        pending = load_pending(pend_p)
    except (OSError, ValueError) as e:
        out("NOT CHECKED: pending events file %s: %s (not overwritten, nothing polled, nothing written)" % (pend_p, e))
        out("merge-tick-run %s poll=- events=- written=- sweep_orders=- sent=- exit=2" % datetime.datetime.now(DUBAI).strftime("%Y-%m-%d %H:%M"))
        return 2
    # 1. poll: every event line goes into the pending file BEFORE poll_events saves its state
    status = {"v": "not_checked"}

    def take(line):
        if line.startswith("{"):
            try:
                ev = json.loads(line)
            except ValueError:
                out("NOT CHECKED: one poll line is not json, that event skipped")
                return
            if isinstance(ev, dict) and add_event(pending, ev):
                atomic_write(pend_p, pending)
        elif line.startswith("poll "):
            status["v"] = line.split()[1]
    pargv = ["--repo", a.repo, "--state-file", os.path.join(sd, "poll.json"), "--requester", a.requester] + (["--plan-repo", a.plan_repo] if a.plan_repo else [])
    try:
        prc = poll_events.main(pargv, fetch=fetch, out=take)
    except Exception as e:      # noqa: BLE001  (a crashed poll is NOT CHECKED, the pending file still runs)
        out("NOT CHECKED: poll crashed (%s)" % type(e).__name__)
        prc = 2
    if prc != 0:
        out("NOT CHECKED: poll %s (exit %s): this run's new events may be missing; the pending file is still processed" % (status["v"], prc))
        rc = 2
    if not os.path.isfile(pend_p):
        atomic_write(pend_p, pending)
    if prc == 0 and not pending:
        out("poll returned no events: nothing recorded")
    # 2. tick, with the board only when its items are readable (a bad board file must not stop the merges)
    targv = ["--kv", "--events", pend_p]
    items = shadow_daily.load_json(board_p) if os.path.isfile(board_p) else None
    if not sweep_on:
        pass
    elif shadow_daily.board_from_items(items) is None:
        out("NOT CHECKED: board items not read, sweep skipped")
        rc = 2
    else:
        targv += ["--board-json", board_p]
        if os.path.isfile(opt_p):
            targv += ["--options", opt_p]
        if a.status_field is not None:
            targv += ["--status-field", str(a.status_field)]
        if send:
            targv.append("--send")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        trc = merge_tick.main(targv, opener=opener, client=client)
    text = buf.getvalue()
    if text:
        out(text.rstrip("\n"))
    if trc == 1:
        rc = max(rc, 1)
    elif trc != 0:
        rc = 2
    w, so, sn = counters(text)
    ts = (now or datetime.datetime.now(DUBAI)).strftime("%Y-%m-%d %H:%M")
    out("merge-tick-run %s poll=%s events=%d written=%s sweep_orders=%s sent=%s exit=%d" % (ts, status["v"], len(pending), w, so, sn, rc))
    return rc


if __name__ == "__main__":
    sys.exit(main())
