#!/usr/bin/env python3
"""plan_tick_run (row 2271): one scheduled run of tools/plan_tick.py, dry unless a person made the apply switch file.

    python3 tools/plan_tick_run.py --state-dir DIR --plan FILE [--checkout DIR] [--python PATH]
    python3 tools/plan_tick_run.py --print-cron --state-dir DIR --plan FILE [--checkout DIR] [--python PATH] [--logs-dir DIR]

One run: (1) the stop file DIR/plan-tick.stop (present = one line, one json line {ts, mode "stopped", rc 0, summary} in DIR/plan-tick-runs.jsonl, exit 0, nothing started; the stop file wins over the apply file);
(2) ONE command, timeout 600 s:
    PYTHON CHECKOUT/tools/plan_tick.py --state-dir DIR --plan FILE [--apply]
The tool has NO --apply flag. plan_tick.py gets --apply ONLY when DIR/plan-tick.apply is a regular file (by lstat, never opened) that a person created; no code here creates it. No file = dry.
A symlink, folder or FIFO there: one added line "NOT CHECKED: plan-tick.apply is not a regular file, run is dry", the run is dry.
The runner prints the lines of plan_tick.py unchanged, so the last line is plan_tick's own summary (plan-tick <ts> mode=<dry|apply> rows=.. planned=.. written=.. not_checked=..); plan_tick.py writes its own run log line.
Exit: plan_tick's exit; 2 for a call that raises or times out ("NOT CHECKED: plan_tick did not run (<reason>)").
--print-cron only PRINTS two lines (a comment with the one-time mkdir and the every-5-minutes crontab line); it writes nothing and the line never carries --apply.
--apply still needs 3 clean dry runs (plan_tick.py checks that, not this runner).
LIMIT: plan_tick.py opens the live KV even on a dry run; not run against it here (NOT CHECKED); the tower python, crontab and timezone are NOT CHECKED."""
import argparse
import datetime
import json
import os
import shlex
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pickup_tick_run as ptr  # noqa: E402  (open_regular, real_run, the Dubai clock: one copy; imported only)

CHECKOUT = os.path.dirname(HERE)
TIMEOUT = 600
CRON_TIMEOUT = "timeout -k 10 600"


def paths(sd):
    return {k: os.path.join(sd, v) for k, v in (("stop", "plan-tick.stop"), ("apply", "plan-tick.apply"), ("log", "plan-tick-runs.jsonl"), ("cron_lock", "plan-tick.cron.lock"))}


def cron_lines(a):
    """-> [comment line with the one-time mkdir, the one crontab line]; never --apply."""
    p, logs = paths(a.state_dir), a.logs_dir or os.path.join(a.state_dir, "logs")
    cmd = [a.python, os.path.join(a.checkout, "tools", "plan_tick_run.py"), "--state-dir", a.state_dir, "--plan", a.plan, "--checkout", a.checkout]
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "*/5 * * * * flock -n %s %s %s >> %s 2>&1" % (shlex.quote(p["cron_lock"]), CRON_TIMEOUT, " ".join(shlex.quote(x) for x in cmd), shlex.quote(os.path.join(logs, "plan-tick.out")))]


def switch_mode(path, out):
    """-> "apply" only when path is a regular file by lstat (never opened); a symlink, folder or FIFO is dry plus one NOT CHECKED line; no file is dry."""
    try:
        st = os.lstat(path)
    except OSError:
        return "dry"
    if stat.S_ISREG(st.st_mode):
        return "apply"
    out("NOT CHECKED: plan-tick.apply is not a regular file, run is dry")
    return "dry"


def log_line(path, entry):
    try:
        fd = ptr.open_regular(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    except OSError:
        return False
    try:
        data = (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8")
        return os.write(fd, data) == len(data)
    except OSError:
        return False
    finally:
        os.close(fd)


def main(argv=None, run=None, now=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--checkout", default=CHECKOUT)
    ap.add_argument("--python", default="python3")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--logs-dir")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    a.state_dir, a.checkout, a.plan = os.path.abspath(a.state_dir), os.path.abspath(a.checkout), os.path.abspath(a.plan)
    a.logs_dir = os.path.abspath(a.logs_dir) if a.logs_dir else a.logs_dir
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    if not os.path.isdir(a.state_dir):
        out("REFUSED: --state-dir %s is not a folder" % a.state_dir)
        return 2
    p = paths(a.state_dir)
    now = now or datetime.datetime.now(ptr.DUBAI)
    ts = now.strftime("%Y-%m-%d %H:%M")
    if os.path.lexists(p["stop"]):
        line = "plan-tick-run stopped: %s is present, nothing run" % p["stop"]
        out(line)
        if not log_line(p["log"], {"ts": ts, "mode": "stopped", "rc": 0, "summary": line}):
            out("NOT CHECKED: run log %s not written" % p["log"])
            return 2
        return 0
    mode = switch_mode(p["apply"], out)
    cmd = [a.python, os.path.join(a.checkout, "tools", "plan_tick.py"), "--state-dir", a.state_dir, "--plan", a.plan] + (["--apply"] if mode == "apply" else [])
    try:
        rc, text = (run or ptr.real_run)(cmd, TIMEOUT, dict(os.environ))
    except Exception as e:  # noqa: BLE001  (a call that raises or times out is NOT CHECKED, never "no change")
        out("NOT CHECKED: plan_tick did not run (%s)" % type(e).__name__)
        return 2
    for ln in (text or "").splitlines():
        out(ln)
    return rc if rc in (0, 2) else 2


if __name__ == "__main__":      # no heartbeat job: the tool adds none (heartbeat.JOBS is unchanged)
    sys.exit(main())
