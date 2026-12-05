#!/usr/bin/env python3
"""shadow_report: read-only evidence report for the owner switch of 22 live jobs (the 9 ticks of G11 row 1994, N16a, plus board_read, build_results, sweep_events, event_writers_tick and release_exec, row 2030, and 8 more in row 2066). It prints, per job, how many runs its log shows, how many clean runs in a row, the NOT CHECKED count, the last run time and the last heartbeat, and says `ready for the owner switch: yes|no` (yes = 3 clean runs in a row, the last run a shadow run). It is evidence, not the owner's go: it turns nothing on and reads no crontab.
    python3 tools/shadow_report.py --state-dir STATE [--logs-dir LOGS] [--beats FILE] [--window N] [--tick NAME ...] [--evidence-dir DIR]
LOGS defaults to STATE/logs, FILE to the env BIFROST_HEARTBEATS, N to 50 runs. --evidence-dir writes, for each tick that is `yes`, ONE new file DIR/<tick>-evidence.txt (the last 3 clean run lines and the report line; the file `controls.py switch --evidence` reads); an existing file is never overwritten.
Exit 0 = the report was printed (also when every tick is `no`), 2 = a bad argument, a folder that is not one, an unknown tick, or an evidence file that exists. Never 1. LIMIT: the tower logs, crontab and heartbeat file are NOT CHECKED here (the profiles come from the code and docs)."""
import argparse
import os
import re
import stat
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))

MAX_READ = 1 << 20          # only the last 1 MiB of a log is read
NEED = 3                    # clean runs in a row
TS_RE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}(?::[0-9]{2})?)(?: |\Z)")
LIVE_NOTE = "already live: the last run is not a shadow run"
BAD_START = ("NOT CHECKED", "REFUSED", "Traceback")

def esc(text):
    """Printable ASCII/unicode kept; anything else (control, surrogate, separator) as an escape: a log text cannot forge a line."""
    return "".join(c if c.isprintable() else (("\\x%02x" % ord(c)) if ord(c) < 256 else ("\\u%04x" % ord(c)) if ord(c) < 65536 else ("\\U%08x" % ord(c))) for c in text)

def kv(rest):
    d = {}
    for tok in rest.split():
        k, eq, v = tok.partition("=")
        if eq and k not in d:
            d[k] = v
    return d

# One profile per tick: log name, run-line prefix, heartbeat key, switch file (None = typed in the crontab), the clean rule and the live rule over the key=value fields.
# A profile function gets the fields and the line rest and returns (clean, live).
def _queue(f, rest):
    return f.get("exit") == "0" and f.get("mode") == "dry" and not rest.endswith(" not run"), f.get("mode") == "send"

def _merge(f, rest):
    return f.get("exit") == "0" and f.get("mode") == "dry" and not rest.endswith(" not run clean"), f.get("mode") == "apply"

def _release(f, rest):
    return f.get("clean") == "yes" and f.get("mode") == "dry", f.get("mode") == "apply"

def _exit(f, rest):
    w = f.get("written", "")
    return f.get("exit") == "0" and f.get("not_checked") == "0" and w == "0", w.isascii() and w.isdigit() and int(w) > 0     # no mode field: written > 0 is the only sign of a live run

def _rework(f, rest):
    return f.get("mode") == "dry" and f.get("exit") == "0" and f.get("not_checked") == "0", f.get("mode") == "apply"

def _ready(f, rest):
    return f.get("mode") == "dry" and f.get("rc") == "0", f.get("mode") == "apply"

def _pickup(f, rest):
    return f.get("mode") == "dry" and f.get("exit") == "0", f.get("mode") == "live"

def _sweep(f, rest):
    return f.get("not_checked") == "0" and f.get("shadow") == "True", f.get("shadow") == "False"

# Row 2030: the five jobs whose run line has no time stamp and no mode field of their own; the line is the whole summary the tool prints.
def _written(f, rest):
    w = f.get("written", "")
    return f.get("not_checked") == "0" and w == "-", w not in ("", "-")      # a file name (or list) written = a live run

def _writers(f, rest):
    return f.get("live") == "0" and f.get("not_written") == "0", f.get("live") == "1"

def _rexec(f, rest):
    return f.get("mode") == "dry" and f.get("fail") == "0" and f.get("not_checked") == "0" and f.get("bad") == "0", f.get("mode") == "apply"

