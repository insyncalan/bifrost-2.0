#!/usr/bin/env python3
"""exit_tick_run: the scheduled caller of tools/exit_tick.py (G11, plan row 1926), built like merge_tick_run and ready_tick_run. It builds the one command, runs it through an injected runner, and logs one run line and one json line. It decides nothing about WHICH ticket is checked.

    python3 tools/exit_tick_run.py --state-dir DIR [--tickets FILE] [--facts FILE] [--apply] [--python PATH] [--timeout SECONDS]
    python3 tools/exit_tick_run.py --state-dir DIR --runlog FILE --kv [--outbox FILE] [--facts FILE] [--apply]
    python3 tools/exit_tick_run.py --print-cron --state-dir DIR [--python PATH] [--logs-dir DIR] [--checkout DIR] [--runlog FILE --kv]

Dry (default) runs `tools/exit_tick.py --tickets DIR/exit-tickets.json --facts DIR/exit-facts.json --done DIR/exit-done.json` (the two input files are made by whoever reads the board and GitHub; this wrapper reads neither). With --runlog the tool makes its own tickets from the feed run log: `--kv --runlog R --facts F --done D --outbox O` (the outbox defaults to DIR/exit-outbox.db); --tickets is then not passed. --db is RETIRED (row 2336): REFUSED, exit 2, nothing run. Bad mixes are REFUSED, exit 2, nothing run: --runlog without --kv; --kv without --runlog; --runlog with --tickets; --outbox without --kv. --apply adds `--apply` and is refused unless the run log DIR/exit-tick-runs.jsonl ends with 3 clean dry runs in a row (clean = mode dry and rc 0).
Order: (1) kill switch file DIR/exit-tick.stop present (any content): one line, one json line with mode 'stopped', exit 0, nothing run; (2) guard (--apply needs 3 clean dry runs): REFUSED, exit 2; (3) non-blocking lock DIR/exit-tick.lock (held: one line, exit 0); (4) the command; (5) the tool's own REFUSED and NOT CHECKED lines, then one run line
    exit-tick-run <ts Dubai> tickets=<n> checked=<n> jobs=<n> written=<n> not_checked=<n> exit=<code>
and one json line {ts, mode, rc, summary} in the run log. The counts are read from the summary line `exit_tick tickets=... ` the tool prints (the wrapper sees only its stdout); a count that cannot be read prints '-'.
Every file opened (lock, run log, and the tool's inputs) is lstat + O_NONBLOCK|O_NOFOLLOW + fstat S_ISREG: a FIFO cannot hang a run, a symlink is refused. The log is read from the end, at most LOG_TAIL_BYTES. A log write that fails, an unwritable state folder or any other crash is NOT CHECKED, exit 2, with the run line, never a traceback.
Exit: 0 = clean (or the lock was held, or stopped), 2 = REFUSED, or anything NOT CHECKED (a crash, a timeout, an exit code the tool does not use, no summary line: "NOT CHECKED: exit_tick did not run (<reason>)", never no change). Without --kv, exit_tick has no writer, so even an allowed --apply ends REFUSED, exit 2 (use --runlog with --kv to name a writer).
--print-cron only PRINTS two lines (the mkdir comment and the hourly crontab line, run under `timeout -k 10 600`, never --apply) and installs nothing.
LIMIT: not run against the live KV, Dum-E, wo.py or the tower crontab (NOT CHECKED)."""
import argparse
import datetime
import fcntl
import json
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import exit_tick  # noqa: E402  (the one copy of open_regular and safe_line)
from exit_tick import safe_line  # noqa: E402
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
CRON_MINUTE = 14      # not the feed's 3,8,13,18,23,...; not 2-57/5 (merge tick), 11, 17, 20
TOOL = "tools/exit_tick.py"
SUMMARY = re.compile(r"^exit_tick tickets=([0-9]+|-) checked=([0-9]+|-) jobs=([0-9]+|-) written=([0-9]+|-) not_checked=([0-9]+|-)\Z")
SUMMARY_MAX = 500
LOG_TAIL_BYTES = 1 << 20      # the clean-run check reads at most this many bytes from the END of the log
CLEAN_NEEDED = 3
MAX_AGE_MINUTES = 30          # row 2178: a clean dry line, the facts file and the tickets file must be younger than this to unlock --apply
CLOCK_SKEW_SECONDS = 120      # a ts or file time this far ahead of the clock is a clock error, not fresh
CHECKED_COUNT = re.compile(r"\bchecked=([0-9]+)\b")
NOT_CHECKED_COUNT = re.compile(r"\bnot_checked=([0-9]+)\b")
TS_FORMAT = "%Y-%m-%d %H:%M"
DEFAULT_TIMEOUT = 540         # inside the cron line's `timeout -k 10 600`
CRON_TIMEOUT = "timeout -k 10 600"
NO_COUNTS = ("-",) * 5
NC_TICKET = re.compile(r"NOT CHECKED: ticket ([0-9]+): ")
QA_SEEN = re.compile(r"^QA tick \((?:shadow|live)\): seen ([0-9]+),", re.M)
QA_TICK_NC = re.compile(r"^QA tick \((?:shadow|live)\):.*?, not checked ([0-9]+)(?:: (.*))?$", re.M)
TICKET_STEP = re.compile(r"^([0-9]+) [a-z_]+$")


