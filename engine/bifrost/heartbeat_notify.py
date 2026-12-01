"""G11: which watched jobs are silent, and the one note per missed job per Dubai day to the lead.
missed() is pure: it reads the heartbeat file through heartbeat.last, writes nothing, sends nothing. send_missed() is dry by default; live it needs con (the notifier outbox) and an injected sender and goes through notifier.notify only: the once-a-day dedupe is the notifier's own key (ticket, lead, job, Dubai day) in its outbox, no other store.
A job is missed when its newest beat is older than LATE_AFTER of its own intervals (exactly that age is not missed); a fail beat is a beat; a job with no beat at all is not listed here (see heartbeat.never_seen)."""
import math
import time

from bifrost import heartbeat, notifier

LEAD = notifier.ESCALATE_TO[0]
TICKET = "heartbeat"


class BeatsUnreadable(Exception):
    """The beat file exists but cannot be read (a directory, no permission): NOT CHECKED, never "nothing missed". A file that does not exist is no beats."""


FUTURE_SLACK = 300      # a beat this far ahead of now is a clock fault, not a beat


def _beats(path, now):
    """{job: newest beat} after EVERY beat line with a job was checked: its ts must be a finite number (not a bool), not negative and not more than FUTURE_SLACK ahead of now; anything else raises BeatsUnreadable (NOT CHECKED), so a bad or future ts never hides a dead job."""
    for r in heartbeat.read(path):
        if not r.get("job"):
            continue
        ts = r.get("ts")
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not math.isfinite(ts) or ts < 0 or ts > now + FUTURE_SLACK:
            raise BeatsUnreadable("%s: the beat of %s has no usable ts" % (path, r.get("job")))
    return heartbeat.last(path)


def missed(path, now, jobs=None):
    """-> [{job, last_ts, age, limit}] for the jobs whose newest beat is older than LATE_AFTER intervals; jobs is the JOBS table or a {job: seconds} map (default JOBS)."""
    try:
        with open(path):
            pass
    except FileNotFoundError:
        return []
    except OSError as e:
        raise BeatsUnreadable("%s: %s" % (path, e.strerror or type(e).__name__))
    beats = _beats(path, now)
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
        with open(path):
            pass
        have = None
        try:
            have = _beats(path, now if now is not None else time.time())
        except BeatsUnreadable:
            out += ["NOT CHECKED: %s: beat unreadable" % j for j in names]
            have = None
        if have is not None:
            out += ["NOT CHECKED: %s: no beat ever" % j for j in names if j not in have]
    except FileNotFoundError:
        out += ["NOT CHECKED: %s: no beat file" % j for j in names]
    except OSError:
        out += ["NOT CHECKED: %s: beat file unreadable" % j for j in names]
    return out + ["NOT CHECKED: %s: no schedule" % j for j in (heartbeat.UNSCHEDULED if unscheduled is None else unscheduled)]
