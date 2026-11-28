"""P11 live steps B3, B5 and C2-C3 of docs/p11-cutover/steps.md as one script. Only the checkable parts; B1, B2, B4, B6, B7 are people (docs/p11-live-steps/runbook.md).

  python3 engine/tools/cutover_day.py b3-copy LEDGER.db --work DIR [--run]
  python3 engine/tools/cutover_day.py b5-check LEDGER.db --count-file FILE --work DIR [--run]
  python3 engine/tools/cutover_day.py b6-count-check LEDGER.db [--panel panel.json] [--release release.json]
  python3 engine/tools/cutover_day.py rollback-put-back --kept DIR --target SCRATCH.db --work DIR [--ledger LIVE.db] [--run]
  python3 engine/tools/cutover_day.py b1-export-count EXPORT.json [--expect N] [--report DIR]
  python3 engine/tools/cutover_day.py b2-no-writer LEDGER.db [--report DIR]
  python3 engine/tools/cutover_day.py b3-readonly FILE [FILE...] [--report DIR]
  python3 engine/tools/cutover_day.py c1-check [--flag PAUSE_FLAG_FILE] [--cron-text CRONTAB_TEXT_FILE]
  python3 engine/tools/cutover_day.py c4-check LEDGER.db --cron-text CRONTAB_TEXT_FILE --keeper-pattern TEXT

b1-export-count, b2-no-writer, b3-readonly (steps B1 export, B2, B3 old ledger read-only; P11 S4 dry): dry only, no --run, never open a ledger as a database; the only thing written is one NAME-report.txt in --report
(refused when inside an input's folder). Exit 0 ok, 1 differs, 2 NOT CHECKED.
c1-check and c4-check (steps C1 and C4) are READ-ONLY and take no --work and no --run: they read the files named (a crontab saved as text; the real crontab is never
read) and write nothing. c1-check: stopped (exit 0) when the flag file is there, or the text has no active (not commented) line for bifrost.tick and bifrost.hourly;
exit 1 when either is still active or the flag is absent and no text is given. c4-check: the ledger file is writable (os.access W_OK) and an active line holding
--keeper-pattern is in the text (the docs name no Keeper cron line or pause flag: both are arguments). Exit 2 on a bad argument or a missing file.

DRY by default: without --run each prints what it would do and writes nothing. With --run it writes only under --work. There is no --apply: the import (B4) is
not here. The ledger named is only read (copied); every dume command runs on a copy inside --work, and rollback-put-back overwrites only a --target inside --work.
Each check prints one line: OK, FAIL or NOT CHECKED, the command and its exit code. Every dume call runs with --no-catch-up (read-only: a copy is never repaired
from its backup before it is judged). dume exit 1 is a FAIL only when dume printed its own report on stdout; a command that errors (exit other than 0 or 1, cannot
start, times out, a Traceback or 'No module named' on stderr, exit 1 with nothing on stdout) is NOT CHECKED, never OK and never FAIL.
b6-count-check (B6, only the number; the look at the live pages stays by eye): reads the files views_build.py writes and compares what each shows with the ledger's own count (the
ticket_state rows, the number `dume selfcheck` prints as "N ticket(s)"): panel.json shows len(tickets), release.json the rows of every release line under rels. Opens the ledger immutable (no -wal/-shm made; a non-empty -wal is NOT CHECKED),
writes nothing, so it has no --run. Prints OK or FAIL (page, both numbers) or NOT CHECKED per page; exit 0 all equal, 1 a page differs (also when another page is NOT CHECKED), 2 NOT CHECKED only.
Exit codes, the same for b3-copy, b5-check and rollback-put-back: 0 all OK, 1 a FAIL, 2 anything NOT CHECKED, a refusal or a bad argument."""
import argparse
import hashlib
import json
import os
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


def _shown(page, path):
    """-> the count a views_build.py file shows: panel.json len(tickets), release.json the rows of all `rels` lines. ValueError when it is not that format."""
    with open(path, encoding="utf-8") as f:
        got = json.load(f)
    key = "tickets" if page == "panel" else "rels"
    if not isinstance(got, dict) or not isinstance(got.get(key), dict):
        raise ValueError(f"not a views_build.py {page}.json: no `{key}` object")
    if page == "panel":
        return len(got[key])
    if not all(isinstance(v, list) for v in got[key].values()):
        raise ValueError("a release line in `rels` is not a list of rows")
    return sum(len(v) for v in got[key].values())


