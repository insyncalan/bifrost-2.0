#!/usr/bin/env python3
"""rework_tick_run (row 1971, piece b): one scheduled run (dry unless a person made the apply switch file) of the rework chain: tools/rework_prs.py, then tools/rework_tick.py --kv.

    python3 tools/rework_tick_run.py --state-dir DIR [--checkout DIR] [--python PATH] [--extra FILE | --auto-extra]
    python3 tools/rework_tick_run.py --print-cron --state-dir DIR [--checkout DIR] [--python PATH] [--extra FILE | --auto-extra] [--logs-dir DIR]

One run: (1) lock DIR/rework-tick.lock (held = one line, exit 0, nothing started); (2) the stop file DIR/rework-tick.stop (present = one line, a json line with mode "stopped", exit 0, nothing started);
(3) the old DIR/rework-prs.json is removed, then ONE command each, timeout 280 s:
    PYTHON CHECKOUT/tools/rework_prs.py --out DIR/rework-prs.json [--extra FILE]
    PYTHON CHECKOUT/tools/rework_tick.py --kv --prs DIR/rework-prs.json [--apply --outbox DIR/rework-outbox.sqlite]
The producer exits 0 or 2 (2 = some entry NOT CHECKED, the file is still written and the tick lists those tickets); another exit, no file written, a raise or a timeout is NOT CHECKED, the tick is not started.
With --auto-extra (row N8c; never together with --extra) the old DIR/rework-jobs.json and DIR/rework-extra.json are removed and two steps run first, each timeout 280 s:
    PYTHON CHECKOUT/tools/rework_jobs.py --out DIR/rework-jobs.json
    PYTHON CHECKOUT/tools/rework_extra.py --jobs DIR/rework-jobs.json --out DIR/rework-extra.json
and the producer gets --extra DIR/rework-extra.json. A step may exit 0 or 2 when its file exists; anything else, a raise, a timeout or no file removes the extra file, the producer runs WITHOUT --extra, "NOT CHECKED: rework extra did not complete (<reason>)" is added and the run exits 2; the tick still starts.
The tool has NO --apply flag. The tick gets "--apply --outbox DIR/rework-outbox.sqlite" ONLY when DIR/rework-tick.apply is a regular file (by lstat) that a person created; no code here creates it. No file = dry. A symlink, folder or FIFO there is never opened: one added line "NOT CHECKED: rework-tick.apply is not a regular file, run is dry", the run is dry. The stop file wins. The producer never gets --apply. The printed cron line never carries the switch (see docs/rework-tick-install.md).
(4) ONE summary line: rework-tick-run <ts Dubai> mode=<dry|apply> tickets=<n> jobs=<n> not_checked=<n> exit=<code>   (counts of the json the tick prints; "-" where unreadable);
(5) one json line in DIR/rework-tick-runs.jsonl: {ts, mode dry|apply|stopped, rc, clean, tickets, jobs, not_checked}.
Exit: the tick's exit (0 or 2) ; 2 for anything else. A failure adds one line before the summary: "NOT CHECKED: rework run did not complete (<reason>)".
LIMIT: not run against the live KV (NOT CHECKED); the tower python, crontab and timezone are NOT CHECKED."""
import argparse
import datetime
import fcntl
import json
import os
import shlex
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pickup_tick_run as ptr  # noqa: E402  (open_regular, real_run, the Dubai clock: one copy)

CHECKOUT = os.path.dirname(HERE)
STEP_TIMEOUT = 280
CRON_TIMEOUT = "timeout -k 10 600"
OUT_MAX = 1048576


def paths(sd):
    return {k: os.path.join(sd, v) for k, v in (("lock", "rework-tick.lock"), ("stop", "rework-tick.stop"), ("prs", "rework-prs.json"), ("jobs", "rework-jobs.json"), ("xtra", "rework-extra.json"), ("log", "rework-tick-runs.jsonl"), ("cron_lock", "rework-tick.cron.lock"), ("apply", "rework-tick.apply"), ("outbox", "rework-outbox.sqlite"))}


