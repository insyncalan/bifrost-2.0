#!/usr/bin/env python3
"""rework_notify_run (row NEW-N8a): one scheduled run of tools/rework_notify.py, dry unless a person made the send switch file AND a sender is injected.

    python3 tools/rework_notify_run.py --state-dir DIR [--checkout DIR] [--python PATH]
    python3 tools/rework_notify_run.py --print-cron --state-dir DIR [--checkout DIR] [--python PATH] [--logs-dir DIR]

One run: (1) lock DIR/rework-notify.lock (held = one line, exit 0); (2) the stop file DIR/rework-notify.stop (present = one line, a json line with mode "stopped", exit 0, nothing called);
(3) the outbox DIR/rework-outbox.sqlite (written only by the tick's apply run): absent = nothing to do, exit 0, the tool is not called;
(4) rework_notify.main(["--outbox", OUTBOX]) in this process, its `would send to` lines unchanged. With --apply only when DIR/rework-notify.send is a regular file (lstat) AND main(sender=) was given a sender: then notifier.open_outbox is
opened, rework_notify.main([... "--apply"], sender=, con=) is called and the connection is closed. The shell entry injects say_sender (say.sh to wanda) only when env REWORK_NOTIFY_SAY_SH is an executable file; otherwise it stays dry and a send file without a sender is NOT CHECKED, exit 2.
(5) ONE summary line: rework-notify-run <ts Dubai> mode=<dry|send> [outbox=absent] would=<n> not_checked=<n> exit=<code>, and one json line in DIR/rework-notify-runs.jsonl: {ts, mode, rc, would, not_checked}.
Exit: the tool's exit (0 or 2); 2 for anything else. A failure is one line "NOT CHECKED: rework notify did not complete (<reason>)". KeyboardInterrupt and SystemExit propagate.
LIMIT: the live say.sh is NOT CHECKED; not run against the live outbox; the tower python, crontab and timezone are NOT CHECKED."""
import argparse
import contextlib
import datetime
import fcntl
import io
import json
import os
import shlex
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import pickup_tick_run as ptr  # noqa: E402  (open_regular, the Dubai clock: one copy)
import rework_tick_run as rtr  # noqa: E402  (log_line: one copy)
import rework_notify  # noqa: E402
from bifrost import notifier  # noqa: E402

CHECKOUT = os.path.dirname(HERE)
CRON_TIMEOUT = "timeout -k 10 540"
OUTBOX_MAX = 64 * 1024 * 1024
WOULD = "would send to "
NC = "NOT CHECKED"
SAY_ENV = "REWORK_NOTIFY_SAY_SH"
SAY_TO = "wanda"
SAY_TIMEOUT = 30
SAY_MAX = 299


def paths(sd):
    return {k: os.path.join(sd, v) for k, v in (("lock", "rework-notify.lock"), ("stop", "rework-notify.stop"), ("send", "rework-notify.send"), ("log", "rework-notify-runs.jsonl"), ("cron_lock", "rework-notify.cron.lock"), ("outbox", "rework-outbox.sqlite"))}


def cron_lines(a):
    """-> [comment line with the one-time mkdir, the one crontab line]; never the send file."""
    p, logs = paths(a.state_dir), a.logs_dir or os.path.join(a.state_dir, "logs")
    cmd = [a.python, os.path.join(a.checkout, "tools", "rework_notify_run.py"), "--state-dir", a.state_dir]
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "*/10 * * * * flock -n %s %s %s >> %s 2>&1" % (shlex.quote(p["cron_lock"]), CRON_TIMEOUT, " ".join(shlex.quote(x) for x in cmd), shlex.quote(os.path.join(logs, "rework-notify.out")))]


def finish(sd, now, rc, lines, mode, out, absent=False, would=0, nc=0):
    ts = now.strftime("%Y-%m-%d %H:%M")
    entry = {"ts": ts, "mode": mode, "rc": rc, "would": would, "not_checked": nc}
    if not rtr.log_line(paths(sd)["log"], entry):          # the log is written first so a failure shows in the summary
        nc, rc = nc + 1, 2
    for ln in lines:
        out(ln)
    out("rework-notify-run %s mode=%s%s would=%d not_checked=%d exit=%d" % (ts, mode, " outbox=absent" if absent else "", would, nc, rc))
    return rc


def _check_outbox(path):
    """-> None if the outbox is a plain file of a sane size, else the reason. lstat only: a FIFO, folder or link is never opened."""
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode):
        return "outbox is not a regular file"
    if st.st_size > OUTBOX_MAX:
        return "outbox is larger than %d bytes" % OUTBOX_MAX
    return None


def _call(fn, argv, sender, con, tickets=None):
    """-> (rc, stdout text, stderr text) of one in-process call of the tool. tickets (row 2192) is passed only when given."""
    o, e = io.StringIO(), io.StringIO()
    kw = {} if tickets is None else {"tickets": tickets}
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        rc = fn(argv, sender=sender, con=con, **kw)
    return rc, o.getvalue(), e.getvalue()


