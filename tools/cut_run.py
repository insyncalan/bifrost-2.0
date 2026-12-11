#!/usr/bin/env python3
"""Row 1890 piece A: the cut runner. ONE run of the release cut, started by cron at 00:00 and 12:00 Dubai (08:00 and 20:00 UTC). The start time is the only thing the schedule fixes; the run takes as long as it takes.

    python3 tools/cut_run.py [--min 1] [--state DIR] [--out FILE] [--poll 300] [--wait 5400] [--print-cron]

It runs engine/tower/daily_cut.py with --min 1 (the install doc names the cron line). WITHOUT the file <STATE>/cut.apply it runs WITHOUT --apply (dry); with it, --apply (the cut itself creates the branch and the tag, the runner adds no write).
With the file <STATE>/cut.version (one line X.Y.Z) it passes --version X.Y.Z; without it daily_cut decides. The runner never publishes, signs or tags, and never calls GitHub directly: the cut goes through daily_cut.py, the gate runs are read with the Dum-E READ op run.list.
Gates: the Ubuntu gate is read from the jobs (run.jobs) of the newest Tests run; the macOS jobs never block. A start finds the lock held: one slot message (a failed send leaves no marker and is tried again); --check-slot: one message for a slot that never started.
The printed cut text becomes the --cut file of tools/release_tick.py (default <STATE>/cut.json): {tag, ubuntu, macos, published, actor, when}. ubuntu and macos come from the runs of branch release-v<ver> (the newest run of the workflow named exactly Tests, and of the one named by --macos-workflow; with no --macos-workflow macos is "not run"):
ubuntu is "pass", "fail" or None (not read = NOT CHECKED); macos is "pass", "fail" or "not run". The gates are read again every --poll seconds (default 300) for up to --wait seconds (default 5400) while one is not final (ubuntu not read or queued/in progress, macos queued/in progress); a gate still not final then is NOT DONE: no cut file, one alert, exit 2. A slot with nothing to cut (no user-visible item) writes {skipped: true, ...} with cut.apply. A start that finds the lock held alerts once per slot (marker <STATE>/held.<slot>) and exits 0. WITHOUT cut.apply (dry) nothing is written: the cut JSON is printed and the file that would be written is named.
A text with NOT CHECKED, NO GREEN COMMIT, NOT DONE or REPORT ONLY, a failed run or a missing DAILY CUT line writes NO cut file (an older file is left as it is), and one message a day goes out through daily_cut.alert_jarvis.
A cut with no user-visible item is a skip: with cut.apply the file {skipped: true, ...} is written, no alert. The last printed lines: one CUT RUN line (what was run, the state, the file), then the text of the cut. Exit 0 the run went through (also a skip), 1 a cut was not made or not read (alerted), 2 the gates were not final when the wait ended (alerted)."""
import argparse
import datetime
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(HERE, "..", "engine")
sys.path.insert(0, ENGINE)
sys.path.insert(0, os.path.join(ENGINE, "tower"))
from bifrost import live_gate, release_cut_tick  # noqa: E402
import daily_cut  # noqa: E402

DAILY_CUT = os.path.join(ENGINE, "tower", "daily_cut.py")
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
ACTOR = "cut-run"
UBUNTU_GATE = "Tests"         # the exact workflow name of the test gate (the one engine/tower/daily_cut.py calls green with Scan); --ubuntu-workflow overrides
MACOS_GATE = None             # no macOS workflow is named in the repo: macos is "not run" until --macos-workflow names one
LOCK_NAME = "daily_cut.lock"  # the one lock file of every cut start, in the state folder (daily_cut.py itself takes none)
PENDING = "pending"          # a run exists but is queued or in progress: the gate is not final
POLL = 300
WAIT = 5400
BAD = live_gate.BAD
DRY_DIR = "cut-dry"          # <STATE>/cut-dry/<slot>.json: one record per dry run that reached its end; cut.apply goes live only when the newest one is clean and at most 72 h old (live_gate.CUT_NEED = 1) (engine/bifrost/live_gate.py)


def _open_regular(path):
    """open a text file only if it is a regular file (a FIFO would block the open forever; a symlink is refused): the repo helper exit_tick.open_regular. Raises OSError."""
    import exit_tick
    return open(exit_tick.open_regular(path, os.O_RDONLY))


