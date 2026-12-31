#!/usr/bin/env python3
"""qa_tick_run: the scheduled caller of tools/qa_tick.py, tools/read_tick.py and tools/reentry_tick.py (G11, plan row 1989, N7a), built like exit_tick_run. It builds the one command of a job, runs it through an injected runner, and logs one run line and one json line. It decides nothing about WHICH ticket is checked.

    python3 tools/qa_tick_run.py --job qa_tick|read_tick|reentry_tick --state-dir DIR [--facts FILE] [--gh-facts DIR] [--facts-dir DIR] [--queue FILE] [--lead L --have N --limit N] [--apply] [--python PATH] [--checkout DIR] [--timeout SECONDS]
    python3 tools/qa_tick_run.py --print-cron --job J --state-dir DIR [--python PATH] [--logs-dir DIR] [--checkout DIR] [the same input options]

Commands (dry is the default; the working folder of the tool is the checkout):
    qa_tick      <python> tools/qa_tick.py --kv --facts DIR/qa-facts.json [--gh-facts X]            (--apply adds: --apply --state DIR/qa-tick-state.json)
    read_tick    <python> tools/read_tick.py --kv [--facts-dir X]                                   (--apply adds: --apply)
    reentry_tick <python> tools/reentry_tick.py --kv [--queue F] [--facts F] [--lead L --have N --limit N]   (--apply adds: --apply, behind the same gate as the others; docs/reentry-tick-install.md)
The reentry queue and facts files default to DIR/reentry-queue.json and DIR/reentry-facts.json and are passed only when given or when they exist.
The wrapper writes NO beat: the tool beats under its own name (the first argument of the heartbeat run call in its __main__, equal to the job name and a key of heartbeat.JOBS), and the tool inherits the environment (BIFROST_HEARTBEATS). A run that is stopped or finds the lock held starts no tool and beats nothing.
Order: (1) stop file DIR/<job>.stop present (any content, even a symlink): one line, mode 'stopped', exit 0, nothing run; (2) --apply: every job needs 3 clean dry runs at the end of DIR/<job>-runs.jsonl (clean = mode dry and rc 0; trailing apply lines with rc 0 are set aside first), else REFUSED, exit 2; (3) non-blocking lock DIR/<job>.lock (held: one line, exit 0); (4) the command; (5) the tool's own REFUSED and NOT CHECKED lines, then
    qa-tick-run <ts Dubai> job=<job> mode=<dry|apply> exit=<rc> lines=<n>
and one json line {ts, job, mode, rc} in DIR/<job>-runs.jsonl. The tool's exit code 0, 1 or 2 is passed on. A crash, a timeout or any other exit code: "NOT CHECKED: <job> did not run (<reason>)", exit 2, the run line with exit=2 lines=-, never a traceback. KeyboardInterrupt and SystemExit propagate.
Every file opened (lock, run log) is lstat + O_NONBLOCK|O_NOFOLLOW + fstat S_ISREG (the exit_tick_run helpers): a FIFO cannot hang a run, a symlink or folder is refused.
--print-cron only PRINTS two lines (the mkdir comment and the hourly crontab line, under `timeout -k 10 600`, never --apply) and installs nothing.
LIMIT: not run against the live KV, GitHub, wo.py or the tower crontab (NOT CHECKED)."""
import argparse
import datetime
import fcntl
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import exit_tick_run  # noqa: E402  (the one copy of open_regular, clean_dry_runs and append_log)
from exit_tick import safe_line  # noqa: E402
from exit_tick_run import append_log, clean_dry_runs, open_regular, ticket_only_checked  # noqa: E402
DUBAI = exit_tick_run.DUBAI
CRON_MINUTES = {"qa_tick": 31, "read_tick": 33, "reentry_tick": 43}      # = the minute in each heartbeat.JOBS schedule text; not 7, 11, 14, 17, 20
JOBS = tuple(CRON_MINUTES)
OK_CODES = (0, 1, 2)
DEFAULT_TIMEOUT = 540         # inside the cron line's `timeout -k 10 600`
CRON_TIMEOUT = "timeout -k 10 600"


def default_runner(python, checkout, timeout):
    def run(cmd):
        p = subprocess.run(cmd, cwd=checkout, capture_output=True, timeout=timeout)
        return p.returncode, (p.stdout or b"").decode("utf-8", "replace")
    return run


def build_command(job, python, apply, sd, a):
    cmd = [python, "tools/%s.py" % job, "--kv"]

    def given_or_exists(opt, given, name):
        path = given or os.path.join(sd, name)
        if given or os.path.lexists(path):
            cmd.extend([opt, path])
    if job == "qa_tick":
        cmd.extend(["--facts", a.facts or os.path.join(sd, "qa-facts.json")])
        if a.gh_facts:
            cmd.extend(["--gh-facts", a.gh_facts])
        if apply:
            cmd.extend(["--apply", "--state", os.path.join(sd, "qa-tick-state.json")])
    elif job == "read_tick":
        if a.facts_dir:
            cmd.extend(["--facts-dir", a.facts_dir])
        if apply:
            cmd.append("--apply")
    else:
        given_or_exists("--queue", a.queue, "reentry-queue.json")
        given_or_exists("--facts", a.facts, "reentry-facts.json")
        for opt, v in (("--lead", a.lead), ("--have", a.have), ("--limit", a.limit)):
            if v is not None:
                cmd.extend([opt, str(v)])
        if apply:
            cmd.append("--apply")
    return cmd