def ticket_only_checked(text):
    """True when the output of a qa_tick pass has at least one NOT CHECKED line or names not-checked tickets in its tick line (`not checked K: <ticket> <step>; ...`, K = the names), every NOT CHECKED line is `NOT CHECKED: ticket <number>: ...` (one ticket each), there is no REFUSED line, and the tick line `QA tick (...): seen N` shows more tickets seen than tickets NOT CHECKED (at least one was checked). The run log marks such a dry pass ticket_nc: true and clean_dry_runs counts it as clean for the checked tickets; a NOT CHECKED about the KV, a file or the whole batch never does."""
    if not isinstance(text, str):
        return False
    lines = text.splitlines()
    if any(ln.startswith("REFUSED:") for ln in lines):
        return False
    nc = [ln for ln in lines if ln.startswith("NOT CHECKED:")]
    tickets = set()
    for ln in nc:
        m = NC_TICKET.match(ln)
        if not m:
            return False
        tickets.add(m.group(1))
    tl = QA_TICK_NC.search(text)      # the tick line names its not-checked rows too: `not checked K: <ticket> <step>; ...` (Wanda WO-M85367); K must equal the names, each one `<number> <step>`
    if tl and int(tl.group(1)) > 0:
        names = (tl.group(2) or "").split("; ") if tl.group(2) else []
        if len(names) != int(tl.group(1)):
            return False
        for n in names:
            m = TICKET_STEP.match(n)
            if not m:
                return False
            tickets.add(m.group(1))
    seen = QA_SEEN.search(text)
    return bool(tickets) and seen is not None and int(seen.group(1)) > len(tickets)


def open_regular(path, flags):
    """exit_tick.open_regular, but None (not an exception) unless it is a regular file: a FIFO, a symlink, a folder, a missing or unwritable path"""
    try:
        return exit_tick.open_regular(path, flags)
    except OSError:
        return None


def _fresh_line(e, now, max_age):
    """row 2178: a dry rc 0 line counts only with a ts (Dubai, minute) not older than max_age minutes and not ahead of the clock, and a summary that shows no not_checked above 0 and no NOT CHECKED text"""
    try:
        ts = datetime.datetime.strptime(e.get("ts"), TS_FORMAT).replace(tzinfo=DUBAI)
        age = (now - ts).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return False
    if age > max_age * 60 or age < -CLOCK_SKEW_SECONDS:
        return False
    s = e.get("summary", "")
    if not isinstance(s, str):
        return False
    if "NOT CHECKED" in s:
        return False
    ncs = NOT_CHECKED_COUNT.findall(s)
    if all(int(n) == 0 for n in ncs):
        return True
    # row 2365: not_checked above 0 is clean only beside at least one checked ticket
    return all(int(c) > 0 for c in CHECKED_COUNT.findall(s)) and bool(CHECKED_COUNT.findall(s))