def read_line(path, out=print):
    """first non-empty line of a small control file, or None when the file is absent or empty (a file that is not a regular file: one NOT CHECKED line, then None)"""
    try:
        with _open_regular(path) as f:
            for ln in f:
                if ln.strip():
                    return ln.strip()
    except OSError:
        not_regular(path, out)
    return None


VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}\Z")


class BadControl(Exception):
    """a control file (cut.apply, cut.version) that cannot be trusted: str() is the one NOT CHECKED line. No cut is made."""


def apply_flag(state):
    """row 2195: -> True (<STATE>/cut.apply is a non-empty regular file, lstat: no link), False (absent). A folder, a link (even dangling), a FIFO or an empty file raises BadControl."""
    path = os.path.join(state, "cut.apply")
    if not os.path.exists(path) and not os.path.islink(path):               # read once per run: ONE exists() probe, then lstat
        return False
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError as e:
        raise BadControl("NOT CHECKED: cut.apply cannot be read (%s): no cut" % type(e).__name__)
    if not stat.S_ISREG(st.st_mode) or st.st_size == 0:
        raise BadControl("NOT CHECKED: cut.apply is not a non-empty regular file (a folder, a link or an empty file): no cut")
    return True


def version_of(state):
    """row 2195: -> X.Y.Z from <STATE>/cut.version, or None when the file is absent or empty (daily_cut decides). A file that cannot be read, or whose first line is not X.Y.Z (or that has a second line), raises BadControl: never the default version."""
    path = os.path.join(state, "cut.version")
    if not os.path.lexists(path):
        return None
    try:
        with _open_regular(path) as f:
            lines = [ln.strip() for ln in f.read(4096).splitlines() if ln.strip()]
    except OSError:
        raise BadControl("NOT CHECKED: cut.version is not a readable regular file: no cut")
    if not lines:
        return None
    if len(lines) != 1 or not VERSION.match(lines[0]):
        raise BadControl("NOT CHECKED: cut.version is not one line X.Y.Z: no cut")
    return lines[0]


_UNSET = object()


def command(state, minimum, python=None, apply=None, version=_UNSET):
    """the argv of the cut: daily_cut.py --state STATE, then --apply only with <STATE>/cut.apply (a dry run gets --no-send: no message, no daily_cut.log line), --version only with <STATE>/cut.version (main checks both files strictly first: apply_flag, version_of)."""
    argv = [python or sys.executable, DAILY_CUT]
    if apply is None:
        apply = os.path.exists(os.path.join(state, "cut.apply"))
    argv += ["--state", state, "--apply"] if apply else ["--no-send", "--state", state]      # apply is decided once by the caller (main: apply_flag, strict; the live gate and --apply must agree)
    argv += ["--min", str(minimum)]
    ver = read_line(os.path.join(state, "cut.version")) if version is _UNSET else version      # main passes the value version_of validated (one read, no race); main has already refused a bad cut.version (version_of); a direct call keeps the old one-line NOT CHECKED and no --version
    if ver:
        argv += ["--version", ver]
    return argv


def run_cut(argv):
    p = subprocess.run(argv, capture_output=True, text=True)
    return p.returncode, p.stdout or ""


def cut_text(out):
    """the DAILY CUT line of the output, or None"""
    ls = [x for x in out.splitlines() if x.startswith("DAILY CUT")]
    return ls[-1] if ls else None


def when_of(r):
    """row 2195: the created_at of a run as an aware datetime (a time without a zone is UTC), or the oldest time when it is not text or not a time: a bad value never raises and never wins"""
    v = r.get("created_at") if isinstance(r, dict) else None
    try:
        t = datetime.datetime.fromisoformat(v.replace("Z", "+00:00")) if isinstance(v, str) else None
    except ValueError:
        t = None
    if t is None:
        return datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
    return t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)


def newest(runs, workflow):
    """the newest run (by parsed created_at) whose name is exactly `workflow`, or None"""
    best = None
    for r in runs if isinstance(runs, list) else ():
        if isinstance(r, dict) and r.get("name") == workflow and (best is None or when_of(r) >= when_of(best)):
            best = r
    return best


def gate_of(runs, key, fallback, workflow=None):
    """newest run of the workflow whose name is EXACTLY `workflow` (a run of any other workflow, lint or scan, never counts) -> pass | fail | PENDING | fallback (no run read)"""
    workflow = workflow or key
    if workflow is None:
        return fallback
    best = None
    for r in runs if isinstance(runs, list) else ():
        n = r.get("name") if isinstance(r, dict) else None
        if not isinstance(n, str) or n != workflow:
            continue
        if best is None or when_of(r) >= when_of(best):
            best = r
    if best is None:
        return fallback
    if best.get("status") != "completed":
        return PENDING
    return "pass" if best.get("conclusion") == "success" else "fail"


