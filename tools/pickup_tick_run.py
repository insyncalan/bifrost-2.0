#!/usr/bin/env python3
"""pickup_tick_run (row 1925): one scheduled run of tools/pickup_path.py --kv, dry first, then one logged live command.

    python3 tools/pickup_tick_run.py --state-dir DIR --queue FILE --quote WORDS [--checkout DIR] [--python PATH] [--claims FILE] [--deps FILE] [--files FILE] [--bodies FILE] [--ready-hash FILE] [--stamps FILE] [--adds FILE] [--on-main FILE] [--open-prs FILE] [--apply]
    python3 tools/pickup_tick_run.py --print-cron --state-dir DIR --queue FILE --quote WORDS [--checkout DIR] [--python PATH] [--logs-dir DIR] [input files]

One run: (1) lock DIR/pickup-tick.lock (a held lock = one line, exit 0, nothing started, no log line); (2) the stop file DIR/pickup-tick.stop: present = one line, a json line with mode "stopped", exit 0, nothing started, for a dry and a live run;
(3) with --apply: a blank or missing --quote is "REFUSED: --apply needs --quote", and a log without 3 clean dry runs in a row is "REFUSED: --apply needs 3 clean dry runs in a row", both exit 2, nothing started, nothing logged;
(4) the tickets are the json list of the --queue file (an unreadable or empty queue is NOT CHECKED, exit 2, nothing started); (5) ONE command, timeout 600 s:
    PYTHON CHECKOUT/tools/pickup_path.py TICKETS --kv --quote WORDS --repo CHECKOUT [--queue F] [--claims F] [--deps F] [--files F] [--bodies F] [--ready-hash F] [--stamps F] [--adds F] [--on-main F] [--open-prs F] [--apply]
--apply is added only by the explicit --apply flag of this tool; the input files are only passed on (who builds them is another row). Every line pickup_path prints is printed unchanged; a call that raises, an exit code other than 0, 1, 2, or no output is "NOT CHECKED: pickup_path did not run (<reason>)", exit 2.
(6) one run line:
    pickup-tick-run <ts Dubai> mode=<dry|live> tickets=<n> picked=<n> skipped=<n> exit=<code>
tickets = len(rows) of the one json document pickup_path prints, picked = rows with action pick, skipped = rows with action skip; a count that cannot be read prints "-". (7) one json line in DIR/pickup-tick-runs.jsonl: {ts, mode dry|apply|stopped, rc, clean, tickets, picked, skipped}.
clean = a dry run with exit 0 and no NOT CHECKED or REFUSED line. The log is what the 3-clean-dry-runs rule reads (the last 3 dry or apply lines must be clean dry lines; stopped lines are skipped).
Exit = pickup_path's exit (0 all passed, 1 a ticket failed or was skipped, 2 not checked); 2 for anything else.
--print-cron only PRINTS two lines (a comment with the one-time mkdir and the hourly crontab line); it installs and writes nothing, and the line never carries --apply (a live run is typed into the crontab by a person).
LIMIT: not run against the live KV (NOT CHECKED here); the tower python, crontab and timezone are NOT CHECKED."""
import argparse
import datetime
import fcntl
import json
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
CRON_MINUTE = 25
TIMEOUT = 600
CLEAN_NEEDED = 3
INPUTS = ("queue", "claims", "deps", "files", "bodies", "ready_hash", "stamps", "adds", "on_main", "open_prs")      # the pickup_path input flags, in its order


def real_run(argv, timeout, env):
    """-> (exit code, printed text of stdout and stderr); raises subprocess.TimeoutExpired or OSError."""
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def flag(k):
    return "--" + k.replace("_", "-")


def logs_dir(a):
    return a.logs_dir or os.path.join(a.state_dir, "logs")


def input_args(a):
    out = []
    for k in INPUTS:
        v = getattr(a, k)
        if v:
            out += [flag(k), v]
    return out


def cron_lines(a):
    """-> [comment line with the one-time mkdir, the crontab line]; never --apply."""
    lock = os.path.join(a.state_dir, "pickup-tick.cron.lock")
    tool = os.path.join(a.checkout, "tools", "pickup_tick_run.py")
    cmd = [a.python, tool, "--state-dir", a.state_dir, "--checkout", a.checkout, "--quote", a.quote or ""] + input_args(a)
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs_dir(a)),
            "%d * * * * flock -n %s %s >> %s 2>&1" % (CRON_MINUTE, shlex.quote(lock), " ".join(shlex.quote(x) for x in cmd), shlex.quote(os.path.join(logs_dir(a), "pickup-tick.out")))]


def read_log(path):
    """-> the json lines of the log that are objects; [] when it is not there; None when it cannot be read."""
    try:
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        return []
    except OSError:
        return None
    out = []
    for ln in text.splitlines():
        try:
            v = json.loads(ln)
        except ValueError:
            continue
        if isinstance(v, dict):
            out.append(v)
    return out


