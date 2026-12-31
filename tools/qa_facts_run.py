#!/usr/bin/env python3
"""qa_facts_run (row 2223, plan row N5a): the one pass that runs tools/qa_facts_make.py, then tools/qa_scope.py, then tools/qa_tick.py, under one lock and one run log, built like qa_tick_run. It decides nothing itself.

    python3 tools/qa_facts_run.py --state-dir DIR --bodies FILE --repo DIR [--clark-repo DIR] [--runs DIR] [--base-file FILE] [--gh-facts DIR] [--apply] [--python PATH] [--checkout DIR] [--timeout SECONDS]

Steps (the working folder of each is the checkout; paths are made absolute first):
    1 qa_facts_make  --bodies FILE --repo DIR --runs RUNS --out DIR/qa-facts.json [--base-file F]      (--apply adds: --write)     never --run: starting qa_run.sh stays behind the live file a person makes
    2 qa_scope       --facts DIR/qa-facts.json                                                         (--apply adds: --write)
    3 qa_tick        --kv --facts DIR/qa-facts.json [--gh-facts DIR]                                                (--apply adds: --apply --state DIR/qa-tick-state.json; the verdict write is qa_tick's guarded qa_record write)
A step 1 or 2 that exits anything but 0 stops the pass, except exit 2 after its write whose only NOT CHECKED lines each name one ticket (that ticket is left out, the others go on; P0 22-12): the later steps do not run on its output and the run line says which step stopped. qa_tick's exit 0, 1 or 2 is passed on.
Dry is the default: no step gets --write or --apply, no folder is made, nothing but the run log and the lock file is written. A dry pass with no facts file yet runs step 1 only (dry writes none, so steps 2 and 3 have nothing to read; the line says so).
Order: (1) stop file DIR/qa_facts_run.stop present (any content, even a symlink): one line, mode 'stopped', exit 0, nothing run; (2) a lock, run log, facts file or state file that is a link, a folder or a FIFO: REFUSED, exit 2, nothing run;
(3) --apply: 3 clean dry runs at the end of DIR/qa_facts_run-runs.jsonl (clean = mode dry and rc 0; trailing apply lines with rc 0 are set aside first), else REFUSED, exit 2; (4) the QA run folder RUNS (default DEFAULT_RUNS): a link or a file is REFUSED
(exit 2); a missing one is made with mode 0700 in --apply only, never in dry; (5) the non-blocking lock DIR/qa_facts_run.lock (held: one line, exit 0); (6) the steps; (7) the tools' own REFUSED and NOT CHECKED lines, then
    qa-facts-run <ts Dubai> mode=<dry|apply> exit=<rc> stopped=<step|->
and one json line {ts, job, mode, rc} in the run log. A crash, a timeout or any other exit code of a step is "NOT CHECKED: <step> did not run (<reason>)", never a traceback.
The wrapper writes no heartbeat and installs no cron: the crons, the folder on the tower and the switch files are installed by hand after 3 clean dry runs.
LIMIT: not run against the live KV, the QA Server box, GitHub or the tower crontab (NOT CHECKED); the run folder path is an argument, the tower path is named by the person who installs it."""
import argparse
import re
import datetime
import fcntl
import os
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import exit_tick_run  # noqa: E402
import qa_facts_make  # noqa: E402
from exit_tick import safe_line  # noqa: E402
from exit_tick_run import append_log, clean_dry_runs, open_regular, ticket_only_checked  # noqa: E402
DUBAI = exit_tick_run.DUBAI
JOB = "qa_facts_run"
DEFAULT_RUNS = qa_facts_make.DEFAULT_RUNS      # the one named constant of the QA run folder (the tower path is named by the person who installs it: pass --runs)
STEPS = ("qa_facts_make", "qa_scope", "qa_tick")
OK_CODES = (0, 1, 2)
DEFAULT_TIMEOUT = 540


def default_runner(checkout, timeout):
    def run(cmd):
        p = subprocess.run(cmd, cwd=checkout, capture_output=True, timeout=timeout)
        return p.returncode, (p.stdout or b"").decode("utf-8", "replace")
    return run


WROTE = {"qa_facts_make": ("wrote ", "would write "), "qa_scope": ("added scope to ", "would add scope to ")}


