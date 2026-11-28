"""P9b-07: rotation of the shadow file and the drift log. Once per hourly run, before anything is written (bifrost.hourly.main), under a non-blocking lock of its own
(a second run that starts at the same time does nothing). The rules:
1. By Dubai day: a file whose last write was on an earlier Dubai day is renamed whole to <name>.<YYYY-MM-DD> (the day of that last write) and a fresh file starts.
2. By size: a current file over MAX_BYTES is renamed to <name>.<YYYY-MM-DD>.<N> (today) and a fresh file starts.
3. Retention: a rotated file is removed only when its NEWEST record (and its last write) is older than RETAIN_DAYS. RETAIN_DAYS is never below drift.CLEAN_DAYS (refused at load).
4. Over MAX_TOTAL_BYTES with nothing old enough: nothing is deleted or cut; one NOT CHECKED line per Dubai day goes to the drift log and the files keep growing.
5. A rename that fails is a NOT CHECKED line in the drift log; the run goes on appending to the old file.
Readers (drift_job._log_keys, tools/clean_days_check.py) take every retained file, oldest first, through read_lines: a torn last line stays one line of its own file.
LIMITS: RETAIN_DAYS 14, MAX_BYTES (50 MB) and MAX_TOTAL_BYTES (10 x MAX_BYTES) are tunable guesses, not measured (no real file size was read); the owner sets them. All three are named constants below, in this one place.
A key whose only line sits in a file removed after RETAIN_DAYS (the no-ledger-row alert key) is forgotten with that file. Fixtures only: not run against a real disk or cron."""
import datetime
import fcntl
import json
import os
import re

from . import drift

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
HOUR, DAY = 3600, 86400
RETAIN_DAYS = 14
MAX_BYTES = 50 * 1024 * 1024
MAX_TOTAL_BYTES = 10 * MAX_BYTES


def check_retain(days):
    if days < drift.CLEAN_DAYS:
        raise ValueError(f"RETAIN_DAYS {days} is below drift.CLEAN_DAYS {drift.CLEAN_DAYS}: the 7-day verdict would lose its records")


check_retain(RETAIN_DAYS)


def _date(ts):
    return datetime.datetime.fromtimestamp(ts, DUBAI).strftime("%Y-%m-%d")


def lock_path(path):
    return path + ".rotate-lock"


def retained(path):
    """The rotated files of `path` (oldest first) and then the current file, those that exist."""
    d, base = os.path.split(os.path.abspath(path))
    pat = re.compile(re.escape(base) + r"\.(\d{4}-\d\d-\d\d)(?:\.(\d+))?$")
    old = []
    for n in os.listdir(d):
        m = pat.match(n)
        if m:
            old.append(((m.group(1), int(m.group(2)) if m.group(2) else float("inf")), os.path.join(d, n)))
    return [p for _, p in sorted(old)] + ([os.path.abspath(path)] if os.path.exists(path) else [])


def read_lines(path):
    """Every non-empty line of every retained file, oldest first, each file split on its own. FileNotFoundError when there is no file at all."""
    files = retained(path)
    if not files:
        raise FileNotFoundError(path)
    out = []
    for p in files:
        with open(p, encoding="utf-8") as f:
            out += [x for x in f.read().split("\n") if x.strip()]
    return out


def _newest(path):
    """The newest time a file holds: its newest record ("hour" or "now") or its last write, whichever is later (so a record is never taken as older than it is)."""
    best = os.path.getmtime(path)
    for x in read_lines_one(path):
        try:
            o = json.loads(x)
        except ValueError:
            continue
        if isinstance(o, dict):
            for k, mul in (("hour", HOUR), ("now", 1)):
                if type(o.get(k)) is int:
                    best = max(best, o[k] * mul)
    return best


def read_lines_one(path):
    with open(path, encoding="utf-8") as f:
        return [x for x in f.read().split("\n") if x.strip()]


def _free(base):
    n = 1
    while os.path.exists(f"{base}.{n}"):
        n += 1
    return f"{base}.{n}"


def _move(path, name, hour, notes):
    try:
        os.rename(path, name)
    except OSError as e:
        b = os.path.basename(path)
        notes.append((f"not-checked:rotate:{b}:{hour}", f"NOT CHECKED: rename of {b} failed ({type(e).__name__}), the run appends to the old file"))
        return
    try:
        open(path, "a").close()
    except OSError:
        pass


def _rotate_one(path, now, notes):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return
    hour, today = int(now) // HOUR, _date(now)
    last = _date(os.path.getmtime(path))
    if last < today:
        name = f"{path}.{last}"
        _move(path, _free(name) if os.path.exists(name) else name, hour, notes)
    elif os.path.getsize(path) > MAX_BYTES:
        _move(path, _free(f"{path}.{today}"), hour, notes)


def _note(drift_log, key, line, hour):
    for x in (read_lines(drift_log) if retained(drift_log) else []):
        try:
            if json.loads(x).get("key") == key:
                return
        except (ValueError, AttributeError):
            pass
    with open(drift_log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"key": key, "line": line, "hour": hour}, sort_keys=True) + "\n")


def run(drift_log, shadow, now, retain_days=None):
    """Rotate both files, remove what is old enough, say NOT CHECKED when the cap is passed with nothing to remove. Returns nothing."""
    days = RETAIN_DAYS if retain_days is None else retain_days
    check_retain(days)
    with open(lock_path(drift_log), "a") as lk:
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return      # another run is rotating
        notes, hour = [], int(now) // HOUR
        for p in (drift_log, shadow):
            _rotate_one(p, now, notes)
            for old in (o for o in retained(p) if o != os.path.abspath(p)):
                if now - _newest(old) > days * DAY:
                    try:
                        os.remove(old)
                    except OSError as e:
                        notes.append((f"not-checked:rotate:remove:{os.path.basename(old)}:{hour}", f"NOT CHECKED: removing {os.path.basename(old)} failed ({type(e).__name__})"))
        if sum(os.path.getsize(p) for f in (drift_log, shadow) for p in retained(f)) > MAX_TOTAL_BYTES:
            notes.append((f"not-checked:size-cap:{_date(now)}", "NOT CHECKED: size cap passed, nothing old enough to remove"))
        for key, line in notes:
            _note(drift_log, key, line, hour)