def three_clean(path):
    runs = read_log(path)
    if runs is None:
        return False
    last = [r for r in runs if r.get("mode") in ("dry", "apply")][-CLEAN_NEEDED:]
    return len(last) == CLEAN_NEEDED and all(r.get("mode") == "dry" and r.get("rc") == 0 and r.get("clean") is True for r in last)


def counts(text):
    """-> (tickets, picked, skipped) as text from the one json document of pickup_path; '-' where it cannot be read."""
    dec = json.JSONDecoder()
    pos = 0
    while pos < len(text):
        i = text.find("{", pos)
        if i < 0:
            break
        if i == 0 or text[i - 1] == "\n":
            try:
                doc, _ = dec.raw_decode(text, i)
            except ValueError:
                doc = None
            if isinstance(doc, dict) and isinstance(doc.get("rows"), list) and all(isinstance(r, dict) for r in doc["rows"]):
                rows = doc["rows"]
                return str(len(rows)), str(sum(1 for r in rows if r.get("action") == "pick")), str(sum(1 for r in rows if r.get("action") == "skip"))
        pos = i + 1
    return "-", "-", "-"


def read_queue(path):
    """-> the ticket list as text; raises ValueError (with the reason) when it is not a non-empty list of tickets."""
    try:
        with open(path) as f:
            v = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("queue file not readable: %s" % type(e).__name__)
    if not isinstance(v, list) or not v or not all(isinstance(t, (str, int)) and not isinstance(t, bool) and str(t).strip() for t in v):
        raise ValueError("queue file is not a non-empty list of tickets")
    return [str(t).strip() for t in v]


def main(argv=None, run=None, now=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--checkout", default=CHECKOUT, help="the checkout whose origin/main is the head and whose tools/ holds pickup_path.py")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--quote", help="the pickup words and time as relayed")
    ap.add_argument("--apply", action="store_true", help="the live run: --kv --apply (refused without a quote and 3 clean dry runs)")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--logs-dir")
    for k in INPUTS:
        ap.add_argument(flag(k), dest=k)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    sd = a.state_dir
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 2
    lock = open(os.path.join(sd, "pickup-tick.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        out("pickup-tick-run busy: another run holds the lock, nothing done")
        lock.close()
        return 0
    try:
        return _run(a, run or real_run, now or datetime.datetime.now(DUBAI), out)
    finally:
        lock.close()


def log_line(a, entry):
    try:
        with open(os.path.join(a.state_dir, "pickup-tick-runs.jsonl"), "a") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
    except OSError:
        pass


def _run(a, run, now, out):
    sd = a.state_dir
    ts = now.strftime("%Y-%m-%d %H:%M")
    stop = os.path.join(sd, "pickup-tick.stop")
    if os.path.exists(stop):
        out("pickup-tick-run stopped: %s is present, nothing run" % stop)
        log_line(a, {"ts": ts, "mode": "stopped", "rc": 0, "clean": False})
        return 0
    if a.apply:
        if not (a.quote or "").strip():
            out("REFUSED: --apply needs --quote")
            return 2
        if not three_clean(os.path.join(sd, "pickup-tick-runs.jsonl")):
            out("REFUSED: --apply needs 3 clean dry runs in a row")
            return 2
    mode = "apply" if a.apply else "dry"
    text, c = "", ("-", "-", "-")
    try:
        tickets = read_queue(a.queue) if a.queue else None
        if tickets is None:
            raise ValueError("no --queue file given")
    except ValueError as e:
        rc, text = 2, "NOT CHECKED: pickup_path did not run (%s)" % e
    else:
        cmd = [a.python, os.path.join(a.checkout, "tools", "pickup_path.py")] + tickets + ["--kv", "--quote", a.quote or "", "--repo", a.checkout] + input_args(a) + (["--apply"] if a.apply else [])
        try:
            rc, text = run(cmd, TIMEOUT, dict(os.environ))
        except subprocess.TimeoutExpired:
            rc, text = 2, "NOT CHECKED: pickup_path did not run (timeout after %d s)" % TIMEOUT
        except Exception as e:      # noqa: BLE001  (a call that raises is NOT CHECKED, never "no change")
            rc, text = 2, "NOT CHECKED: pickup_path did not run (%s)" % type(e).__name__
        else:
            if rc not in (0, 1, 2):
                text = "NOT CHECKED: pickup_path did not run (exit %s)" % rc + ("\n" + text.rstrip("\n") if text and text.strip() else "")
                rc = 2
            elif not (text or "").strip():
                text, rc = "NOT CHECKED: pickup_path did not run (no output)", 2
            else:
                c = counts(text)
    if text:
        out(text.rstrip("\n"))
    clean = mode == "dry" and rc == 0 and not re.search(r"NOT CHECKED|REFUSED", text)
    out("pickup-tick-run %s mode=%s tickets=%s picked=%s skipped=%s exit=%d" % (ts, "live" if a.apply else "dry", c[0], c[1], c[2], rc))
    log_line(a, {"ts": ts, "mode": mode, "rc": rc, "clean": clean, "tickets": c[0], "picked": c[1], "skipped": c[2]})
    return rc


if __name__ == "__main__":
    sys.exit(main())
