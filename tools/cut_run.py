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
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(HERE, "..", "engine")
sys.path.insert(0, ENGINE)
sys.path.insert(0, os.path.join(ENGINE, "tower"))
from bifrost import release_cut_tick  # noqa: E402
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
BAD = ("NOT CHECKED", "NO GREEN COMMIT", "NOT DONE", "REPORT ONLY")


def read_line(path):
    """first non-empty line of a small control file, or None when the file is absent or empty"""
    try:
        with open(path) as f:
            for ln in f:
                if ln.strip():
                    return ln.strip()
    except OSError:
        pass
    return None


def command(state, minimum, python=None):
    """the argv of the cut: --apply only with <STATE>/cut.apply, --version only with <STATE>/cut.version"""
    argv = [python or sys.executable, DAILY_CUT]
    if os.path.exists(os.path.join(state, "cut.apply")):
        argv.append("--apply")
    argv += ["--min", str(minimum)]
    ver = read_line(os.path.join(state, "cut.version"))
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


def newest(runs, workflow):
    """the newest run whose name is exactly `workflow`, or None"""
    best = None
    for r in runs if isinstance(runs, list) else ():
        if isinstance(r, dict) and r.get("name") == workflow and (best is None or (r.get("created_at") or "") >= (best.get("created_at") or "")):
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
        if best is None or (r.get("created_at") or "") >= (best.get("created_at") or ""):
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


def shards_missing(jobs):
    """True when the ubuntu jobs name shards 'i/N' and, in ANY matrix group (the job name with the 'i/N' part removed, same N), not every shard 1..N is listed (a run still going, no total_count in the reply: how GitHub lists part of a matrix is NOT CHECKED)"""
    groups = {}
    for j in jobs:
        if j["name"].lower().startswith("ubuntu"):
            m = re.search(r"(\d+)/(\d+)", j["name"])
            if m:
                key = (j["name"][:m.start()] + "#" + j["name"][m.end():], int(m.group(2)))
                groups.setdefault(key, set()).add(int(m.group(1)))
    return any(i not in seen for (_, n), seen in groups.items() for i in range(1, n + 1))


def read_gates(reader, tag, ubuntu_workflow=None, macos_workflow=None):
    """-> {ubuntu, macos}: the runs of branch release-<tag> through the Dum-E READ op run.list. A read that fails is ubuntu None (NOT CHECKED) and macos "not run". A run not completed is PENDING."""
    try:
        d = reader.read("run.list", "", {"branch": "release-" + tag, "per_page": 100})
    except Exception:  # noqa: BLE001  (a gate that cannot be read is never a pass)
        return {"ubuntu": None, "macos": "not run"}
    runs = d.get("runs") if isinstance(d, dict) else None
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


def wait_gates(reader, tag, poll, wait, sleep, clock, ubuntu_workflow=None, macos_workflow=None):
    """read the gates until they are final or `wait` seconds are used up -> (gates, reads)"""
    end = clock() + wait
    reads = 0
    while True:
        gates = read_gates(reader, tag, ubuntu_workflow, macos_workflow)
        reads += 1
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


def alert_once_per_slot(state, slot, kind, why, slot_alert=None):
    """-> the alert result text: one alert per slot and kind (a marker file <STATE>/<kind>.<slot>), a rerun of the same slot sends none"""
    marker = os.path.join(state, "%s.%s" % (kind, slot))
    if os.path.exists(marker):
        return "already sent for slot " + slot
    res = alert_result(lambda: (slot_alert or slot_alert_default)(why, slot, kind))
    if res in SENT:
        with open(marker, "w") as f:                     # the marker only after a sent or duplicate result: a failed send is tried again by the next run or check
            f.write(why)
    return res


def slot_of_text(when_iso):
    try:
        return slot_of(datetime.datetime.fromisoformat(when_iso))
    except (TypeError, ValueError):
        return None


def slot_started(state, slot, cut_when):
    return any(os.path.exists(os.path.join(state, "%s.%s" % (k, slot))) for k in ("started", "held")) or slot_of_text(cut_when) == slot


def check_slot(state, now, slot_alert=None, out=print):
    """a small check a few minutes after each start: the slot has run when <STATE>/started.<slot> or held.<slot> exists, or the cut file's `when` is in the slot; otherwise one alert for the slot. A missed-slot alert whose send failed (file missed-failed.<slot>) is sent again by every later check until a send works -> 0"""
    slot = slot_of(now)
        cut_when = None
    try:
        with open(os.path.join(state, "cut.json")) as f:
            cut_when = json.load(f).get("when")
    except (OSError, ValueError, AttributeError):
        pass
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
    res = alert_once_per_slot(state, slot, "missed", "the cut slot %s never started: no run line, no cut file, no held marker" % slot, slot_alert)
    if res not in SENT and not res.startswith("already sent"):
        with open(os.path.join(state, "missed-failed." + slot), "w") as f:
            f.write(res)
    out("CUT SLOT %s: NEVER STARTED; alert=%s" % (slot, res))
    return 0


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
        return check_slot(a.state, now or datetime.datetime.now(DUBAI), slot_alert, out)
    lock = take_lock(a.state)
    slot = slot_of(now or datetime.datetime.now(DUBAI))
    if lock is None:
        res = alert_once_per_slot(a.state, slot, "held", "a second start found the cut lock %s held (a cut is running; this is not a failed cut)" % os.path.join(a.state, LOCK_NAME), slot_alert)
        out("CUT RUN held: another cut start holds %s; nothing read, nothing written; alert=%s" % (os.path.join(a.state, LOCK_NAME), res))
        return 0
    with open(os.path.join(a.state, "started." + slot), "w") as f:
        f.write("started")
    cmd = command(a.state, a.min)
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
                                      a.ubuntu_workflow, a.macos_workflow)
        else:
            gates = read_gates(reader or daily_cut.DumeReader(), got["cut"]["tag"], a.ubuntu_workflow, a.macos_workflow)
        if apply_ and not final(gates):
            why = "NOT DONE: the gates are not final after %s reads and %s seconds (ubuntu=%s, macos=%s): NOT CHECKED, no cut file" % (reads, a.wait, gates["ubuntu"], gates["macos"])
            if gates["ubuntu"] == PENDING:
                why += "; NOT CHECKED: the Ubuntu jobs of the Tests run could not be read as final through run.jobs (read failed, no job named ubuntu, or one still going)"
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
        if "--apply" in cmd:
            os.makedirs(os.path.dirname(os.path.abspath(cut_file)), exist_ok=True)
            write_cut(cut_file, skip)
            wrote = True
        else:
            would = json.dumps(skip, sort_keys=True)
    alerted = "no"
    if why is not None:
        alerted = alert_result(lambda: (alert or daily_cut.alert_jarvis)("the daily cut did not make a cut: " + why))
    out("CUT RUN %s: %s; state=%s; cut_file=%s; alert=%s%s" % ("apply" if "--apply" in cmd else "dry", " ".join(cmd[2:]), state,
                                                              cut_file if wrote else "none", alerted, "; " + why if why else "") + ("; " + macos_note if macos_note else ""))
    if would:
        out("WOULD WRITE %s (dry run, nothing written): %s" % (cut_file, would))
    if text:
        out(text)
    return code2 or (1 if why is not None else 0)


if __name__ == "__main__":
    sys.exit(main())