def cron_lines(a):
    """-> [comment line with the one-time mkdir, the one crontab line]; never --apply."""
    p, logs = paths(a.state_dir), a.logs_dir or os.path.join(a.state_dir, "logs")
    cmd = [a.python, os.path.join(a.checkout, "tools", "rework_tick_run.py"), "--state-dir", a.state_dir, "--checkout", a.checkout] + (["--extra", a.extra] if a.extra else []) + (["--auto-extra"] if a.auto_extra else [])
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "*/5 * * * * flock -n %s %s %s >> %s 2>&1" % (shlex.quote(p["cron_lock"]), CRON_TIMEOUT, " ".join(shlex.quote(x) for x in cmd), shlex.quote(os.path.join(logs, "rework-tick.out")))]


def counts(text):
    """-> (tickets, jobs, not_checked) as text from the LAST json document in the output that is the tick summary (queue, jobs, not_checked lists);
    a stderr line before or after it is skipped; '-' where none can be read."""
    dec, lines, pos, found = json.JSONDecoder(), text.splitlines(keepends=True), 0, ("-", "-", "-")
    for ln in lines:
        if ln.startswith("{"):
            try:
                d, _ = dec.raw_decode(text, pos)
                n = tuple(str(len(d[k])) for k in ("queue", "jobs", "not_checked") if isinstance(d.get(k), list))
                if len(n) == 3:
                    found = n
            except (ValueError, AttributeError, RecursionError):
                pass
        pos += len(ln)
    return found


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


def finish(sd, now, rc, why, c, out, mode="dry"):
    ts = now.strftime("%Y-%m-%d %H:%M")
    if why:
        out("NOT CHECKED: rework run did not complete (%s)" % why)
    out("rework-tick-run %s mode=%s tickets=%s jobs=%s not_checked=%s exit=%d" % (ts, mode, c[0], c[1], c[2], rc))
    if not log_line(paths(sd)["log"], {"ts": ts, "mode": mode, "rc": rc, "clean": rc == 0 and not why, "tickets": c[0], "jobs": c[1], "not_checked": c[2]}):
        out("NOT CHECKED: run log %s not written" % paths(sd)["log"])
        return 2
    return rc


def step(run, cmd):
    """-> (rc, text, why); why is None when the command ran."""
    try:
        rc, text = run(cmd, STEP_TIMEOUT, dict(os.environ))
    except subprocess.TimeoutExpired:
        return 2, "", "%s timeout after %d s" % (os.path.basename(cmd[1]), STEP_TIMEOUT)
    except Exception as e:  # noqa: BLE001  (a call that raises is NOT CHECKED, never "no change")
        return 2, "", "%s raised %s" % (os.path.basename(cmd[1]), type(e).__name__)
    return rc, (text or "").encode("utf-8", "replace")[:OUT_MAX].decode("utf-8", "ignore"), None    # the output of a step is capped to OUT_MAX bytes


def switch_mode(path, out):
    """-> "apply" only when path is a regular file by lstat (never opened); a symlink, folder or FIFO is dry plus one NOT CHECKED line; no file is dry."""
    try:
        st = os.lstat(path)
    except OSError:
        return "dry"
    if stat.S_ISREG(st.st_mode):
        return "apply"
    out("NOT CHECKED: rework-tick.apply is not a regular file, run is dry")
    return "dry"