def clean_dry_runs(log_path, skip_applied=False, now=None, max_age=MAX_AGE_MINUTES):
    """-> True when the last CLEAN_NEEDED lines of the log are all mode dry with rc 0. With skip_applied, trailing apply lines with rc 0, or rc 2 with the real true ticket_nc mark, are first set aside (an apply that worked, or only left single tickets NOT CHECKED, keeps the gate open; a failed apply, or a log of apply lines only, does not). Only the last LOG_TAIL_BYTES are read. Anything unreadable or odd (a FIFO, a symlink, bad bytes, nested json) is not clean. Row 2178: with `now` (a clock reading) each of the last lines must also be fresh (_fresh_line); without `now` the old rule only, which the other wrapper that imports this function still uses."""
    fd = open_regular(log_path, os.O_RDONLY)
    if fd is None:
        return False
    try:
        size = os.fstat(fd).st_size
        start = max(0, size - LOG_TAIL_BYTES)
        os.lseek(fd, start, os.SEEK_SET)
        data = b""
        while len(data) < LOG_TAIL_BYTES:
            chunk = os.read(fd, min(65536, LOG_TAIL_BYTES - len(data)))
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
    if skip_applied:
        while lines:
            try:
                e = json.loads(lines[-1])
            except (ValueError, RecursionError):
                return False
            if isinstance(e, dict) and e.get("mode") == "apply" and type(e.get("rc")) is int and (e["rc"] == 0 or e["rc"] == 2 and e.get("ticket_nc") is True):      # row 2424 AP5: an apply that exits 2 only for single NOT CHECKED tickets (the wrapper's ticket_nc mark) is set aside too
                lines.pop()
            else:
                break
    if len(lines) < CLEAN_NEEDED:
        return False
    for ln in lines[-CLEAN_NEEDED:]:
        try:
            e = json.loads(ln)
        except (ValueError, RecursionError):
            return False
        if not (isinstance(e, dict) and e.get("mode") == "dry" and type(e.get("rc")) is int and (e["rc"] == 0 or e["rc"] == 2 and e.get("ticket_nc") is True)):      # a dry exit 2 counts only when the wrapper marked it: every NOT CHECKED line named one ticket and a ticket was checked (ticket_only_checked)
            return False
        if now is not None and not _fresh_line(e, now, max_age):
            return False
    return True


def stale_input(path, now, max_age):
    """row 2178 -> None when the file is a regular file younger than max_age minutes (not ahead of the clock) holding non-empty json, else the reason (never a traceback)"""
    fd = open_regular(path, os.O_RDONLY)
    if fd is None:
        return "%s is missing or not a regular file" % os.path.basename(path)
    try:
        age = now.timestamp() - os.fstat(fd).st_mtime
        data = os.read(fd, exit_tick.MAX_INPUT + 1)
    except OSError:
        return "%s cannot be read" % os.path.basename(path)
    finally:
        os.close(fd)
    if age > max_age * 60 or age < -CLOCK_SKEW_SECONDS:
        return "%s is older than %d minutes" % (os.path.basename(path), max_age)
    try:
        empty = not json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        return "%s is not json" % os.path.basename(path)
    return "%s is empty" % os.path.basename(path) if empty else None