def b6_count_check(a):
    pages = [(n, p) for n, p in (("panel", a.panel), ("release", a.release)) if p]
    if not pages:
        print("NOT CHECKED: no page named (give --panel and/or --release)")
        return 2
    if not os.path.isfile(a.ledger):
        print(f"NOT CHECKED: the ledger file {a.ledger} is not there")
        return 2
    wal = a.ledger + "-wal"
    if os.path.isfile(wal) and os.path.getsize(wal):
        print(f"NOT CHECKED: {wal} holds uncommitted-to-file pages (a writer has the ledger open): this check does not read past it")
        return 2
    try:
        con = sqlite3.connect("file:" + a.ledger + "?immutable=1", uri=True)      # immutable: no lock, no -wal/-shm made beside the file (mode=ro makes both)
        try:
            want = con.execute("SELECT count(*) FROM ticket_state").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error as e:
        print(f"NOT CHECKED: the ledger {a.ledger} cannot be counted: {type(e).__name__}: {e}")
        return 2
    results = []
    for name, path in pages:
        try:
            have = _shown(name, path)
        except (OSError, ValueError) as e:
            results.append("NOT CHECKED")
            print(f"NOT CHECKED {name}: {path}: {type(e).__name__}: {e}")
            continue
        results.append("OK" if have == want else "FAIL")
        print(f"{results[-1]} {name}: shows {have}, dume {want}")
    return 1 if "FAIL" in results else 2 if "NOT CHECKED" in results else 0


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


CLOCK = ("bifrost.tick", "bifrost.hourly")


def _active_lines(path):
    """the crontab text file's lines that are not blank and not commented out; a file that cannot be read is Refused"""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeError) as e:
        raise Refused(f"the crontab text file {path} cannot be read: {type(e).__name__}") from None
    return [l for l in (x.strip() for x in lines) if l and not l.startswith("#")]


def c1_check(a):
    if not a.flag and not a.cron_text:
        raise Refused("name a pause flag (--flag) or a crontab text file (--cron-text)")
    active = None if not a.cron_text else _active_lines(a.cron_text)
    if a.flag and os.path.isfile(a.flag):
        print(f"OK C1 stopped: the pause flag {a.flag} is there")
        return 0
    if active is None:
        print(f"FAIL C1 not stopped: the pause flag {a.flag} is not there and no crontab text was given")
        return 1
    running = [n for n in CLOCK if any(n in l for l in active)]
    if running:
        print(f"FAIL C1 not stopped: an active cron line is still there for {', '.join(running)}")
        return 1
    print(f"OK C1 stopped: no active cron line for {' or '.join(CLOCK)} in {a.cron_text}")
    return 0


def c4_check(a):
    if not a.keeper_pattern:
        raise Refused("--keeper-pattern must name text that is in the Keeper cron line (the docs do not name the line)")
    if not os.path.isfile(a.ledger):
        raise Refused(f"the ledger file {a.ledger} is not there")
    active = _active_lines(a.cron_text)
    fails = []
    if not os.access(a.ledger, os.W_OK):
        fails.append(f"the old ledger {a.ledger} is not writable")
    if not any(a.keeper_pattern in l for l in active):
        fails.append(f"the Keeper cron line ({a.keeper_pattern}) is missing or commented out in {a.cron_text}")
    if fails:
        print("FAIL C4: " + "; ".join(fails))
        return 1
    print(f"OK C4: the old ledger is writable and the Keeper cron line ({a.keeper_pattern}) is active")
    return 0


DRY_NOTE = "dry run: ledger not opened, nothing written"


def _report_dir(a, guards):
    """-> the real report folder, or None when --report is not given; Refused when it is, or is inside, the folder of any input file"""
    if not a.report:
        return None
    rep = os.path.realpath(a.report)
    for g in guards:
        if _inside(rep, os.path.dirname(os.path.realpath(g))):
            raise Refused(f"the report folder {rep} is the folder of {g} or inside it: it must be a scratch folder")
    return rep


def _finish(rep, name, lines, code):
    """print the lines; with a report folder write the same text there as the one file NAME-report.txt"""
    text = "".join(l + "\n" for l in lines)
    sys.stdout.write(text)
    if rep:
        os.makedirs(rep, exist_ok=True)
        with open(os.path.join(rep, f"{name}-report.txt"), "w", encoding="utf-8") as f:
            f.write(text)
    return code


def b1_export_count(a):
    rep = _report_dir(a, [a.export])
    name = "b1-export-count"

    def stop(msg):
        return _finish(rep, name, [f"NOT CHECKED {name}: {msg}"], 2)
    if not os.path.isfile(a.export):
        return stop(f"{a.export} is not there")
    try:
        with open(a.export, encoding="utf-8") as f:
            got = json.load(f)
    except (ValueError, UnicodeError):
        return stop(f"{a.export} is not JSON")
    if not isinstance(got, list):
        return stop(f"{a.export} is not a JSON list")
    for i, item in enumerate(got, 1):
        if not isinstance(item, dict):
            return stop(f"item {i} of {a.export} is not an object")
    if not got:
        return stop(f"{a.export} holds 0 rows")
    seen = {}
    for item in got:
        if "row" in item:
            seen[json.dumps(item["row"])] = seen.get(json.dumps(item["row"]), 0) + 1
    twice = [(k, n) for k, n in seen.items() if n > 1]
    if twice:
        return _finish(rep, name, [f"FAIL {name}: row {twice[0][0]} is in the export {twice[0][1]} times"], 1)
    if a.expect is not None and a.expect != len(got):
        return _finish(rep, name, [f"FAIL {name}: the export holds {len(got)} row(s), expected {a.expect}"], 1)
    return _finish(rep, name, [f"OK {name}: {len(got)} row(s) in {a.export}", DRY_NOTE], 0)