def make_extra(a, run, p, tools):
    """-> (extra file path or None, why or None). Removes the old jobs and extra files, runs rework_jobs.py then rework_extra.py; a failed step leaves no extra file."""
    for k in ("jobs", "xtra"):
        try:
            os.unlink(p[k])      # a stale file must never be read as this run's
        except FileNotFoundError:
            pass
        except OSError as e:
            return None, "old %s file not removable: %s" % (os.path.basename(p[k]), type(e).__name__)
    for cmd in ([a.python, os.path.join(tools, "rework_jobs.py"), "--out", p["jobs"]],
                [a.python, os.path.join(tools, "rework_extra.py"), "--jobs", p["jobs"], "--out", p["xtra"]]):
        out_file = cmd[-1]
        rc, _, why = step(run, cmd)
        if why is None and (rc not in (0, 2) or not os.path.isfile(out_file)):
            why = "%s exit %s, no file" % (os.path.basename(cmd[1]), rc)
        if why:
            try:
                os.unlink(p["xtra"])
            except OSError:
                pass
            return None, why
    return p["xtra"], None


def _run(a, run, now, out):
    sd, p = a.state_dir, paths(a.state_dir)
    if os.path.lexists(p["stop"]):
        out("rework-tick-run stopped: %s is present, nothing run" % p["stop"])
        if not log_line(p["log"], {"ts": now.strftime("%Y-%m-%d %H:%M"), "mode": "stopped", "rc": 0, "clean": False}):
            out("NOT CHECKED: run log %s not written" % p["log"])
            return 2
        return 0
    no = ("-", "-", "-")
    mode = switch_mode(p["apply"], out)
    try:
        os.unlink(p["prs"])      # a stale file from an earlier run must never be read as this run's
    except FileNotFoundError:
        pass
    except OSError as e:
        return finish(sd, now, 2, "old prs file not removable: %s" % type(e).__name__, no, out, mode)
    tools = os.path.join(a.checkout, "tools")
    extra, xwhy = a.extra, None
    if a.auto_extra:
        extra, xwhy = make_extra(a, run, p, tools)
        if xwhy:
            out("NOT CHECKED: rework extra did not complete (%s)" % xwhy)
    rc, _, why = step(run, [a.python, os.path.join(tools, "rework_prs.py"), "--out", p["prs"]] + (["--extra", extra] if extra else []))
    if why is None and (rc not in (0, 2) or (rc == 2 and not os.path.isfile(p["prs"]))):
        why = "rework_prs.py exit %s, no prs file" % rc
    if why:
        return finish(sd, now, 2, why, no, out, mode)
    rc, text, why = step(run, [a.python, os.path.join(tools, "rework_tick.py"), "--kv", "--prs", p["prs"]] + (["--apply", "--outbox", p["outbox"]] if mode == "apply" else []))
    if why is None and rc not in (0, 2):
        why = "rework_tick.py exit %s" % rc
    elif why is None and not text.strip():
        why = "rework_tick.py printed nothing"
    c = no if why else counts(text)
    if why is None and c == no:
        why = "rework_tick.py output not readable"
    return finish(sd, now, 2 if why or xwhy else rc, why, c, out, mode)


def main(argv=None, run=None, now=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--checkout", default=CHECKOUT)
    ap.add_argument("--python", default="python3")
    ap.add_argument("--extra", help="the {ticket: {pr_files, fix_files, proofs}} file rework_prs.py reads (a file you made; --auto-extra makes it each run)")
    ap.add_argument("--auto-extra", action="store_true", help="make the --extra file each run: rework_jobs.py, then rework_extra.py (row N8c)")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--logs-dir")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.auto_extra and a.extra:
        out("REFUSED: --auto-extra and --extra are two sources, give one")
        return 2
    a.state_dir, a.checkout = os.path.abspath(a.state_dir), os.path.abspath(a.checkout)
    a.extra = os.path.abspath(a.extra) if a.extra else a.extra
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
        return finish(a.state_dir, now, 2, "lock file not usable: %s" % type(e).__name__, ("-", "-", "-"), out)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("rework-tick-run busy: another run holds the lock, nothing done")
            return 0
        return _run(a, run or ptr.real_run, now, out)
    finally:
        os.close(lock)


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(HERE, "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("rework_tick_run", main, os.environ.get("BIFROST_HEARTBEATS")))