def _ticket_only(step, text):
    """P0 (Wanda WO-M74491): True when a step that exited 2 DID its write for at least one ticket and its only NOT CHECKED lines name one ticket each. qa_facts_make and qa_scope leave such a ticket out and write the others, so the batch goes on; a step
    that wrote nothing, a REFUSED, a NOT CHECKED that is not about one ticket (the KV, the file) or no write line at all still stops the pass."""
    lines = (text or "").splitlines()
    if any(ln.startswith("REFUSED:") for ln in lines):
        return False
    pre = WROTE.get(step, ("\0",))
    if not any(m and int(m.group(1)) > 0 for m in (re.match(r"(?:%s)(\d+) " % "|".join(map(re.escape, pre)), ln) for ln in lines)):
        return False      # nothing was written for any ticket (every ticket NOT CHECKED): there is nothing to go on with, the pass stops as before
    return all(ln.startswith("NOT CHECKED: ticket ") for ln in lines if ln.startswith("NOT CHECKED:"))


def build_command(step, python, apply, sd, a):
    tool = os.path.join(a.checkout, "tools", step + ".py")
    facts = os.path.join(sd, "qa-facts.json")
    if step == "qa_facts_make":
        cmd = [python, tool, "--bodies", a.bodies, "--repo", a.repo, "--runs", a.runs, "--out", facts, "--now", str(int(time.time()))]      # the clock: the 24 h verdict age rule applies; without it qa_facts_make makes no entry
        if a.base_file:
            cmd += ["--base-file", a.base_file]
        if a.clark_repo:
            cmd += ["--clark-repo", a.clark_repo]
    elif step == "qa_scope":
        cmd = [python, tool, "--facts", facts]
    else:
        cmd = [python, tool, "--kv", "--facts", facts] + (["--gh-facts", a.gh_facts] if a.gh_facts else [])
        if apply:
            return cmd + ["--apply", "--state", os.path.join(sd, "qa-tick-state.json")]
        return cmd
    return cmd + (["--write"] if apply else [])


def _kind(path):
    """-> None (missing), 'file' (a regular file), 'bad' (a link, a folder, a FIFO, anything else)"""
    try:
        return "file" if stat.S_ISREG(os.lstat(path).st_mode) else "bad"
    except FileNotFoundError:
        return None
    except OSError:
        return "bad"