def append_log(log_path, entry):
    """-> True only when the whole line was written; False for anything else (never swallowed: the caller says NOT CHECKED)"""
    fd = open_regular(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    if fd is None:
        return False
    try:
        data = (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8")
        while data:
            n = os.write(fd, data)
            if not n or n < 0:
                return False
            data = data[n:]
        return True
    except (OSError, ValueError):
        return False
    finally:
        os.close(fd)


def build_command(python, apply, state_dir, tickets, facts, runlog=None, kv=False, outbox=None):
    done = os.path.join(state_dir, "exit-done.json")
    if not runlog:
        cmd = [python, TOOL, "--tickets", tickets, "--facts", facts, "--done", done]
    elif kv:
        cmd = [python, TOOL, "--kv", "--runlog", runlog, "--facts", facts, "--done", done, "--outbox", outbox or os.path.join(state_dir, "exit-outbox.db")]
    return cmd + ["--apply"] if apply else cmd


DB_RETIRED = "REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing run"


def flag_refusal(a):
    """-> the one REFUSED line for a bad mix of --kv, --runlog, --tickets and --outbox, or --db (retired, row 2336), or None"""
    if a.db:
        return DB_RETIRED
    if a.runlog and a.tickets:
        return "REFUSED: --runlog replaces --tickets, give one"
    if a.kv and not a.runlog:
        return "REFUSED: --kv needs --runlog"
    if a.runlog and not a.kv:
        return "REFUSED: --runlog needs --kv"
    if a.outbox and not a.kv:
        return "REFUSED: --outbox needs --kv"
    return None


def default_runner(python, checkout, timeout):
    def run(cmd):
        p = subprocess.run(cmd, cwd=checkout, capture_output=True, timeout=timeout)
        return p.returncode, (p.stdout or b"").decode("utf-8", "replace")
    return run


def logs_dir(a):
    return a.logs_dir or os.path.join(a.state_dir, "logs")


def cron_lines(a):
    lock = os.path.join(a.state_dir, "exit-tick.cron.lock")
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "exit_tick_run.py")
    cmd = "%s %s --state-dir %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.state_dir))
    for flag, val in (("--kv", a.kv), ("--runlog", a.runlog), ("--outbox", a.outbox)):
        if val:
            cmd += " " + flag + ("" if val is True else " " + shlex.quote(val))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs_dir(a)),
            "%d * * * * %s flock -n %s %s >> %s 2>&1" % (CRON_MINUTE, CRON_TIMEOUT, shlex.quote(lock), cmd, shlex.quote(os.path.join(logs_dir(a), "exit-tick.out")))]


def main(argv=None, runner=None, now=None, out=print):
    """a crash that is not a named case is NOT CHECKED, exit 2, with the run line: never a traceback"""
    ctx = {}
    raw, out = out, (lambda x: raw(safe_line(x)))
    try:
        return _main(argv, runner, now, out, ctx)
    except Exception as e:      # noqa: BLE001
        try:
            out("NOT CHECKED: exit_tick did not run (%s)" % type(e).__name__)
            line = "exit-tick-run %s tickets=- checked=- jobs=- written=- not_checked=- exit=2" % ctx.get("ts", "-")
            out(line)
            if ctx.get("log_p") and not append_log(ctx["log_p"], {"ts": ctx.get("ts", "-"), "mode": ctx.get("mode", "dry"), "rc": 2, "summary": line[:SUMMARY_MAX]}):
                out("NOT CHECKED: run log %s not written" % ctx["log_p"])
        except Exception:      # noqa: BLE001  (even the output failed: only the exit code is left)
            pass
        return 2


