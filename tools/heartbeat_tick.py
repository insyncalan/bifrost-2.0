#!/usr/bin/env python3
"""G11 (row 1916 piece 2): the one run for cron that reads the beat file and tells the lead about each missed job, one note per job per Dubai day.

    python3 tools/heartbeat_tick.py --file FILE [--outbox DB] [--deadline TEXT] [--live]
    python3 tools/heartbeat_tick.py --print-cron --file FILE --outbox DB [--python PATH] [--logs-dir DIR] [--checkout DIR]

Dry by default: the notes are only printed ("would send"). --live needs an injected sender, --outbox and --deadline; the tool installs no sender, so a run from the shell refuses --live (NOT CHECKED: no real sender exists in the repo).
A non-blocking flock on <FILE>.lock (held = one line, exit 0); a file <FILE>.off switches the tick off (one line, exit 0).
A dry run is NOT write-free: it creates <FILE>.lock and, when BIFROST_HEARTBEATS is set, appends its own beat (job heartbeat_tick); it writes no outbox row and sends nothing. A blank --file is refused (exit 1) before anything is created.
Beats are read by the tool's own reader: bytes that are not UTF-8, a non-regular file (a fifo is never opened and gets no lock), a too deeply nested line and a job that is a list or an object are NOT CHECKED too. A beat with ts 0 is a real beat.
One unreadable beat line makes only its own job NOT CHECKED (exit 2, the other jobs are still evaluated); a file that cannot be read, or a line with no readable job name, makes every job NOT CHECKED. The read is bounded: more than 64 MB read (a file that grows during the read) is NOT CHECKED, and an int of more than 20 digits as ts is an unreadable line.
Exit 0 nothing missed and nothing NOT CHECKED, 1 a missed beat, 2 anything NOT CHECKED or refused (2 wins over 1). --print-cron only prints, it installs and writes nothing; its cron line runs the tool under a 120 s timeout inside the flock, so a stuck run is killed and frees the lock."""
import argparse
import fcntl
import os
import shlex
import stat
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
from bifrost import heartbeat, heartbeat_notify, notifier  # noqa: E402

CHECKOUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def exit_code(missed, not_checked):
    return 2 if not_checked else 1 if missed else 0


def cron_lines(a):
    logs = a.logs_dir or os.path.dirname(os.path.abspath(a.file))
    tool = os.path.join(a.checkout or CHECKOUT, "tools", "heartbeat_tick.py")
    lock = a.file + ".cron.lock"                  # not the tool's own <FILE>.lock: a second flock on that file would always find it held
    cmd = "%s %s --file %s --outbox %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.file), shlex.quote(a.outbox))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "*/10 * * * * flock -n %s timeout -k 10 120 %s >> %s 2>&1" % (shlex.quote(lock), cmd, shlex.quote(os.path.join(logs, "heartbeat-tick.out")))]


def main(argv=None, now=None, sender=None, out=print, jobs=None, unscheduled=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True)
    ap.add_argument("--outbox")
    ap.add_argument("--deadline")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    a = ap.parse_args(argv)
    if not a.file.strip():
        out("REFUSED: --file is blank")
        return 1
    if a.print_cron:
        if not a.outbox:
            out("REFUSED: --print-cron needs --file and --outbox")
            return 2
        for ln in cron_lines(a):
            out(ln)
        return 0
    if a.live and (sender is None or not a.outbox or not (a.deadline or "").strip()):
        out("REFUSED: --live needs a sender, --outbox and --deadline")
        return 2
    if os.path.exists(a.file + ".off"):
        out("heartbeat-tick is off: the file %s.off exists, nothing done" % a.file)
        return 0
    try:
        regular = stat.S_ISREG(os.stat(a.file).st_mode)
    except OSError:
        regular = True                   # missing or unreadable: the lock and the check below say so
    if not regular:                      # a fifo, a directory, a device: never opened, no lock made
        return _run(a, int(now if now is not None else time.time()), sender, out, jobs, unscheduled)
    try:
        lock = open(a.file + ".lock", "a")
    except OSError:
        out("NOT CHECKED: heartbeat-tick cannot open its lock %s.lock" % a.file)
        return 2
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("heartbeat-tick busy: another run holds the lock, nothing done")
            return 0
        return _run(a, int(now if now is not None else time.time()), sender, out, jobs, unscheduled)
    finally:
        lock.close()


def _run(a, now, sender, out, jobs, unscheduled):
    sc = heartbeat_notify.scan(a.file, now, jobs)
    nc = heartbeat_notify.not_checked_of(sc, jobs, unscheduled)
    ms = heartbeat_notify.missed_of(sc, now, jobs)
    sent = 0
    for m in ms:
        out("missed: %s last ts %d age %d s limit %d s" % (m["job"], m["last_ts"], m["age"], m["limit"]))
    if ms and a.live:
        con = notifier.open_outbox(a.outbox)
        try:
            sent = len(heartbeat_notify.send_notes(ms, a.deadline, now, con=con, sender=sender, dry=False)["sent"])
        finally:
            con.close()
    else:
        for lead, text in heartbeat_notify.would_send(ms):
            out("would send to %s: %s" % (lead, text))
    for ln in nc:
        out(ln)
    out("heartbeat tick missed=%d not_checked=%d sent=%d" % (len(ms), len(nc), sent))
    return exit_code(len(ms), len(nc))


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("heartbeat_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