def ensure_runs(path, apply):
    """-> None when the QA run folder is usable (made with mode 0700 in apply only), else the REFUSED / NOT CHECKED line. A link or a file is refused; dry never creates it."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        if not apply:
            return None
        if not os.path.isdir(os.path.dirname(path) or "."):
            return "REFUSED: the folder of --runs %s does not exist, nothing made" % path
        try:
            os.mkdir(path, 0o700)
            os.chmod(path, 0o700)
        except OSError as e:
            return "NOT CHECKED: the QA run folder %s was not made (%s)" % (path, type(e).__name__)
        return None
    except OSError as e:
        return "NOT CHECKED: the QA run folder %s could not be read (%s)" % (path, type(e).__name__)
    if not stat.S_ISDIR(st.st_mode):
        return "REFUSED: --runs %s is a link or a file, not a folder" % path
    return None


def main(argv=None, runner=None, now=None, out=print):
    """a crash that is not a named case is NOT CHECKED, exit 2, never a traceback"""
    ctx = {}
    raw, out = out, (lambda x: raw(safe_line(x)))
    try:
        return _main(argv, runner, now, out, ctx)
    except Exception as e:      # noqa: BLE001
        try:
            out("NOT CHECKED: %s did not run (%s)" % (JOB, type(e).__name__))
            out("qa-facts-run %s mode=%s exit=2 stopped=-" % (ctx.get("ts", "-"), ctx.get("mode", "dry")))
            if ctx.get("log_p") and not append_log(ctx["log_p"], {"ts": ctx.get("ts", "-"), "job": JOB, "mode": ctx.get("mode", "dry"), "rc": 2}):
                out("NOT CHECKED: run log %s not written" % ctx["log_p"])
        except Exception:      # noqa: BLE001
            pass
        return 2


def _abs(p):
    return os.path.abspath(p) if p else p


def _main(argv, runner, now, out, ctx):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--bodies", required=True)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--runs", default=DEFAULT_RUNS)
    ap.add_argument("--base-file")
    ap.add_argument("--clark-repo", help="passed to qa_facts_make: a clark checkout for the rows of insyncalan/clark")
    ap.add_argument("--gh-facts", help="passed to qa_tick: the folder of tools/gh_facts_collect.py (qa_feed makes need, read and by-eye from it); without it a ticket that needs a read is NOT CHECKED there")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--python", default=sys.executable or "python3")
    ap.add_argument("--checkout", default=os.path.dirname(HERE))
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    for k in ("state_dir", "bodies", "repo", "runs", "base_file", "gh_facts", "checkout", "clark_repo"):
        setattr(a, k, _abs(getattr(a, k)))
    sd = a.state_dir
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 2
    stop, log_p = os.path.join(sd, JOB + ".stop"), os.path.join(sd, JOB + "-runs.jsonl")
    mode = "apply" if a.apply else "dry"
    ts = (now or (lambda: datetime.datetime.now(DUBAI)))().strftime("%Y-%m-%d %H:%M")
    ctx.update(ts=ts, log_p=log_p, mode=mode)

    def log(m, rc, **extra):
        if not append_log(log_p, dict({"ts": ts, "job": JOB, "mode": m, "rc": rc}, **extra)):
            out("NOT CHECKED: run log %s not written" % log_p)
            return False
        return True
    if os.path.lexists(stop):
        out("qa-facts-run stopped: %s is present, nothing run" % stop)
        return 0 if log("stopped", 0) else 2
    facts_p = os.path.join(sd, "qa-facts.json")
    for p in (os.path.join(sd, JOB + ".lock"), log_p, facts_p, os.path.join(sd, "qa-tick-state.json")):
        if _kind(p) == "bad":
            out("REFUSED: %s is a link, a folder or not a regular file, nothing run" % p)
            return 2
    if a.apply and not clean_dry_runs(log_p, skip_applied=True):
        out("REFUSED: --apply needs 3 clean dry runs in a row")
        return 2
    bad = ensure_runs(a.runs, a.apply)
    if bad:
        out(bad)
        return 2
    lock_fd = open_regular(os.path.join(sd, JOB + ".lock"), os.O_RDWR | os.O_CREAT)
    if lock_fd is None:
        out("NOT CHECKED: %s did not run (lock file cannot be opened)" % JOB)
        out("qa-facts-run %s mode=%s exit=2 stopped=-" % (ts, mode))
        log(mode, 2)
        return 2
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("qa-facts-run busy: another run holds the lock, nothing done")
            return 0
        runner = runner or default_runner(a.checkout, a.timeout)
        rc, stopped, said = 0, "-", []
        for i, step in enumerate(STEPS):
            if step != "qa_facts_make" and not a.apply and _kind(facts_p) != "file":
                out("qa-facts-run: %s not run in dry: no facts file yet (dry writes none)" % step)
                continue
            try:
                crc, text = runner(build_command(step, a.python, a.apply, sd, a))
                err = None
            except Exception as e:      # noqa: BLE001  a crash or a timeout is NOT CHECKED, the lock is freed below
                crc, text, err = None, "", type(e).__name__
            if err is None and (type(crc) is not int or crc not in OK_CODES):
                err = "rc %s" % (crc if type(crc) is int and abs(crc) < 10 ** 6 else "?")
            if err:
                out("NOT CHECKED: %s did not run (%s)" % (step, err))
                rc, stopped = 2, step
                break
            for ln in (text or "").splitlines():
                if ln.startswith(("REFUSED:", "NOT CHECKED:")):
                    out(ln)
                if ln.startswith(("REFUSED:", "NOT CHECKED:", "QA tick (")):
                    said.append(ln)
            if step == "qa_tick":
                rc = crc
            elif crc != 0 and not (crc == 2 and _ticket_only(step, text)):
                out("NOT CHECKED: %s exited %d: the later steps do not run on its output" % (step, crc))
                rc, stopped = 2, step
                break
        out("qa-facts-run %s mode=%s exit=%d stopped=%s" % (ts, mode, rc, stopped))
        mark = {"ticket_nc": True} if rc == 2 and stopped == "-" and ticket_only_checked("\n".join(said)) else {}      # the log keeps rc 2; the mark lets the 3-clean-dry gate count a dry (and set aside an apply, row 2424 AP5) whose only NOT CHECKED lines name one ticket each
        if not log(mode, rc, **mark):
            rc = 2
        return rc
    finally:
        os.close(lock_fd)


if __name__ == "__main__":
    sys.exit(main())