def jobs_of(reader, run_id):
    """the jobs of one run through the Dum-E READ op run.jobs (target = the run id, payload {}; reply {"run": id, "jobs": [{id, name, status, conclusion, ...}]}, a total_count when the reply carries one) -> (jobs, total) or (None, None) when not read"""
    try:
        d = reader.read("run.jobs", str(run_id), {})
    except Exception:  # noqa: BLE001
        return None, None
    jobs = d.get("jobs") if isinstance(d, dict) else None
    if not isinstance(jobs, list):
        return None, None
    total = d.get("total_count")
    return [j for j in jobs if isinstance(j, dict) and isinstance(j.get("name"), str)], total if isinstance(total, int) and not isinstance(total, bool) else None


NOT_RUN = ("skipped", "neutral")     # a job that did not run by design (the PR-only jobs of a dispatch run): left out of the decision


def job_gate(jobs, prefix):
    """-> fail (one job completed with a conclusion other than success, skipped, neutral) | PENDING (one not completed, or no job of this name ran: all skipped) | pass (at least one completed success) | None (no job of this name)"""
    mine = [j for j in jobs if j["name"].lower().startswith(prefix)]
    if not mine:
        return None
    if any(j.get("status") == "completed" and j.get("conclusion") not in ("success",) + NOT_RUN for j in mine):
        return "fail"
    if any(j.get("status") != "completed" for j in mine):
        return PENDING
    return "pass" if any(j.get("conclusion") == "success" for j in mine) else PENDING


SHARD = re.compile(r"(?<![0-9])([0-9]{1,9})/([0-9]{1,9})(?![0-9])")  # bounded ASCII digits: linear on a long digit run


def shards_missing(jobs):
    """True when the ubuntu jobs name shards 'i/N' and, in ANY matrix group (the job name with the 'i/N' part removed, same N), not every shard 1..N is listed (a run still going, no total_count in the reply: how GitHub lists part of a matrix is NOT CHECKED)"""
    groups = {}
    for j in jobs:
        if j["name"].lower().startswith("ubuntu"):
            m = SHARD.search(j["name"])
            if m:
                key = (j["name"][:m.start()] + "#" + j["name"][m.end():], int(m.group(2)))
                groups.setdefault(key, set()).add(int(m.group(1)))
    return any(i not in seen for (_, n), seen in groups.items() for i in range(1, n + 1))


def sha_of(text):
    """the commit the cut is made on, from the DAILY CUT text ("... and tag v1.3.5-rc1 on deadbeef"), or None"""
    m = re.search(r"\btag \S+ on ([0-9a-f]{7,40})\b", text or "")
    return m.group(1) if m else None


def read_gates(reader, tag, ubuntu_workflow=None, macos_workflow=None, sha=False):
    """-> {ubuntu, macos}: the runs of branch release-<tag> through the Dum-E READ op run.list. A read that fails is ubuntu None (NOT CHECKED) and macos "not run". A run not completed is PENDING.
    sha (a str) = the cut commit: only a run whose head_sha starts with it counts (a run of another commit, or with no head_sha, is never a pass: not final); sha None = the cut commit is not known: ubuntu None (NOT CHECKED); sha False = no commit check (direct calls)"""
    if sha is None:
        return {"ubuntu": None, "macos": "not run"}
    try:
        d = reader.read("run.list", "", {"branch": "release-" + tag, "per_page": 100})
    except Exception:  # noqa: BLE001  (a gate that cannot be read is never a pass)
        return {"ubuntu": None, "macos": "not run"}
    runs = d.get("runs") if isinstance(d, dict) else None
    other = None
    if sha is not False:
        other = newest(runs, ubuntu_workflow or UBUNTU_GATE)
        runs = [r for r in runs if isinstance(r, dict) and isinstance(r.get("head_sha"), str) and r["head_sha"].lower().startswith(sha.lower())] if isinstance(runs, list) else []
        if other is not None and newest(runs, ubuntu_workflow or UBUNTU_GATE) is None:
            return {"ubuntu": PENDING, "macos": gate_of(runs, MACOS_GATE, "not run", macos_workflow)}
    ubuntu = gate_of(runs, UBUNTU_GATE, None, ubuntu_workflow)
    macos = gate_of(runs, MACOS_GATE, "not run", macos_workflow)
    best = newest(runs, ubuntu_workflow or UBUNTU_GATE)
    if best is not None and best.get("id") is not None:
        # the run has an id: the jobs decide, never the run-level conclusion (a macOS job inside the run moves it). Jobs not read, empty or partial = not final.
        jobs, total = jobs_of(reader, best["id"])
        if not jobs:
            return {"ubuntu": PENDING, "macos": macos if macos_workflow else "not run"}
        ub = job_gate(jobs, "ubuntu")
        partial = (total is not None and len(jobs) < total) or (total is None and best.get("status") != "completed" and shards_missing(jobs))
        ubuntu = PENDING if ub is None or (ub == "pass" and partial) else ub
        if macos_workflow is None:
            mine = [j for j in jobs if j["name"].lower().startswith("macos")]
            if mine and all(j.get("status") == "completed" and j.get("conclusion") == "success" for j in mine):
                macos = "pass"
            elif any(j.get("status") == "completed" and j.get("conclusion") == "failure" for j in mine):
                macos = "fail"
            else:
                macos = "not run"                                    # queued, running, skipped or absent: never blocks
    return {"ubuntu": ubuntu, "macos": macos}


