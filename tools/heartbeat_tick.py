#!/usr/bin/env python3
"""G11 (row 1916 piece 2): the one run for cron that reads the beat file and tells the lead about each missed job, one note per job per Dubai day.

    python3 tools/heartbeat_tick.py --file FILE [--outbox DB] [--deadline TEXT] [--state S] [--live --send-cmd JSON]
    python3 tools/heartbeat_tick.py --print-cron --file FILE --outbox DB [--state S] [--python PATH] [--logs-dir DIR] [--checkout DIR]

Dry by default: the notes are only printed ("would send"). --live needs a sender, --outbox and --deadline; the tool installs no sender: from the shell the tower hands in its own with --send-cmd (a JSON argv list, never a shell string; one JSON line {key, text, to} on stdin, exit 0 = sent; NOT CHECKED: the tower command itself). The --send-cmd path is closed unless --state holds clean_dry >= 3 (every dry run with --state counts: exit 0 or 1 +1, exit 2 back to 0) and no <FILE>.live-stop exists (with it the run is dry and the count is reset). A state file that cannot be read is NOT CHECKED (live refused, dry exit 2). Without --send-cmd a shell --live is refused as before.
A non-blocking flock on <FILE>.lock (held = one line, exit 0); a file <FILE>.off switches the tick off (one line, exit 0).
A dry run is NOT write-free: it creates <FILE>.lock and, when BIFROST_HEARTBEATS is set, appends its own beat (job heartbeat_tick); it writes no outbox row and sends nothing. A blank --file is refused (exit 1) before anything is created.
Beats are read by the tool's own reader: bytes that are not UTF-8, a non-regular file (a fifo is never opened and gets no lock), a too deeply nested line and a job that is a list or an object are NOT CHECKED too. A beat with ts 0 is a real beat.
One unreadable beat line makes only its own job NOT CHECKED (exit 2, the other jobs are still evaluated); a file that cannot be read, or a line with no readable job name, makes every job NOT CHECKED. The read is bounded: more than 64 MB read (a file that grows during the read) is NOT CHECKED, and an int of more than 20 digits as ts is an unreadable line.
Exit 0 nothing missed and nothing NOT CHECKED, 1 a missed beat, 2 anything NOT CHECKED or refused (2 wins over 1). --print-cron only prints, it installs and writes nothing; its cron line runs the tool under a 120 s timeout inside the flock, so a stuck run is killed and frees the lock."""
import argparse
import fcntl
import json
import os
import shlex
import stat
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
from bifrost import heartbeat, heartbeat_notify, notifier  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auto_stamp_tick  # noqa: E402   (argv_of, runner, CLEAN_NEEDED: the one copy)

CHECKOUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
STATE_MAX = 1 << 20
STATE_BAD = "NOT CHECKED: the state file cannot be read"


class StateUnreadable(Exception):
    pass


def _no_const(c):
    raise ValueError(c)


def load_state(path):
    """-> clean_dry (int >= 0). No path or no file = 0. A non-regular file (fifo, folder, symlink), one over 1 MiB, bad UTF-8, NaN, too deep, a non-dict, a bool, negative or non-int clean_dry raises StateUnreadable. A fifo is never opened."""
    if not path:
        return 0
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise StateUnreadable()
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        return 0
    except OSError:
        raise StateUnreadable()
    try:
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise StateUnreadable()
            raw = f.read(STATE_MAX + 1)
        if len(raw) > STATE_MAX:
            raise StateUnreadable()
        d = json.loads(raw.decode("utf-8"), parse_constant=_no_const)
    except (OSError, ValueError, RecursionError):
        raise StateUnreadable()
    n = d.get("clean_dry", 0) if isinstance(d, dict) else None
    if type(n) is not int or n < 0:
        raise StateUnreadable()
    return n


def save_state(path, n):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644)
    with os.fdopen(fd, "w") as f:
        json.dump({"clean_dry": n}, f, sort_keys=True)
    os.replace(tmp, path)


def exit_code(missed, not_checked):
    return 2 if not_checked else 1 if missed else 0


