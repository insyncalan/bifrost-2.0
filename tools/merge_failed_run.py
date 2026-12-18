#!/usr/bin/env python3
"""merge_failed_run: the one scheduled entry that turns a poll of the CODE repo into MERGE_FAILED events and runs tools/merge_failed_tick.py on them (G11 row 1923, after row 1888). It decides nothing itself.
    python3 tools/merge_failed_run.py --repo OWNER/NAME [--repo OWNER/NAME ...] --state-dir DIR [--plan-repo OWNER/NAME] [--requester NAME] | --print-cron [--python PATH] [--logs-dir DIR] --repo-dir DIR (required, absolute)
One run: (1) lock DIR/merge-failed.lock (a non-regular lock is refused); (2) one poll PER --repo (row 2389: insyncalan/clark and insyncalan/bifrost-2.0 are allowed; bifrost-2.0 keeps its own state file DIR/merge-failed-poll.json, another repo has DIR/merge-failed-poll-<name>.json; a repo that cannot be read is one `NOT CHECKED: repo ...` line and the run ends exit 2, the other repos are still handled); only MERGE_FAILED events go into DIR/merge-failed-events.json (json list, dedup on event_id, newest 500, atomic write); (3) tools/merge_failed_tick.py --kv --events FILE, plus --apply ONLY when DIR/merge-failed.apply exists; (4) one run line:
    merge-failed-run <ts Dubai> poll=<status> events=<n> mode=<dry|apply> exit=<code>[ not run clean]
An events file that exists and is not a readable json list in a regular file (a symlink, folder or FIFO is refused too) is never overwritten: NOT CHECKED, nothing polled, exit 2. A failed write is NOT CHECKED, exit 2, the tick does not run.
--print-cron only PRINTS a `mkdir -p LOGS` comment and one crontab line (every 10 minutes, flock -n, timeout -k 10 600, no --apply); it installs nothing.
Exit 0 = ok or lock held, 1 = REFUSED (before anything ran, or a refused tick write), 2 = anything NOT CHECKED. LIMIT: never run against the live KV, poll or a real crontab (NOT CHECKED)."""
import argparse
import datetime
import fcntl
import json
import os
import re
import shlex
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
import merge_failed_tick  # noqa: E402
import poll_events  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
KEEP = 500
ALLOWED_REPOS = ("insyncalan/bifrost-2.0", "insyncalan/clark")      # row 2217: the only repos this entry may poll (row 2389: clark, where the row PRs live, added); any other --repo is REFUSED before anything is read
OWN_STATE = "insyncalan/bifrost-2.0"      # this repo keeps the state file name it always had
TIMEOUT = 600


def atomic_write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, sort_keys=True)
    os.replace(tmp, path)


def _key(e):
    return e.get("event_id") if e.get("event_id") is not None else json.dumps(e, sort_keys=True)


def load_events(path):
    """-> the list, [] when the file is not there yet; raises ValueError / OSError when it is there and not a readable json list (never overwritten then)."""
    if not os.path.lexists(path):
        return []
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise ValueError("not a regular file")
    with open(path) as f:
        v = json.load(f)
    if not isinstance(v, list):
        raise ValueError("not a json list")
    return v


_RUN = re.compile(r"mergefail:[0-9]+\Z")


def has_run_id(ev):
    """Row 2217: a MERGE_FAILED event names its Mergify run in its source_id (mergefail:<run id>, as the collector makes it); one without it is NOT CHECKED, never kept."""
    return isinstance(ev, dict) and isinstance(ev.get("source_id"), str) and bool(_RUN.match(ev["source_id"]))


def add_event(pending, ev):
    """Only a MERGE_FAILED event, deduped on its id; the newest KEEP stay. True when it was new."""
    if not isinstance(ev, dict) or "MERGE_FAILED" not in (ev.get("name"), ev.get("type")):
        return False
    if any(isinstance(x, dict) and _key(x) == _key(ev) for x in pending):
        return False
    pending.append(ev)
    del pending[:-KEEP]
    return True


def cron_lines(a):
    logs = a.logs_dir or os.path.join(a.state_dir, "logs")
    tool = os.path.join(a.repo_dir, "tools", "merge_failed_run.py")
    cmd = "timeout -k 10 %d %s %s %s --state-dir %s" % (TIMEOUT, shlex.quote(a.python), shlex.quote(tool), " ".join("--repo " + shlex.quote(r) for r in a.repo), shlex.quote(a.state_dir))
    line = "*/10 * * * * flock -n %s %s >> %s 2>&1" % (shlex.quote(os.path.join(a.state_dir, "merge-failed.cron.lock")), cmd, shlex.quote(os.path.join(logs, "merge-failed-tick.out")))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs), line]


