#!/usr/bin/env python3
"""controls: the headless controls of plan O3 (row 1924 piece A). Dry unless --apply; every changing command needs --by and --reason and writes a line to <CONTROLS>/controls-log.jsonl before it changes anything. The controls folder is --controls, else env BIFROST_CONTROLS_DIR, else ~/wo/state/bifrost-controls. Exit 0 = done, dry or noop; 1 = a rule refused (held by another); 2 = REFUSED input or NOT CHECKED. Full text: docs/controls-install.md."""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import controls, kv_ledger  # noqa: E402

NAME = "controls"


def main(argv=None, opener=None, clock=None, out=print, env=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pause", "resume", "hold", "release", "switch", "flip", "archive-test-lines"])
    ap.add_argument("args", nargs="*", help="pause|resume JOB; hold TICKET LEAD; release TICKET; switch JOB live|shadow; flip NAME on|off; archive-test-lines (none)")
    ap.add_argument("--by")
    ap.add_argument("--reason")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--controls")
    ap.add_argument("--state-dir", help="the state folder of the runners (cut.apply and the other live files)")
    ap.add_argument("--evidence", help="switch live: a file with at least 3 lines that are not blank (the shadow lines)")
    ap.add_argument("--repo", default=os.path.abspath(os.path.join(HERE, "..")))
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    env = os.environ if env is None else env
    now = int((clock or time.time)())
    ctl = controls.controls_dir(a.controls, env, os.path.expanduser("~"))
    bad = controls.who_why(a.by, a.reason)
    if bad:
        out(bad)
        return 2
    if len(a.args) != {"hold": 2, "switch": 2, "flip": 2, "archive-test-lines": 0}.get(a.cmd, 1):
        out(controls.REF + "wrong number of arguments for " + a.cmd)
        return 2
    if a.cmd in ("pause", "resume"):
        rc, lines = controls.pause(ctl, a.args[0], a.by, a.reason, a.apply, now, resume=a.cmd == "resume", state=a.state_dir)
    elif a.cmd == "flip":
        rc, lines = controls.flip(ctl, a.state_dir, a.args[0], a.args[1], a.by, a.reason, a.apply, now)
    elif a.cmd == "archive-test-lines":
        rc, lines = controls.archive_test_lines(ctl, a.by, a.reason, a.apply, now)
    elif a.cmd == "switch":
        rc, lines = controls.switch(ctl, a.state_dir, a.repo, a.args[0], a.args[1], a.by, a.reason, a.evidence, a.apply, now)
    else:
        kvl = (opener or kv_ledger.cli_open)(NAME)
        if kvl is None:
            rc, lines = 2, [controls.NC + "the KV could not be opened"]
        else:
            rc, lines = controls.hold(kvl, ctl, a.args[0], a.args[1] if a.cmd == "hold" else None, a.by, a.reason, a.apply, now, release=a.cmd == "release")
    for ln in lines:
        out(ln)
    return rc


if __name__ == "__main__":
    sys.exit(main())
