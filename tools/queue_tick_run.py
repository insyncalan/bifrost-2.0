#!/usr/bin/env python3
"""queue_tick_run (row 1922): one scheduled run of tools/queue_tick.py, shadow first, then live.

    python3 tools/queue_tick_run.py --state-dir DIR [--repo OWNER/NAME] [--check-name NAME]
    python3 tools/queue_tick_run.py --print-cron --state-dir DIR [--python PATH] [--repo-dir DIR] [--logs-dir DIR]

One run: (1) lock DIR/queue-tick.lock (a held lock = one line, exit 0, nothing started); (2) ONE fixed command: queue_tick.py --kv --check-name NAME --repo OWNER/NAME --state DIR/queue, plus --send only when the file DIR/queue-tick.send exists (remove the file to go back to dry); (3) every line the tick prints is printed unchanged, then one run line:
    queue-tick-run <date time Dubai> exit=<code> mode=<dry|send>
and, when the tick did not finish (exit 2, raised or timed out), the same line ends with "not run": that run is NOT CHECKED, never clean.
--repo is one of insyncalan/bifrost-2.0 (check engine) or code (check Tests passed), else REFUSED, exit 2; --check-name defaults per repo. Exit is 0, 1 or 2 only: any other code, empty output with 0, or NOT CHECKED text with 0 is 2 with a NOT CHECKED line.
--check-name is never empty (empty = REFUSED, exit 2, nothing called). A send run needs DIR/queue to be a folder (the done file lives there), else REFUSED, exit 2, nothing called.
Exit = the tick's exit code (0 clean, 1 refused rows, 2 not checked); 1 when --state-dir is not a folder.
--print-cron only PRINTS two lines (a comment with the one-time mkdir and the crontab line every 10 minutes); it installs and writes nothing, and the line never carries the send file.
LIMIT: not run against the live KV, GitHub or Dum-E (NOT CHECKED here)."""
import argparse
import datetime
import fcntl
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
DEFAULT_REPO = "insyncalan/bifrost-2.0"
KNOWN_REPOS = {"insyncalan/bifrost-2.0": "engine", "code": "Tests passed"}     # repo -> its check name (row 2184)
TIMEOUT = 540       # under the 10 minute cadence: a run never outlives the next cron start


def real_run(argv, timeout):
    """-> (exit code, printed text of stdout and stderr); raises subprocess.TimeoutExpired or OSError."""
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def cron_lines(a):
    state = a.state_dir
    logs = a.logs_dir or os.path.join(state, "logs")
    tool = os.path.join(a.repo_dir or os.path.dirname(HERE), "tools", "queue_tick_run.py")
    lock = os.path.join(state, "queue-tick.cron.lock")
    cmd = "%s %s --state-dir %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(state))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "*/10 * * * * flock -n %s timeout -k 10 600 %s >> %s 2>&1 || echo \"NOT CHECKED: queue-tick did not run or did not finish (lock held, timeout or error)\" >> %s" % (shlex.quote(lock), cmd, shlex.quote(os.path.join(logs, "queue-tick.out")), shlex.quote(os.path.join(logs, "queue-tick.out")))]


def main(argv=None, run=None, clock=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--check-name", default=None, help="default: per repo (%s)" % ", ".join("%s -> %s" % kv for kv in KNOWN_REPOS.items()))
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--repo-dir")
    ap.add_argument("--logs-dir")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 1
    if a.repo not in KNOWN_REPOS:      # row 2279: before --print-cron, so a cron line is never printed for a repo the run would refuse
        out("REFUSED: --repo %r is not one of %s, nothing called" % (a.repo, ", ".join(KNOWN_REPOS)))
        return 2
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    if a.check_name is None:
        a.check_name = KNOWN_REPOS[a.repo]
    if not a.check_name.strip():
        out("REFUSED: --check-name must not be empty (the tick exits 2 without it), nothing called")
        return 2
    if not os.path.isdir(a.state_dir):
        out("REFUSED: --state-dir %s is not a folder" % a.state_dir)
        return 1
    send = os.path.isfile(os.path.join(a.state_dir, "queue-tick.send"))
    qdir = os.path.join(a.state_dir, "queue")
    if send and not os.path.isdir(qdir):
        out("REFUSED: send mode needs --state %s (the done file folder) to be a folder, nothing called" % qdir)
        return 2
    lock = open(os.path.join(a.state_dir, "queue-tick.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        out("queue-tick-run busy: another run holds the lock, nothing done")
        lock.close()
        return 0
    try:
        return _run(a, send, qdir, run or real_run, clock, out)
    finally:
        lock.close()


def _run(a, send, qdir, run, clock, out):
    argv = [sys.executable, os.path.join(HERE, "queue_tick.py"), "--kv", "--check-name", a.check_name, "--repo", a.repo, "--state", qdir]
    if a.repo == "insyncalan/bifrost-2.0":      # row 2399: the bifrost repo needs read-gate and Scan green too, guarded PRs need 2 reads and the per-head WO-GRANT, and the label is followed by @mergifyio queue
        argv += ["--require-check", "read-gate", "--require-check", "Scan", "--guard", "--mergify-comment"]
    if send:
        argv.append("--send")
    try:
        rc, text = run(argv, TIMEOUT)
    except subprocess.TimeoutExpired:
        rc, text = 2, "NOT CHECKED: queue tick did not finish: timeout after %d s" % TIMEOUT
    except Exception as e:      # noqa: BLE001  (a call that raises is NOT CHECKED)
        rc, text = 2, "NOT CHECKED: queue tick did not finish: %s" % type(e).__name__
    if type(rc) is not int or rc not in (0, 1, 2):
        text, rc = "NOT CHECKED: queue tick gave an unknown exit code (%s)" % (rc if type(rc) is int and abs(rc) < 10 ** 6 else "?"), 2
    elif rc == 0 and not (text or "").strip():
        text, rc = "NOT CHECKED: queue tick printed nothing", 2
    elif rc == 0 and "NOT CHECKED" in text:
        text, rc = text.rstrip("\n") + "\nNOT CHECKED: queue tick text says NOT CHECKED, exit 0 is not clean", 2
    if text:
        out(text.rstrip("\n"))
    ts = (clock or (lambda: datetime.datetime.now(DUBAI)))().strftime("%Y-%m-%d %H:%M")
    out("queue-tick-run %s exit=%s mode=%s%s" % (ts, rc, "send" if send else "dry", " not run" if rc == 2 else ""))
    return rc


if __name__ == "__main__":
    sys.exit(main())