def final(gates):
    """the cut can be written when ubuntu is pass or fail; macOS never blocks it (still running at the end = "not run")"""
    return gates["ubuntu"] in ("pass", "fail")


def settled(gates):
    """both gates final: no reason to read again"""
    return final(gates) and gates["macos"] != PENDING


def wait_gates(reader, tag, poll, wait, sleep, clock, ubuntu_workflow=None, macos_workflow=None, sha=False):
    """read the gates until they are final or `wait` seconds are used up -> (gates, reads). An Ubuntu pass once proved is kept: a later read that fails or is not final never drops it, and then only the macOS side keeps its last value and keeps waiting"""
    end = clock() + wait
    reads = 0
    proven = None
    while True:
        gates = read_gates(reader, tag, ubuntu_workflow, macos_workflow, sha)
        reads += 1
        if proven is not None and gates["ubuntu"] not in ("pass", "fail"):
            gates = {"ubuntu": "pass", "macos": proven["macos"]}
        if gates["ubuntu"] == "pass":
            proven = gates
        if settled(gates) or clock() + poll > end:
            return gates, reads
        sleep(poll)


def take_lock(state):
    """a non-blocking flock on <STATE>/daily_cut.lock (the cron line takes no second lock) -> the open file, or None when another start holds it"""
    os.makedirs(state, exist_ok=True)
    f = open(os.path.join(state, LOCK_NAME), "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def check_cron_line(repo, logs):
    """the second cron line: ten minutes after each start it checks that the slot started (no flock: it takes no lock)"""
    return "10 8,20 * * * python3 %s/tools/cut_run.py --check-slot >> %s/cut.out 2>&1" % (repo, logs)


def cron_line(repo, state, logs):
    """the one cron line: 08:00 and 20:00 UTC = 12:00 and 00:00 Dubai; python3 is explicit so a lost mode bit cannot break it. NO flock in the line: cut_run.py takes <STATE>/daily_cut.lock itself, a second flock on the same file would always find it held"""
    return "0 8,20 * * * python3 %s/tools/cut_run.py --min 1 >> %s/cut.out 2>&1" % (repo, logs)


def slot_of(when):
    """the start slot of a time in Dubai: <date>-00 or <date>-12"""
    w = when.astimezone(DUBAI)
    return "%s-%s" % (w.date().isoformat(), "00" if w.hour < 12 else "12")


SENT = ("sent", "duplicate", "ok")


def alert_result(call):
    """-> sent | duplicate | ok, or 'failed (...) (will retry)' for any other status or an exception"""
    try:
        st = (call() or {}).get("status", "sent")
    except Exception as e:  # noqa: BLE001
        return "failed (%s) (will retry)" % type(e).__name__
    return st if st in SENT else "failed (status %s) (will retry)" % st


def slot_alert_default(why, slot, kind):
    """a slot alert has its own ticket and key (cut-slot-<kind>:<slot>): it never uses the day's one 'did not make a cut' message"""
    return daily_cut.alert_jarvis(why, ticket="cut-slot-" + kind, key="cut-slot-%s:%s" % (kind, slot))


CLAIM_STALE = 600     # seconds: a claim older than this belongs to a sender that died mid-send and is taken over


def claim_send(path):
    """claim the right to send one alert: an atomic create (O_EXCL) of `path`; -> True when this caller won, False when another sender holds a fresh claim"""
    for _ in range(2):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except FileExistsError:
            try:
                if time.time() - os.stat(path).st_mtime < CLAIM_STALE:
                    return False
                os.remove(path)                          # a sender that died mid-send
            except OSError:
                pass
    return False


def settled_res(res):
    """a result after which nothing is left to send: sent, duplicate, ok, or a marker already there"""
    return res in SENT or res.startswith("already sent")


def alert_once_per_slot(state, slot, kind, why, slot_alert=None, call=None):
    """-> the alert result text: one alert per slot and kind (a marker file <STATE>/<kind>.<slot>), a rerun of the same slot sends none. The send is claimed first (<kind>.<slot>.claim, O_EXCL): a start and a check that meet send it once, the other one returns 'being sent'"""
    marker = os.path.join(state, "%s.%s" % (kind, slot))
    if os.path.exists(marker):
        return "already sent for slot " + slot
    claim = marker + ".claim"
    if not claim_send(claim):
        return "being sent by another start or check for slot " + slot
    try:
        if os.path.exists(marker):
            return "already sent for slot " + slot
        res = alert_result(call or (lambda: (slot_alert or slot_alert_default)(why, slot, kind)))
        if res in SENT:
            with open(marker, "w") as f:                 # the marker only after a sent or duplicate result: a failed send is tried again by the next run or check
                f.write(why)
        return res
    finally:
        try:
            os.remove(claim)
        except OSError:
            pass


def slot_of_text(when_iso):
    try:
        return slot_of(datetime.datetime.fromisoformat(when_iso))
    except (TypeError, ValueError):
        return None


def slot_started(state, slot, cut_when):
    return any(os.path.exists(os.path.join(state, "%s.%s" % (k, slot))) for k in ("started", "held", "done")) or slot_of_text(cut_when) == slot


def cause_of(why):
    return "%08x" % zlib.crc32(why.encode())


def not_regular(path, out):
    """one line when a state file is there but is not a regular file (a FIFO, a symlink, a folder); a missing file is silent"""
    if os.path.lexists(path) and (os.path.islink(path) or not os.path.isfile(path)):
        out("NOT CHECKED: %s is not a regular file" % os.path.basename(path))


def retry_pending(state, slot_alert=None, out=print):
    """every failed cut alert still pending (file cutpending.<slot>.<cause>) is sent again, once: its own key per slot and cause; the marker cutfail-<cause>.<slot> is written only after a sent or duplicate result, then the pending file goes"""
    for name in sorted(os.listdir(state)):
        parts = name.split(".")
        if len(parts) != 3 or parts[0] != "cutpending":
            continue
        path = os.path.join(state, name)
        try:
            with _open_regular(path) as f:
                why = f.read()
        except OSError:
            not_regular(path, out)
            continue
        res = alert_once_per_slot(state, parts[1], "held" if parts[2] == "held" else "cutfail-" + parts[2], why, slot_alert)
        out("CUT ALERT retry for slot %s: %s" % (parts[1], res))
        if settled_res(res):
            try:
                os.remove(path)
            except OSError:
                pass


def proc_stat(pid):
    """(state letter, start time in clock ticks) of a process from /proc, or None when it cannot be read"""
    try:
        with open("/proc/%d/stat" % pid) as f:
            rest = f.read().rsplit(")", 1)[1].split()
        return rest[0], int(rest[19])
    except (OSError, IndexError, ValueError):
        return None


def run_id():
    """what started.<slot> holds: the pid and the start time of this process (a pid alone where /proc cannot be read)"""
    st = proc_stat(os.getpid())
    return "%d %d" % (os.getpid(), st[1]) if st else str(os.getpid())


def pid_alive(text):
    """True when `text` (the content of started.<slot>: 'pid start-time', or the pid alone as an earlier run wrote it) is a live run. A pid that is gone, a zombie, or now another process (another start time) is not"""
    parts = (text or "").split()
    try:
        pid = int(parts[0])
        os.kill(pid, 0)
    except PermissionError:
        pass
    except (IndexError, ValueError, OSError):
        return False
    if len(parts) > 1:
        st = proc_stat(pid)
        if st is not None:
            if st[0] in ("Z", "X"):
                return False
            if str(st[1]) != parts[1]:
                return False
    return True


def check_slot(state, now, slot_alert=None, out=print, cut_file=None):
    """a small check a few minutes after each start: the slot has run when <STATE>/done.<slot> (the run finished) or held.<slot> exists, or the cut file's `when` is in the slot; otherwise one alert for the slot. A slot with started.<slot> but no done.<slot> and no cut file `when` in it, while NO run holds the lock, is a killed run: one alert (marker killed.<slot>, a failed send is sent again by every later check). A missed-slot alert whose send failed (file missed-failed.<slot>) is sent again by every later check until a send works. A failed cut alert (cutpending.*) is sent again too -> 0, or 2 for a slot that never started"""
    slot = slot_of(now)
    cut_when = None
    cut_path = cut_file or os.path.join(state, "cut.json")
    try:
        with _open_regular(cut_path) as f:
            cut_when = json.load(f).get("when")
    except (OSError, ValueError, AttributeError):
        not_regular(cut_path, out)
    retry_pending(state, slot_alert, out)
    for name in sorted(os.listdir(state)):                                  # a start without a result whose own process is gone is a killed run, whatever a later run holds
        if not name.startswith("started."):
            continue
        old = name[len("started."):]
        if os.path.exists(os.path.join(state, "done." + old)) or os.path.exists(os.path.join(state, "killed." + old)) or pid_alive(read_line(os.path.join(state, name))):
            continue
        res = alert_once_per_slot(state, old, "killed", "the cut slot %s started but never finished: no end marker of that run, and the process of that run (the pid in started.%s) is gone (a killed run?)" % (old, old), slot_alert)
        out("CUT SLOT %s: STARTED, NEVER FINISHED; alert=%s" % (old, res))
    for name in sorted(os.listdir(state)):                                  # every earlier failed slot is retried on every check until a send works
        if not name.startswith("missed-failed.") or name == "missed-failed." + slot:
            continue
        old = name[len("missed-failed."):]
        failed = os.path.join(state, name)
        if os.path.exists(os.path.join(state, "missed." + old)) or slot_started(state, old, None):
            os.remove(failed)
            continue
        res = alert_once_per_slot(state, old, "missed", "the cut slot %s never started: no run line, no cut file, no held marker" % old, slot_alert)
        out("CUT SLOT %s: NEVER STARTED; alert=%s (sent again)" % (old, res))
        if res in SENT:
            os.remove(failed)
    if slot_started(state, slot, cut_when):
        out("CUT SLOT %s: started" % slot)
        return 0
    pend = os.path.join(state, "missed-failed." + slot)
    with open(pend, "w") as f:                                              # the pending record is written before the send: a check killed in the send leaves it
        f.write("pending")
    res = alert_once_per_slot(state, slot, "missed", "the cut slot %s never started: no run line, no cut file, no held marker" % slot, slot_alert)
    if settled_res(res):
        try:
            os.remove(pend)
        except OSError:
            pass
    else:
        with open(pend, "w") as f:
            f.write(res)
    out("CUT SLOT %s: NEVER STARTED; alert=%s" % (slot, res))
    return 2                                                                # row 2195: a slot that never started is not a clean check


def write_dry_record(state, slot, when, code, kind, alert, texts):
    """ONE record per dry run, atomic (temp file, then rename)"""
    d = os.path.join(state, DRY_DIR)
    os.makedirs(d, exist_ok=True)
    rec = {"slot": slot, "when": when, "exit": code, "state": kind, "alert": alert, "clean": live_gate.is_clean(code, kind, alert, texts)}
    path = os.path.join(d, slot + ".json")
    with open(path + ".tmp", "w") as f:
        json.dump(rec, f, sort_keys=True)
    os.replace(path + ".tmp", path)


def unpublished_cut(path):
    """row 2195: the tag of the cut file when it holds a real cut (a tag, not a skip) that is not published, else None. A file that cannot be read as a json object is NOT a cut here (the skip may replace it)."""
    try:
        with _open_regular(path) as f:
            d = json.load(f)
    except (OSError, ValueError, RecursionError):
        return None
    if isinstance(d, dict) and not d.get("skipped") and isinstance(d.get("tag"), str) and d.get("published") is not True:
        return d["tag"]
    return None


def write_cut(path, cut):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cut, f, sort_keys=True)
    os.replace(tmp, path)


