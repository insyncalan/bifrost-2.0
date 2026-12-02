"""G11: which watched jobs are silent, and the one note per missed job per Dubai day to the lead.
missed() is pure: it reads the heartbeat file through the shared checked reader (heartbeat._scan), writes nothing, sends nothing. send_missed() is dry by default; live it needs con (the notifier outbox) and an injected sender and goes through notifier.notify only: the once-a-day dedupe is the notifier's own key (ticket, lead, job, Dubai day) in its outbox, no other store.
Hostile data in the file: undecodable bytes, a non-regular file, a too deeply nested line and a list or object job are NOT CHECKED (BeatsUnreadable), never a traceback. The beat file has a size cap of 64 MB (larger = NOT CHECKED). send_missed puts the job name into the note text and key unchanged: the names come from the fixed JOBS table in the tool, a caller of the API passing other names must sanitise them. A missing beat file leaves no file but the tool's own <FILE>.lock. A beat with ts 0 is a real beat (only a negative ts or one more than 300 s ahead of now is refused).
A job is missed when its newest beat is older than LATE_AFTER of its own intervals (exactly that age is not missed); a fail beat is a beat; a job with no beat at all is not listed here (see heartbeat.never_seen)."""
import time

from bifrost import heartbeat, notifier

LEAD = notifier.ESCALATE_TO[0]
TICKET = "heartbeat"


BeatsUnreadable = heartbeat.BeatsUnreadable      # the one guard lives in heartbeat.py; these names stay here for the callers and tests
FileUnreadable = heartbeat.FileUnreadable
MAX_BYTES = heartbeat.MAX_BYTES
FUTURE_SLACK = heartbeat.FUTURE_SLACK
_usable = heartbeat._usable


def _read(path):
    """A generator of the beat lines (see heartbeat._scan: the one shared safe reader)."""
    return heartbeat._scan(path)


def _beats(path, now):
    """{job: newest beat}, every beat checked (see heartbeat._beats)."""
    return heartbeat._beats(path, now)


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
