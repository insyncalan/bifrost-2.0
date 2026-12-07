"""W8-1: the ticket panel is the event list of the ticket: one row per ledger event, in ledger order: event, head, result, time (Dubai).
The old sections are not rebuilt (design, Logging). Reads the ledger table event_log only; writes nothing."""
import datetime
import json
import os
import re
import sqlite3
import time

from . import db, heartbeat, regfile

NC = "not checked"


def _body(r):
    """The event body of a ledger row as a dict, or {} when it is missing or not JSON (never raises)."""
    try:
        b = json.loads(r["body"]) if isinstance(r["body"], str) else r["body"]
    except (TypeError, KeyError, ValueError, IndexError):
        return {}
    return b if isinstance(b, dict) else {}


def _pr(b):
    """The PR number of the body: a positive int, else None (a bool, a string or a missing value is not a number)."""
    n = b.get("pr")
    return n if type(n) is int and n > 0 else None


def _merge_sha(kind, b):
    """The merge commit sha: only a MERGED event carries it, as its evidence (the collector and the backfill both write it there); a 40-hex string, else None."""
    e = b.get("evidence")
    return e if kind == "MERGED" and isinstance(e, str) and len(e) == 40 and all(c in "0123456789abcdef" for c in e) else None


def build_events(rows):
    """[{event, head, result, time, pr, merge_sha}] for rows in ledger order, or "no events". A row that is not a record, or has no event name, shows event and result "not checked"; this never raises."""
    out = []
    for r in rows:
        try:
            kind = r["kind"]
            if not isinstance(kind, str) or not kind:
                raise ValueError
            res = r["result"]
            body = _body(r)
            if res is None:
                res = body.get("result")
            out.append(dict(event=kind, head=r["head"], result=res or None, time=r["time_dubai"], pr=_pr(body), merge_sha=_merge_sha(kind, body)))
        except (TypeError, KeyError, ValueError, IndexError):
            out.append(dict(event=NC, head=None, result=NC, time=None))      # unchanged: the "not checked" row has no pr or merge_sha key (read it with .get)
    return out or "no events"


SQL = "SELECT kind, body, head, result, time_dubai FROM event_log WHERE ticket = ? ORDER BY seq"


def ticket_panel(source, ticket):
    """The events of one ticket from the ledger (event_log), in the ticket's sequence order. `source` is a connection (read as is) or a database path (opened read-only: a missing,
    unreadable or non-database path creates nothing and gives one "not checked" row)."""
    if isinstance(source, sqlite3.Connection):
        source.row_factory = sqlite3.Row
        return build_events(source.execute(SQL, (str(ticket),)).fetchall())
    try:
        fd = regfile.open_fd(source)      # opened once, never blocks: a FIFO, folder or symlink is refused; sqlite reads THIS file
        try:
            con = sqlite3.connect("file:/dev/fd/%d?mode=ro" % fd, uri=True)
            try:
                con.row_factory = sqlite3.Row
                return build_events(con.execute(SQL, (str(ticket),)).fetchall())
            finally:
                con.close()
        finally:
            os.close(fd)
    except (OSError, TypeError, sqlite3.Error):
        return build_events([None])


DUBAI = datetime.timedelta(hours=4)      # Asia/Dubai has no daylight saving: UTC+4 all year


def _hhmm(h, m):
    return (datetime.datetime(2000, 1, 1, h, m) + DUBAI).strftime("%H:%M")


def dubai_hhmm(box_at):
    """A UTC box time as Dubai time "HH:MM": either "HH:MM" (03:57 -> 07:57) or the crontab "MINUTE HOUR" of a heartbeat job ("59 23" -> "03:59"; hours "8,20" -> "12:00,00:00"). A job that runs more than once an hour (a "*", range or step in the minute or hour) has no single daily time; anything else is "not checked". Display only: the crontab lines in docs/bifrost-go-live.md are schedule only (install every job dry first, no --apply), and the jobs whose minute clash is NOT CHECKED are listed by heartbeat.unchecked_jobs() (rework_tick and rework_tick_run are a known shared-minute pair)."""
    try:
        if ":" in box_at:
            h, m = box_at.split(":")
            if not (re.fullmatch(r"[0-9]+", h) and re.fullmatch(r"[0-9]+", m)):
                return NC
            return _hhmm(int(h), int(m))
        mi, hr = box_at.split(" ")      # exactly one space: split() would hide a newline or a leading space
        if not re.fullmatch(r"[0-9]+", mi) or not re.fullmatch(r"[0-9]+(,[0-9]+)*", hr):
            return NC
        return ",".join(_hhmm(int(h), int(mi)) for h in hr.split(","))
    except (AttributeError, TypeError, ValueError):
        return NC


def pipeline_rows(path, jobs=None):
    """P0 (AP5, AP6): one row per job of the table, in table order: {job, last_ran (Dubai "YYYY-MM-DD HH:MM"), last_result, scheduled_dubai}. A job with no heartbeat shows "not checked" for last ran and last result;
    scheduled_dubai is the Dubai time of a UTC job's daily box time, "not checked" when the table has none. Reads the heartbeat file only."""
    jobs = heartbeat.JOBS if jobs is None else jobs
    try:
        beats = heartbeat.last(path, time.time())
    except heartbeat.BeatsUnreadable:
        return [dict(job=job, last_ran=NC, last_result=NC, scheduled_dubai=NC) for job in jobs]      # a file that cannot be read: every row "not checked", never an exception
    rows = []
    for job, cfg in jobs.items():
        b = beats.get(job)
        ran = (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=b["ts"]) + DUBAI).strftime("%Y-%m-%d %H:%M") if b else NC
        at = cfg.get("at") if isinstance(cfg, dict) and cfg.get("tz") == "UTC" else None
        rows.append(dict(job=job, last_ran=ran, last_result=b.get("result", NC) if b else NC, scheduled_dubai=dubai_hhmm(at) if at else NC))
    return rows

