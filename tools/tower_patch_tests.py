#!/usr/bin/env python3
"""Run every tower-patch/test_*.py file alone, each in its own process (Row 1941, G11).

Usage: python3 tools/tower_patch_tests.py [FOLDER] [--timeout SECONDS]

Each file runs as `python3 -m unittest <module>` with the folder as cwd, an empty temporary
HOME and no WO_BASE / LEDGER_CMDS_BASE / LEDGER_GUARD_BASE, so no live tower file is read.
All files run even after a failure. One line per file, one total line. Exit 1 if any file
failed, timed out or ran 0 tests, or if no file was found."""
import argparse
import os
import re
import subprocess
import sys
import tempfile

DROPPED = ("WO_BASE", "LEDGER_CMDS_BASE", "LEDGER_GUARD_BASE")


def run_file(folder, module, home, timeout):
    env = {k: v for k, v in os.environ.items() if k not in DROPPED}
    env["HOME"] = home
    try:
        p = subprocess.run([sys.executable, "-m", "unittest", module], cwd=folder, env=env,
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, 0, 0, "timed out after %s s" % timeout
    out = p.stdout + p.stderr
    m = re.search(r"^Ran (\d+) tests? in", out, re.M)
    ran = int(m.group(1)) if m else 0
    s = re.search(r"^(?:OK|FAILED) \(.*?skipped=(\d+)", out, re.M)
    skipped = int(s.group(1)) if s else 0
    if p.returncode != 0:
        why = "exit %d" % p.returncode
    elif ran == 0:
        why = "ran 0 tests"
    else:
        why = ""
    if why:
        return False, ran, skipped, why + "\n" + "\n".join(out.strip().splitlines()[-15:])
    return True, ran, skipped, ""


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tower-patch"))
    ap.add_argument("--timeout", type=int, default=300)
    a = ap.parse_args(argv)
    folder = os.path.abspath(a.folder)
    files = sorted(f for f in os.listdir(folder) if re.fullmatch(r"test_.*\.py", f)) if os.path.isdir(folder) else []
    if not files:
        print("FAIL no test_*.py file found in %s" % folder)
        return 1
    tot_run = tot_skip = 0
    failed = []
    with tempfile.TemporaryDirectory(prefix="tower-patch-home-") as home:
        for f in files:
            mod = f[:-3]
            ok, ran, skipped, why = run_file(folder, mod, home, a.timeout)
            tot_run += ran
            tot_skip += skipped
            print("%-4s %s run=%d skipped=%d%s" % ("ok" if ok else "FAIL", mod, ran, skipped,
                                                   "" if ok else " (" + why.split("\n")[0] + ")"), flush=True)
            if not ok:
                failed.append(mod)
                print("\n".join("     | " + l for l in why.split("\n")[1:]), flush=True)
    print("total files=%d run=%d skipped=%d failed=%d" % (len(files), tot_run, tot_skip, len(failed)))
    for mod in failed:
        print("FAILED FILE: %s" % mod)
    return 1 if failed or tot_run == 0 else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