def cron_lines(a):
    logs = a.logs_dir or os.path.dirname(os.path.abspath(a.file))
    tool = os.path.join(a.checkout or CHECKOUT, "tools", "heartbeat_tick.py")
    lock = a.file + ".cron.lock"                  # not the tool's own <FILE>.lock: a second flock on that file would always find it held
    cmd = "%s %s --file %s --outbox %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.file), shlex.quote(a.outbox))
    if a.state:
        cmd += " --state %s" % shlex.quote(a.state)
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "*/10 * * * * flock -n %s timeout -k 10 120 %s >> %s 2>&1" % (shlex.quote(lock), cmd, shlex.quote(os.path.join(logs, "heartbeat-tick.out")))]


def main(argv=None, now=None, sender=None, out=print, jobs=None, unscheduled=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", required=True)
    ap.add_argument("--outbox")
    ap.add_argument("--deadline")
    ap.add_argument("--state")
    ap.add_argument("--send-cmd")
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
    cmd_path = a.send_cmd is not None
    if cmd_path:
        if not a.live:
            out("REFUSED: --send-cmd needs --live")
            return 2
        if sender is not None:
            out("REFUSED: --send-cmd and an injected sender are two senders")
            return 2
        try:
            call = auto_stamp_tick.runner(auto_stamp_tick.argv_of(a.send_cmd, "--send-cmd"), "send")
        except auto_stamp_tick.Refused as e:
            out("REFUSED: %s" % e)
            return 2
        sender = lambda to, text, key: call({"key": key, "text": text, "to": to})
    if a.live and (sender is None or not a.outbox or not (a.deadline or "").strip()):
        out("REFUSED: --live needs a sender, --outbox and --deadline")
        return 2
    stopped = cmd_path and os.path.exists(a.file + ".live-stop")
    if stopped:
        out("heartbeat-tick live is stopped: %s.live-stop exists, running dry" % a.file)
        a.live, sender = False, None
    have, bad = 0, False
    if cmd_path or a.state:
        try:
            have = load_state(a.state)
        except StateUnreadable:
            out(STATE_BAD)
            bad = True
    if cmd_path and a.live:
        if bad:
            return 2
        if have < auto_stamp_tick.CLEAN_NEEDED:
            out("REFUSED: --live needs %d clean dry runs in the state file (have %d)" % (auto_stamp_tick.CLEAN_NEEDED, have))
            return 2
    ran = []

    def go():
        ran.append(1)
        return _run(a, int(now if now is not None else time.time()), sender, out, jobs, unscheduled, cmd_path)
    rc = _locked(a, go, out)
    if ran and not a.live and a.state:
        if bad:
            return 2
        try:
            save_state(a.state, 0 if stopped or rc == 2 else have + 1)
        except OSError:
            out("NOT CHECKED: the state file cannot be written")
            return 2
    return rc


def _locked(a, go, out):
    if os.path.exists(a.file + ".off"):
        out("heartbeat-tick is off: the file %s.off exists, nothing done" % a.file)
        return 0
    try:
        regular = stat.S_ISREG(os.stat(a.file).st_mode)
    except OSError:
        regular = True                   # missing or unreadable: the lock and the check below say so
    if not regular:                      # a fifo, a directory, a device: never opened, no lock made
        return go()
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
        return go()
    finally:
        lock.close()


def _run(a, now, sender, out, jobs, unscheduled, strict=False):
    sc = heartbeat_notify.scan(a.file, now, jobs)
    nc = heartbeat_notify.not_checked_of(sc, jobs, unscheduled)
    ms = heartbeat_notify.missed_of(sc, now, jobs)
    sent = 0
    for m in ms:
        out("missed: %s last ts %d age %d s limit %d s" % (m["job"], m["last_ts"], m["age"], m["limit"]))
    if ms and a.live:
        con = notifier.open_outbox(a.outbox)
        try:
            res = heartbeat_notify.send_notes(ms, a.deadline, now, con=con, sender=sender, dry=False)
            sent = len(res["sent"])
            if strict:                   # the --send-cmd path: a note neither sent nor already sent is NOT CHECKED
                nc += ["NOT CHECKED: note for %s: %s" % (heartbeat_notify._name(j), st) for j, st in res["status"].items() if st not in ("sent", "duplicate")]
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