def _main(argv, runner, now, out, ctx):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--tickets", help="default DIR/exit-tickets.json")
    ap.add_argument("--facts", help="default DIR/exit-facts.json")
    ap.add_argument("--runlog", help="the feed run log: exit_tick makes its own tickets from it (needs --kv)")
    ap.add_argument("--kv", action="store_true", help="the live KV ledger (needs --runlog; the tower python)")
    ap.add_argument("--db", help="RETIRED (row 2336): refused with one line, nothing run")
    ap.add_argument("--outbox", help="with --kv; default DIR/exit-outbox.db")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default=sys.executable or "python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    ap.add_argument("--max-age-minutes", type=int, default=MAX_AGE_MINUTES, help="--apply needs fresh dry lines and fresh non-empty input files (default 30)")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    # the tool runs with cwd = the checkout: a relative path would name another folder there, so each path is made absolute against THIS process's cwd first
    a.state_dir = os.path.abspath(a.state_dir)
    a.tickets = os.path.abspath(a.tickets) if a.tickets else a.tickets
    a.facts = os.path.abspath(a.facts) if a.facts else a.facts
    a.logs_dir = os.path.abspath(a.logs_dir) if a.logs_dir else a.logs_dir
    a.runlog = os.path.abspath(a.runlog) if a.runlog else a.runlog
    a.db = os.path.abspath(a.db) if a.db else a.db
    a.outbox = os.path.abspath(a.outbox) if a.outbox else a.outbox
    bad_mix = flag_refusal(a)
    if bad_mix:
        out(bad_mix)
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
    stop, log_p = os.path.join(sd, "exit-tick.stop"), os.path.join(sd, "exit-tick-runs.jsonl")
    mode = "apply" if a.apply else "dry"
    clock = (now or (lambda: datetime.datetime.now(DUBAI)))()
    ts = clock.strftime(TS_FORMAT)
    ctx.update(ts=ts, log_p=log_p, mode=mode)

    def log(m, rc, summary):
        if not append_log(log_p, {"ts": ts, "mode": m, "rc": rc, "summary": summary[:SUMMARY_MAX]}):
            out("NOT CHECKED: run log %s not written" % log_p)
            return False
        return True
    if os.path.lexists(stop):
        line = "exit-tick-run stopped: %s is present, nothing run" % stop
        out(line)
        return 0 if log("stopped", 0, line) else 2
    apply_now, refused_gate = a.apply, False
    if a.apply and not clean_dry_runs(log_p, now=clock, max_age=a.max_age_minutes):      # row 2346: ONLY this refusal still runs the DRY command and logs it (so the gate can fill); the exit stays 2
        out("REFUSED: --apply needs 3 clean dry runs in a row")
        apply_now, refused_gate, mode = False, True, "dry"
        ctx.update(mode=mode)
    if apply_now:      # row 2178: the inputs the apply would read must be fresh and not empty (with --runlog the tickets come from the run log: only the facts file)
        files = [a.facts or os.path.join(sd, "exit-facts.json")] + ([] if a.runlog else [a.tickets or os.path.join(sd, "exit-tickets.json")])
        why = next(filter(None, (stale_input(f, clock, a.max_age_minutes) for f in files)), None)
        if why:
            out("NOT CHECKED: --apply is locked, %s" % why)
            return 2
    lock_fd = open_regular(os.path.join(sd, "exit-tick.lock"), os.O_RDWR | os.O_CREAT)
    if lock_fd is None:
        out("NOT CHECKED: exit_tick did not run (lock file cannot be opened)")
        line = "exit-tick-run %s tickets=- checked=- jobs=- written=- not_checked=- exit=2" % ts
        out(line)
        log(mode, 2, line)
        return 2
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("exit-tick-run busy: another run holds the lock, nothing done")
            return 0
        runner = runner or default_runner(a.python, a.checkout or os.path.dirname(HERE), a.timeout)
        cmd = build_command(a.python, apply_now, sd, a.tickets or os.path.join(sd, "exit-tickets.json"), a.facts or os.path.join(sd, "exit-facts.json"), a.runlog, a.kv, a.outbox)
        try:
            crc, text = runner(cmd)
            err = None
        except Exception as e:      # noqa: BLE001  (a crash or a timeout is NOT CHECKED, the lock is freed below)
            crc, text, err = None, "", type(e).__name__
        lines, counts = (text or "").splitlines(), None
        for ln in lines:
            m = SUMMARY.match(ln)
            if m:
                counts = m.groups()
        if err is not None:
            bad = err
        elif type(crc) is not int or crc not in (0, 2):
            bad = "rc %s" % (crc if type(crc) is int and abs(crc) < 10 ** 6 else "?")
        elif counts is None:
            bad = "no summary line"
        else:
            bad = None
        if bad:
            out("NOT CHECKED: exit_tick did not run (%s)" % bad)
            counts, rc = ("-",) * 5, 2
        else:
            for ln in lines:
                if ln.startswith(("REFUSED:", "NOT CHECKED:")):
                    out(ln)
            rc = crc
            if rc == 0 and (counts[4] == "-" or counts[1] == "-" or ((int(counts[4]) > 0 or any(x.startswith("NOT CHECKED:") for x in lines)) and int(counts[1]) == 0)):
                rc = 2      # row 2178, row 2365: a run that says NOT CHECKED with nothing checked is never rc 0 (so never a clean dry run); NOT CHECKED rows beside checked ones are skipped
        line = "exit-tick-run %s tickets=%s checked=%s jobs=%s written=%s not_checked=%s exit=%d" % ((ts,) + tuple(counts) + (rc,))
        out(line)
        if not log(mode, rc, line):
            rc = 2
        return 2 if refused_gate else rc      # row 2346: a refused apply stays exit 2 (Romanoff WO-M69544)
    finally:
        os.close(lock_fd)


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("exit_tick_run", main, os.environ.get("BIFROST_HEARTBEATS")))
