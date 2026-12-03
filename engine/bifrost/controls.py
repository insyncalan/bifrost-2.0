"""controls (row 1924 piece A): pause or resume the sweep and pickup, hold or release one ticket, switch a job from shadow to live. Dry unless applied; a name and a reason are required; the log line is written BEFORE the change. The folder holds <job>.pause (json by, reason, at), controls.live and controls-log.jsonl. The clock and the KV come from the caller; each function returns (exit code, [lines]): 0 done, dry or noop, 1 a rule refused, 2 REFUSED input or NOT CHECKED."""
import copy
import hashlib
import json
import os

from . import regfile

NC, REF = "NOT CHECKED: ", "REFUSED: "
PAUSE_JOBS, LOG, LIVE = ("sweep", "pickup"), "controls-log.jsonl", "controls.live"
RECORDED = "recorded; the drivers are in shadow and do not honour it yet"
SWITCH_JOBS = {
    "controls": ("controls", LIVE, "tools/controls.py"),
    "cut": ("state", "cut.apply", "tools/cut_run.py"),
    "release-tick": ("state", "release-tick.apply", "tools/release_tick_run.py"),
    "queue-tick": ("state", "queue-tick.send", "tools/queue_tick_run.py"),
    "merge-failed": ("state", "merge-failed.apply", "tools/merge_failed_run.py"),
}
NO_LIVE_FILE = ("sweep-tick", "merge-tick", "ready-driver")      # go live by a flag today; each gets its own row
MIN_EVIDENCE = 3


def controls_dir(arg, env, home):
    return arg or env.get("BIFROST_CONTROLS_DIR") or os.path.join(home, "wo", "state", "bifrost-controls")


def who_why(by, reason):
    """PURE. a REFUSED line when --by or --reason is missing or blank, else None. Call it before any command."""
    for label, v in (("--by", by), ("--reason", reason)):
        if not isinstance(v, str) or not v.strip():
            return REF + "%s is missing or blank" % label
    return None


def append_log(ctl, entry):
    os.makedirs(ctl, exist_ok=True)
    with open(os.path.join(ctl, LOG), "a") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _do(ctl, now, cmd, target, by, reason, before, after, change, apply, **more):
    """dry: ONE 'WOULD' line. apply: log first, then change(); a log or change that cannot be written = NOT CHECKED, exit 2."""
    e = dict(more, ts=now, cmd=cmd, target=str(target), by=by.strip(), reason=reason.strip(), before=before, after=after)
    if not apply:
        return 0, ["WOULD %s %s: %s -> %s" % (cmd, target, before, after)]
    try:
        append_log(ctl, e)
    except OSError as ex:
        return 2, [NC + "the log could not be written (%s): nothing changed" % type(ex).__name__]
    try:
        change()
    except Exception as ex:
        return 2, [NC + "the change failed (%s: %s) after its log line" % (type(ex).__name__, ex)]
    return 0, ["DONE %s %s: %s -> %s" % (cmd, target, before, after)] + ([] if os.path.exists(os.path.join(ctl, LIVE)) else [RECORDED])


def pause(ctl, job, by, reason, apply, now, resume=False):
    if job not in PAUSE_JOBS:
        return 2, [REF + "%s: only %s can be paused" % (job, " and ".join(PAUSE_JOBS))]
    path = os.path.join(ctl, job + ".pause")
    if resume != os.path.exists(path):
        return 0, ["noop: %s is already %s" % (job, "running" if resume else "paused")]

    def change():
        if resume:
            os.remove(path)
        else:
            with open(path, "w") as f:
                json.dump(dict(by=by.strip(), reason=reason.strip(), at=now), f)
    return _do(ctl, now, "resume" if resume else "pause", job, by, reason, "paused" if resume else "running", "running" if resume else "paused", change, apply)


def hold(kvl, ctl, ticket, value, by, reason, apply, now, release=False):
    value = "" if release else (value or "").strip()
    if not release and not value:
        return 2, [REF + "the lead name is blank"]
    t = str(ticket)
    try:
        got = kvl.get(t)
    except Exception as ex:
        return 2, [NC + "read of ticket %s failed: %s" % (t, type(ex).__name__)]
    if got is None:
        return 2, [NC + "ticket %s has no row" % t]
    old, rev = got
    cur = old.get("hold") or ""
    if cur == value:
        return 0, ["noop: ticket %s %s" % (t, "is not held" if release else "is already held by " + value)]
    if cur and not release:
        return 1, [REF + "ticket %s is held by %s" % (t, cur)]
    new = copy.deepcopy(old)
    new.update(hold=value, ts=now, by=by.strip(), dirty=dict(fields=["hold"], rev=None, at=now))
    if release:
        new.pop("hold_why", None), new.pop("hold_reason", None)
    else:
        new["hold_why"], new["hold_reason"] = dict(by=by.strip(), reason=reason.strip(), at=now), reason.strip()      # hold_reason: the plain text the ledger check (I16) reads

    def change():
        kvl._run(kvl.guard.write(kvl.b, t, new, by=by.strip(), cmd="release" if release else "hold", mode="update", last=rev, old=old, reason=reason.strip(), log_path=kvl.log_path))
    return _do(ctl, now, "release" if release else "hold", t, by, reason, cur, value, change, apply)