def _holders(paths):
    """-> {pid: path} of the processes with one of paths open (/proc/PID/fd); OSError when /proc cannot be listed. A process that ends or is not ours to read is skipped."""
    want = {os.path.realpath(p): p for p in paths}
    found = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            fds = os.listdir(f"/proc/{pid}/fd")
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(f"/proc/{pid}/fd/{fd}")
            except OSError:
                continue
            if target in want:
                found.setdefault(int(pid), want[target])
    return found


def b2_no_writer(a):
    rep = _report_dir(a, [a.ledger])
    name = "b2-no-writer"
    if not os.path.isfile(a.ledger):
        return _finish(rep, name, [f"NOT CHECKED {name}: {a.ledger} is not there"], 2)
    sides = [a.ledger + "-wal", a.ledger + "-shm"]
    for side in sides:
        if os.path.isfile(side) and os.path.getsize(side):
            return _finish(rep, name, [f"FAIL {name}: {side} holds {os.path.getsize(side)} byte(s)"], 1)
    try:
        found = _holders([a.ledger] + sides)
    except OSError:
        return _finish(rep, name, [f"NOT CHECKED {name}: /proc cannot be read, so no process can be ruled out"], 2)
    if found:
        pid = min(found)
        return _finish(rep, name, [f"FAIL {name}: process {pid} holds {found[pid]} open"], 1)
    return _finish(rep, name, [f"OK {name}: no -wal or -shm with content and no process holds {a.ledger}", DRY_NOTE,
                               "LIMIT: a process of another user whose /proc/PID/fd cannot be read is not seen"], 0)


def b3_readonly(a):
    rep = _report_dir(a, a.files)
    name = "b3-readonly"
    lines, results = [], []
    for path in a.files:
        if not os.path.isfile(path):
            results.append("NOT CHECKED")
            lines.append(f"NOT CHECKED {name}: {path} is not there")
            continue
        mode = os.stat(path).st_mode & 0o7777
        if mode & 0o222:
            results.append("FAIL")
            lines.append(f"FAIL {name}: {path} is writable, mode {mode:04o}")
        else:
            results.append("OK")
            lines.append(f"OK {name}: {path} mode {mode:04o}")
    lines.append(DRY_NOTE)
    return _finish(rep, name, lines, 1 if "FAIL" in results else 2 if "NOT CHECKED" in results else 0)


def main(argv=None):
    ap = argparse.ArgumentParser(description="P11 live steps B3, B5, C2-C3: dry by default, writes only under --work")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("b6-count-check")
    p.set_defaults(fn=b6_count_check)
    p.add_argument("ledger", help="the ledger file (opened read-only)")
    p.add_argument("--panel", help="panel.json as views_build.py writes it")
    p.add_argument("--release", help="release.json as views_build.py writes it")
    for name, fn in (("b3-copy", b3_copy), ("b5-check", b5_check), ("rollback-put-back", rollback_put_back)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        if name != "rollback-put-back":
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
    p = sub.add_parser("b1-export-count")
    p.set_defaults(fn=b1_export_count)
    p.add_argument("export", help="the Active Sprint export saved as a JSON list")
    p.add_argument("--expect", type=int, help="the count the list must have")
    p.add_argument("--report", help="scratch folder for the one report file")
    p = sub.add_parser("b2-no-writer")
    p.set_defaults(fn=b2_no_writer)
    p.add_argument("ledger", help="the ledger file (never opened as a database)")
    p.add_argument("--report", help="scratch folder for the one report file")
    p = sub.add_parser("b3-readonly")
    p.set_defaults(fn=b3_readonly)
    p.add_argument("files", nargs="+", help="the old ledger set: each file must have no write bit")
    p.add_argument("--report", help="scratch folder for the one report file")
    p = sub.add_parser("c1-check")
    p.set_defaults(fn=c1_check)
    p.add_argument("--flag", help="the pause flag file: stopped when it is there")
    p.add_argument("--cron-text", help="the crontab saved as a text file (never the real crontab)")
    p = sub.add_parser("c4-check")
    p.set_defaults(fn=c4_check)
    p.add_argument("ledger", help="the old ledger file (only checked, not opened)")
    p.add_argument("--cron-text", required=True, help="the crontab saved as a text file")
    p.add_argument("--keeper-pattern", required=True, help="text in the Keeper cron line")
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
