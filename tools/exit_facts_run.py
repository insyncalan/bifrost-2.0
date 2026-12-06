#!/usr/bin/env python3
"""exit_facts_run (defect 2139, part 1): one scheduled run that makes DIR/exit-facts.json, the facts file tools/exit_tick_run.py reads.

    python3 tools/exit_facts_run.py --state-dir DIR --runlog FILE --db FILE --bodies FILE [--gh-facts-dir DIR] [--mirror DIR] [--wo-dir DIR] [--apply]

One run: (1) kill switch DIR/exit-facts.stop present (any content): one line, exit 0, nothing run; (2) lock DIR/exit-facts-run.lock (held: one line, exit 0); (3) tools/gh_facts_collect.py --open --repo insyncalan/bifrost-2.0 --out-dir G [--write]; (4) tools/exit_facts.py --gh-facts G --bodies F --runlog R --db B --out DIR/exit-facts.json [--mirror M] [--write]. G defaults to DIR/gh-facts (made when it is missing and --apply is given).
Dry unless --apply is typed: --apply becomes --write on both calls and nothing else. exit_facts writes ONE file (exit-facts.json); a ticket whose facts, signal or body are missing is left OUT of it with a NOT CHECKED line (exit_facts' own), so the exit tick cannot move it.
A collector call that raises, times out or exits other than 0 or 1 is NOT CHECKED, exit 2, and exit_facts is NOT run (the old file stays). Exit: exit_facts' own code (0 clean, 2 anything NOT CHECKED), else 2 for a failed call. Every line a call prints is printed unchanged.
The READY_FOR_QA run log (--runlog) is NOT made here: it is the Dum-E collector's (docs/design-v2.0.md); this tool only passes the path. exit_facts reads the ledger through --db (sqlite); it has no --kv.
LIMIT: not run against the live KV, Dum-E, mirror or tower crontab (NOT CHECKED)."""
import argparse
import fcntl
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = "insyncalan/bifrost-2.0"
COLLECT_TIMEOUT, FACTS_TIMEOUT = 600, 300


def real_run(argv, timeout, env):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main(argv=None, run=None, out=print, home=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--runlog", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--bodies", required=True)
    ap.add_argument("--gh-facts-dir")
    ap.add_argument("--mirror")
    ap.add_argument("--wo-dir")
    ap.add_argument("--apply", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if not os.path.isdir(a.state_dir):
        out("REFUSED: --state-dir %s is not a folder" % a.state_dir)
        return 1
    if os.path.lexists(os.path.join(a.state_dir, "exit-facts.stop")):
        out("exit facts run: stopped (exit-facts.stop), nothing done")
        return 0
    lock = open(os.path.join(a.state_dir, "exit-facts-run.lock"), "a")
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("exit facts run: another run holds the lock, nothing done")
            return 0
        return _run(a, run or real_run, out, home or os.path.expanduser("~"))
    finally:
        lock.close()


def _call(run, argv, timeout, env, out):
    """-> (exit code, or None when the call raised or timed out; reason)"""
    try:
        rc, text = run(argv, timeout, env)
    except subprocess.TimeoutExpired:
        return None, "timeout after %d s" % timeout
    except Exception as e:      # noqa: BLE001
        return None, type(e).__name__
    if text:
        out(text.rstrip("\n"))
    return rc, "exit %s" % rc


def _run(a, run, out, home):
    wo = a.wo_dir or os.path.join(home, "wo")
    env = dict(os.environ)
    env["BIFROST_WO"] = wo
    env["PATH"] = wo + os.pathsep + env.get("PATH", "")
    gh_dir = a.gh_facts_dir or os.path.join(a.state_dir, "gh-facts")
    w = ["--write"] if a.apply else []
    if a.apply:
        os.makedirs(gh_dir, exist_ok=True)
    c, why = _call(run, [sys.executable, os.path.join(HERE, "gh_facts_collect.py"), "--open", "--repo", REPO, "--out-dir", gh_dir] + w, COLLECT_TIMEOUT, env, out)
    if c not in (0, 1):
        out("NOT CHECKED: exit facts run: collector did not finish: %s; exit_facts not run, the old file stays" % why)
        return 2
    cmd = [sys.executable, os.path.join(HERE, "exit_facts.py"), "--gh-facts", gh_dir, "--bodies", a.bodies, "--runlog", a.runlog, "--db", a.db,
           "--out", os.path.join(a.state_dir, "exit-facts.json")] + (["--mirror", a.mirror] if a.mirror else []) + w
    c, why = _call(run, cmd, FACTS_TIMEOUT, env, out)
    if c is None:
        out("NOT CHECKED: exit facts run: exit_facts did not finish: %s" % why)
        return 2
    return c if c in (0, 2) else 2


if __name__ == "__main__":
    sys.exit(main())