# Row 2066: eight more jobs whose wrapper prints one run line. A profile function may return None: the line is another job's, so it is no run.
def _merge_tick(f, rest):
    # The run line has no mode field and the tick writes the KV live, so the only dry signs are written=0 and sent=0 (plus exit=0). A run with written>0 or sent>0 is not clean and is a live run; any other value is not clean.
    w, s = f.get("written", ""), f.get("sent", "")
    live = any(v.isascii() and v.isdigit() and int(v) > 0 for v in (w, s))
    return f.get("exit") == "0" and w == "0" and s == "0", live

def _pickup_queue(f, rest):
    return f.get("exit") == "0" and f.get("mode") == "dry", f.get("mode") == "write"

def _qa_job(job):
    def fn(f, rest):
        if f.get("job") != job:
            return None
        return f.get("exit") == "0" and f.get("mode") == "dry", f.get("mode") == "apply"
    return fn

def _rework_notify(f, rest):
    return f.get("mode") == "dry" and f.get("exit") == "0" and f.get("not_checked") == "0", f.get("mode") == "apply"

def _board_tick(f, rest):
    s = f.get("sent", "")
    return f.get("exit") == "0" and f.get("not_checked") == "0" and s == "0", s.isascii() and s.isdigit() and int(s) > 0

def _drift_hourly(f, rest):
    # drift_hourly exits 1 when it prints ALERT lines; its summary line carries alerts=N (no exit field), so alerts=0 stands for exit 0. An exit field, if one is ever there, must be 0. Read only: never live.
    return f.get("alerts") == "0" and f.get("not_checked") == "0" and f.get("exit", "0") == "0", False

PROFILES = (
    ("queue-tick", "queue-tick.out", "queue-tick-run", "queue_tick", "queue-tick.send", _queue),
    ("merge-failed", "merge-failed-tick.out", "merge-failed-run", "merge_failed_run", "merge-failed.apply", _merge),
    ("release-tick", "release-tick.out", "release-tick-run", "release_tick", "release-tick.apply", _release),
    ("cut", "cut.out", None, "cut_run", "cut.apply", None),
    ("exit-tick", "exit-tick.out", "exit-tick-run", "exit_tick_run", None, _exit),
    ("rework-tick", "rework-tick.out", "rework-tick-run", "rework_tick", None, _rework),
    ("ready-tick", "ready-tick.out", "ready-tick-run", "ready_fix_tick", None, _ready),
    ("pickup-tick", "pickup-tick.out", "pickup-tick-run", "pickup_tick_run", None, _pickup),
    ("sweep-tick", "sweep-tick.out", None, "sweep_tick", None, _sweep),
    ("board-read", "board-read.out", "board-read items=", "board_read", None, _written),
    ("build-results", "build-results.out", "build_results tickets=", "build_results", None, _written),
    ("sweep-events", "sweep-events.out", "sweep_events tickets=", "sweep_events", None, _written),
    ("event-writers-tick", "event-writers-tick.out", "event_writers_tick live=", "event_writers_tick", None, _writers),
    ("release-exec", "release-exec.out", "release-exec run requests=", "release_exec", None, _rexec),
    ("merge-tick", "merge-tick.out", "merge-tick-run", "merge_tick_run", None, _merge_tick),
    ("pickup-queue", "pickup-queue.out", "pickup-queue-run", "pickup_queue_run", None, _pickup_queue),
    ("qa-tick", "qa-tick.out", "qa-tick-run", "qa_tick", None, _qa_job("qa_tick")),
    ("read-tick", "read-tick.out", "qa-tick-run", "read_tick", None, _qa_job("read_tick")),
    ("reentry-tick", "reentry-tick.out", "qa-tick-run", "reentry_tick", None, _qa_job("reentry_tick")),
    ("rework-notify", "rework-notify.out", "rework-notify-run", "rework_notify_run", None, _rework_notify),
    ("board-tick", "board-tick.out", "board-tick", "board_tick", None, _board_tick),
    ("drift-hourly", "drift-hourly.out", "drift_hourly", "drift_hourly", None, _drift_hourly),
)
NO_TS = ("board-read", "build-results", "sweep-events", "event-writers-tick", "release-exec")     # the run line starts with the prefix, has no time stamp
NAMES = [p[0] for p in PROFILES]

