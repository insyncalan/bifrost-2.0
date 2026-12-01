#!/usr/bin/env python3
"""Row 1890 piece A: the cut runner. ONE run of the release cut, started by cron at 00:00 and 12:00 Dubai (08:00 and 20:00 UTC). The start time is the only thing the schedule fixes; the run takes as long as it takes.

    python3 tools/cut_run.py [--min 1] [--state DIR] [--out FILE]

It runs engine/tower/daily_cut.py with --min 1 (the install doc names the flock cron line). WITHOUT the file <STATE>/cut.apply it runs WITHOUT --apply (dry); with it, --apply (the cut itself creates the branch and the tag, the runner adds no write).
With the file <STATE>/cut.version (one line X.Y.Z) it passes --version X.Y.Z; without it daily_cut decides. The runner never publishes, signs or tags, and never calls GitHub directly: the cut goes through daily_cut.py, the gate runs are read with the Dum-E READ op run.list.
The printed cut text becomes the --cut file of tools/release_tick.py (default <STATE>/cut.json): {tag, ubuntu, macos, published, actor, when}. ubuntu and macos come from the runs of branch release-v<ver> (a workflow whose name holds "ubuntu" or "macos", the newest run of each; override with --ubuntu-workflow / --macos-workflow):
ubuntu is "pass", "fail" or None (not read = NOT CHECKED); macos is "pass", "fail" or "not run". A text with NOT CHECKED, NO GREEN COMMIT, NOT DONE or REPORT ONLY, a failed run or a missing DAILY CUT line writes NO cut file (an older file is left as it is), and one message a day goes out through daily_cut.alert_jarvis.
A cut with no user-visible item is a skip: no file, no alert. The last printed lines: one CUT RUN line (what was run, the state, the file), then the text of the cut. Exit 0 the run went through (also a skip), 1 a cut was not made or not read (alerted)."""
import argparse
import datetime
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(HERE, "..", "engine")
sys.path.insert(0, ENGINE)
sys.path.insert(0, os.path.join(ENGINE, "tower"))
from bifrost import release_cut_tick  # noqa: E402
import daily_cut  # noqa: E402

DAILY_CUT = os.path.join(ENGINE, "tower", "daily_cut.py")
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
ACTOR = "cut-run"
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


def gate_of(runs, key, fallback, workflow=None):
    """newest run of a workflow (name equal to `workflow`, else name holding `key`) -> pass | fail | fallback (not read or not finished)"""
    best = None
    for r in runs if isinstance(runs, list) else ():
        n = r.get("name") if isinstance(r, dict) else None
        if not isinstance(n, str) or not (n == workflow if workflow else key in n.lower()):
            continue
        if best is None or (r.get("created_at") or "") >= (best.get("created_at") or ""):
            best = r
    if best is None or best.get("status") != "completed":
        return fallback
    return "pass" if best.get("conclusion") == "success" else "fail"


def read_gates(reader, tag, ubuntu_workflow=None, macos_workflow=None):
    """-> {ubuntu, macos}: the runs of branch release-<tag> through the Dum-E READ op run.list. A read that fails is ubuntu None (NOT CHECKED) and macos "not run"."""
    try:
        d = reader.read("run.list", "", {"branch": "release-" + tag, "per_page": 100})
    except Exception:  # noqa: BLE001  (a gate that cannot be read is never a pass)
        return {"ubuntu": None, "macos": "not run"}
    runs = d.get("runs") if isinstance(d, dict) else None
    return {"ubuntu": gate_of(runs, "ubuntu", None, ubuntu_workflow), "macos": gate_of(runs, "macos", "not run", macos_workflow)}


def write_cut(path, cut):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cut, f, sort_keys=True)
    os.replace(tmp, path)


def main(argv=None, run=None, reader=None, alert=None, now=None, out=print):
    ap = argparse.ArgumentParser()
    ap.add_argument("--min", type=int, default=1)
    ap.add_argument("--state", default=daily_cut.STATE, help="the state folder (cut.apply, cut.version, cut.json); daily_cut keeps its own files in the same folder")
    ap.add_argument("--out", help="the cut file (default <STATE>/cut.json)")
    ap.add_argument("--ubuntu-workflow")
    ap.add_argument("--macos-workflow")
    a = ap.parse_args(argv)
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
    if state == "cut" and why is None:
        gates = read_gates(reader or daily_cut.DumeReader(), got["cut"]["tag"], a.ubuntu_workflow, a.macos_workflow)
        when = (now or datetime.datetime.now(DUBAI)).astimezone(DUBAI).isoformat(timespec="seconds")
        cut = dict(got["cut"], ubuntu=gates["ubuntu"], macos=gates["macos"], published=False, actor=ACTOR, when=when)
        os.makedirs(os.path.dirname(os.path.abspath(cut_file)), exist_ok=True)
        write_cut(cut_file, cut)
        wrote = True
    alerted = "no"
    if why is not None:
        try:
            alerted = (alert or daily_cut.alert_jarvis)("the daily cut did not make a cut: " + why).get("status", "sent")
        except Exception as e:  # noqa: BLE001
            alerted = "failed (%s)" % type(e).__name__
    out("CUT RUN %s: %s; state=%s; cut_file=%s; alert=%s%s" % ("apply" if "--apply" in cmd else "dry", " ".join(cmd[2:]), state if why is None else "not_checked",
                                                              cut_file if wrote else "none", alerted, "; " + why if why else ""))
    if text:
        out(text)
    return 1 if why is not None else 0


if __name__ == "__main__":
    sys.exit(main())
