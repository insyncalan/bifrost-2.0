#!/usr/bin/env python3
"""live_gates_run (row 1908): one scheduled run of the facts collector and the live gates writer.

    python3 tools/live_gates_run.py --state-dir DIR [--wo-dir DIR] [--out-dir DIR] [--apply]
    python3 tools/live_gates_run.py --print-cron --state-dir DIR [--python PATH] [--checkout DIR] [--logs-dir DIR]

One run: (1) lock DIR/live-gates-run.lock (a held lock = one line, exit 0, nothing done); (2) tools/gh_facts_collect.py --open (with --write only when --apply is typed: a dry run writes no facts file, row 2179) for the repo 'code' and then for 'insyncalan/bifrost-2.0' (a call that exits 2, raises or times out never stops the next one); (3) tools/live_gates_write.py --kv --facts FILE once for each facts file of THIS run (read_at not before the run start cut to whole seconds) whose every value has pr_state 'open'; an older or not open file is not given to the writer; a file that cannot be read or judged, a read_at in the future, mixed values, two files for one ticket and a missing --state-dir are NOT CHECKED (exit 2).
Dry unless --apply is typed: --apply is passed to every writer call, nothing else is (no --by). Each call gets BIFROST_WO = --wo-dir (default ~/wo) in its environment and that folder first on PATH, so dume is found; timeout 600 s for a collector call and 120 s for a writer call.
Exit 2 = a collector or writer call exited 2, raised or timed out; else 1 = a writer call exited 1; else 0 (a collector exit 1 alone gives 0). Every line a call prints is printed unchanged.
--print-cron only PRINTS two lines (a comment with the one-time mkdir and the crontab line at minutes 5,20,35,50); it installs and writes nothing, and the line never carries --apply.
LIMIT: not run against the live KV or GitHub (NOT CHECKED here)."""
import argparse
import datetime
import fcntl
import json
import os
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
REPOS = ("code", "insyncalan/bifrost-2.0")
COLLECT_TIMEOUT, WRITE_TIMEOUT = 600, 120
CRON_MINUTES = "5,20,35,50"     # 10 minutes before each feed minute 0, 15, 30, 45: a record is 600 s old, 1500 s after one missed run


def real_run(argv, timeout, env):
    """-> (exit code, printed text of stdout and stderr); raises subprocess.TimeoutExpired or OSError."""
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _epoch(text):
    try:
        return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


FUTURE_SLACK_S = 300      # row 2179: a read_at more than this many seconds after now cannot be a read of this run


def _judge_file(p, start, now):
    """-> ('give', None) a file to give the writer, ('skip', None) nothing to do, or ('nc', why). EVERY value of the file is judged (row 2179): a file whose values are not all open and of this run is given whole only when all are; mixed = NOT CHECKED."""
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError, RecursionError, MemoryError) as e:
        return "nc", "%s: %s" % (type(e).__name__, str(e)[:80])
    if not isinstance(d, dict) or not d:
        return "nc", "not a non-empty object {ticket: facts}"
    verdicts = []
    for k, facts in d.items():
        try:
            at = _epoch(facts["read_at"])
            state = facts["pr_state"]
        except (KeyError, TypeError, AttributeError, IndexError):
            return "nc", "value %s has no readable read_at and pr_state" % k
        if at is None:
            return "nc", "value %s: read_at is not readable" % k
        if at > now + FUTURE_SLACK_S:
            return "nc", "value %s: read_at is in the future" % k
        verdicts.append(at >= start and state == "open")
    if all(verdicts):
        return "give", [str(k) for k in d]
    if any(verdicts):
        return "nc", "values differ (some open and of this run, some not): the file cannot be split"
    return "skip", None


def open_files_of_run(out_dir, start, now=None):
    """-> (sorted paths of the facts files in out_dir whose every value has read_at >= start and pr_state 'open', [NOT CHECKED lines]). A file that cannot be read or judged, two files for one ticket, are NOT CHECKED (row 2179)."""
    now = start if now is None else now
    found, bad, tickets = [], [], {}
    try:
        names = sorted(os.listdir(out_dir))
    except OSError:
        return found, bad
    for n in names:
        p = os.path.join(out_dir, n)
        if not n.endswith(".json") or not os.path.isfile(p):
            continue
        v, why = _judge_file(p, start, now)
        if v == "give":
            tickets[p] = why
        if v == "nc":
            bad.append("NOT CHECKED: live gates run: facts file %s: %s" % (p, why))
        elif v == "give":
            found.append(p)
    by_ticket = {}
    for p in found:
        for k in tickets[p]:
            by_ticket.setdefault(k, []).append(p)
    dup = {p for ps in by_ticket.values() if len(ps) > 1 for p in ps}
    for t, ps in sorted(by_ticket.items()):
        if len(ps) > 1:
            bad.append("NOT CHECKED: live gates run: ticket %s is in %d facts files (%s), none is written" % (t, len(ps), ", ".join(ps)))
    return [p for p in found if p not in dup], bad