def read_evidence(path):
    try:
        fd = regfile.open_fd(path)      # opened once, never blocks on a FIFO; a non-regular file is refused
        with open(fd, "rb") as f:
            raw = f.read(regfile.MAX_INPUT + 1)
        if len(raw) > regfile.MAX_INPUT:
            raise ValueError("file too big")
    except (OSError, TypeError, ValueError):
        return None, REF + "the evidence file is not readable"
    n = sum(1 for x in raw.decode("utf-8", "replace").splitlines() if x.strip())
    if n < MIN_EVIDENCE:
        return None, REF + "the evidence has %d lines that are not blank, %d are needed" % (n, MIN_EVIDENCE)
    return dict(evidence_sha256=hashlib.sha256(raw).hexdigest(), evidence_lines=n), None


def switch(ctl, state, repo, job, mode, by, reason, evidence, apply, now):
    if job in NO_LIVE_FILE:
        return 2, [REF + "%s has no live file yet (its own row): not switched" % job]
    if job not in SWITCH_JOBS:
        return 2, [REF + "%s is not a job with a live file (%s)" % (job, ", ".join(SWITCH_JOBS))]
    if mode not in ("live", "shadow"):
        return 2, [REF + "the mode is live or shadow"]
    where, name, runner = SWITCH_JOBS[job]
    base = ctl if where == "controls" else state
    if not base:
        return 2, [REF + "%s needs --state-dir" % job]
    more = {}
    if mode == "live":
        if not os.path.exists(os.path.join(repo, runner)):
            return 2, [REF + "%s: the runner %s is not in this checkout" % (job, runner)]
        if apply or evidence:
            more, note = read_evidence(evidence)
            if note:
                return 2, [note]
    path = os.path.join(base, name)
    on = os.path.exists(path)
    if on == (mode == "live"):
        return 0, ["noop: %s is already %s" % (job, mode)]

    def change():
        if mode == "live":
            os.makedirs(base, exist_ok=True)
            with open(path, "w") as f:
                json.dump(dict(by=by.strip(), reason=reason.strip(), at=now), f)
        else:
            os.remove(path)
    return _do(ctl, now, "switch", job, by, reason, "live" if on else "shadow", mode, change, apply, **more)


# ---- what the drivers read (piece B). Without controls.live the drivers only report; with it they honour hold and pause. ----
def is_live(ctl):
    """A controls path that exists but is not a folder counts as live (a broken folder cannot show shadow)."""
    return bool(ctl) and (os.path.isfile(os.path.join(ctl, LIVE)) or (os.path.exists(ctl) and not os.path.isdir(ctl)))


def pause_view(ctl, job):
    """-> (verdict, [lines]). verdict 'run' | 'paused' | 'unreadable'. Shadow: always 'run', 'WOULD PAUSE <job>' for a pause file (read or not). Live: a pause file = 'paused by <by>: <reason>'; a pause that cannot be read counts as paused (NOT CHECKED)."""
    if not ctl:
        return "run", []
    live, path = is_live(ctl), os.path.join(ctl, job + ".pause")
    if not os.path.isdir(ctl):
        why = "the controls path is not a folder" if os.path.exists(ctl) else None
    elif not os.path.exists(path):
        why = None
    else:
        try:
            p = json.loads(regfile.read_regular_text(path))
            why = None if isinstance(p, dict) else "the pause file is not a json object"
        except (OSError, ValueError) as ex:
            why = "the pause file cannot be read (%s)" % type(ex).__name__
    if why is None and not os.path.exists(path):
        return "run", []
    if not live:
        return "run", ["WOULD PAUSE " + job]
    if why:
        return "unreadable", [NC + "%s: %s, counted as paused" % (job, why)]
    return "paused", ["%s paused by %s: %s" % (job, p.get("by"), p.get("reason"))]


def hold_view(ctl, rows, tickets):
    """-> ({ticket: value} to honour, [lines]) for the tickets the driver looks at. Live: the held ones. Shadow (or no folder): none, and 'WOULD HOLD <ticket>: held by <value>' per held ticket."""
    held = {str(t): str(rows[t].get("hold")) for t in tickets if isinstance(rows.get(t), dict) and rows[t].get("hold")}
    if not ctl:
        return {}, []
    return (held, []) if is_live(ctl) else ({}, ["WOULD HOLD %s: held by %s" % kv for kv in held.items()])