def cron_lines(a):
    logs = a.logs_dir or os.path.join(a.state_dir, "logs")
    lock = os.path.join(a.state_dir, "%s.cron.lock" % a.job)
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "qa_tick_run.py")
    parts = [shlex.quote(a.python), shlex.quote(tool), "--job", a.job, "--state-dir", shlex.quote(a.state_dir)]
    for opt, v in (("--facts", a.facts), ("--gh-facts", a.gh_facts), ("--facts-dir", a.facts_dir), ("--queue", a.queue), ("--lead", a.lead), ("--have", a.have), ("--limit", a.limit)):
        if v is not None:
            parts.extend([opt, shlex.quote(str(v))])
    if a.checkout:
        parts.extend(["--checkout", shlex.quote(a.checkout)])
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "%d * * * * %s flock -n %s %s >> %s 2>&1" % (CRON_MINUTES[a.job], CRON_TIMEOUT, shlex.quote(lock), " ".join(parts), shlex.quote(os.path.join(logs, a.job + ".out")))]


def main(argv=None, runner=None, now=None, out=print):
    """a crash that is not a named case is NOT CHECKED, exit 2, with the run line: never a traceback"""
    ctx = {}
    raw, out = out, (lambda x: raw(safe_line(x)))
    try:
        return _main(argv, runner, now, out, ctx)
    except Exception as e:      # noqa: BLE001
        try:
            job = ctx.get("job", "qa_tick_run")
            out("NOT CHECKED: %s did not run (%s)" % (job, type(e).__name__))
            out("qa-tick-run %s job=%s mode=%s exit=2 lines=-" % (ctx.get("ts", "-"), job, ctx.get("mode", "dry")))
            if ctx.get("log_p") and not append_log(ctx["log_p"], {"ts": ctx.get("ts", "-"), "job": job, "mode": ctx.get("mode", "dry"), "rc": 2}):
                out("NOT CHECKED: run log %s not written" % ctx["log_p"])
        except Exception:      # noqa: BLE001  (even the output failed: only the exit code is left)
            pass
        return 2


def _abs(p):
    return os.path.abspath(p) if p else p


def _main(argv, runner, now, out, ctx):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--job", required=True, choices=JOBS)
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--facts", help="qa_tick: default DIR/qa-facts.json; reentry_tick: default DIR/reentry-facts.json when it exists")
    ap.add_argument("--gh-facts")
    ap.add_argument("--facts-dir")
    ap.add_argument("--queue")
    ap.add_argument("--lead")
    ap.add_argument("--have", type=int)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default=sys.executable or "python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    # the tool runs with cwd = the checkout: a relative path would name another folder there, so each path is made absolute against THIS process's cwd first
    for k in ("state_dir", "facts", "gh_facts", "facts_dir", "queue", "logs_dir"):
        setattr(a, k, _abs(getattr(a, k)))
    job, sd = a.job, a.state_dir
    ctx["job"] = job
    if a.print_cron:
        if a.apply:
            out("REFUSED: --print-cron never takes --apply")
            return 2
        for ln in cron_lines(a):
            out(ln)
        return 0
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 2
    stop, log_p = os.path.join(sd, job + ".stop"), os.path.join(sd, job + "-runs.jsonl")
    mode = "apply" if a.apply else "dry"
    ts = (now or (lambda: datetime.datetime.now(DUBAI)))().strftime("%Y-%m-%d %H:%M")
    ctx.update(ts=ts, log_p=log_p, mode=mode)

    def log(m, rc, **extra):
        if not append_log(log_p, dict({"ts": ts, "job": job, "mode": m, "rc": rc}, **extra)):
            out("NOT CHECKED: run log %s not written" % log_p)
            return False
        return True
    if os.path.lexists(stop):
        out("qa-tick-run stopped: %s is present, nothing run" % stop)
        return 0 if log("stopped", 0) else 2
    if a.apply and not clean_dry_runs(log_p, skip_applied=True):
        out("REFUSED: --apply needs 3 clean dry runs in a row")
        return 2
    lock_fd = open_regular(os.path.join(sd, job + ".lock"), os.O_RDWR | os.O_CREAT)
    if lock_fd is None:
        out("NOT CHECKED: %s did not run (lock file cannot be opened)" % job)
        out("qa-tick-run %s job=%s mode=%s exit=2 lines=-" % (ts, job, mode))
        log(mode, 2)
        return 2
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("qa-tick-run busy: another run holds the lock, nothing done")
            return 0
        runner = runner or default_runner(a.python, a.checkout or os.path.dirname(HERE), a.timeout)
        cmd = build_command(job, a.python, a.apply, sd, a)
        try:
            crc, text = runner(cmd)
            err = None
        except Exception as e:      # noqa: BLE001  (a crash or a timeout is NOT CHECKED, the lock is freed below)
            crc, text, err = None, "", type(e).__name__
        lines = (text or "").splitlines()
        if err is not None:
            bad = err
        elif type(crc) is not int or crc not in OK_CODES:
            bad = "rc %s" % (crc if type(crc) is int and abs(crc) < 10 ** 6 else "?")
        else:
            bad = None
        if bad:
            out("NOT CHECKED: %s did not run (%s)" % (job, bad))
            rc, n = 2, "-"
        else:
            for ln in lines:
                if ln.startswith(("REFUSED:", "NOT CHECKED:")):
                    out(ln)
            rc, n = crc, str(len(lines))
        out("qa-tick-run %s job=%s mode=%s exit=%d lines=%s" % (ts, job, mode, rc, n))
        mark = {"ticket_nc": True} if job == "qa_tick" and not bad and rc == 2 and ticket_only_checked("\n".join(lines)) else {}      # the log keeps rc 2; the mark lets the 3-clean-dry gate count a dry (and set aside an apply, row 2424 AP5) whose only NOT CHECKED lines name one ticket each
        if not log(mode, rc, **mark):
            rc = 2
        return rc
    finally:
        os.close(lock_fd)


if __name__ == "__main__":
    sys.exit(main())
