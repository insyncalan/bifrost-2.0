"""controls (row 1924 piece A): pause or resume the sweep and pickup, hold or release one ticket, switch a job from shadow to live. Dry unless applied; a name and a reason are required; the log line is written BEFORE the change. The folder holds <job>.pause (json by, reason, at), controls.live and controls-log.jsonl. The clock and the KV come from the caller; each function returns (exit code, [lines]): 0 done, dry or noop, 1 a rule refused, 2 REFUSED input or NOT CHECKED."""
import copy
import hashlib
import json
import os
import re
import stat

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
# the 8 switch files flip accepts, taken from this module (SWITCH_JOBS files, the two .pause files) and the stop file of pickup_tick_run.py: name -> folder ("controls" or "state"). Nothing else is accepted.
FLIP_FILES = {
    "controls.live": "controls", "sweep.pause": "controls", "pickup.pause": "controls",
    "cut.apply": "state", "release-tick.apply": "state", "queue-tick.send": "state", "merge-failed.apply": "state",
    "pickup-tick.stop": "state",
}
# the safe side of flip: the stop files (pauses, the pickup stop) are ON, every apply/live/send file is OFF. A move to the other side is the live side and goes only through the existing evidence gate.
STOP_JOB = "pickup-tick.stop"
STOP_FILES = ("sweep.pause", "pickup.pause", STOP_JOB)
LIVE_VIA = {"controls.live": "switch controls live", "cut.apply": "switch cut live", "release-tick.apply": "switch release-tick live",
            "queue-tick.send": "switch queue-tick live", "merge-failed.apply": "switch merge-failed live"}
BY_OK = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._@-]{0,63}\Z")
ARCHIVE = "controls-log.test-archive.jsonl"
NO_LIVE_FILE = ("sweep-tick", "merge-tick", "ready-driver")      # go live by a flag today; each gets its own row
MIN_EVIDENCE = 3


def controls_dir(arg, env, home):
    return arg or env.get("BIFROST_CONTROLS_DIR") or os.path.join(home, "wo", "state", "bifrost-controls")


def who_why(by, reason):
    """PURE. a REFUSED line when --by or --reason is missing or blank, else None. Call it before any command."""
    for label, v in (("--by", by), ("--reason", reason)):
        if not isinstance(v, str) or not v.strip():
            return REF + "%s is missing or blank" % label
    if by.strip() in ("X", "t"):
        return REF + "--by X and t are placeholder names of test lines, give a real name"
    if not BY_OK.match(by.strip()):
        return REF + "--by must be plain ASCII letters, digits, space, . _ @ - (1 to 64 characters)"
    return None


def append_log(ctl, entry):
    os.makedirs(ctl, exist_ok=True)
    path = os.path.join(ctl, LOG)
    try:
        st = os.lstat(path)      # never follow: a link at the log path is refused, whatever it points to
    except FileNotFoundError:
        st = None
    if st is not None and not stat.S_ISREG(st.st_mode):
        raise OSError("the log path is not a regular file")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o644)      # O_NONBLOCK: a FIFO swapped in after the lstat cannot hang the open
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("the log path is not a regular file")
    except BaseException:
        os.close(fd)
        raise
    with os.fdopen(fd, "a") as f:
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
        why = "%s: %s" % (type(ex).__name__, ex)
        try:
            append_log(ctl, dict(e, cmd=cmd + "-failed", reason="change failed (%s): nothing was changed" % why))
        except OSError:
            pass
        return 2, [NC + "the change failed (%s) after its log line" % why]
    return 0, ["DONE %s %s: %s -> %s" % (cmd, target, before, after)] + ([] if os.path.exists(os.path.join(ctl, LIVE)) else [RECORDED])


def pause(ctl, job, by, reason, apply, now, resume=False, state=None):
    if job == STOP_JOB:      # the pickup stop file lives in the state folder; resume lifts it like a pause
        if not state:
            return 2, [REF + "%s needs --state-dir" % job]
        path = os.path.join(state, STOP_JOB)
    elif job in PAUSE_JOBS:
        path = os.path.join(ctl, job + ".pause")
    else:
        return 2, [REF + "%s: only %s can be paused" % (job, ", ".join(PAUSE_JOBS + (STOP_JOB,)))]
    if resume != os.path.lexists(path):      # row 2189: a dangling link is a pause that resume lifts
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


PAUSE_FILES = ("sweep.pause", "pickup.pause")


