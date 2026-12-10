"""P0 (C14): a heartbeat per engine job run, and the check that raises ONE escalation when a job has none for two of its intervals.
A heartbeat is one JSON line {job, ts, result} appended to the heartbeat file (result ok|fail). A failed run is a heartbeat, so it is never "missing".
An escalation is a line {kind: escalation, job, since} in the same file, written once per missed stretch; a newer heartbeat of the job re-arms it.
The module reads no clock unless the caller omits one (run() takes clock=time.time); the notifier is injected: notify(["Jarvis", "Wanda"], text). Nothing here sends.
JOBS: the jobs of tools/*.py and the schedules as constants (the box runs UTC). `at` is the crontab time of the job, "MINUTE HOUR" (the first two cron fields, box time), never None; the minutes were chosen against the tower crontab read on 03-12 (row 2029, quoted in the PR). The crontab block that installs them is in docs/bifrost-go-live.md."""
import io
import json
import math
import os
import re
import stat
import sys
import time

RECIPIENTS = ("Jarvis", "Wanda")
LATE_AFTER = 2          # Q1 ruling: late after two of the job's own intervals

JOBS = {
    "feed_events": dict(interval=60, at="* *", tz="UTC", schedule="every minute"),
    "shadow_daily": dict(interval=86400, at="59 23", tz="UTC", schedule="daily"),
    "drift_daily": dict(interval=86400, at="58 23", tz="UTC", schedule="daily"),
    "ledger_recompute_daily": dict(interval=86400, at="57 23", tz="UTC", schedule="daily"),
    "board_apply": dict(interval=86400, at="15 0", tz="UTC", schedule="daily"),
    "merge_tick_run": dict(interval=300, at="2-57/5 *", tz="UTC", schedule="every 5 minutes"),
    "pickup_tick_run": dict(interval=300, at="3-58/5 *", tz="UTC", schedule="every 5 minutes"),
    "pickup_queue_run": dict(interval=300, at="4-59/5 *", tz="UTC", schedule="every 5 minutes"),
    "exit_tick_run": dict(interval=3600, at="14 *", tz="UTC", schedule="hourly at minute 14"),
    "cut_run": dict(interval=43200, at="0 8,20", tz="UTC", schedule="08:00 and 20:00 UTC"),
    "rework_tick": dict(interval=600, at="1-51/10 *", tz="UTC", schedule="every 10 minutes"),
    "heartbeat_tick": dict(interval=600, at="2-52/10 *", tz="UTC", schedule="every 10 minutes"),
    "queue_tick": dict(interval=600, at="4-54/10 *", tz="UTC", schedule="every 10 minutes"),
    "merge_failed_tick": dict(interval=600, at="3-53/10 *", tz="UTC", schedule="every 10 minutes"),
    "merge_failed_run": dict(interval=600, at="*/10 *", tz="UTC", schedule="every 10 minutes"),
    "release_tick": dict(interval=3600, at="20 *", tz="UTC", schedule="hourly at minute 20"),
    "drift_hourly": dict(interval=3600, at="53 *", tz="UTC", schedule="hourly"),
    "qa_tick": dict(interval=3600, at="31 *", tz="UTC", schedule="hourly at minute 31"),
    "read_tick": dict(interval=3600, at="33 *", tz="UTC", schedule="hourly at minute 33"),
    "reentry_tick": dict(interval=3600, at="43 *", tz="UTC", schedule="hourly at minute 43"),
    "sweep_tick": dict(interval=3600, at="17 *", tz="UTC", schedule="hourly at minute 17"),
    "sweep_events": dict(interval=3600, at="12 *", tz="UTC", schedule="hourly at minute 12"),
    "board_tick": dict(interval=3600, at="11 *", tz="UTC", schedule="hourly at minute 11"),
    "ready_fix_tick": dict(interval=300, at="*/5 *", tz="UTC", schedule="every 5 minutes"),
    "auto_stamp_tick": dict(interval=600, at="6-56/10 *", tz="UTC", schedule="every 10 minutes"),
    "build_progress_tick": dict(interval=300, at="2-57/5 *", tz="UTC", schedule="every 5 minutes"),
    "build_results": dict(interval=300, at="1-56/5 *", tz="UTC", schedule="every 5 minutes"),
    "event_writers_tick": dict(interval=3600, at="49 *", tz="UTC", schedule="hourly at minute 49"),
    "rework_tick_run": dict(interval=300, at="1-56/5 *", tz="UTC", schedule="every 5 minutes"),
    "release_exec": dict(interval=3600, at="25 *", tz="UTC", schedule="hourly at minute 25"),
    "board_read": dict(interval=300, at="4-59/5 *", tz="UTC", schedule="every 5 minutes"),
    "rework_notify_run": dict(interval=600, at="8-58/10 *", tz="UTC", schedule="every 10 minutes"),
    "byeye_tick": dict(interval=3600, at="40 *", tz="UTC", schedule="hourly at minute 40"),
    "exit_facts_run": dict(interval=3600, at="9 *", tz="UTC", schedule="hourly at minute 9"),      # row 2315: docs/exit-tick-install.md:41 names "hourly at minute 9"
    "sweep_comments": dict(interval=3600, at="41 *", tz="UTC", schedule="hourly at minute 41"),      # row 2315: the tool's CRON_MINUTE is 41, hourly (docs/sweep-tick-install.md:57)
    "backlog_ready_tick": dict(interval=60, at="* *", tz="UTC", schedule="every minute"),      # row 2317: one chain feed_events, board_read, ready_fix_tick (tools/backlog_ready_tick.py); cron line has flock -n
}
def print_cron_if_asked(job, argv, checkout, out=print):
    """Row 2033: the whole of `--print-cron [--python P] [--checkout C]` for a tool of JOBS, read from argv BEFORE the tool's own parser (the tool adds no flag). Returns None when argv has no --print-cron (the tool goes on), 0 after printing the one line, 2 (one REFUSED line, nothing printed) when argv holds anything else with it. Writes nothing, installs nothing."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--print-cron" not in argv:
        return None
    rest = [x for x in argv if x != "--print-cron"]
    python, where = "python3", checkout
    try:
        while rest:
            flag = rest.pop(0)
            if flag == "--python":
                python = rest.pop(0)
            elif flag == "--checkout":
                where = rest.pop(0)
            else:
                raise IndexError(flag)
    except IndexError:
        out("REFUSED: --print-cron takes only --python P and --checkout C")
        return 2
    out(cron_line(job, os.path.abspath(where), python))
    return 0


def cron_line(job, checkout, python="python3"):
    """Row 2033: the one cron line of a job of JOBS: its `at` (minute hour) as the first two fields, then the tool. PURE: no clock, no file, no install. The tool's own arguments are in its install doc; the line holds no --apply and no live flag."""
    return "%s * * * %s %s" % (JOBS[job]["at"], python, os.path.join(checkout, "tools", job + ".py"))


