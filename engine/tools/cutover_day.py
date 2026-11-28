"""P11 live steps B1 (pre-flight), B3, B5 and C2-C3 of docs/p11-cutover/steps.md as one script. Only the checkable parts; B2, B4, B6, B7 are people (docs/p11-live-steps/runbook.md).

  python3 engine/tools/cutover_day.py b3-copy LEDGER.db --work DIR [--run]
  python3 engine/tools/cutover_day.py b5-check LEDGER.db --count-file FILE --work DIR [--run]
  python3 engine/tools/cutover_day.py rollback-put-back --kept DIR --target SCRATCH.db --work DIR [--ledger LIVE.db] [--run]
  python3 engine/tools/cutover_day.py b1-preflight --work DIR [--repo DIR] [--drift-log F --runs F --until YYYY-MM-DD] [--count-file F] [--ledger LIVE.db] [--wrapper F] [--run]

DRY by default: without --run each prints what it would do and writes nothing. With --run it writes only under --work. There is no --apply: the import (B4) is
not here. The ledger named is only read (copied); every dume command runs on a copy inside --work, and rollback-put-back overwrites only a --target inside --work.
Each check prints one line: OK, FAIL or NOT CHECKED, the command and its exit code. Every dume call runs with --no-catch-up (read-only: a copy is never repaired
from its backup before it is judged). dume exit 1 is a FAIL only when dume printed its own report on stdout; a command that errors (exit other than 0 or 1, cannot
start, times out, a Traceback or 'No module named' on stderr, exit 1 with nothing on stdout) is NOT CHECKED, never OK and never FAIL.
b1-preflight is read-only: it prints one line a check of docs/p11-cutover/b1-preflight.md (PASS, FAIL or NOT CHECKED, the check number first) and a last line that
says whether B1 is passed (checks 4, 7, 9 and 11 all PASS: the stop condition). Check 9 (dume on a copy) runs only with --run, into --work; without it check 9 is NOT CHECKED,
so a dry run never exits 0. The live ledger, drift log, runs file, count file and wrapper are only read; the work folder must not be the ledger's folder.
Exit codes, the same for b1-preflight, b3-copy, b5-check and rollback-put-back: 0 all OK, 1 a FAIL, 2 anything NOT CHECKED, a refusal or a bad argument."""
import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKUP = ".backup.jsonl"
TIMEOUT = 300


class Refused(Exception):
    pass


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _inside(child, parent):
    child, parent = os.path.realpath(child), os.path.realpath(parent)
    return child == parent or child.startswith(parent + os.sep)


def _work(work, ledger_dir=None):
    work = os.path.realpath(work)
    if ledger_dir is not None and _inside(work, ledger_dir):
        raise Refused(f"the work folder {work} is the ledger's own folder or inside it: it must be a scratch folder")
    return work


def _ledger(path):
    """-> (ledger, backup) when both files are there, else Refused."""
    if not os.path.isfile(path):
        raise Refused(f"the ledger file {path} is not there")
    backup = path + BACKUP
    if not os.path.isfile(backup):
        raise Refused(f"the backup file {backup} is not there (a ledger opened without it would write a new one)")
    return path, backup