def _run(a, fn, sender, now, out, tickets=None):
    sd, p = a.state_dir, paths(a.state_dir)
    if os.path.lexists(p["stop"]):
        out("rework-notify-run stopped: %s is present, nothing run" % p["stop"])
        rtr.log_line(p["log"], {"ts": now.strftime("%Y-%m-%d %H:%M"), "mode": "stopped", "rc": 0})
        return 0
    try:
        os.lstat(p["outbox"])
    except FileNotFoundError:
        return finish(sd, now, 0, [], "dry", out, absent=True)
    except OSError as e:
        return finish(sd, now, 2, ["%s: rework notify did not complete (outbox %s)" % (NC, type(e).__name__)], "dry", out, nc=1)
    lines, mode, pre = [], "dry", 0
    try:
        sendfile = stat.S_ISREG(os.lstat(p["send"]).st_mode)
    except OSError:
        sendfile = False
    if sendfile and sender is None:
        lines.append("%s: rework-notify.send is set but no sender is wired, dry" % NC)
        pre = 1
    elif sendfile:
        mode = "send"
    con = None
    try:
        why = _check_outbox(p["outbox"])
        if why:
            raise OSError(why)
        argv = ["--outbox", p["outbox"]]
        if mode == "send":
            con = notifier.open_outbox(p["outbox"])
            argv.append("--apply")
        rc, so, se = _call(fn, argv, sender if mode == "send" else None, con, tickets() if callable(tickets) else tickets)
    except Exception as e:  # noqa: BLE001  (a tool that raises is NOT CHECKED, never "no change")
        reason = str(e) if isinstance(e, OSError) and e.args and isinstance(e.args[0], str) and not e.errno else type(e).__name__
        return finish(sd, now, 2, lines + ["%s: rework notify did not complete (%s)" % (NC, reason)], mode, out, nc=pre + 1)
    finally:
        if con is not None:
            con.close()
    would = [x for x in so.splitlines() if x.startswith(WOULD)]
    ncs = [x for x in se.splitlines() if x.startswith(NC)]
    bad = [x for x in ncs if x.startswith(NC + ": the outbox cannot be read")]
    if bad:
        ncs = ["%s: rework notify did not complete (%s)" % (NC, bad[0][bad[0].find("(") + 1:].rstrip(")"))]
    if rc not in (0, 2):
        ncs = ["%s: rework notify did not complete (exit %s)" % (NC, rc)]
    return finish(sd, now, rc if rc in (0, 2) and not pre else 2, lines + would + ncs, mode, out, would=len(would), nc=pre + len(ncs))


def main(argv=None, run=None, now=None, out=print, sender=None, tickets=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--checkout", default=CHECKOUT)
    ap.add_argument("--python", default="python3")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--logs-dir")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    a.state_dir, a.checkout = os.path.abspath(a.state_dir), os.path.abspath(a.checkout)
    a.logs_dir = os.path.abspath(a.logs_dir) if a.logs_dir else a.logs_dir
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    if not os.path.isdir(a.state_dir):
        out("REFUSED: --state-dir %s is not a folder" % a.state_dir)
        return 2
    now = now or datetime.datetime.now(ptr.DUBAI)
    try:
        lock = ptr.open_regular(paths(a.state_dir)["lock"], os.O_RDWR | os.O_CREAT)
    except OSError as e:
        return finish(a.state_dir, now, 2, ["%s: rework notify did not complete (lock file not usable: %s)" % (NC, type(e).__name__)], "dry", out, nc=1)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("rework-notify-run busy: another run holds the lock, nothing done")
            return 0
        return _run(a, run or rework_notify.main, sender, now, out, tickets)
    finally:
        os.close(lock)


_main = main  # the real run function; entry() calls it by this fixed name


def say_sender(say_sh, run=subprocess.run, timeout=SAY_TIMEOUT):
    """-> sender(to, text, key) that runs `WO_FROM=rework-notify SAY_SH wanda TEXT` (no shell, text as one argument, timeout). Every notice goes to wanda whatever `to` is (ruling 06-12). A non-zero exit, a timeout or an OS error raises: the send failed, never counted as sent."""
    def send(to, text, key):
        text = " ".join(str(text).split())[:SAY_MAX]
        r = run([say_sh, SAY_TO, text], shell=False, timeout=timeout, env=dict(os.environ, WO_FROM="rework-notify"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if r.returncode != 0:
            raise RuntimeError("say.sh exit %s: %s" % (r.returncode, " ".join((r.stderr or "").split())[:200]))
    return send


def live_tickets(opener=None):
    """Row 2192: {ticket: engine stage} read from the live KV ledger; any failure gives rework_notify.UNREAD (NOT CHECKED: --apply then sends nothing). Called once per run, only when the run is going to look at the tool."""
    try:
        from bifrost import kv_ledger  # noqa: E402
        kvl = (opener or (lambda: kv_ledger.cli_open("rework-notify")))()
        if kvl is None:
            return rework_notify.UNREAD
        try:
            rows = kvl.rows()
        finally:
            kvl.close()
        return {str(t): r["stage"] for t, r in rows.items() if isinstance(r, dict) and isinstance(r.get("stage"), int)}
    except Exception:  # noqa: BLE001
        return rework_notify.UNREAD


def entry(argv=None, env=None, main_fn=None, tickets=live_tickets):
    """The shell entry: injects say_sender when REWORK_NOTIFY_SAY_SH names an executable file, else stays dry with a NOT CHECKED line."""
    env = os.environ if env is None else env
    path = env.get(SAY_ENV) or ""
    sender = None
    if path and os.path.isfile(path) and os.access(path, os.X_OK):
        sender = say_sender(path)
    else:
        print("%s: %s is unset or not an executable file, dry" % (NC, SAY_ENV), file=sys.stderr)
    return (main_fn or _main)(argv, sender=sender, tickets=tickets)


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    main = entry  # the shell entry is entry(): main() plus the say.sh sender
    sys.exit(heartbeat.run("rework_notify_run", main, os.environ.get("BIFROST_HEARTBEATS")))