# The state files each job touches, DERIVED from the job's own source (tools/<job>.py): every string literal that names a .json or .jsonl file. A literal may be a read as well as a write, so this over-counts (safe for a clash check); a job whose tool names no file has () and is NOT CHECKED beyond that, never "writes nothing". No hand list: it cannot drift from the code (row 2029, AP3).
_FILE_LITERAL = re.compile(r"[\"']([A-Za-z0-9_./-]*[A-Za-z0-9_-]+\.jsonl?)[\"']")
TOOLS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools")


def writes(jobs=None, tools_dir=None):
    """{job: sorted tuple of the state-file names tools/<job>.py names}, one key per job of the table (a tool file that cannot be read gives None for that job: NOT CHECKED)."""
    out = {}
    for job in (JOBS if jobs is None else jobs):
        try:
            with open(os.path.join(TOOLS_DIR if tools_dir is None else tools_dir, job + ".py")) as f:
                out[job] = tuple(sorted({os.path.basename(x) for x in _FILE_LITERAL.findall(f.read())}))
        except OSError:
            out[job] = None
    return out


def unchecked_jobs(jobs=None, tools_dir=None):
    """Sorted tuple of the jobs the minute-clash check does NOT cover: their tool names no state-file literal (or cannot be read). Derived from writes(), never hand-listed."""
    return tuple(sorted(j for j, f in writes(jobs, tools_dir).items() if not f))


