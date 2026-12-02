"""P0 (C14): a heartbeat per engine job run, and the check that raises ONE escalation when a job has none for two of its intervals.
A heartbeat is one JSON line {job, ts, result} appended to the heartbeat file (result ok|fail). A failed run is a heartbeat, so it is never "missing".
An escalation is a line {kind: escalation, job, since} in the same file, written once per missed stretch; a newer heartbeat of the job re-arms it.
The module reads no clock unless the caller omits one (run() takes clock=time.time); the notifier is injected: notify(["Jarvis", "Wanda"], text). Nothing here sends.
JOBS: the jobs of tools/*.py and the schedules as constants. NOT CHECKED against the tower crontab (the box runs UTC). `at` is the box time of a daily job, None = NOT CHECKED."""
import json
import os
import stat
import time

RECIPIENTS = ("Jarvis", "Wanda")
LATE_AFTER = 2          # Q1 ruling: late after two of the job's own intervals

JOBS = {
    "feed_events": dict(interval=60, at=None, tz="UTC", schedule="every minute"),
    "shadow_daily": dict(interval=86400, at=None, tz="UTC", schedule="daily"),
    "drift_daily": dict(interval=86400, at=None, tz="UTC", schedule="daily"),
    "ledger_recompute_daily": dict(interval=86400, at=None, tz="UTC", schedule="daily"),
    "board_apply": dict(interval=86400, at=None, tz="UTC", schedule="daily"),
    "merge_tick_run": dict(interval=3600, at=None, tz="UTC", schedule="hourly at minute 7"),
    "cut_run": dict(interval=43200, at=None, tz="UTC", schedule="08:00 and 20:00 UTC"),
    "rework_tick": dict(interval=600, at=None, tz="UTC", schedule="every 10 minutes"),
    "heartbeat_tick": dict(interval=600, at=None, tz="UTC", schedule="every 10 minutes"),
}
# Ticks that run the wrapper but name no cron line anywhere in the repo: their interval is NOT KNOWN, so they are not in JOBS.
UNSCHEDULED = ("queue_tick", "qa_tick", "read_tick", "release_tick", "merge_failed_tick", "reentry_tick")


def intervals(jobs=None):
    """{job: seconds}; jobs may already be that map (numbers) or the JOBS table."""
    return {k: (v["interval"] if isinstance(v, dict) else v) for k, v in (JOBS if jobs is None else jobs).items()}


def write(path, job, ts, result):
    with open(path, "a") as f:
        f.write(json.dumps({"job": job, "ts": ts, "result": result}, sort_keys=True) + "\n")


def _lines(path):
    try:
        with open(path) as f:
            out = []
            for x in f:
                try:
                    r = json.loads(x)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
            return out
    except OSError:
        return []


def read(path):
    """The heartbeats in file order (escalation lines left out)."""
    return [r for r in _lines(path) if r.get("kind") != "escalation"]


def last(path):
    """{job: its newest heartbeat}."""
    out = {}
    for r in read(path):
        if r.get("job") and (r["job"] not in out or r["ts"] >= out[r["job"]]["ts"]):
            out[r["job"]] = r
    return out


def _beat(path, job, result, clock):
    """Best effort: a beat that cannot be written (no dir, a directory, read-only, disk full) never changes what the job returned or raised."""
    if path:
        try:
            if os.path.exists(path) and not stat.S_ISREG(os.stat(path).st_mode):
                return                      # a fifo or a device is never opened for a beat: open() would block the tick
            write(path, job, int(clock()), result)
        except OSError:
            pass


def run(job, fn, path, clock=time.time):
    """Run fn() (returns an exit code, None = 0) and write one heartbeat: ok for 0, fail for any other code or a raise (which is re-raised). A SystemExit with code 0 or None is ok (--help), any other SystemExit code is fail. path None writes nothing (NOT CHECKED: the heartbeat file is not set). The write is best effort (OSError only): the job's own exit code or exception always wins."""
    try:
        code = fn()
    except SystemExit as e:
        _beat(path, job, "ok" if e.code in (None, 0) else "fail", clock)
        raise
    except BaseException:
        _beat(path, job, "fail", clock)
        raise
    _beat(path, job, "ok" if code in (None, 0) else "fail", clock)
    return code


def check(path, now, jobs, notify, record=True):
    """-> the jobs missing now (last heartbeat older than two intervals), and ONE escalation each to Jarvis and Wanda via notify(recipients, text) the first time. A job with no heartbeat at all is not checked here: see never_seen."""
    beats, lines = last(path), _lines(path)
    missing = []
    for job, iv in intervals(jobs).items():
        b = beats.get(job)
        if b is None or now - b["ts"] <= LATE_AFTER * iv:
            continue
        missing.append(job)
        if any(r.get("kind") == "escalation" and r.get("job") == job and r.get("since") == b["ts"] for r in lines):
            continue
        notify(list(RECIPIENTS), "heartbeat missing: %s last ran at ts %d, no heartbeat for %d s (limit %d s)" % (job, b["ts"], now - b["ts"], LATE_AFTER * iv))
        if record:
            with open(path, "a") as f:
                f.write(json.dumps({"kind": "escalation", "job": job, "since": b["ts"], "ts": now}, sort_keys=True) + "\n")
    return missing


def never_seen(path, jobs):
    have = last(path)
    return [j for j in intervals(jobs) if j not in have]
