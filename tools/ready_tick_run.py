#!/usr/bin/env python3
"""ready_tick_run: the scheduled caller of tools/ready_fix_tick.py (G11, plan row 1912). It builds the one command, runs it through an injected runner, and logs one run line and one json line. It decides nothing about WHICH ticket is fixed.

    python3 tools/ready_tick_run.py --state-dir DIR [--apply --requester ID --status-field N [--board-json F] [--options F]] [--python PATH] [--timeout SECONDS]
    python3 tools/ready_tick_run.py --print-cron --state-dir DIR [--python PATH] [--logs-dir DIR] [--checkout DIR]

Dry (default) runs `tools/ready_fix_tick.py --kv`. Live runs `tools/ready_fix_tick.py --kv --apply --state DIR/ready-fix-state.json --requester ID` and is refused unless --requester is given and not blank, and the run log DIR/ready-tick-runs.jsonl ends with 3 clean dry runs in a row (clean = mode dry, rc 0, ts under 30 minutes old, summary with not_checked=0). --apply also needs --status-field and the files --board-json / --options (default DIR/items.json, DIR/board-options.json), else NOT CHECKED naming what is missing, exit 2, nothing run.
Order: (1) kill switch file DIR/ready-tick.stop present (any content): one line, one json line with mode 'stopped', exit 0, nothing run; (2) guards (--apply needs --requester, then 3 clean dry runs): REFUSED, exit 2; (3) non-blocking lock DIR/ready-tick.lock (held: one line, exit 0); (4) the command; (5) one run line 'ready-tick-run <date time Dubai> mode=<dry|apply> rc=<code> <last ready_fix_tick line>' and one json line {ts, mode, rc, summary}.
Exit codes follow ready_fix_tick: 0 clean, 1 something NOT CHECKED or a fix not written, 2 usage, refused, crash, or no 'ready_fix_tick ' summary line (NOT CHECKED, never no change).
--print-cron only PRINTS two lines (the mkdir comment and the crontab line every 5 minutes (*/5), never --apply) and installs nothing.
LIMIT: not run against the live KV, Dum-E, wo.py or the tower crontab (NOT CHECKED)."""
import argparse
import datetime
import fcntl
import json
import os
import re
import shlex
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
CRON_MINUTE = "*/5"      # every 5 minutes (row 1969, Done-when)
TOOL = "tools/ready_fix_tick.py"
TAIL_BYTES = 262144      # the clean-run check reads only the end of the log
CLEAN_NEEDED = 3
SUMMARY_MAX = 500
FRESH_SECONDS = 1800     # a clean dry line must be younger than 30 minutes (row 2184)
REASON_START = ("NOT CHECKED", "REFUSED", "not_checked:")      # row 2352: the child lines that name a row and a reason (its `not_checked: <row> <why>` lines too)
REASONS_MAX, REASON_CHARS = 5, 200
NOT_CHECKED_COUNT = re.compile(r"(?<!\w)(\w*not_checked)=(\d+)(?!\w)")      # every key that ends in not_checked (row 2279: kv_not_checked=3 is not clean)


def reasons_of(text):
    """row 2352: the child's NOT CHECKED / REFUSED / `not_checked:` lines, control characters escaped, each at most 200 characters, at most 5 entries (a longer list is its first 4 and one last `+N more`)."""
    got = []
    for ln in (text or "").splitlines():
        if ln.startswith(REASON_START):
            ln = "".join(c if 32 <= ord(c) != 127 else "\\x%02x" % ord(c) for c in ln)
            got.append(ln[:REASON_CHARS])
    if len(got) > REASONS_MAX:
        got = got[:REASONS_MAX - 1] + ["+%d more" % (len(got) - REASONS_MAX + 1)]
    return got


def build_command(python, apply, state_dir, requester, status_field=None, board_json=None, options=None):
    cmd = [python, TOOL, "--kv"]
    if apply:
        cmd += ["--apply", "--state", os.path.join(state_dir, "ready-fix-state.json"), "--requester", requester,
                "--status-field", str(status_field), "--board-json", board_json, "--options", options]
    return cmd