# Ticks that run the wrapper but name no cron line anywhere in the repo: their interval is NOT KNOWN, so they are not in JOBS. exit_tick_run and pickup_tick_run are in JOBS.
UNSCHEDULED = ()


def intervals(jobs=None):
    """{job: seconds}; jobs may already be that map (numbers) or the JOBS table."""
    return {k: (v["interval"] if isinstance(v, dict) else v) for k, v in (JOBS if jobs is None else jobs).items()}


MODES = ("dry", "live")


def write(path, job, ts, result, mode=None):
    """Append one beat. mode (row 2230) is the job's own word dry or live; None writes the old line exactly (no mode key), anything else than dry or live raises ValueError before the file is opened."""
    if mode is not None and (type(mode) is not str or mode not in MODES):
        raise ValueError("mode is dry or live")
    rec = {"job": job, "ts": ts, "result": result}
    if mode is not None:
        rec["mode"] = mode
    with open(path, "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")


class BeatsUnreadable(Exception):
    """The beat file exists but cannot be read, or holds a beat that cannot be trusted: NOT CHECKED, never "nothing missed". A file that does not exist is no beats."""


class FileUnreadable(BeatsUnreadable):
    """The beat file itself cannot be read: a directory, a fifo or other non-regular file, no permission, bytes that are not UTF-8, too large."""


MAX_BYTES = 64 * 1024 * 1024    # a beat file larger than this is NOT CHECKED
FUTURE_SLACK = 300      # a beat this far ahead of now is a clock fault, not a beat


MAX_DEPTH = 100         # no real beat nests deeper than 2; a line nested deeper than this is NOT CHECKED before json is called (so the outcome never depends on the Python build)


def _too_deep(line):
    """True when the line nests '[' and '{' deeper than MAX_DEPTH outside string literals (a quote opens and closes a string, a backslash inside a string skips the next character, a backslash outside means nothing, an unterminated string runs to the end of the line). One linear character loop, no regex, no recursion; a line with at most MAX_DEPTH openers in total is not scanned; stops at the first bracket past the bound."""
    if line.count("[") + line.count("{") <= MAX_DEPTH:
        return False
    depth, in_str, esc = 0, False, False
    for c in line:
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "[" or c == "{":
            depth += 1
            if depth > MAX_DEPTH:
                return True
        elif c == "]" or c == "}":
            if depth:
                depth -= 1
    return False


MAX_INT_DIGITS = 4300      # Python refuses int() and json.dumps of an int with more digits


def _parse_int(text):
    """An int literal is the plain int (as before the shared reader); over MAX_INT_DIGITS digits it is the text "not checked", never a number and never an object. A ts like that is unusable (_usable wants a number), so it still fails closed; an int over 10**15 as ts is refused there too."""
    return int(text) if len(text) <= MAX_INT_DIGITS else "not checked"


class _Budget(io.RawIOBase):
    """The raw file with a byte budget: more than MAX_BYTES read in total is FileUnreadable (too large), whatever the stat said before the open (a file that grows during the read)."""
    def __init__(self, raw, path):
        self._raw, self._path, self._n = raw, path, 0

    def readable(self):
        return True

    def readinto(self, b):
        n = self._raw.readinto(b) or 0
        self._n += n
        if self._n > MAX_BYTES:
            raise FileUnreadable("%s: too large" % self._path)
        return n


