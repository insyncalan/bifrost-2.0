"""G11: which watched jobs are silent. Pure: reads the heartbeat file through heartbeat.last, writes nothing, sends nothing.
A job is missed when its newest beat is older than LATE_AFTER of its own intervals (exactly that age is not missed); a fail beat is a beat; a job with no beat at all is not listed here (see heartbeat.never_seen)."""
from bifrost import heartbeat


class BeatsUnreadable(Exception):
    """The beat file exists but cannot be read (a directory, no permission): NOT CHECKED, never "nothing missed". A file that does not exist is no beats."""


def missed(path, now, jobs=None):
    """-> [{job, last_ts, age, limit}] for the jobs whose newest beat is older than LATE_AFTER intervals; jobs is the JOBS table or a {job: seconds} map (default JOBS)."""
    try:
        with open(path):
            pass
    except FileNotFoundError:
        return []
    except OSError as e:
        raise BeatsUnreadable("%s: %s" % (path, e.strerror or type(e).__name__))
    beats = heartbeat.last(path)
    out = []
    for job, iv in heartbeat.intervals(jobs).items():
        b = beats.get(job)
        limit = heartbeat.LATE_AFTER * iv
        if b is not None and now - b["ts"] > limit:
            out.append({"job": job, "last_ts": b["ts"], "age": now - b["ts"], "limit": limit})
    return out