def classify(name, prefix, fn, line):
    """None = no run line; else dict(clean, live, ts) of the run this line ends. busy is no run; stopped is a run that is not clean."""
    if name == "cut":
        m = re.match(r"CUT RUN (dry|apply): ", line)
        if not m:
            return None                                     # includes `CUT RUN held` (lock held)
        a = re.search(r"; alert=([^;]*)", line)
        return dict(clean=m.group(1) == "dry" and a is not None and a.group(1).strip() == "no", live=m.group(1) == "apply", ts=None)
    if name == "sweep-tick":
        if not line.startswith("sweep tick visits="):
            return None
        clean, live = fn(kv(line), line)
        return dict(clean=clean, live=live, ts=None)
    if name in NO_TS:
        if not line.startswith(prefix):
            return None
        clean, live = fn(kv(line), line)
        return dict(clean=clean, live=live, ts=None)
    if not line.startswith(prefix + " "):
        return None
    rest = line[len(prefix) + 1:]
    if rest.startswith("busy:"):
        return None
    if rest.startswith("stopped:"):
        return dict(clean=False, live=False, ts=None)
    m = TS_RE.match(rest)
    if not m:
        return dict(clean=False, live=False, ts=None)       # a run line this tool cannot read: not clean, never yes
    res = fn(kv(rest[m.end():]), rest)
    if res is None:
        return None
    return dict(clean=res[0], live=res[1], ts=m.group(1))