def main(argv=None, poll=None, tick=None, out=print, now=None):
    """poll(argv, out=) and tick(argv, out=) are poll_events.main and merge_failed_tick.main unless handed in."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True, action="append", help="a repo whose events are polled (repeat for more)")
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--requester", default="poller")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    for opt in ("--plan-repo", "--logs-dir", "--repo-dir"):
        ap.add_argument(opt)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 1
    a.repo = list(dict.fromkeys(a.repo))
    for r in a.repo:
        if r not in ALLOWED_REPOS:
            out("REFUSED: --repo %s is not an allowed repo (%s): nothing read" % (r[:80], ", ".join(ALLOWED_REPOS)))
            return 1
    if a.print_cron:
        if not a.repo_dir or not os.path.isabs(a.repo_dir):
            out("REFUSED: --print-cron needs --repo-dir, the absolute path of the main checkout (no default: the folder of this file may be an old checkout)")
            return 1
        for ln in cron_lines(a):
            out(ln)
        return 0
    sd = a.state_dir
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 1
    try:
        fd = os.open(os.path.join(sd, "merge-failed.lock"), os.O_WRONLY | os.O_CREAT | os.O_NONBLOCK | os.O_NOFOLLOW, 0o644)
        lock = os.fdopen(fd, "a")
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            lock.close()
            raise OSError("not a regular file")
    except OSError as e:
        out("NOT CHECKED: lock cannot be opened (%s): nothing ran" % type(e).__name__)
        return 2
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        out("merge-failed-run busy: another run holds the lock, nothing done")
        lock.close()
        return 0
    try:
        return _run(a, poll or poll_events.main, tick or merge_failed_tick.main, out, now)
    finally:
        lock.close()


def poll_word(polled):
    """The run line's `poll=` word: the one status when every repo gave the same, else all of them joined."""
    return polled[0] if len(set(polled)) == 1 else "+".join(polled)


def _run(a, poll, tick, out, now):
    sd = a.state_dir
    ev_p = os.path.join(sd, "merge-failed-events.json")
    mode = "apply" if os.path.isfile(os.path.join(sd, "merge-failed.apply")) else "dry"
    def line(status, n, rc):
        ts = (now or datetime.datetime.now(DUBAI)).strftime("%Y-%m-%d %H:%M")
        out("merge-failed-run %s poll=%s events=%s mode=%s exit=%d%s" % (ts, status, n, mode, rc, "" if rc == 0 else " not run clean"))
        return rc
    try:
        pending = load_events(ev_p)
    except (OSError, ValueError, RecursionError, MemoryError) as e:
        out("NOT CHECKED: events file %s: %s (not overwritten, nothing polled, nothing written)" % (ev_p, e))
        return line("-", "-", 2)
    status = {"v": "not_checked", "w": True}
    polled = []
    def save():
        """The atomic write; a failed one (disk full, read-only, no permission) is NOT CHECKED once and later writes are not tried."""
        if status["w"]:
            try:
                atomic_write(ev_p, pending)
            except OSError as e:
                status["w"] = False
                out("NOT CHECKED: events file cannot be written (%s)" % type(e).__name__)
    def take(text):
        if text.startswith("{"):
            try:
                ev = json.loads(text)
            except ValueError:
                out("NOT CHECKED: one poll line is not json, that event skipped")
                status["nc"] = True
                return
            if isinstance(ev, dict) and "MERGE_FAILED" in (ev.get("name"), ev.get("type")) and not has_run_id(ev):
                out("NOT CHECKED: one MERGE_FAILED event has no run id (source_id), that event skipped")
                status["nc"] = True
                return
            if add_event(pending, ev):
                save()
        elif text.startswith("poll "):
            status["v"] = text.split()[1]
    rc = 0
    for repo in a.repo:      # row 2389: one poll per repo, each on its own state file; a repo that cannot be read is named, never a silent events=0
        state_file = os.path.join(sd, "merge-failed-poll.json" if repo == OWN_STATE else "merge-failed-poll-%s.json" % repo.split("/")[-1])
        pargv = ["--repo", repo, "--state-file", state_file, "--requester", a.requester] + (["--plan-repo", a.plan_repo] if a.plan_repo else [])
        status["v"] = "not_checked"
        try:
            prc = poll(pargv, out=take)
        except Exception as e:      # noqa: BLE001  (a crashed poll is NOT CHECKED; the kept events still go to the tick)
            out("NOT CHECKED: repo %s: poll crashed (%s)" % (repo, type(e).__name__))
            prc = 2
        if prc != 0:
            out("NOT CHECKED: repo %s: poll %s (exit %s): this run's new events may be missing; the kept events are still processed" % (repo, status["v"], prc))
            rc = 2
        polled.append(status["v"])
    if not os.path.isfile(ev_p):
        save()
    if not status["w"]:
        return line(poll_word(polled), len(pending), 2)
    targv = ["--kv", "--events", ev_p, "--orders"] + (["--apply"] if mode == "apply" else [])
    try:
        trc = tick(targv, out=out)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: tick crashed (%s)" % type(e).__name__)
        trc = 2
    if trc != 0:
        rc = 2 if trc != 1 else max(rc, 1)
    if status.get("nc"):
        rc = 2
    return line(poll_word(polled), len(pending), rc)


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("merge_failed_run", main, os.environ.get("BIFROST_HEARTBEATS")))