def _scan(path, escalations=False):
    """THE shared safe reader: a generator (streamed) of the object lines in file order; escalation lines only when asked. A file that does not exist raises FileNotFoundError (no beats). A non-regular file is never opened (a fifo would block); bytes that are not UTF-8, a line nested too deep for json and a beat whose job is a list or an object raise BeatsUnreadable. A line that is not json or not an object is skipped. The bytes read are counted: more than MAX_BYTES in total is FileUnreadable (too large) although the stat was under the cap; an int literal of more than 4300 digits is the text "not checked" (see _parse_int)."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        raise
    except OSError as e:
        raise FileUnreadable("%s: %s" % (path, e.strerror or type(e).__name__))
    if not stat.S_ISREG(st.st_mode):
        raise FileUnreadable("%s: not a regular file" % path)
    if st.st_size > MAX_BYTES:
        raise FileUnreadable("%s: too large" % path)
    try:
        with open(path, "rb") as raw:
            f = io.TextIOWrapper(io.BufferedReader(_Budget(raw, path)), encoding="utf-8")
            for x in f:
                if _too_deep(x):
                    raise BeatsUnreadable("%s: a beat line is nested too deep" % path)
                try:
                    r = json.loads(x, parse_int=_parse_int)
                except ValueError:
                    continue
                except RecursionError:
                    raise BeatsUnreadable("%s: a beat line is nested too deep" % path)
                if not isinstance(r, dict):
                    continue
                if r.get("kind") == "escalation":
                    if escalations:
                        yield r
                    continue
                if isinstance(r.get("job"), (list, dict)):
                    raise BeatsUnreadable("%s: a beat has a job that is not a name" % path)
                yield r
    except FileNotFoundError:
        raise
    except UnicodeDecodeError:
        raise FileUnreadable("%s: not UTF-8" % path)
    except OSError as e:
        raise FileUnreadable("%s: %s" % (path, e.strerror or type(e).__name__))


def _usable(ts, now=None):
    """A finite real number (not a bool) from 0 up to now + FUTURE_SLACK (no upper bound by the clock when now is None); an int above 10**15 can never be a unix time. Any overflow is unusable, never a traceback."""
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return False
    try:
        if abs(ts) > 10 ** 15:
            return False
        return math.isfinite(ts) and 0 <= ts and (now is None or ts <= now + FUTURE_SLACK)
    except (OverflowError, ValueError, TypeError):
        return False


def _read(path, escalations=False):
    return _scan(path, escalations)


def _beats(path, now=None, esc=None, watched=()):
    """{job: newest beat} after EVERY beat line with a job was checked: its ts must be usable (see _usable); anything else raises BeatsUnreadable (NOT CHECKED), so a bad or future ts never hides a dead job. One unreadable line for any job makes the whole file NOT CHECKED. A file that does not exist raises FileNotFoundError. With a set as esc the same pass also adds (job, since) of every escalation line of a watched job whose since is a number (streamed: nothing else is kept)."""
    out = {}
    for r in _scan(path, esc is not None):
        if r.get("kind") == "escalation":
            j, since = r.get("job"), r.get("since")
            if isinstance(j, str) and j in watched and isinstance(since, (int, float)):
                esc.add((j, since))
            continue
        if not r.get("job"):
            continue
        ts = r.get("ts")
        if not _usable(ts, now):
            raise BeatsUnreadable("%s: the beat of %s has no usable ts" % (path, r.get("job")))
        if r["job"] not in out or ts >= out[r["job"]]["ts"]:
            out[r["job"]] = r
    return out


def _lines(path):
    """Every object line of the file (escalations too); [] for a missing file; BeatsUnreadable for a file that cannot be read."""
    try:
        return list(_scan(path, True))
    except FileNotFoundError:
        return []


def read(path):
    """The heartbeats in file order (escalation lines left out). BeatsUnreadable for a file that cannot be read."""
    try:
        return list(_scan(path))
    except FileNotFoundError:
        return []


def last(path, now=None):
    """{job: its newest heartbeat}. Every beat with a job needs a usable ts, else BeatsUnreadable (a future ts is checked only when now is given)."""
    try:
        return _beats(path, now)
    except FileNotFoundError:
        return {}


WRITE_FLAGS = {"build_results": "--write", "board_read": "--write", "merge_failed_tick": "--apply"}      # row 2174 AP2: the jobs whose argparse (tools/<job>.py) was read: the flag is a store_true write switch and the run without it is a dry run. Every other job is NOT verified (LIMIT): its beat is unchanged and says so.


def _mode(job, path):
    """row 2174: "dry" or "live" for a job in WRITE_FLAGS (read from the command line), else None: the old beat, no mode."""
    flag = WRITE_FLAGS.get(job)
    if flag is None:      # LIMIT (named in the PR): a job whose write flag is not verified keeps its old beat; test_g11_heartbeat_tick_jobs :43 pins an empty stderr for a wrapped main, so no line here without a stamped R4
        return None
    return "live" if flag in sys.argv[1:] else "dry"


def _beat(path, job, result, clock):
    """Best effort: a beat that cannot be written (no dir, a directory, read-only, disk full) never changes what the job returned or raised; it prints ONE NOT CHECKED line to stderr (never a traceback)."""
    if not path:      # row 2174: an unset or empty BIFROST_HEARTBEATS was silent: the cron line that lost the variable looked like a job that never ran
        print("NOT CHECKED: BIFROST_HEARTBEATS is not set, no beat written for %s" % job, file=sys.stderr)
    else:
        try:
            if os.path.exists(path) and not stat.S_ISREG(os.stat(path).st_mode):
                print("NOT CHECKED: heartbeat of %s not written (%s is not a regular file)" % (job, path), file=sys.stderr)
                return                      # a fifo or a device is never opened for a beat: open() would block the tick
            write(path, job, int(clock()), result, _mode(job, path))
        except OSError as e:
            print("NOT CHECKED: heartbeat of %s not written (%s)" % (job, e.strerror or type(e).__name__), file=sys.stderr)


def _asked_for_help():
    """row 2174: True when the command line asks for --help (argparse prints the usage and exits 0 before the tool did anything): that run is no sign of life, so it writes no beat."""
    return any(a in ("-h", "--help") for a in sys.argv[1:])


def run(job, fn, path, clock=time.time):
    """Run fn() (returns an exit code, None = 0) and write one heartbeat: ok for 0, fail for any other code or a raise (which is re-raised). A SystemExit with code 0 or None is ok (--help), any other SystemExit code is fail. path None writes nothing (NOT CHECKED: the heartbeat file is not set). The write is best effort (OSError only): the job's own exit code or exception always wins."""
    try:
        code = fn()
    except SystemExit as e:
        if not (e.code in (None, 0) and _asked_for_help()):
            _beat(path, job, "ok" if e.code in (None, 0) else "fail", clock)
        raise
    except BaseException:
        _beat(path, job, "fail", clock)
        raise
    _beat(path, job, "ok" if code in (None, 0) else "fail", clock)
    return code