MODES = ("dry", "live")
MODE_NC = "NOT CHECKED"      # the word of the ticket (the page shows dry, live or this)
MAX_AT = 64      # no real schedule is longer; a longer one is NOT CHECKED before it is parsed
MAX_EPOCH = 253402300799      # 9999-12-31 23:59:59 UTC
_FIELD = re.compile(r"(?:\*|([0-9]{1,2})(?:-([0-9]{1,2}))?)(?:/([0-9]{1,2}))?")


def _field(text, lo, hi):
    """The set of values of one cron field (a comma list of *, N, a-b, a-b/s, */s) inside lo..hi, or None when any part is odd."""
    out = set()
    for part in text.split(","):
        m = _FIELD.fullmatch(part)
        if not m:
            return None
        a, b, step = m.groups()
        if part.startswith("*"):
            first, last = lo, hi
        else:
            first = int(a)
            last = int(b) if b is not None else (hi if step is not None else first)
        step = int(step) if step is not None else 1
        if step < 1 or first < lo or last > hi or first > last:
            return None
        out.update(range(first, last + 1, step))
    return out


def _fires(at):
    """(minutes, hours) sets of a UTC schedule "MINUTE HOUR" (one space) or "HH:MM", or None."""
    if not isinstance(at, str) or not at or len(at) > MAX_AT:
        return None
    if ":" in at:
        h, _, m = at.partition(":")
        if not (re.fullmatch(r"[0-9]{1,2}", h) and re.fullmatch(r"[0-9]{1,2}", m)):
            return None
        mi, hr = {int(m)}, {int(h)}
        return (mi, hr) if int(m) < 60 and int(h) < 24 else None
    parts = at.split(" ")
    if len(parts) != 2:
        return None
    mi, hr = _field(parts[0], 0, 59), _field(parts[1], 0, 23)
    return (mi, hr) if mi and hr else None


def next_check(at, tz, now):
    """-> (epoch int or None, reason or None): the first fire time strictly after `now` of a UTC job schedule. Never a guess: an unknown schedule, a non-UTC table or a bad `now` gives (None, reason)."""
    if type(now) not in (int, float) or not (0 <= now <= MAX_EPOCH):      # bool, str, NaN, inf, negative, huge
        return None, "now is not a usable time"
    if tz != "UTC":
        return None, "the schedule is not a UTC schedule"
    f = _fires(at)
    if f is None:
        return None, "the schedule is unknown or not readable"
    mi, hr = f
    t = (int(now) // 60 + 1) * 60
    for _ in range(366 * 1440):      # a daily-or-faster schedule fires within a day; the longest legal gap is one day
        d = (t // 60) % 1440
        if d % 60 in mi and d // 60 in hr:
            return t, None
        t += 60
    return None, "no fire time found"


def schedule_rows(jobs, now, modes):
    """Row 2230 (N15): [{job, next_check, mode}] one per job in table order, plus next_check_reason when next_check is None and mode_reason when mode is NOT CHECKED.
    mode is 'dry' or 'live' only when `modes` (an injected {job: 'dry'|'live'}) says exactly that: the repo holds no live crontab, so otherwise it is NOT CHECKED. Pure: reads and writes nothing; a `jobs` that is not a dict gives []."""
    if not isinstance(jobs, dict):
        return []
    rows = []
    for job, cfg in jobs.items():
        cfg = cfg if isinstance(cfg, dict) else {}
        n, why = next_check(cfg.get("at"), cfg.get("tz"), now)
        row = dict(job=job, next_check=n)
        if n is None:
            row["next_check_reason"] = why
        m = modes.get(job) if isinstance(modes, dict) else None
        if type(m) is str and m in MODES:
            row["mode"] = m
        else:
            row["mode"] = MODE_NC
            row["mode_reason"] = "no mode was given for this job" if m is None else "the mode given is not 'dry' or 'live'"
        rows.append(row)
    return rows

RED_CHIP = "Red"      # the word is decided (ticket 1796)


def chips(source):
    """{ticket: RED_CHIP} for every red ticket of the ledger (read only). `source` is a connection."""
    from . import red_marker
    return {t: RED_CHIP for t in red_marker.red_tickets(source)}


def chip(source, ticket):
    """The Pipeline chip of one ticket: RED_CHIP when it is red, else None."""
    return chips(source).get(str(ticket))


def pipeline_page(path, con, jobs=None, now=None, modes=None):
    """R8: the Pipeline page: {jobs: pipeline_rows, red: [{ticket, chip}] for every red ticket, sorted, schedule: schedule_rows (next_check and mode per job, row 2230)}. Reads only. `now` (default the clock) and `modes` are injectable."""
    jobs = heartbeat.JOBS if jobs is None else jobs
    return dict(jobs=pipeline_rows(path, jobs), red=[dict(ticket=t, chip=c) for t, c in sorted(chips(con).items())],
                schedule=schedule_rows(jobs, time.time() if now is None else now, modes))
