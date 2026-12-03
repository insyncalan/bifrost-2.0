#!/usr/bin/env python3
"""pickup_queue_run (row 1988, N5): one scheduled run of tools/pickup_queue.py, the producer of the queue file that tools/pickup_tick_run.py --queue reads.

    python3 tools/pickup_queue_run.py --state-dir DIR [--checkout DIR] [--python PATH] [--queue-file FILE] [--plan-file FILE]
    python3 tools/pickup_queue_run.py --print-cron --state-dir DIR [--checkout DIR] [--python PATH] [--queue-file FILE] [--logs-dir DIR]

One run: (1) the stop file DIR/pickup-queue.stop (anything at that path, never opened): one line, exit 0, nothing started; (2) lock DIR/pickup-queue.lock (held: one line, exit 0, nothing started); (3) ONE command under timeout 240:
    PYTHON CHECKOUT/tools/pickup_queue.py
plus `--plan-write PLANFILE --write QUEUEFILE` ONLY while the file DIR/pickup-queue.write is a plain file a person made (QUEUEFILE default DIR/pickup-queue.json, PLANFILE default DIR/pickup-plan.json, row 2009; no second switch). Without that file the run is dry and writes nothing. This tool never creates, edits or removes the switch file and never opens the queue file.
Every line pickup_queue printed is printed unchanged, then one run line:
    pickup-queue-run <date time Dubai> exit=<code> mode=<dry|write>
A call that raises, times out, exits with a code other than 0 or 2, or prints nothing is "NOT CHECKED: pickup_queue did not run (<reason>)" plus the run line with exit=2, exit 2.
Exit = pickup_queue's own (0 ok, 2 NOT CHECKED); 2 for REFUSED and anything else.
--print-cron only PRINTS two lines (the one-time mkdir comment and the crontab line, every 5 minutes at minutes 1,6,11,...); it installs and writes nothing, and the line never names the switch file.
LIMIT: not run against the live KV (pickup_queue opens it in its own process, tower python); the tower crontab is NOT CHECKED."""
import argparse
import datetime
import fcntl
import os
import shlex
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
TIMEOUT = 240
CRON_TIMEOUT = "timeout -k 10 240"


class NotRegular(OSError):
    """the path is a FIFO, a link, a folder or another file that is not a plain file"""


def open_regular(path, flags):
    """-> an fd of a plain file: lstat first, then O_NONBLOCK|O_NOFOLLOW, then S_ISREG on the fd. Raises NotRegular or the OSError of the open."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        if not flags & os.O_CREAT:
            raise
    else:
        if not stat.S_ISREG(st.st_mode):
            raise NotRegular("not a regular file")
    fd = os.open(path, flags | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NotRegular("not a regular file")
    except BaseException:
        os.close(fd)
        raise
    return fd


def is_plain_file(path):
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def real_run(argv, timeout):
    """-> (exit code, printed text of stdout and stderr); raises subprocess.TimeoutExpired or OSError."""
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def cron_lines(a):
    state = a.state_dir
    logs = a.logs_dir or os.path.join(state, "logs")
    tool = os.path.join(a.checkout, "tools", "pickup_queue_run.py")
    cmd = [a.python, tool, "--state-dir", state, "--checkout", a.checkout]
    if a.queue_file:
        cmd += ["--queue-file", a.queue_file]
    if a.plan_file:
        cmd += ["--plan-file", a.plan_file]
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "1-56/5 * * * * flock -n %s %s %s >> %s 2>&1" % (shlex.quote(os.path.join(state, "pickup-queue.cron.lock")), CRON_TIMEOUT,
                                                           " ".join(shlex.quote(x) for x in cmd), shlex.quote(os.path.join(logs, "pickup-queue.out")))]


def main(argv=None, run=None, clock=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--checkout", default=os.path.dirname(HERE))
    ap.add_argument("--python", default="python3")
    ap.add_argument("--queue-file")
    ap.add_argument("--plan-file")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--logs-dir")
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
    stop = os.path.join(sd, "pickup-queue.stop")
    if os.path.lexists(stop):
        out("pickup-queue-run stopped: %s is present, nothing run" % stop)
        return 0
    write = is_plain_file(os.path.join(sd, "pickup-queue.write"))
    try:
        lock = open_regular(os.path.join(sd, "pickup-queue.lock"), os.O_RDWR | os.O_CREAT)
    except OSError as e:
        return finish(write, clock, 2, "NOT CHECKED: pickup_queue did not run (lock file not usable: %s)" % type(e).__name__, out)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("pickup-queue-run busy: another run holds the lock, nothing done")
            return 0
        return _run(a, write, run or real_run, clock, out)
    finally:
        os.close(lock)


def _run(a, write, run, clock, out):
    argv = [a.python, os.path.join(a.checkout, "tools", "pickup_queue.py")]
    if write:
        argv += ["--plan-write", os.path.abspath(a.plan_file or os.path.join(a.state_dir, "pickup-plan.json")), "--write", os.path.abspath(a.queue_file or os.path.join(a.state_dir, "pickup-queue.json"))]
    try:
        rc, text = run(argv, TIMEOUT)
    except subprocess.TimeoutExpired:
        rc, text = 2, "NOT CHECKED: pickup_queue did not run (timeout after %d s)" % TIMEOUT
    except Exception as e:      # noqa: BLE001  (a call that raises is NOT CHECKED)
        rc, text = 2, "NOT CHECKED: pickup_queue did not run (%s)" % type(e).__name__
    else:
        if rc not in (0, 2):
            text, rc = (text or "").rstrip("\n") + "\nNOT CHECKED: pickup_queue did not run (exit %s)" % rc, 2
        elif not (text or "").strip():
            text, rc = "NOT CHECKED: pickup_queue did not run (it printed nothing)", 2
    return finish(write, clock, rc, text, out)


def finish(write, clock, rc, text, out):
    for ln in (text or "").rstrip("\n").split("\n") if text else []:
        out(ln)
    ts = (clock or (lambda: datetime.datetime.now(DUBAI)))().strftime("%Y-%m-%d %H:%M")
    out("pickup-queue-run %s exit=%s mode=%s" % (ts, rc, "write" if write else "dry"))
    return rc


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(HERE, "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("pickup_queue_run", main, os.environ.get("BIFROST_HEARTBEATS")))
