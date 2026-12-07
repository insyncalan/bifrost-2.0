#!/usr/bin/env python3
"""release_tick_run (row 1921): one scheduled run of the release cut tick, shadow first, then live.

    python3 tools/release_tick_run.py --state-dir DIR [--repo-dir DIR] [--python PATH]
    python3 tools/release_tick_run.py --print-cron --state-dir DIR [--repo-dir DIR] [--python PATH] [--logs-dir DIR]

One run: (1) lock DIR/release-tick-run.lock (a held lock = one line, exit 0, nothing started); (2) the cut file DIR/cut.json must be readable, else the line "not run: the cut file is not readable", exit 2, nothing started; (3) ONE fixed command, timeout 600 s:
    PYTHON REPO/tools/release_tick.py --kv --cut DIR/cut.json --state DIR/release-tick.json --repo REPO --lock-file DIR/release-tick.lock
That is a dry (shadow) run: no --apply, no --send. ONLY when the file DIR/release-tick.apply exists the runner adds `--apply --send DIR/release-send.jsonl`; remove the file to go back to dry. Every line the tick prints is printed unchanged; a call that raises or times out is "NOT CHECKED: release tick did not finish: <reason>", exit 2. (4) one run line:
    release-tick-run <ts Dubai> mode=<dry|apply> exit=<code> writes=<n or -> kv_not_checked=<n or -> clean=<yes|no|->
clean=yes only for a dry run with exit 0, writes=0, kv_not_checked=0, not_checked=0 and no NOT CHECKED line; an apply run prints clean=-.
Exit = the tick's exit (0, 1, 2), 2 for anything else. --print-cron only PRINTS two lines (a comment with the one-time mkdir and the crontab line at minute 20 of every hour); it installs and writes nothing, and the line never carries the apply file or any apply flag.
LIMIT: not run against the live KV (NOT CHECKED here); the tower python, crontab and timezone are NOT CHECKED."""
import argparse
import datetime
import fcntl
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
CRON_MINUTE = 20
TIMEOUT = 600


def real_run(argv, timeout, env):
    """-> (exit code, printed text of stdout and stderr); raises subprocess.TimeoutExpired or OSError."""
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def logs_dir(a):
    return a.logs_dir or os.path.join(a.state_dir, "logs")


def cron_lines(a):
    """-> [comment line with the one-time mkdir, the crontab line]."""
    lock = os.path.join(a.state_dir, "release-tick-run.cron.lock")
    tool = os.path.join(a.repo_dir, "tools", "release_tick_run.py")
    cmd = "%s %s --state-dir %s --repo-dir %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.state_dir), shlex.quote(a.repo_dir))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs_dir(a)),
            "%d * * * * flock -n %s timeout -k 10 900 %s >> %s 2>&1 || echo \"NOT CHECKED: release-tick did not run or did not finish (lock held, timeout or error)\" >> %s" % (CRON_MINUTE, shlex.quote(lock), cmd, shlex.quote(os.path.join(logs_dir(a), "release-tick.out")), shlex.quote(os.path.join(logs_dir(a), "release-tick.out")))]


def tick_argv(a, apply):
    sd = a.state_dir
    argv = [a.python, os.path.join(a.repo_dir, "tools", "release_tick.py"), "--kv", "--cut", os.path.join(sd, "cut.json"),
            "--state", os.path.join(sd, "release-tick.json"), "--repo", a.repo_dir, "--lock-file", os.path.join(sd, "release-tick.lock")]
    return argv + (["--apply", "--send", os.path.join(sd, "release-send.jsonl")] if apply else [])


def run_line(now, apply, rc, text):
    w, k = re.search(r"\bwrites=([0-9]+)", text), re.search(r"\bkv_not_checked=([0-9]+)", text)
    n = re.search(r"(?<![a-z_])not_checked=([0-9]+)", text)
    clean = "-"
    if not apply:
        ok = rc == 0 and w and k and w.group(1) == "0" and k.group(1) == "0" and n and n.group(1) == "0" and "NOT CHECKED" not in text
        clean = "yes" if ok else "no"
    return "release-tick-run %s mode=%s exit=%d writes=%s kv_not_checked=%s clean=%s" % (
        now.strftime("%Y-%m-%d %H:%M"), "apply" if apply else "dry", rc, w.group(1) if w else "-", k.group(1) if k else "-", clean)


def main(argv=None, run=None, now=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--repo-dir", default=CHECKOUT)
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--print-cron", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 1
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    if not os.path.isdir(a.state_dir):
        out("REFUSED: --state-dir %s is not a folder" % a.state_dir)
        return 1
    lock = open(os.path.join(a.state_dir, "release-tick-run.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        out("release tick run: another run holds the lock, nothing done")
        lock.close()
        return 0
    try:
        return _run(a, run or real_run, now or datetime.datetime.now(DUBAI), out)
    finally:
        lock.close()


def _run(a, run, now, out):
    apply = os.path.exists(os.path.join(a.state_dir, "release-tick.apply"))
    try:
        open(os.path.join(a.state_dir, "cut.json")).close()
    except OSError:
        out("not run: the cut file is not readable")
        out(run_line(now, apply, 2, ""))
        return 2
    try:
        rc, text = run(tick_argv(a, apply), TIMEOUT, dict(os.environ))
    except subprocess.TimeoutExpired:
        rc, text = 2, "NOT CHECKED: release tick did not finish: timeout after %d s" % TIMEOUT
    except Exception as e:      # noqa: BLE001  (a call that raises is NOT CHECKED, never "no change")
        rc, text = 2, "NOT CHECKED: release tick did not finish: %s" % type(e).__name__
    if text:
        out(text.rstrip("\n"))
    rc = rc if rc in (0, 1, 2) else 2
    out(run_line(now, apply, rc, text or ""))
    return rc


if __name__ == "__main__":
    sys.exit(main())