def run_exit1_ok(job, fn, path, clock=time.time):
    """Row 1977 (ruling A2, WO-M41803): as run(), but exit code 1 is an ok beat (the tool ran and reported its finding); 0, None and 1 are ok, any other code (2 = not checked) or a raise is fail. Returns (or re-raises) exactly what fn did: the process exit code is never changed. run() itself is unchanged."""
    try:
        code = fn()
    except SystemExit as e:
        if not (e.code in (None, 0, 1) and _asked_for_help()):
            _beat(path, job, "ok" if e.code in (None, 0, 1) else "fail", clock)
        raise
    except BaseException:
        _beat(path, job, "fail", clock)
        raise
    _beat(path, job, "ok" if code in (None, 0, 1) else "fail", clock)
    return code


def check(path, now, jobs, notify, record=True):
    """-> the jobs missing now (last heartbeat older than two intervals), and ONE escalation each to Jarvis and Wanda via notify(recipients, text) the first time. A job with no heartbeat at all is not checked here: see never_seen."""
    esc = set()
    try:
        beats = _beats(path, now, esc, frozenset(intervals(jobs)))
    except FileNotFoundError:
        beats = {}
    missing = []
    for job, iv in intervals(jobs).items():
        b = beats.get(job)
        if b is None or now - b["ts"] <= LATE_AFTER * iv:
            continue
        missing.append(job)
        if (job, b["ts"]) in esc:
            continue
        notify(list(RECIPIENTS), "heartbeat missing: %s last ran at ts %d, no heartbeat for %d s (limit %d s)" % (job, b["ts"], now - b["ts"], LATE_AFTER * iv))
        if record:
            with open(path, "a") as f:
                f.write(json.dumps({"kind": "escalation", "job": job, "since": b["ts"], "ts": now}, sort_keys=True) + "\n")
    return missing


def never_seen(path, jobs):
    have = last(path)
    return [j for j in intervals(jobs) if j not in have]
