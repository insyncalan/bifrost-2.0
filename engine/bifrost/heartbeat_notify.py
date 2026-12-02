"""G11: which watched jobs are silent, and the one note per missed job per Dubai day to the lead.
missed() is pure: it reads the heartbeat file through its own checked reader, writes nothing, sends nothing. send_missed() is dry by default; live it needs con (the notifier outbox) and an injected sender and goes through notifier.notify only: the once-a-day dedupe is the notifier's own key (ticket, lead, job, Dubai day) in its outbox, no other store.
The file is read here (not through heartbeat._lines): undecodable bytes, a non-regular file, a too deeply nested line and a list or object job are NOT CHECKED (BeatsUnreadable), never a traceback. The beat file has a size cap of 64 MB (larger = NOT CHECKED). send_missed puts the job name into the note text and key unchanged: the names come from the fixed JOBS table in the tool, a caller of the API passing other names must sanitise them. A missing beat file leaves no file but the tool's own <FILE>.lock. A beat with ts 0 is a real beat (only a negative ts or one more than 300 s ahead of now is refused).
A job is missed when its newest beat is older than LATE_AFTER of its own intervals (exactly that age is not missed); a fail beat is a beat; a job with no beat at all is not listed here (see heartbeat.never_seen)."""
import json
import math
import os
import stat
import time

from bifrost import heartbeat, notifier

LEAD = notifier.ESCALATE_TO[0]
TICKET = "heartbeat"


class BeatsUnreadable(Exception):
    """The beat file exists but cannot be read (a directory, no permission): NOT CHECKED, never "nothing missed". A file that does not exist is no beats."""


MAX_BYTES = 64 * 1024 * 1024    # a beat file larger than this is NOT CHECKED (no rotation exists in the repo: past this size the tick needs a follow-up)
FUTURE_SLACK = 300      # a beat this far ahead of now is a clock fault, not a beat


class FileUnreadable(BeatsUnreadable):
    """The beat file itself cannot be read: a directory, a fifo or other non-regular file, no permission, bytes that are not UTF-8."""


def _read(path):
    """A generator (the file is streamed, nothing is kept) of the beat lines in file order (escalation lines left out), read here and not through heartbeat._lines, so hostile data is NOT CHECKED and never a traceback. A file that does not exist raises FileNotFoundError (no beats). A non-regular file is never opened (a fifo would block); bytes that are not UTF-8, a line nested too deep for json and a job that is a list or an object raise BeatsUnreadable. A line that is not json or not an object is skipped, as heartbeat.read does."""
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
        with open(path, encoding="utf-8") as f:
            for x in f:
                try:
                    r = json.loads(x)
                except ValueError:
                    continue
                except RecursionError:
                    raise BeatsUnreadable("%s: a beat line is nested too deep" % path)
                if isinstance(r, dict) and r.get("kind") != "escalation":
                    if isinstance(r.get("job"), (list, dict)):
                        raise BeatsUnreadable("%s: a beat has a job that is not a name" % path)
                    yield r
    except FileNotFoundError:
        raise
    except UnicodeDecodeError:
        raise FileUnreadable("%s: not UTF-8" % path)
    except OSError as e:
        raise FileUnreadable("%s: %s" % (path, e.strerror or type(e).__name__))


def _usable(ts, now):
    """A finite real number (not a bool) from 0 up to now + FUTURE_SLACK; an int above 10**15 can never be a unix time. Any overflow is unusable, never a traceback."""
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return False
    try:
        if isinstance(ts, int) and abs(ts) > 10 ** 15:
            return False
        return math.isfinite(ts) and 0 <= ts <= now + FUTURE_SLACK
    except (OverflowError, ValueError, TypeError):
        return False


def _beats(path, now):
    """{job: newest beat} after EVERY beat line with a job was checked: its ts must be a finite number (not a bool), not negative (0 is a real beat) and not more than FUTURE_SLACK ahead of now; anything else raises BeatsUnreadable (NOT CHECKED), so a bad or future ts never hides a dead job. One unreadable line for any job makes the whole file NOT CHECKED."""
    out = {}
    for r in _read(path):
        if not r.get("job"):
            continue
        ts = r.get("ts")
        if not _usable(ts, now):
            raise BeatsUnreadable("%s: the beat of %s has no usable ts" % (path, r.get("job")))
        if r["job"] not in out or ts >= out[r["job"]]["ts"]:
            out[r["job"]] = r
    return out


def missed(path, now, jobs=None):
    """-> [{job, last_ts, age, limit}] for the jobs whose newest beat is older than LATE_AFTER intervals; jobs is the JOBS table or a {job: seconds} map (default JOBS)."""
    try:
        beats = _beats(path, now)
    except FileNotFoundError:
        return []
    out = []
    for job, iv in heartbeat.intervals(jobs).items():
        b = beats.get(job)
        limit = heartbeat.LATE_AFTER * iv
        if b is not None and now - b["ts"] > limit:
            out.append({"job": job, "last_ts": b["ts"], "age": now - b["ts"], "limit": limit})
    return out


def reason(m):
    return "heartbeat missing: %s last ran at ts %d, no heartbeat for %d s (limit %d s)" % (m["job"], m["last_ts"], m["age"], m["limit"])


def would_send(ms):
    """-> [(lead, reason text)] one per missed job; nothing is sent."""
    return [(LEAD, reason(m)) for m in ms]


def send_missed(deadline, now, path, jobs=None, con=None, sender=None, dry=True):
    """One notifier.notify per missed job to LEAD, key = the job (so one note per job per Dubai day). A blank deadline raises ValueError dry or live; a live call without con or sender raises ValueError before anything is sent. Dry returns the messages, sent empty, and writes nothing.
    -> {missed, messages, sent: [job], status: {job: notifier status}}. BeatsUnreadable passes through (NOT CHECKED)."""
    if deadline is None or not str(deadline).strip():
        raise ValueError("a deadline is required")
    if not dry and (con is None or sender is None):
        raise ValueError("a live send needs con and sender")
    ms = missed(path, now, jobs)
    out = {"missed": ms, "messages": would_send(ms), "sent": [], "status": {}}
    if dry:
        return out
    for m in ms:
        st = notifier.notify(con, {"ticket": TICKET, "reason": reason(m), "lead": LEAD}, now, sender, deadline=deadline, key=m["job"])["status"]
        out["status"][m["job"]] = st
        if st == "sent":
            out["sent"].append(m["job"])
    return out


def not_checked(path, jobs=None, now=None, unscheduled=None):
    """-> ['NOT CHECKED: <job>: <reason>'] for every job whose state cannot be known: no beat file, an unreadable file, a bad beat, no beat ever, and each unscheduled tick. Never a missed beat, never alive."""
    out = []
    names = list(heartbeat.intervals(jobs))
    try:
        have = _beats(path, now if now is not None else time.time())
        out += ["NOT CHECKED: %s: no beat ever" % j for j in names if j not in have]
    except FileNotFoundError:
        out += ["NOT CHECKED: %s: no beat file" % j for j in names]
    except FileUnreadable:
        out += ["NOT CHECKED: %s: beat file unreadable" % j for j in names]
    except BeatsUnreadable:
        out += ["NOT CHECKED: %s: beat unreadable" % j for j in names]
    return out + ["NOT CHECKED: %s: no schedule" % j for j in (heartbeat.UNSCHEDULED if unscheduled is None else unscheduled)]
