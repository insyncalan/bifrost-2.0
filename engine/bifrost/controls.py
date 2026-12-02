"""controls (row 1924 piece A): the headless controls of plan O3. Pause or resume the sweep and pickup, hold or release one ticket, switch a job from shadow to live. Every changing command is dry unless applied, needs a name and a reason, and writes its log line BEFORE the change.
Files live in the controls folder: <job>.pause (json by, reason, at), controls.live, controls-log.jsonl. An absent folder or file means not paused and not live. The functions take the clock and the KV from the caller; each returns (exit code, [lines]). Exit 0 = done, dry or noop, 1 = a rule refused, 2 = REFUSED input or NOT CHECKED."""
import copy
import hashlib
import json
import os

NC, REF = "NOT CHECKED: ", "REFUSED: "
PAUSE_JOBS = ("sweep", "pickup")
LOG = "controls-log.jsonl"
LIVE = "controls.live"
RECORDED = "recorded; the drivers are in shadow and do not honour it yet"
# job -> (folder: 'controls' or 'state', file, runner file that must be in the checkout)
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
    """PURE. --controls, else BIFROST_CONTROLS_DIR, else <home>/wo/state/bifrost-controls."""
    return arg or env.get("BIFROST_CONTROLS_DIR") or os.path.join(home, "wo", "state", "bifrost-controls")


def who_why(by, reason):
    """PURE. a REFUSED line when the name or the reason is missing or blank, else None."""
    for label, v in (("--by", by), ("--reason", reason)):
        if not isinstance(v, str) or not v.strip():
            return REF + "%s is missing or blank" % label
    return None


def is_live(ctl):
    return os.path.exists(os.path.join(ctl, LIVE))


def read_pause(ctl, job):
    """-> (dict, None) for a readable pause file, (None, None) when absent, (None, note) when it is not a json object or the path is not readable."""
    p = os.path.join(ctl, job + ".pause")
    try:
        with open(p) as f:
            d = json.load(f)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as e:
        return None, NC + "%s: %s" % (job + ".pause", type(e).__name__)
    return (d, None) if isinstance(d, dict) else (None, NC + "%s is not a json object" % (job + ".pause"))


def append_log(ctl, entry):
    """Write ONE json line (flushed and synced). Raises OSError when it cannot."""
    os.makedirs(ctl, exist_ok=True)
    with open(os.path.join(ctl, LOG), "a") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def entry(now, cmd, target, by, reason, before, after, **more):
    return dict(more, ts=now, cmd=cmd, target=str(target), by=by.strip(), reason=reason.strip(), before=before, after=after)


def _do(ctl, e, change, apply, ctl_live):
    """dry: ONE 'WOULD' line. apply: log first, then change(); a log or change that cannot be written = NOT CHECKED, exit 2."""
    if not apply:
        return 0, ["WOULD %s %s: %s -> %s" % (e["cmd"], e["target"], e["before"], e["after"])]
    try:
        append_log(ctl, e)
    except OSError as ex:
        return 2, [NC + "the log could not be written (%s): nothing changed" % type(ex).__name__]
    try:
        change()
    except Exception as ex:
        return 2, [NC + "the change failed (%s: %s) after its log line" % (type(ex).__name__, ex)]
    out = ["DONE %s %s: %s -> %s" % (e["cmd"], e["target"], e["before"], e["after"])]
    return 0, out + ([] if ctl_live else [RECORDED])


def pause(ctl, job, by, reason, apply, now, resume=False):
    cmd = "resume" if resume else "pause"
    bad = who_why(by, reason)
    if bad:
        return 2, [bad]
    if job not in PAUSE_JOBS:
        return 2, [REF + "%s: only %s can be paused" % (job, " and ".join(PAUSE_JOBS))]
    cur, note = read_pause(ctl, job)
    if note:
        return 2, [note]
    if resume == (cur is None):
        return 0, ["noop: %s is already %s" % (job, "running" if resume else "paused")]
    path = os.path.join(ctl, job + ".pause")

    def change():
        if resume:
            os.remove(path)
        else:
            with open(path, "w") as f:
                json.dump(dict(by=by.strip(), reason=reason.strip(), at=now), f)
    e = entry(now, cmd, job, by, reason, "paused" if resume else "running", "running" if resume else "paused")
    return _do(ctl, e, change, apply, is_live(ctl))


def hold(kvl, ctl, ticket, value, by, reason, apply, now, release=False):
    """hold <ticket> <lead> / release <ticket>: one guarded write on the row (compare-and-set on the revision read)."""
    bad = who_why(by, reason)
    if bad:
        return 2, [bad]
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
        new.pop("hold_why", None)
    else:
        new["hold_why"] = dict(by=by.strip(), reason=reason.strip(), at=now)
    cmd = "release" if release else "hold"

    def change():
        kvl._run(kvl.guard.write(kvl.b, t, new, by=by.strip(), cmd=cmd, mode="update", last=rev, old=old, reason=reason.strip(), log_path=kvl.log_path))
    return _do(ctl, entry(now, cmd, t, by, reason, cur, value), change, apply, is_live(ctl))


def read_evidence(path):
    """-> (more dict, None) with the sha256 and the count of non-blank lines, or (None, note) when unreadable or under MIN_EVIDENCE lines."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except (OSError, TypeError):
        return None, REF + "the evidence file is not readable"
    n = sum(1 for x in raw.decode("utf-8", "replace").splitlines() if x.strip())
    if n < MIN_EVIDENCE:
        return None, REF + "the evidence has %d lines that are not blank, %d are needed" % (n, MIN_EVIDENCE)
    return dict(evidence_sha256=hashlib.sha256(raw).hexdigest(), evidence_lines=n), None


def switch(ctl, state, repo, job, mode, by, reason, evidence, apply, now):
    bad = who_why(by, reason)
    if bad:
        return 2, [bad]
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
    e = entry(now, "switch", job, by, reason, "live" if on else "shadow", mode, **more)
    return _do(ctl, e, change, apply, True)