def cron_lines(a, home):
    state = a.state_dir
    logs = a.logs_dir or os.path.join(state, "logs")
    tool = os.path.join(a.checkout or CHECKOUT, "tools", "live_gates_run.py")
    lock = os.path.join(state, "live-gates-run.cron.lock")
    cmd = "%s %s --state-dir %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(state))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "%s * * * * flock -n %s timeout -k 10 1500 %s >> %s 2>&1 || echo \"NOT CHECKED: live-gates-run did not run or did not finish (lock held, timeout or error)\" >> %s" % (CRON_MINUTES, shlex.quote(lock), cmd, shlex.quote(os.path.join(logs, "live-gates-run.out")), shlex.quote(os.path.join(logs, "live-gates-run.out")))]


def main(argv=None, run=None, clock=None, out=print, home=None):
    home = home or os.path.expanduser("~")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)      # row 2036: --a and --app must not turn on --apply
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--wo-dir")
    ap.add_argument("--out-dir")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0      # row 2036: a usage error is exit 2 (argparse's own code), nothing is run
    if a.print_cron:
        for ln in cron_lines(a, home):
            out(ln)
        return 0
    run = run or real_run
    start = int((clock or time.time)())
    wo = a.wo_dir or os.path.join(home, "wo")
    out_dir = a.out_dir or os.path.join(home, "wo", "state", "gh-facts")
    if not os.path.isdir(a.state_dir):
        out("NOT CHECKED: --state-dir %s is not a folder" % a.state_dir)
        return 2
    lock = open(os.path.join(a.state_dir, "live-gates-run.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        out("live gates run: another run holds the lock, nothing done")
        lock.close()
        return 0
    try:
        return _run(a, run, start, wo, out_dir, out, clock)
    finally:
        lock.close()


def _text(x):
    if isinstance(x, bytes):
        return x.decode("utf-8", "replace")
    return x if isinstance(x, str) else ""


def _call(run, argv, timeout, env, out):
    """-> (exit code or None when it raised or timed out, reason text)."""
    try:
        rc, text = run(argv, timeout, env)
    except subprocess.TimeoutExpired as e:
        text = _text(e.stdout if e.stdout is not None else e.output) + _text(e.stderr)      # row 2036: what the call printed before the timeout is kept, printed before the timeout line
        if text:
            out(text.rstrip("\n"))
        return None, "timeout after %d s" % timeout
    except Exception as e:      # noqa: BLE001  (a call that raises is NOT CHECKED for that call only)
        return None, type(e).__name__
    if text:
        out(text.rstrip("\n"))
    return rc, "exit %s" % rc


def _run(a, run, start, wo, out_dir, out, clock=None):
    env = dict(os.environ)
    env["BIFROST_WO"] = wo
    env["PATH"] = wo + os.pathsep + env.get("PATH", "")
    rc = 0
    for repo in REPOS:
        c, why = _call(run, [sys.executable, os.path.join(CHECKOUT, "tools", "gh_facts_collect.py"), "--open"] + (["--write"] if a.apply else []) + ["--repo", repo, "--out-dir", out_dir], COLLECT_TIMEOUT, env, out)
        if c not in (0, 1):
            out("NOT CHECKED: live gates run: collector for %s did not finish: %s" % (repo, why))
            rc = 2
    files, bad = open_files_of_run(out_dir, start, int(time.time()) if clock is None else int(clock()))
    for ln in bad:
        out(ln)
        rc = 2
    out("live gates run: %d facts files of this run, %d writer calls, apply %s" % (len(files), len(files), "yes" if a.apply else "no"))
    for f in files:
        argv = [sys.executable, os.path.join(CHECKOUT, "tools", "live_gates_write.py"), "--kv", "--facts", f] + (["--apply"] if a.apply else [])
        c, why = _call(run, argv, WRITE_TIMEOUT, env, out)
        if c not in (0, 1):
            out("NOT CHECKED: live gates run: writer for %s did not finish: %s" % (f, why))
            rc = 2
        elif c == 1 and rc == 0:
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