def _dume(python, path, cmd):
    """-> (state, exit code or None, first line of output); state is OK, FAIL or NOT CHECKED. Exit 0 = OK, 1 = FAIL, anything else or no exit = NOT CHECKED."""
    argv = [python, "-m", "bifrost.dume", path, cmd] + ([] if cmd == "rebuild" else ["--no-catch-up"])    # rebuild is the A4 form: flag-free, dry; a flag would send it to the writing path, which dume refuses
    try:
        r = subprocess.run(argv, cwd=ENGINE, capture_output=True, text=True, timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return "NOT CHECKED", None, f"{type(e).__name__}: {e}"
    out, err = r.stdout.strip().splitlines(), r.stderr.strip().splitlines()
    broken = "Traceback" in r.stderr or "No module named" in r.stderr
    if r.returncode == 0:
        state = "OK"
    elif r.returncode == 1 and out and not broken:
        state = "FAIL"
    else:
        state = "NOT CHECKED"
    text = out if state != "NOT CHECKED" or not err else err[-1:]
    return state, r.returncode, text[0] if text else ""


def _line(state, name, cmd, code, detail):
    cmd = f" [{cmd} exit {code}]" if cmd else ""
    print(f"{state} {name}{cmd}: {detail}")


def _copy_pair(ledger, dest):
    os.makedirs(dest)
    names = []
    for src in (ledger, ledger + BACKUP):                                                      # never the -wal or -shm: dume would delete the copied one
        if os.path.isfile(src):
            name = os.path.basename(src)
            shutil.copy2(src, os.path.join(dest, name))
            names.append(name)
    return names


def b3_copy(a):
    ledger, backup = _ledger(a.ledger)
    work = _work(a.work, os.path.dirname(os.path.realpath(ledger)))
    kept = os.path.join(work, "kept")
    if os.path.exists(kept):
        raise Refused(f"{kept} is there already: it holds an earlier copy and is not overwritten")
    print(f"b3-copy: would copy {ledger} and {backup} to {kept}, write the dume checksum of the copy and MANIFEST.json there")
    if not a.run:
        print("DRY: nothing written (add --run to write into the work folder)")
        return 0
    os.makedirs(work, exist_ok=True)
    try:
        return _b3_run(a, ledger, backup, kept)
    except BaseException:
        shutil.rmtree(kept, ignore_errors=True)                                                # kept/ is the one this run made
        raise


def _b3_run(a, ledger, backup, kept):
    names = _copy_pair(ledger, kept)
    copy = os.path.join(kept, os.path.basename(ledger))
    results, checksum = [], ""
    for s in ("selfcheck", "verify-backup", "checksum"):
        state, code, detail = _dume(a.python, copy, s)
        results.append(state)
        _line(state, f"dume {s} of the copy", f"{a.python} -m bifrost.dume COPY {s} --no-catch-up", code, detail)
        if s == "checksum":
            checksum = detail
        if state != "OK":
            break
    if results[-1] != "OK" or len(results) < 3:
        shutil.rmtree(kept)
        print(f"b3-copy: the copy failed a check, {kept} is removed and no MANIFEST.json is written")
        return 1 if "FAIL" in results else 2
    last = None
    with open(os.path.join(kept, os.path.basename(backup)), encoding="utf-8") as f:
        for row in f:
            if row.strip():
                last = json.loads(row).get("sha256")
    man = {"step": "B3", "source": os.path.realpath(ledger), "taken_at": time.strftime("%Y-%m-%d %H:%M:%S"), "checksum": checksum, "backup_last_sha256": last,
           "files": [{"name": n, "sha256": _sha(os.path.join(kept, n)), "bytes": os.path.getsize(os.path.join(kept, n))} for n in names if os.path.isfile(os.path.join(kept, n))]}
    with open(os.path.join(kept, "MANIFEST.json"), "w", encoding="utf-8") as f:
        json.dump(man, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"OK b3-copy: {len(man['files'])} file(s) in {kept}, dume checksum {checksum}: write this checksum down (B3)")
    return 0


def _list_count(path):
    """-> the number the list holds: a JSON list's length, or a bare whole number."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    got = json.loads(text)
    if isinstance(got, list):
        return len(got)
    if type(got) is int and got >= 0:
        return got
    raise ValueError("the count file is neither a JSON list nor a whole number")


def _row_count(path):
    con = sqlite3.connect("file:" + path + "?mode=ro", uri=True)
    try:
        return con.execute("SELECT count(*) FROM ticket_state").fetchone()[0]
    finally:
        con.close()


def b5_check(a):
    ledger, _ = _ledger(a.ledger)
    work = _work(a.work, os.path.dirname(os.path.realpath(ledger)))
    try:
        want = _list_count(a.count_file)
    except (OSError, ValueError) as e:
        print(f"NOT CHECKED count file {a.count_file}: {type(e).__name__}: {e}")
        return 2
    dest = os.path.join(work, "b5")
    if _inside(ledger, dest):
        raise Refused(f"the ledger {ledger} is inside {dest}, the folder b5-check makes its copy in")
    if os.path.lexists(dest):
        raise Refused(f"{dest} is there already: it was not made by this run and is not removed (move it away or use another --work)")
    steps = ("rebuild", "selfcheck", "verify-backup")
    print(f"b5-check: would copy {ledger} and its backup to {os.path.join(work, 'b5')}, count its rows against {a.count_file} ({want}), run {', '.join(steps)} on the copy")
    if not a.run:
        for s in steps:
            print(f"  {a.python} -m bifrost.dume COPY {s}")
        print("DRY: nothing written (add --run to write into the work folder)")
        return 0
    _copy_pair(ledger, dest)
    copy = os.path.join(dest, os.path.basename(ledger))
    results = []
    try:
        have = _row_count(copy)
        results.append("OK" if have == want else "FAIL")
        _line(results[-1], "row count", None, None, f"the ledger holds {have} row(s), the list {want}")
    except sqlite3.Error as e:
        results.append("NOT CHECKED")
        _line("NOT CHECKED", "row count", None, None, f"{type(e).__name__}: {e}")
    for s in steps:
        state, code, detail = _dume(a.python, copy, s)
        results.append(state)
        _line(state, s, f"{a.python} -m bifrost.dume COPY {s}", code, detail)
    return 1 if "FAIL" in results else 2 if "NOT CHECKED" in results else 0


def _sub(argv, cwd):
    """-> (exit code, stdout, stderr), or None when the command cannot start or times out."""
    argv = [argv[0], "-B"] + list(argv[1:])    # -B and the env var: a dry run never writes __pycache__
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT, env=env)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return r.returncode, r.stdout, r.stderr


def _unittest_state(got):
    """-> (state, detail) of a unittest run: OK with at least one test = PASS, exit 1 with FAILED = FAIL, anything else NOT CHECKED."""
    if got is None:
        return "NOT CHECKED", "the test run could not start"
    code, _, err = got
    ran = re.search(r"Ran (\d+) tests?", err)
    if code == 0 and ran and int(ran.group(1)) >= 1:
        return "PASS", f"{ran.group(0)}, OK"
    if code == 1 and "FAILED" in err:
        return "FAIL", err.strip().splitlines()[-1]
    return "NOT CHECKED", f"exit {code}, {ran.group(0) if ran else 'no Ran line'}"


def _json_file(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def b1_preflight(a):
    repo = os.path.realpath(a.repo)
    eng = os.path.join(repo, "engine")
    ledger = None
    if a.ledger:
        ledger, _ = _ledger(a.ledger)
    work = _work(a.work, os.path.dirname(os.path.realpath(ledger)) if ledger else None)
    res = {}

    def say(n, state, name, detail):
        res[n] = state
        print(f"{state} {n} {name}: {detail}")

    def want(n, name, *flags):
        miss = [f for f in flags if not getattr(a, f)]
        if miss:
            say(n, "NOT CHECKED", name, "not given: --" + ", --".join(m.replace("_", "-") for m in miss))
        return not miss

    paths = ("engine/tools/clean_days_check.py", "engine/tools/cutover_day.py", "docs/p11-cutover/steps.md")
    gone = [p for p in paths if not os.path.isfile(os.path.join(repo, p))]
    say(1, "FAIL" if gone else "PASS", "steps file and cutover tools", f"missing {', '.join(gone)}" if gone else f"{len(paths)} paths there")
    try:
        items = {x["id"]: x.get("passes") for x in _json_file(os.path.join(repo, "docs/p9b-drift/done.json"))["items"]}
        bad = [i for i in ("P9b-04", "P9b-05") if items.get(i) is not True]
        say(2, "FAIL" if bad else "PASS", "P9b done", f"{', '.join(bad)} not true" if bad else "P9b-04 and P9b-05 true")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        say(2, "NOT CHECKED", "P9b done", f"{type(e).__name__}: {e}")
    days = None
    if want(3, "drift log and runs file", "drift_log", "runs"):
        bad = [f for f in (a.drift_log, a.runs) if not os.path.isfile(f)]
        if not bad and os.path.getsize(a.runs) == 0:
            bad = [a.runs + " is empty"]
        say(3, "FAIL" if bad else "PASS", "drift log and runs file", f"{', '.join(bad)}" if bad else "both there, runs not empty")
    if want(4, "seven clean days", "drift_log", "runs", "until"):
        got = _sub([a.python, os.path.join(eng, "tools", "clean_days_check.py"), "--drift-log", a.drift_log, "--runs", a.runs, "--until", a.until], eng)
        try:
            days = [json.loads(x) for x in got[1].splitlines() if x.strip()] if got else None
        except ValueError:
            days = None
        if got is None or got[0] not in (0, 1) or days is None:
            say(4, "NOT CHECKED", "seven clean days", "the tool did not run" if got is None else f"exit {got[0]}")
            days = None
        else:
            ok = got[0] == 0 and len(days) == 7 and all(d.get("clean") is True for d in days)
            say(4, "PASS" if ok else "FAIL", "seven clean days", f"exit {got[0]}, {len(days)} day line(s)")
    if days is None:
        say(5, "NOT CHECKED", "no drift difference", "check 4 did not run")
    else:
        diffs = sum(d.get("diffs", 0) for d in days)
        say(5, "FAIL" if diffs else "PASS", "no drift difference", f"{diffs} difference(s) in {len(days)} day(s)")
    if want(6, "wrapper writes the run line", "wrapper"):
        try:
            with open(a.wrapper, encoding="utf-8") as f:
                hit = any("rc=$?" in x for x in f)
            say(6, "PASS" if hit else "FAIL", "wrapper writes the run line", "rc=$? found" if hit else "no line with rc=$?")
        except OSError as e:
            say(6, "NOT CHECKED", "wrapper writes the run line", f"{type(e).__name__}: {e}")
    count = None
    if want(11, "Active Sprint row count", "count_file"):
        try:
            count = _list_count(a.count_file)
            say(11, "PASS", "Active Sprint row count", f"{count} row(s): write this number down")
        except (OSError, ValueError) as e:
            say(11, "NOT CHECKED", "Active Sprint row count", f"{type(e).__name__}: {e}")
    if not os.path.isfile(os.path.join(eng, "bifrost", "cutover.py")):
        say(7, "NOT CHECKED", "import dry", "bifrost/cutover.py is not on main: A2 is not run")
    elif count is None:
        say(7, "NOT CHECKED", "import dry", "no row count (check 11)")
    else:
        scratch = os.path.join(work, "b1-a2", "scratch.db")                                    # a path that is only named: the dry run never opens it
        got = _sub([a.python, "-m", "bifrost.cutover", scratch, a.count_file], eng)
        m = re.search(r"dry run: (\d+) rows, 0 refused, nothing written", got[1]) if got else None
        if got is None or got[0] != 0 or not m:
            say(7, "FAIL" if got and got[0] == 1 else "NOT CHECKED", "import dry", "no dry run line" if got else "the command did not run")
        else:
            say(7, "PASS" if int(m.group(1)) == count else "FAIL", "import dry", f"{m.group(1)} row(s), the list {count}")
    state, detail = _unittest_state(_sub([a.python, "-m", "unittest", "tests.test_p11_clean_days", "-k", "test_the_copy_put_back"], eng))
    say(8, state, "rollback drill", detail)
    if ledger is None:
        say(9, "NOT CHECKED", "dume on a copy", "not given: --ledger")
        say(10, "NOT CHECKED", "b5-check plan", "not given: --ledger")
    else:
        _b1_ledger(a, ledger, work, count, say)
    try:
        with open(os.path.join(repo, "docs", "implementation-plan.md"), encoding="utf-8") as f:
            lines = [x for x in f if x.startswith("Open question P11")]
        ok = len(lines) == 2 and all("| OPEN |" in x for x in lines)
        say(12, "PASS" if ok else "FAIL", "open plan questions", f"{len(lines)} line(s), expect two, both OPEN")
    except OSError as e:
        say(12, "NOT CHECKED", "open plan questions", f"{type(e).__name__}: {e}")
    state, detail = _unittest_state(_sub([a.python, "-m", "unittest", "tests.test_p11_cutover_day", "tests.test_p11_clean_days"], eng))
    say(13, state, "day tools test set", detail)
    stop = [n for n in (4, 7, 9, 11) if res[n] != "PASS"]
    code = 1 if "FAIL" in res.values() else 2 if "NOT CHECKED" in res.values() else 0
    if stop:
        print("B1 NOT PASSED: check(s) " + ", ".join(map(str, stop)) + " not PASS; do not start B2")
    else:
        print("B1 PASSED: checks 4, 7, 9 and 11 are PASS" + ("" if code == 0 else f"; not every check passed (exit {code})"))
    return code


def _b1_ledger(a, ledger, work, count, say):
    if count is None:
        say(10, "NOT CHECKED", "b5-check plan", "no row count (check 11)")
    else:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = b5_check(argparse.Namespace(ledger=ledger, count_file=a.count_file, work=work, run=False, python=a.python))
        say(10, "PASS" if code == 0 else "FAIL" if code == 1 else "NOT CHECKED", "b5-check plan", f"dry, exit {code}")
    if not a.run:
        say(9, "NOT CHECKED", "dume on a copy", "dry: add --run to copy into --work and run selfcheck, verify-backup, rebuild there")
        return
    dest = os.path.join(work, "b1", "copy")
    _copy_pair(ledger, dest)
    copy = os.path.join(dest, os.path.basename(ledger))
    got = [_dume(a.python, copy, s) for s in ("selfcheck", "verify-backup", "rebuild")]
    states = [g[0] for g in got]
    say(9, "FAIL" if "FAIL" in states else "NOT CHECKED" if "NOT CHECKED" in states else "PASS", "dume on a copy", ", ".join(f"{s} {g[0]}" for s, g in zip(("selfcheck", "verify-backup", "rebuild"), got)))


def rollback_put_back(a):
    kept = os.path.realpath(a.kept)
    try:
        with open(os.path.join(kept, "MANIFEST.json"), encoding="utf-8") as f:
            man = json.load(f)
        files = man["files"]
        names = [x["name"] for x in files]
        want = man["checksum"]
        if not isinstance(files, list) or not isinstance(want, str):
            raise ValueError("the manifest is not the shape b3-copy writes")
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Refused(f"the manifest of {kept} cannot be read: {type(e).__name__}: {e}") from None
    if not all(isinstance(n, str) and n and n == os.path.basename(n) for n in names):
        raise Refused("the manifest names a file with a folder part: each name must be a bare file name")
    base = [n for n in names if not n.endswith((BACKUP, "-wal"))]
    if len(base) != 1 or base[0] + BACKUP not in names:
        raise Refused("the manifest does not name one ledger file and its backup file: both are put back or neither")
    for x in files:
        p = os.path.join(kept, os.path.basename(x["name"]))
        if not os.path.isfile(p) or _sha(p) != x["sha256"]:
            raise Refused(f"the kept file {x['name']} is missing or is not the one the manifest wrote down")
    work = _work(a.work)
    target = os.path.realpath(a.target)
    if not _inside(target, work) or _inside(target, kept) or target == work:
        raise Refused(f"the target {target} is not inside the work folder {work} (or is the kept copy): only a scratch ledger is overwritten")
    if a.ledger:
        live = os.path.realpath(a.ledger)
        if target == live or os.path.dirname(target) == os.path.dirname(live):
            raise Refused(f"the target {target} is the live ledger {live} or is in its folder")
    for w in (target, target + BACKUP, target + "-wal", target + "-shm"):
        if os.path.lexists(w) and (not _inside(w, work) or _inside(w, kept)):
            raise Refused(f"{w} resolves outside the work folder (or into the kept copy): nothing is written")
    print(f"rollback-put-back: would put {', '.join(names)} from {kept} over {target} and {target + BACKUP}, then check the dume checksum equals {want}, "
          "selfcheck, verify-backup, rebuild")
    if not a.run:
        print("DRY: nothing written (add --run to overwrite the scratch target)")
        return 0
    os.makedirs(os.path.dirname(target), exist_ok=True)
    for suffix in ("-wal", "-shm"):
        if os.path.exists(target + suffix):
            os.remove(target + suffix)
    shutil.copy2(os.path.join(kept, base[0]), target)
    shutil.copy2(os.path.join(kept, base[0] + BACKUP), target + BACKUP)
    results = []
    state, code, detail = _dume(a.python, target, "checksum")
    if state == "OK":
        state = "OK" if detail == want else "FAIL"
    results.append(state)
    _line(state, "checksum equals the one written down", f"{a.python} -m bifrost.dume TARGET checksum --no-catch-up", code, f"{detail} (written down: {want})")
    for s in ("selfcheck", "verify-backup", "rebuild"):
        state, code, detail = _dume(a.python, target, s)
        results.append(state)
        _line(state, s, f"{a.python} -m bifrost.dume TARGET {s}", code, detail)
    return 1 if "FAIL" in results else 2 if "NOT CHECKED" in results else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="P11 live steps B3, B5, C2-C3: dry by default, writes only under --work")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("b1-preflight", b1_preflight), ("b3-copy", b3_copy), ("b5-check", b5_check), ("rollback-put-back", rollback_put_back)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        if name == "b1-preflight":
            p.add_argument("--repo", default=os.path.dirname(ENGINE), help="the repo root to read (default: this one)")
            p.add_argument("--drift-log", help="DRIFT.jsonl (only read)")
            p.add_argument("--runs", help="RUNS.jsonl (only read)")
            p.add_argument("--until", help="last day, YYYY-MM-DD")
            p.add_argument("--count-file", help="the Active Sprint export (JSON list) or a file holding the row count")
            p.add_argument("--ledger", help="the ledger file (only read; check 9 runs on a copy under --work with --run)")
            p.add_argument("--wrapper", help="the hourly wrapper script (only read)")
        if name not in ("rollback-put-back", "b1-preflight"):
            p.add_argument("ledger", help="the ledger file (only read)")
        if name == "b5-check":
            p.add_argument("--count-file", required=True, help="the Active Sprint export (JSON list) or a file holding the row count")
        if name == "rollback-put-back":
            p.add_argument("--kept", required=True, help="the folder b3-copy wrote (kept/)")
            p.add_argument("--target", required=True, help="the scratch ledger to overwrite; must be inside --work")
            p.add_argument("--ledger", help="the live ledger: refused as a target, or any file in its folder")
        p.add_argument("--work", required=True, help="scratch folder: the only place written")
        p.add_argument("--run", action="store_true", help="do it (into --work); without it, print the plan only")
        p.add_argument("--python", default=sys.executable, help="interpreter for the dume commands")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    try:
        return a.fn(a)
    except Refused as e:
        print(f"NOT CHECKED: refused: {e}")
        return 2
    except OSError as e:
        print(f"NOT CHECKED: {type(e).__name__}: {e}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
