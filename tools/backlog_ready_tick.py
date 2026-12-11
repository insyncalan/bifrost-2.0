#!/usr/bin/env python3
"""backlog_ready_tick (row 2317): ONE job that runs the three hops of Backlog to Ready in order, every minute: feed_events, then board_read, then ready_fix_tick.

    python3 tools/backlog_ready_tick.py --state-dir DIR [--requester ID] [--feed-state FILE] [--fix-state FILE] [--fields FILE] [--repo R] [--write]
    python3 tools/backlog_ready_tick.py --print-cron [--python P] [--checkout C]

DRY unless --write is typed by a person: a dry run prints the argv of each hop it would run (one line per hop) and runs nothing, writes nothing (0 writes). --write runs each hop with its own live flag (feed_events --apply, board_read --write, ready_fix_tick --apply; each hop keeps its own switch: BIFROST_FEED_INTAKE_LIVE, BIFROST_READY_FIX_LIVE) and needs --requester, --feed-state and --fix-state (the hops have no default for them).
A hop that ends with a code that is not ok (feed_events 0, board_read 0, ready_fix_tick 0 or 1, as their own heartbeat wrappers read it), that times out or cannot start, STOPS the chain: the later hops are not run (never skipped over), one NOT CHECKED line names the hop and the reason (it goes to the cron log), the wrapper writes a fail heartbeat, exit 2. The tool itself writes no file of its own: only the hops write. The next minute starts again at the first hop.
No hop is changed: this tool only calls the three tools/*.py files with their own flags. No key or token of its own.
--print-cron prints the one cron line: the first two fields are JOBS["backlog_ready_tick"]["at"], then `flock -n STATE/backlog-ready.cron.lock` (a run that finds the lock held is skipped by flock, never run twice at once), `timeout -k 10 240`, and the tool in its dry form. STATE and LOGS are for the person who installs it to fill in (docs/backlog-ready-install.md). The tool takes no lock of its own: a second flock on the same file would always find it held.
NOT CHECKED: the run time of each hop on the tower, the live crontab."""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = "insyncalan/clark-plan"
HOP_TIMEOUT = 240      # one hop never runs longer than the whole chain may (4 minutes, ruling row 2317)
HOPS = (      # (job of heartbeat.JOBS, tool file, exit codes that are ok): the order IS the chain
    ("feed_events", "feed_events.py", (0,)),
    ("board_read", "board_read.py", (0,)),
    ("ready_fix_tick", "ready_fix_tick.py", (0, 1)),
)


def hop_argv(job, a, state):
    """-> the arguments of one hop (after the tool path), live flag only when a.write"""
    if job == "feed_events":
        return ["--kv"] + (["--apply"] if a.write else []) + (["--state-file", a.feed_state] if a.feed_state else []) + ["--repo", a.repo, "--plan-repo", a.repo]
    if job == "board_read":
        return ["--state-dir", state] + (["--fields", a.fields] if a.fields else []) + (["--write"] if a.write else [])
    return ["--kv"] + (["--apply", "--state", a.fix_state, "--requester", a.requester] if a.write else [])


def real_run(argv, timeout):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def cron_text(line):
    """the line of heartbeat.print_cron_if_asked (AT * * * python3 TOOL) with flock, timeout, the dry arguments and the log added"""
    f = line.split(" ")
    at, py, tool = " ".join(f[:5]), f[5], " ".join(f[6:])
    return "%s flock -n STATE/backlog-ready.cron.lock timeout -k 10 %d %s %s --state-dir STATE >> LOGS/backlog-ready.out 2>&1" % (at, HOP_TIMEOUT, py, tool)


def main(argv=None, run=None, out=print):
    sys.path.insert(0, os.path.join(HERE, "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    lines = []
    rc = heartbeat.print_cron_if_asked("backlog_ready_tick", argv, os.path.dirname(HERE), lines.append)
    if rc is not None:
        for ln in lines:
            out(cron_text(ln))
        return rc
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], allow_abbrev=False)
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--requester")
    ap.add_argument("--fields")
    ap.add_argument("--feed-state", help="feed_events --state-file (its own file; named by the caller, so this tool names no state file of another job)")
    ap.add_argument("--fix-state", help="ready_fix_tick --state (its own file; named by the caller)")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--write", action="store_true", help="run the hops with their live flags (default: dry, prints only)")
    a = ap.parse_args(argv)
    if a.write and not (a.requester and a.feed_state and a.fix_state):
        out("REFUSED: --write needs --requester, --feed-state and --fix-state (the hops have no default for them)")
        return 2
    if not os.path.isdir(a.state_dir):
        out("NOT CHECKED: --state-dir %s is not a folder, nothing done" % a.state_dir)
        return 2
    run = run or real_run
    state = os.path.abspath(a.state_dir)
    done = []
    for job, tool, ok in HOPS:
        argv_hop = [sys.executable, os.path.join(HERE, tool)] + hop_argv(job, a, state)
        if not a.write:
            out("dry: would run hop %d of %d: %s" % (len(done) + 1, len(HOPS), " ".join(argv_hop)))
            done.append(job)
            continue
        try:
            code, text = run(argv_hop, HOP_TIMEOUT)
            why = None if code in ok else "exit %s" % code
        except subprocess.TimeoutExpired:
            code, text, why = None, "", "timeout after %d s" % HOP_TIMEOUT
        except OSError as e:
            code, text, why = None, "", "could not start (%s)" % type(e).__name__
        for ln in (text or "").splitlines():
            out(ln)
        if why:
            out("NOT CHECKED: backlog_ready_tick: hop %s failed (%s), the later hops were not run, the next run starts at feed_events" % (job, why))
            return 2
        done.append(job)
    out("backlog_ready_tick hops=%d mode=%s" % (len(done), "write" if a.write else "dry"))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(HERE, "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("backlog_ready_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