def _write_flag(base, path, obj):
    """tmp file made with O_EXCL|O_NOFOLLOW, then renamed over the flag name: the flag is never half written and a planted link is never followed."""
    os.makedirs(base, exist_ok=True)
    tmp = "%s.tmp.%d" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(obj, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def flip(ctl, state, name, onoff, by, reason, apply, now):
    """create (on) or remove (off) ONE named switch file; only the names of FLIP_FILES; a link in place of the file is refused."""
    if not isinstance(name, str) or name not in FLIP_FILES:
        return 2, [REF + "%r is not one of the switch files (%s)" % (name if isinstance(name, str) and len(name) < 60 else "that name", ", ".join(FLIP_FILES))]
    if onoff not in ("on", "off"):
        return 2, [REF + "the state is on or off"]
    base = ctl if FLIP_FILES[name] == "controls" else state
    if not base:
        return 2, [REF + "%s needs --state-dir" % name]
    path = os.path.join(base, name)
    if os.path.islink(path):
        return 2, [REF + "%s is a link, not a switch file" % name]
    on = os.path.lexists(path)
    if on and not os.path.isfile(path):
        return 2, [REF + "%s is not a plain file" % name]
    state_now = "on" if on else "off"
    if state_now == onoff:
        if not apply:
            return 0, ["noop: %s is already %s" % (name, onoff)]
        rc, lines = _do(ctl, now, "flip-noop", name, by, reason, state_now, onoff, lambda: None, True)
        return (rc, ["noop: %s is already %s" % (name, onoff)]) if rc == 0 else (rc, lines)
    if (name in STOP_FILES) == (onoff == "off"):      # a move to the live side: only through the existing evidence gate
        via = LIVE_VIA.get(name)
        how = "controls %s --evidence FILE (at least %d lines)" % (via, MIN_EVIDENCE) if via else "controls resume %s" % name.split(".")[0] if name in PAUSE_FILES else "controls resume %s --state-dir DIR" % name
        return 2, [NC + "flip does not move %s to the live side (%s): use %s" % (name, onoff, how)]

    def change():
        if onoff == "on":
            _write_flag(base, path, dict(by=by.strip(), reason=reason.strip(), at=now))
        else:
            os.remove(path)
    return _do(ctl, now, "flip", name, by, reason, state_now, onoff, change, apply)


def _count_lines(path):
    with open(path) as f:
        return sum(1 for x in f if x.strip())


def _is_test_line(raw):
    try:
        e = json.loads(raw)
    except ValueError:
        return False
    return isinstance(e, dict) and e.get("by") == "X" and e.get("cmd") == "recheck"


def archive_test_lines(ctl, by, reason, apply, now, count=None):
    """ONE-TIME move of the test lines (by X, cmd recheck) from controls-log.jsonl to controls-log.test-archive.jsonl, ending with a count line. The count read back must equal the count moved, else the log stays whole."""
    log, arch = os.path.join(ctl, LOG), os.path.join(ctl, ARCHIVE)
    try:
        with open(log) as f:
            rows = [x for x in f.read().splitlines() if x.strip()]
    except OSError as ex:
        return 2, [NC + "the log could not be read (%s)" % type(ex).__name__]
    tests = [x for x in rows if _is_test_line(x)]
    if not tests:
        return 0, ["noop: no test lines in the log"]
    if os.path.lexists(arch):
        return 2, [REF + "the archive file exists already: not overwritten"]
    if not apply:
        return 0, ["WOULD archive-test-lines: %d of %d lines -> %s" % (len(tests), len(rows), ARCHIVE)]
    tmp_a, tmp_l = arch + ".tmp", log + ".tmp"
    try:
        with open(tmp_a, "w") as f:
            f.write("\n".join(tests + [json.dumps(dict(count_in=len(tests), count_out=len(tests)), sort_keys=True)]) + "\n")
            f.flush()
            os.fsync(f.fileno())
        got = (count or _count_lines)(tmp_a) - 1
        if got != len(tests):
            os.remove(tmp_a)
            return 2, [NC + "the archive holds %d lines, %d were moved: the log is left whole" % (got, len(tests))]
        keep = [x for x in rows if not _is_test_line(x)]
        e = dict(ts=now, cmd="archive-test-lines", target=ARCHIVE, by=by.strip(), reason=reason.strip(), before=len(rows), after=len(keep) + 1)
        with open(tmp_l, "w") as f:
            f.write("\n".join(keep + [json.dumps(e, sort_keys=True)]) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_a, arch)
        os.replace(tmp_l, log)
    except OSError as ex:
        for p in (tmp_a, tmp_l):
            try:
                os.remove(p)
            except OSError:
                pass
        return 2, [NC + "the archive failed (%s): the log is left whole" % type(ex).__name__]
    return 0, ["DONE archive-test-lines: %d in, %d out, log now %d lines" % (len(tests), len(tests), len(keep) + 1)]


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
    elif not os.path.lexists(path):      # row 2189: lexists, a dangling link is a pause file that cannot be read
        why = None
    else:
        try:
            p = json.loads(regfile.read_regular_text(path))
            why = None if isinstance(p, dict) else "the pause file is not a json object"
        except (OSError, ValueError) as ex:
            why = "the pause file cannot be read (%s)" % type(ex).__name__
    if why is None and not os.path.lexists(path):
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