def default_runner(python, checkout, timeout):
    def run(cmd):
        p = subprocess.run(cmd, cwd=checkout, capture_output=True, timeout=timeout)
        return p.returncode, (p.stdout or b"").decode("utf-8", "replace")
    return run


def open_regular(path, flags):
    """open without ever blocking; None unless it is a regular file (a FIFO or a folder in its place)"""
    try:
        fd = os.open(path, flags | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            return None
    except OSError:
        os.close(fd)
        return None
    return fd


def fresh_clean(e, now):
    """-> True when the log entry e is a clean dry line: mode dry, rc 0, a ts (YYYY-MM-DD HH:MM Dubai) 0 to 30 minutes before now, and a summary with not_checked=0."""
    if not (isinstance(e, dict) and e.get("mode") == "dry" and type(e.get("rc")) is int and e["rc"] == 0):
        return False
    ts, summary = e.get("ts"), e.get("summary")
    if not (isinstance(ts, str) and isinstance(summary, str) and summary.startswith("ready_fix_tick ")):
        return False
    counts = NOT_CHECKED_COUNT.findall(summary)
    if not any(k == "not_checked" for k, _ in counts) or any(c.strip("0") for _, c in counts):      # all zeros as TEXT: a 5000-digit value is never turned into an int (row 2279)
        return False
    try:
        t = datetime.datetime.strptime(ts, "%Y-%m-%d %H:%M").replace(tzinfo=DUBAI)
    except ValueError:
        return False
    return 0 <= (now - t).total_seconds() < FRESH_SECONDS


def clean_dry_runs(log_path, now):
    """-> True when the last CLEAN_NEEDED lines of the log are all clean dry lines (fresh_clean). Anything unreadable or odd is not clean."""
    fd = open_regular(log_path, os.O_RDONLY)
    if fd is None:
        return False
    try:
        size = os.fstat(fd).st_size
        start = max(0, size - TAIL_BYTES)
        os.lseek(fd, start, os.SEEK_SET)
        data = b""
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            data += chunk
    except OSError:
        return False
    finally:
        os.close(fd)
    lines = data.decode("utf-8", "replace").split("\n")
    if start > 0:
        lines = lines[1:]      # the first line may be cut
    lines = [x for x in lines if x.strip()]
    if len(lines) < CLEAN_NEEDED:
        return False
    for ln in lines[-CLEAN_NEEDED:]:
        try:
            e = json.loads(ln)
        except (ValueError, RecursionError):
            return False
        if not fresh_clean(e, now):
            return False
    return True


def append_log(log_path, entry):
    fd = open_regular(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    if fd is None:
        return False
    try:
        os.write(fd, (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8"))
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def logs_dir(a):
    return a.logs_dir or os.path.join(a.state_dir, "logs")


def cron_lines(a):
    lock = os.path.join(a.state_dir, "ready-tick.cron.lock")
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "ready_tick_run.py")
    cmd = "%s %s --state-dir %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.state_dir))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs_dir(a)),
            "%s * * * * flock -n %s timeout -k 10 1000 %s >> %s 2>&1 || echo \"NOT CHECKED: ready-tick did not run or did not finish (lock held, timeout or error)\" >> %s" % (CRON_MINUTE, shlex.quote(lock), cmd, shlex.quote(os.path.join(logs_dir(a), "ready-tick.out")), shlex.quote(os.path.join(logs_dir(a), "ready-tick.out")))]


def main(argv=None, runner=None, now=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--requester")
    ap.add_argument("--status-field", type=int, help="the board Status field id the move to Ready needs (--apply only)")
    ap.add_argument("--board-json", help="the project items file (--apply only; default DIR/items.json)")
    ap.add_argument("--options", help="the board options file (--apply only; default DIR/board-options.json)")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default=sys.executable or "python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    ap.add_argument("--timeout", type=int, default=900)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.print_cron:
        if a.apply:
            out("REFUSED: --print-cron never takes --apply")
            return 2
        for ln in cron_lines(a):
            out(ln)
        return 0
    sd = a.state_dir
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 2
    stop, log_p = os.path.join(sd, "ready-tick.stop"), os.path.join(sd, "ready-tick-runs.jsonl")
    mode = "apply" if a.apply else "dry"
    t_now = (now or (lambda: datetime.datetime.now(DUBAI)))()
    ts = t_now.strftime("%Y-%m-%d %H:%M")

    def log(m, rc, summary, reasons=()):
        entry = {"ts": ts, "mode": m, "rc": rc, "summary": summary[:SUMMARY_MAX]}
        if reasons:
            entry["reasons"] = list(reasons)      # row 2352: a new field only when the child named a reason; the four old fields are as before
        if not append_log(log_p, entry):
            out("NOT CHECKED: run log %s not written" % log_p)
            return False
        return True
    if os.path.lexists(stop):
        line = "ready-tick-run stopped: %s is present, nothing run" % stop
        out(line)
        return 0 if log("stopped", 0, line) else 2
    if a.apply and not (a.requester and a.requester.strip()):
        out("REFUSED: --apply needs --requester (no default, not blank)")
        return 2
    if a.apply and (a.status_field is not None and a.status_field < 1):
        out("REFUSED: --status-field must be a positive whole number")
        return 2
    apply_now, refused_gate = a.apply, False
    if a.apply and not clean_dry_runs(log_p, t_now):      # row 2346: ONLY this refusal still runs the DRY command and logs it (so the gate can fill); the exit stays 2
        out("REFUSED: --apply needs 3 clean dry runs in a row, each younger than 30 minutes with not_checked=0 (run log %s)" % log_p)
        apply_now, refused_gate, mode = False, True, "dry"
    board_json = a.board_json or os.path.join(sd, "items.json")
    options = a.options or os.path.join(sd, "board-options.json")
    if apply_now:
        missing = []
        if a.status_field is None:
            missing.append("--status-field")
        if not os.path.isfile(board_json):
            missing.append("--board-json (no file %s)" % board_json)
        elif os.path.getsize(board_json) == 0:
            missing.append("--board-json (empty file %s)" % board_json)
        if not os.path.isfile(options):
            missing.append("--options (no file %s)" % options)
        elif os.path.getsize(options) == 0:
            missing.append("--options (empty file %s)" % options)
        if missing:
            out("NOT CHECKED: --apply cannot move a ticket to Ready, missing %s; nothing run" % ", ".join(missing))
            return 2
    lock_fd = open_regular(os.path.join(sd, "ready-tick.lock"), os.O_RDWR | os.O_CREAT)
    if lock_fd is None:
        out("NOT CHECKED: lock file %s cannot be opened, nothing run" % os.path.join(sd, "ready-tick.lock"))
        return 2
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("ready-tick-run busy: another run holds the lock, nothing done")
            return 0
        runner = runner or default_runner(a.python, a.checkout or os.path.dirname(HERE), a.timeout)
        cmd = build_command(a.python, apply_now, sd, (a.requester or "").strip() if apply_now else None,
                            a.status_field, board_json, options)
        try:
            crc, text = runner(cmd)
            err = None
        except Exception as e:      # noqa: BLE001  (a crash or a timeout is NOT CHECKED, the lock is freed below)
            crc, text, err = None, "", type(e).__name__
        summary = None
        for ln in (text or "").splitlines():
            if ln.startswith("ready_fix_tick "):
                summary = ln
        if err is not None:
            bad = "ready_fix_tick did not run (%s)" % err
        elif type(crc) is not int or crc not in (0, 1, 2):
            bad = "ready_fix_tick did not run (rc %s)" % (crc if type(crc) is int and abs(crc) < 10 ** 6 else "?")
        elif summary is None:
            bad = "ready_fix_tick gave no summary line"
        else:
            bad = None
        if bad:
            out("NOT CHECKED: " + bad)
            summary, rc = "NOT CHECKED: " + bad, 2
        else:
            rc = crc
        out("ready-tick-run %s mode=%s rc=%d %s" % (ts, mode, rc, summary))
        reasons = reasons_of(text)
        for ln in reasons:
            out(ln)      # row 2352: after the summary, so ready-tick.out names the row and the reason
        if not log(mode, rc, summary, reasons):
            rc = 2
        return 2 if refused_gate else rc      # row 2346: a refused apply stays exit 2 (Romanoff WO-M69544)
    finally:
        os.close(lock_fd)


if __name__ == "__main__":
    sys.exit(main())