def read_tail(path):
    """(text, None) or (None, reason). lstat, then O_NONBLOCK|O_NOFOLLOW and fstat: only a regular file is read, only its last 1 MiB; strict UTF-8."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None, "log not found"
    except OSError as e:
        return None, "log cannot be read (%s)" % (e.strerror or type(e).__name__)
    if not stat.S_ISREG(st.st_mode):
        return None, "log is not a regular file"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    except OSError as e:
        return None, "log cannot be opened (%s)" % (e.strerror or type(e).__name__)
    try:
        fs = os.fstat(fd)
        if not stat.S_ISREG(fs.st_mode):
            return None, "log is not a regular file"
        cut = fs.st_size > MAX_READ
        if cut:
            os.lseek(fd, fs.st_size - MAX_READ, os.SEEK_SET)
        chunks, got = [], 0
        while got < MAX_READ:
            b = os.read(fd, min(65536, MAX_READ - got))
            if not b:
                break
            chunks.append(b)
            got += len(b)
    except OSError as e:
        return None, "log cannot be read (%s)" % (e.strerror or type(e).__name__)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if cut:
        i = data.find(b"\n")
        data = data[i + 1:] if i >= 0 else b""              # the first line of the tail may be a partial one
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "log is not UTF-8"

def analyse(name, text, window):
    prefix, fn = next((p[2], p[5]) for p in PROFILES if p[0] == name)
    runs, bad, nc = [], False, 0
    for line in text.split("\n"):
        if line.endswith("\r"):
            line = line[:-1]
        starts_bad = line.startswith(BAD_START)
        if line.startswith("NOT CHECKED"):
            nc += 1
        if starts_bad:
            bad = True
        r = classify(name, prefix, fn, line)
        if r is not None:
            r["clean"] = r["clean"] and not bad
            r["nc"], r["line"] = nc, line
            runs.append(r)
            bad, nc = False, 0
    last = runs[-window:]
    not_checked = sum(r["nc"] for r in last) + nc           # lines after the last run line are in the window too
    streak = []
    for r in reversed(last):
        if not r["clean"]:
            break
        streak.append(r)
    streak.reverse()
    return dict(runs=len(last), last=last, streak=streak, not_checked=not_checked)

def beat_of(name_key, beats, now):
    if beats is None:
        return "NOT CHECKED"
    b = beats.get(name_key)
    if b is None:
        return "none"
    res = b.get("result")
    if res not in ("ok", "fail"):
        return "NOT CHECKED"
    return "%s(%dm)" % (res, max(0, int((now - b["ts"]) // 60)))

def read_beats(path, now):
    """{job: beat} or None (NOT CHECKED: no path, missing, not a regular file, or the shared reader refuses it)."""
    if not path:
        return None
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        from bifrost import heartbeat
        return heartbeat.last(path, now)
    except Exception:       # noqa: BLE001  (BeatsUnreadable, OSError, ValueError, RecursionError: all NOT CHECKED; KeyboardInterrupt and SystemExit are not caught)
        return None

def switch_of(state, fname):
    if fname is None:
        return "typed in crontab: not read"
    try:
        return "on" if stat.S_ISREG(os.lstat(os.path.join(state, fname)).st_mode) else "off"
    except OSError:
        return "off"

def write_evidence(d, tick, lines):
    """One new file, atomic: a temporary file in d, then a hard link under the final name (fails if the name exists, a symlink too), then the temporary name is removed. Returns the path or None when the name exists."""
    final = os.path.join(d, tick + "-evidence.txt")
    if os.path.lexists(final):
        return None
    fd, tmp = tempfile.mkstemp(prefix=".%s-" % tick, suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        try:
            os.link(tmp, final)
        except FileExistsError:
            return None
        return final
    finally:
        os.unlink(tmp)

def main(argv, out, now):
    """The one entry. out(line) prints one line; now = the clock (a number or a callable), used only for the beat age."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--logs-dir")
    ap.add_argument("--beats")
    ap.add_argument("--window", type=int, default=50)
    ap.add_argument("--tick", action="append")
    ap.add_argument("--evidence-dir")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2

    def say(s):
        out(esc(s))
    if a.window < 1:
        say("REFUSED: --window must be 1 or more")
        return 2
    for t in a.tick or []:
        if t not in NAMES:
            say("REFUSED: unknown tick %s" % t)
            return 2
    for flag, d in (("--state-dir", a.state_dir), ("--evidence-dir", a.evidence_dir)):
        if d is not None and not os.path.isdir(d):
            say("REFUSED: %s %s is not a folder" % (flag, d))
            return 2
    logs = a.logs_dir if a.logs_dir is not None else os.path.join(a.state_dir, "logs")
    clock = now() if callable(now) else now
    beats = read_beats(a.beats if a.beats is not None else os.environ.get("BIFROST_HEARTBEATS"), clock)
    rc, n, ready, unchecked = 0, 0, 0, 0
    for name, logname, _prefix, key, sfile, _fn in PROFILES:
        if a.tick and name not in a.tick:
            continue
        n += 1
        text, why = read_tail(os.path.join(logs, logname))
        res = analyse(name, text, a.window) if text is not None else dict(runs=0, last=[], streak=[], not_checked=0)
        streak = res["streak"]
        yes = len(streak) >= NEED and text is not None
        if yes and name == "release-tick":
            yes = len({r["ts"][:13] for r in streak[-NEED:] if r["ts"]}) == NEED     # 3 different hours of the run line time
        live = bool(res["last"]) and res["last"][-1]["live"]
        if live:
            yes = False
        stamps = [r["ts"] for r in res["last"] if r["ts"]]
        line = "shadow-report %s runs=%d clean_in_a_row=%d not_checked=%d last_run=%s beat=%s switch=%s ready for the owner switch: %s" % (
            name, res["runs"], len(streak), res["not_checked"], stamps[-1] if stamps else "none", beat_of(key, beats, clock),
            switch_of(a.state_dir, sfile), "yes" if yes else "no")
        say(line + ("; " + LIVE_NOTE if live else ""))
        if why:
            unchecked += 1
            say("NOT CHECKED: %s: %s" % (name, why))
        if yes:
            ready += 1
            if a.evidence_dir is not None:
                body = [esc(r["line"])[:500] for r in streak[-NEED:]] + [esc(line)]
                try:
                    done = write_evidence(a.evidence_dir, name, body)
                except OSError as e:
                    say("NOT CHECKED: %s: evidence file not written (%s)" % (name, e.strerror or type(e).__name__))
                    rc = 2
                else:
                    if done is None:
                        say("NOT CHECKED: %s exists, not overwritten" % os.path.join(a.evidence_dir, name + "-evidence.txt"))
                        rc = 2
    say("shadow-report ticks=%d ready=%d not_ready=%d not_checked=%d" % (n, ready, n - ready, unchecked))
    return rc

if __name__ == "__main__":
    import time as _clock
    sys.exit(main(sys.argv[1:], print, _clock.time()))