def main(argv=None, run=None, reader=None, alert=None, now=None, out=print, sleep=None, clock=None, slot_alert=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=int, default=1)
    ap.add_argument("--state", default=daily_cut.STATE, help="the state folder (cut.apply, cut.version, cut.json); daily_cut keeps its own files in the same folder")
    ap.add_argument("--out", help="the cut file (default <STATE>/cut.json)")
    ap.add_argument("--ubuntu-workflow")
    ap.add_argument("--macos-workflow")
    ap.add_argument("--poll", type=int, default=POLL, help="seconds between two reads of the gates")
    ap.add_argument("--wait", type=int, default=WAIT, help="seconds to wait for the gates to be final")
    ap.add_argument("--print-cron", action="store_true", help="print the cron line and exit")
    ap.add_argument("--print-check-cron", action="store_true", help="print the slot-check cron line and exit")
    ap.add_argument("--check-slot", action="store_true", help="check that this slot started; one alert for the slot if not")
    ap.add_argument("--repo", default=os.path.abspath(os.path.join(HERE, "..")))
    ap.add_argument("--logs", help="the log folder of the cron line (default the state folder)")
    a = ap.parse_args(argv)
    if a.print_cron:
        out(cron_line(a.repo, a.state, a.logs or a.state))
        return 0
    if a.print_check_cron:
        out(check_cron_line(a.repo, a.logs or a.state))
        return 0
    if a.check_slot:
        return check_slot(a.state, now or datetime.datetime.now(DUBAI), slot_alert, out, a.out)
    try:
        apply = apply_flag(a.state)                                          # read once: the gate and the command use this one answer
        ver = version_of(a.state)                                            # a bad cut.version stops the run before the lock, the marker and the cut
    except BadControl as e:
        out(str(e))
        return 2
    if apply:
        kept = live_gate.count_clean(os.path.join(a.state, DRY_DIR), (now or datetime.datetime.now(DUBAI)).timestamp(), need=live_gate.CUT_NEED)
        if kept < live_gate.CUT_NEED:
            out("NOT CHECKED: cut live refused, %d of 1 clean dry run kept" % kept)
            return 2
    lock = take_lock(a.state)
    slot = slot_of(now or datetime.datetime.now(DUBAI))
    if lock is None:
        retry_pending(a.state, slot_alert, out)
        if not apply:                                                       # row 2299: a dry run sends no alert and writes no marker, held or not
            out("CUT RUN held: another cut start holds %s; nothing read, nothing written; alert=none (dry run)" % os.path.join(a.state, LOCK_NAME))
            return 0
        why_held = "a second start found the cut lock %s held (a cut is running; this is not a failed cut)" % os.path.join(a.state, LOCK_NAME)
        pend = os.path.join(a.state, "cutpending.%s.held" % slot)
        with open(pend, "w") as f:                                          # written before the send, kept until a send works: every later start and check sends it again
            f.write(why_held)
        res = alert_once_per_slot(a.state, slot, "held", why_held, slot_alert)
        if settled_res(res):
            try:
                os.remove(pend)
            except OSError:
                pass
        out("CUT RUN held: another cut start holds %s; nothing read, nothing written; alert=%s" % (os.path.join(a.state, LOCK_NAME), res))
        return 0
    for old in ("done.", "killed."):                                        # a rerun of a slot is a new run: the old run's end marker must not hide it
        try:
            os.remove(os.path.join(a.state, old + slot))
        except OSError:
            pass
    with open(os.path.join(a.state, "started." + slot), "w") as f:
        f.write(run_id())                                                   # the pid and start time of this run: the check asks whether that process is still this run
    retry_pending(a.state, slot_alert, out)
    cmd = command(a.state, a.min, apply=apply, version=ver)
    code, text_out = (run or run_cut)(cmd)
    text = cut_text(text_out)
    why = None
    state = "not_checked"
    if code != 0:
        why = "daily_cut exited %s" % code
    elif text is None:
        why = "daily_cut printed no DAILY CUT line"
    elif any(w in text for w in BAD):
        why = text[:300]
    elif any(w in ln for ln in text_out.splitlines() for w in BAD):         # row 2195: a bad word on ANY line of the output is no cut, not only on the DAILY CUT line
        why = "daily_cut printed a refusal word on a line other than the DAILY CUT line: " + next(ln for ln in text_out.splitlines() if any(w in ln for w in BAD))[:300]
    else:
        got = release_cut_tick.cut_of_dry_run(text, {})
        state = got["state"]
        if state == "not_checked":
            why = "the cut text could not be read: " + text[:300]
    cut_file = a.out or os.path.join(a.state, "cut.json")
    wrote = False
    code2 = None
    would = None
    macos_note = None
    if state == "cut" and why is None:
        apply_ = "--apply" in cmd
        reads = 1
        if apply_:
            gates, reads = wait_gates(reader or daily_cut.DumeReader(), got["cut"]["tag"], a.poll, a.wait, sleep or time.sleep, clock or time.monotonic,
                                      a.ubuntu_workflow, a.macos_workflow, sha_of(text))
        else:
            gates = read_gates(reader or daily_cut.DumeReader(), got["cut"]["tag"], a.ubuntu_workflow, a.macos_workflow, sha_of(text))
        if apply_ and not final(gates):
            why = "NOT DONE: the gates are not final after %s reads and %s seconds (ubuntu=%s, macos=%s): NOT CHECKED, no cut file" % (reads, a.wait, gates["ubuntu"], gates["macos"])
            if gates["ubuntu"] == PENDING:
                why += "; NOT CHECKED: the Ubuntu jobs of the Tests run could not be read as final through run.jobs (read failed, no job named ubuntu, or one still going), or no run of the cut commit was read"
            state, code2 = "not_checked", 2
        else:
            if gates["macos"] == PENDING:
                gates["macos"] = "not run"
                macos_note = "macos still queued or running when the wait ended: recorded not run"
            gates = {k: (None if v == PENDING else v) for k, v in gates.items()}
            when = (now or datetime.datetime.now(DUBAI)).astimezone(DUBAI).isoformat(timespec="seconds")
            cut = dict(got["cut"], ubuntu=gates["ubuntu"], macos=gates["macos"], published=False, actor=ACTOR, when=when)
            if apply_:
                os.makedirs(os.path.dirname(os.path.abspath(cut_file)), exist_ok=True)
                write_cut(cut_file, cut)
                wrote = True
            else:
                would = json.dumps(cut, sort_keys=True)
    if state == "skip" and why is None:
        when = (now or datetime.datetime.now(DUBAI)).astimezone(DUBAI).isoformat(timespec="seconds")
        skip = {"skipped": True, "published": False, "actor": ACTOR, "when": when}
        kept = unpublished_cut(cut_file)
        if "--apply" in cmd and kept:
            macos_note = "the skip is not written: %s holds an unpublished cut (%s), kept" % (cut_file, kept)
        elif "--apply" in cmd:
            os.makedirs(os.path.dirname(os.path.abspath(cut_file)), exist_ok=True)
            write_cut(cut_file, skip)
            wrote = True
        else:
            would = json.dumps(skip, sort_keys=True)
    alerted = "no"
    if why is not None and not apply:                                       # row 2299: a dry run (no cut.apply) sends no alert and writes no cutpending or cutfail marker
        alerted = "none (dry run)"
    elif why is not None:
        reason = "the daily cut did not make a cut: " + why
        cause = cause_of(reason)
        pend = os.path.join(a.state, "cutpending.%s.%s" % (slot, cause))
        with open(pend, "w") as f:                                          # kept until a send works: the next start or check sends it again
            f.write(reason)
        alerted = alert_once_per_slot(a.state, slot, "cutfail-" + cause, reason, call=(lambda: alert(reason)) if alert else None)   # the default sender is the slot sender: the same ticket and key as the retry, so a repeat after a kill is a duplicate
        if settled_res(alerted):
            try:
                os.remove(pend)
            except OSError:
                pass
    out("CUT RUN %s: %s; state=%s; cut_file=%s; alert=%s%s" % ("apply" if "--apply" in cmd else "dry", " ".join(cmd[2:]), state,
                                                              cut_file if wrote else "none", alerted, "; " + why if why else "") + ("; " + macos_note if macos_note else ""))
    if would:
        out("WOULD WRITE %s (dry run, nothing written): %s" % (cut_file, would))
    if text:
        out(text)
    result = code2 or (1 if why is not None else 0)
    if "--apply" not in cmd:
        write_dry_record(a.state, slot, (now or datetime.datetime.now(DUBAI)).astimezone(DUBAI).isoformat(timespec="seconds"), result, state, alerted if isinstance(alerted, str) else str(alerted), (text_out, text or ""))
    with open(os.path.join(a.state, "done." + slot), "w") as f:              # the run reached its end: a start without this file is a killed run
        f.write("done")
    return result


if __name__ == "__main__":
    import os  # noqa: E402
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("cut_run", main, os.environ.get("BIFROST_HEARTBEATS")))
