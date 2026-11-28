"""p10_tower_run.py: P10 done items D5 and D8, run on the tower with ONE command; prints one line per item: `D5 PASS|FAIL|NOT CHECKED <reason>`, then `D8 ...`.
Exit 0 only when both pass, 2 when any item is not checked, else 1. stdlib only.
It runs the two real commands of docs/p10-views/done.json (D8: views_build.py && views_check.py, then D5: views_sidebyside.py on the file D8 wrote), reads their exit codes AND
the `expected` text of D5 and D8 from that file, and passes an item only when the exit code is accepted and the expected text is found in the output.
It never edits done.json and never ticks anything: a non-builder ticks.
  usage: p10_tower_run.py --db LEDGER.db --old-release PATH --views-dir DIR [--rows 20] [--python PATH] [--reuse]"""
import json
import os
import re
import shlex
import subprocess
import sys

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(ENGINE)
DONE_JSON = os.path.join(os.path.dirname(ENGINE), "docs", "p10-views", "done.json")
PASS, FAIL, NC = "PASS", "FAIL", "NOT CHECKED"


def real_runner(cmd, cwd):
    """-> (exit code, stdout + stderr). Raises OSError / TimeoutExpired: the caller says NOT CHECKED."""
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=1800)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def load_expected(done_json=None):
    items = {i["id"]: i for i in json.load(open(done_json or DONE_JSON))["items"]}
    return items["D5"]["expected"], items["D8"]["expected"]


def accepted_exits(expected):
    """D5 says `exit 0 or 1`; D8 says `exits 0`. Read from the text, not guessed."""
    m = re.search(r"\bexit (\d) or (\d)\b", expected)
    return {int(m.group(1)), int(m.group(2))} if m else {0}


def template(expected, which, subs):
    """The first single-quoted phrase of the expected text that holds `which`, as a regex: N and M are numbers (N is the row count when subs says so), <VIEWS_DIR> is the directory."""
    for q in re.findall(r"'([^']+)'", expected):
        if which in q:
            rx = re.escape(q)
            for k, v in subs.items():
                rx = rx.replace(re.escape(k), v)
            return rx
    return None


def judge(rc, out, ok_exits, rx, last_line=False, no_fail=False):
    if rc == 2:
        return NC, "exit 2 (the command says not checked): %s" % (out.strip().splitlines() or [""])[-1]
    if rc not in ok_exits:
        return FAIL, "exit %s, accepted %s" % (rc, sorted(ok_exits))
    if rx is None:
        return NC, "the expected text of done.json has no phrase this script can look for"
    lines = [x for x in out.splitlines() if x.strip()]
    hit = re.fullmatch(rx, lines[-1].strip()) if (last_line and lines) else (None if last_line else re.search(rx, out))
    if not hit:
        return FAIL, "exit %s but the expected text /%s/ is not %s" % (rc, rx, "the last line" if last_line else "in the output")
    if no_fail and re.search(r"\bFAIL\b", out):
        return FAIL, "exit %s but the output holds a FAIL line" % rc
    return PASS, "exit %s and the expected text was found" % rc


def required_rows(expected):
    """D5 says `N = 20`: read the number from the text; 20 when it names none."""
    m = re.search(r"\bN = (\d+)", expected)
    return int(m.group(1)) if m else 20


def under(path, root):
    p, r = os.path.realpath(path), os.path.realpath(root)
    return p == r or p.startswith(r + os.sep)


def run(argv, runner=real_runner, out=print, done_json=None, engine=ENGINE, repo=REPO):
    a = list(argv)

    def arg(k, d=None):
        return a[a.index(k) + 1] if k in a and a.index(k) + 1 < len(a) else d
    db, old, vdir, rows, py = arg("--db"), arg("--old-release"), arg("--views-dir"), arg("--rows", "20"), arg("--python", sys.executable)
    if not (db and old and vdir) or not re.fullmatch(r"[0-9]+", rows) or int(rows) < 1:
        out("usage: p10_tower_run.py --db LEDGER.db --old-release PATH --views-dir DIR [--rows 20] [--python PATH] [--reuse]")
        out("D5 NOT CHECKED no or bad arguments")
        out("D8 NOT CHECKED no or bad arguments")
        return 2
    if under(vdir, repo):
        out("refused: --views-dir %s is inside the repo %s (private release data must not land in it)" % (vdir, repo))
        out("D5 NOT CHECKED views dir inside the repo")
        out("D8 NOT CHECKED views dir inside the repo")
        return 2
    rows = str(int(rows))
    exp5, exp8 = load_expected(done_json)
    res = {}
    built = False
    if os.path.exists(vdir) and not os.path.isdir(vdir):
        res["D5"] = res["D8"] = (NC, "%s is not a directory" % vdir)
    elif os.path.isdir(vdir) and os.listdir(vdir) and "--reuse" not in a:
        res["D5"] = res["D8"] = (NC, "refused: %s is not empty (pass --reuse to use it)" % vdir)
    elif not os.path.isfile(db):
        res["D8"] = (NC, "ledger db %s does not exist" % db)
    else:
        os.makedirs(vdir, exist_ok=True)

    def go(cmd):
        out("RUN (cd %s && %s)" % (shlex.quote(engine), shlex.join(cmd)))
        try:
            return runner(cmd, engine)
        except (OSError, subprocess.TimeoutExpired) as e:          # cannot run or timed out = not checked
            return None, "cannot run: %s" % type(e).__name__
    if "D8" not in res:
        b = [py, "tower/views_build.py", "--db", db, "--out", vdir]
        c = [py, "tower/views_check.py", "--db", db, "--views", vdir]
        rc, o1 = go(b)
        if rc is None:
            res["D8"] = (NC, o1)
        else:
            v = judge(rc, o1, accepted_exits(exp8), template(exp8, "<VIEWS_DIR>", {"N": r"\d+", "<VIEWS_DIR>": re.escape(vdir)}))
            built = v[0] == PASS
            if v[0] == PASS:                                            # `&&`: the check runs only after the build exited 0
                rc2, o2 = go(c)
                v = (NC, o2) if rc2 is None else judge(rc2, o2, accepted_exits(exp8), r"", no_fail=True)
            res["D8"] = v
    if "D5" not in res:
        new = os.path.join(vdir, "release.json")
        if not os.path.isfile(old):
            res["D5"] = (NC, "old release file %s does not exist" % old)
        elif not os.path.isfile(new):
            res["D5"] = (NC, "new release file %s does not exist (D8 did not write it)" % new)
        elif "--reuse" in a and not built:
            res["D5"] = (NC, "--reuse: this run did not build %s, so it cannot show release.json belongs to this run" % new)
        elif int(rows) != required_rows(exp5):
            res["D5"] = (FAIL, "--rows %s but done.json expects N = %d" % (rows, required_rows(exp5)))
        else:
            rc, o = go([py, "tower/views_sidebyside.py", "--old", old, "--new", new, "--rows", rows])
            res["D5"] = (NC, o) if rc is None else judge(rc, o, accepted_exits(exp5), template(exp5, "N rows", {"N": rows, "M": r"\d+"}), last_line=True)
    for k in ("D5", "D8"):
        out("%s %s %s" % (k, res[k][0], res[k][1]))
    st = [res[k][0] for k in ("D5", "D8")]
    return 0 if st == [PASS, PASS] else 2 if NC in st else 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
