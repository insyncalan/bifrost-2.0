"""W5-7: the local pre-CI. ONE command, six steps, scripts only (never a model), same tools as CI where there is one, run under the load gate (-p 70).

    python3 tools/pre_ci.py <facts.json> --repo CLONE [--gate PATH] [--no-gate]

facts.json: {"head": full sha, "base_sha": full sha, "named_tests": ["tests/<file>.py::<name>", ...], "tests_in_change": [...] (optional)}. CLONE is a checkout of the PR head.
Steps (each alone; one failing never hides another):
  1 scan      tools/ci_scan.py (a small port of the clark scan: secrets, secret file names, programs and archives, size, noreply addresses) over BASE..HEAD
  2 honesty   tools/honesty_check.py (no test deleted, no new skip, assert count not lower) and, from the exit check, the two checks that need no later record: named tests in the change, tests first
  3 named     each named test, run alone (unittest -k, engine/tests layout), through the load gate
  4 affected  the test modules of the changed files (a changed engine/<x>/<name>.py runs the test files whose name holds <name>; a changed test file runs itself), through the load gate
  5 py39      every changed .py file compiles on Python 3.9 (python3.9 if the box has one, else the 3.9 grammar of the running Python; the step says which)
  6 smoke     one engine decision through decide.mjs (a new ticket goes to stage 0) and the transitions file parses
--post PR (defect 2215, off by default): after the run, when the result is pass, write ONE comment `PRE-CI <head sha8> pass` on that PR of insyncalan/bifrost-2.0 through the Dum-E writer (issue.comment), so the 'tests run' record exists per head with no hook edit. A fail or not_checked run posts nothing (rc 1 / 2 as without --post).
  The head of the facts must be the git HEAD of CLONE at post time (else rc 2, nothing posted); a step result that is not pass, fail or not_checked, a bad PR number, or a writer that raises, times out or does not answer done/noop is rc 2 with a NOT CHECKED line, never rc 0. Without --post nothing changes: same output, same rc, no writer is imported or called.
  The record is read back by engine/bifrost/gh_facts.py (pre_ci_record: exact sha8, the word pass, a login of the authors file only).
Output: one JSON line {"head", "base", "result": "pass"|"fail"|"not_checked", "steps": {name: {"result", "why"}}, "pr_size"} (pr_size is information, never a failure).
Exit 0 pass; 1 ONLY when a step failed, then a `FAIL <step>` line per failed step is printed last; 2 on any internal error or unreadable input (a traceback exits 2, never 1) or a step not checked (never a pass; a load gate that does not start a run, rc 75, is not checked). Each step prints its result line as it lands.
LIMIT: needs npm ci in engine/xstate first (without it smoke is not_checked; named and affected tests that need node fail with their own error); the tools run are the ones next to this file, so run it from the BASE checkout; the scan is the small port, not the clark scan; "affected" is by file name, not by import."""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import exit_tick  # noqa: E402
SHA = re.compile(r"[0-9a-f]{40}\Z")
NAMED = re.compile(r"tests/(test_[A-Za-z0-9_]+)\.py::(test[A-Za-z0-9_]*)\Z")


BIFROST_REPO = "insyncalan/bifrost-2.0"
PR_NUM = re.compile(r"[1-9][0-9]{0,8}\Z")
RAN = re.compile(r"^Ran ([0-9]{1,9}) tests?\b", re.M)
RESULTS = ("pass", "fail", "not_checked")


def record_body(head, result):
    """-> the comment text `PRE-CI <head sha8> pass`; ValueError for a head that is not 40 lowercase hex or a result that is not exactly pass (only a pass is ever recorded)."""
    if not isinstance(head, str) or not SHA.match(head):
        raise ValueError("the record needs a full 40-hex head")
    if not isinstance(result, str) or result != "pass":
        raise ValueError("only pass is recorded")
    return "PRE-CI %s pass" % head[:8]


def post_record(send, pr, head, result, note=""):
    """Hand the record to the writer: send(op, repo, target, payload, requester, key, reason=...) (dume_client.send in main; a stub in the tests). Nothing is sent for a bad pr, head or result (ValueError);
    a writer that raises (a timeout too) or answers anything but status done/noop is RuntimeError."""
    if not isinstance(pr, str) or not PR_NUM.match(pr):
        raise ValueError("the PR must be a number as text")
    body = record_body(head, result)
    try:
        res = send("issue.comment", BIFROST_REPO, pr, {"body": body}, "pre_ci", "PRECI:%s:%s:%s" % (pr, head, result), reason=("pre-CI result of the exact head" + (" (%s)" % note if note else ""))[:300])
    except Exception as e:
        raise RuntimeError("the writer raised %s" % type(e).__name__)
    st = res.get("status") if isinstance(res, dict) else None
    if st not in ("done", "noop"):
        raise RuntimeError("the writer did not take the record (status %s)" % str(st)[:20])


def run(cmd, cwd=None, env=None, timeout=900):
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()


def step(res, why=""):
    return {"result": res, "why": why[:300]}


def git(repo, *a):
    rc, out = run(["git", "-C", repo, *a])
    if rc:
        raise RuntimeError(f"git {a[0]} failed ({rc})")
    return out


PR_PATH = "/usr/local/bin:/usr/bin:/bin"      # row 2052: the PATH PR code gets; fixed system directories only, none a user can write
PR_ENV_KEEP = ("PATH", "LANG", "LC_ALL", "TZ", "BIFROST_TRANSITIONS")      # row 2038: the only names of this process's env that PR code gets (same list as QA_ENV_KEEP in qa_server/qa_run.sh and ENV_KEEP of bifrost/decide.py plus PATH)


def pr_env(src, home):
    """The env of the child that runs PR code: the allowlisted names of src, a scratch HOME (so the box's gh login is not found) and PYTHONPATH=. ; no token, no gh config dir."""
    env = {k: v for k, v in src.items() if k in PR_ENV_KEEP}
    env.update(HOME=home, PYTHONPATH=".")
    if "PATH" in env:
        env["PATH"] = PR_PATH      # row 2052: fixed system directories only; no node folder is added (the smoke runs node by its absolute path, see run_smoke)
    return env


def run_smoke(repo, home):
    """row 2052 (rule b): the PARENT finds node by absolute path on its OWN PATH (the runner's setup-node node is first there), checks it against .nvmrc, and runs one decision with that absolute path
    under env -i + pr_env (fixed PATH, scratch HOME). A node on the fixed list (a preinstalled /usr/bin/node of another version) can never win. -> (rc, last line)"""
    node = shutil.which("node")
    if not node:
        return 1, "node is not on the PATH of this process"
    node = os.path.abspath(node)
    try:
        want = open(os.path.join(repo, ".nvmrc")).read().strip()
    except OSError:
        return 1, "no .nvmrc to check node against"
    rc, out = run([node, "--version"])
    if rc or out.strip() != "v" + want:
        return 1, "node %s (%s) is not the pinned v%s (.nvmrc)" % (out.strip()[:40], node, want)
    scrub = ["env", "-i"] + ["%s=%s" % kv for kv in sorted(pr_env(os.environ, home).items())]
    req = json.dumps({"state": None, "event": {"type": "TICKET_CREATED"}})
    p = subprocess.run(scrub + [node, "decide.mjs"], cwd=os.path.join(repo, "engine", "xstate"), input=req, capture_output=True, text=True)
    try:
        r = json.loads(p.stdout)
        assert r["ok"] and r["state"]["state"] == "0", r
        json.load(open(os.path.join(repo, "rules", "transitions.json")))
    except (ValueError, KeyError, TypeError, AssertionError, OSError) as e:
        return 1, ("%s %s %s" % (type(e).__name__, e, p.stderr.strip()))[:300]
    return 0, ""


def tested(gate, repo, args):
    """Run a unittest command in CLONE/engine through the gate -> (rc, output); 75 = the gate did not start it.
    The gate runs in this process's env (it logs under HOME); the PR code behind it runs under `env -i` with pr_env only (row 2038)."""
    cmd = ["bash", gate, "-p", "70", "-w", os.environ.get("PRE_CI_WAIT", "600"), "--"] if gate else []
    with tempfile.TemporaryDirectory(prefix="pre_ci_home_") as home:
        scrub = ["env", "-i"] + ["%s=%s" % kv for kv in sorted(pr_env(os.environ, home).items())]
        return run(cmd + scrub + [sys.executable, "-m", "unittest", *args], cwd=os.path.join(repo, "engine"))


def test_step(gate, repo, args, label):
    rc, out = tested(gate, repo, args)
    if rc == 0:      # Hawkeye 2215: rc 0 alone is not a pass; Python < 3.12 runs 0 tests for `-k nomatch` and exits 0
        ran = RAN.findall(out)
        if len(ran) != 1:
            return step("not_checked", f"{label}: the runner printed {len(ran)} 'Ran N tests' lines, not exactly 1")
        if int(ran[0]) == 0:
            return step("not_checked", f"{label}: ran 0 tests")
        return step("pass", f"ran {int(ran[0])} test{'' if int(ran[0]) == 1 else 's'}")
    if rc == 75:
        return step("not_checked", f"{label}: the load gate did not start it")
    return step("fail", f"{label}: " + (out.splitlines() or [""])[-1])


class Steps(dict):
    """the results, each printed as it lands: `<step> <result> <why>`"""
    def __setitem__(self, k, v):
        super().__setitem__(k, v)
        print(f"{k} {v['result']} {v['why']}".rstrip(), flush=True)


def steps(facts, repo, gate):
    head, base = facts["head"], facts["base_sha"]
    s = Steps()
    mb = git(repo, "merge-base", base, head)
    changed = [f for f in git(repo, "diff", "--name-only", "--diff-filter=AMR", mb, head).splitlines() if f]
    # 1 scan
    rc, out = run([sys.executable, os.path.join(HERE, "ci_scan.py"), "--repo", repo, "--base", base, "--head", head])
    s["scan"] = step("pass" if rc == 0 else "fail" if rc == 1 else "not_checked", out if rc else "")
    # 2 honesty + the two exit checks
    rc, out = run([sys.executable, os.path.join(HERE, "honesty_check.py"), "--repo", repo, "--base", base, "--head", head, "--json"])
    why = "" if rc == 0 else "honesty_check exit %d: %s" % (rc, out[:200])
    res = "pass" if rc == 0 else "fail" if rc == 1 else "not_checked"
    sys.path.insert(0, os.path.join(HERE, "..", "engine"))
    from bifrost import exit_check
    ch = exit_check.tests_changed(repo, base, head)
    got = exit_check.exit_check({"head": head, "named_tests": facts.get("named_tests"), "tests_in_change": facts.get("tests_in_change", ch), "tests_changed": ch})
    mine = [f for f in got["failing"] if f["check"] in ("named_tests_in_change", "tests_first")]
    if mine:
        why += "; " + "; ".join(f"{f['check']}: {f['why']}" for f in mine)
        res = "not_checked" if res == "not_checked" else ("fail" if all(not f["why"].startswith(exit_check.NC) for f in mine) or res == "fail" else "not_checked")
    s["honesty"] = step(res, why.strip("; "))
    # 3 named tests
    named, bad, parts = facts.get("named_tests") or [], [], []
    for t in named:
        m = NAMED.match(t) if isinstance(t, str) else None
        if not m:
            bad.append(f"not a named test: {str(t)[:60]}")
            continue
        parts.append(test_step(gate, repo, ["discover", "-s", "tests", "-t", "tests", "-p", m.group(1) + ".py", "-k", m.group(2)], t))
    s["named"] = step("not_checked", "no named tests were given") if not named else step("fail", "; ".join(bad)) if bad else _fold(parts)
    # 4 affected tests
    mods = set()
    all_tests = sorted(f[:-3] for f in os.listdir(os.path.join(repo, "engine", "tests")) if f.startswith("test_") and f.endswith(".py"))
    for f in changed:
        if f.startswith("engine/tests/test_") and f.endswith(".py"):
            mods.add(os.path.basename(f)[:-3])
        elif f.startswith("engine/") and f.endswith((".py", ".mjs")):
            stem = os.path.basename(f).rsplit(".", 1)[0]
            mods |= {t for t in all_tests if stem in t}
    s["affected"] = _fold([test_step(gate, repo, ["discover", "-s", "tests", "-t", "tests", "-p", m + ".py"], m) for m in sorted(mods)]) if mods else step("pass", "no test file is affected")
    # 5 python 3.9
    py = shutil.which("python3.9")
    bad = []
    for f in changed:
        if f.endswith(".py"):
            src = git(repo, "show", f"{head}:{f}")
            try:
                if py:
                    rc, out = _compile39(py, src, f)
                    if rc:
                        bad.append(f"{f}: {out.splitlines()[-1] if out else 'does not compile'}")
                else:
                    ast.parse(src, f, feature_version=(3, 9))
            except SyntaxError as e:
                bad.append(f"{f}:{e.lineno}: {e.msg}")
    s["py39"] = step("fail", "; ".join(bad)) if bad else step("pass", "python3.9" if py else "the 3.9 grammar of the running Python (no python3.9 on this box)")
    # 6 smoke
    if not os.path.isdir(os.path.join(repo, "engine", "xstate", "node_modules")):
        s["smoke"] = step("not_checked", "xstate not installed: run npm ci in engine/xstate")      # a missing prerequisite is never a code failure
    else:
        with tempfile.TemporaryDirectory(prefix="pre_ci_home_") as home:      # row 2052: PR code runs under env -i + pr_env + a scratch HOME here too
            rc, why = run_smoke(repo, home)
        s["smoke"] = step("pass" if rc == 0 else "fail", why)
    size = git(repo, "diff", "--shortstat", mb, head)
    return s, size


def _compile39(py, src, name):
    p = subprocess.run([py, "-c", "import sys; compile(sys.stdin.read(), sys.argv[1], 'exec')", name], input=src, capture_output=True, text=True, timeout=60)
    return p.returncode, (p.stdout + p.stderr).strip()


def _fold(parts):
    for want in ("fail", "not_checked"):
        hit = [p for p in parts if p["result"] == want]
        if hit:
            return step(want, "; ".join(p["why"] for p in hit))
    ran = "; ".join(p["why"] for p in parts if p["why"].startswith("ran "))
    r = step("pass", "; ".join(p["why"] for p in parts if p["why"] and not p["why"].startswith("ran ")))
    if ran:
        r["_ran"] = ran      # the run counts ride along to the writer reason only; never printed (AP1: same JSON line as before)
    return r


def main(argv=None, send=None):
    """Exit 0 all six pass; 1 ONLY when a step failed (then a `FAIL <step>` line per failed step, LAST on stdout); 2 on any internal error, unreadable input or a step not checked."""
    try:
        return _main(list(sys.argv[1:] if argv is None else argv), send)
    except Exception as e:      # a traceback must never read as a failed step
        import traceback
        traceback.print_exc(file=sys.stderr)
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2


def _main(argv, send=None):
    gate, repo, post = os.path.join(HERE, "qa_server", "loadgate.sh"), None, None
    try:
        if "--post" in argv:
            i = argv.index("--post")
            post = argv[i + 1]
            del argv[i:i + 2]
            if not PR_NUM.match(post):
                raise ValueError("--post needs a PR number")
        if "--repo" in argv:
            i = argv.index("--repo")
            repo = argv[i + 1]
            del argv[i:i + 2]
        if "--gate" in argv:
            i = argv.index("--gate")
            gate = argv[i + 1]
            del argv[i:i + 2]
        if "--no-gate" in argv:
            argv.remove("--no-gate")
            gate = None
        if len(argv) != 1 or not repo:
            raise ValueError("usage: python3 tools/pre_ci.py <facts.json> --repo CLONE [--gate PATH] [--no-gate]")
        with open(exit_tick.open_regular(argv[0], os.O_RDONLY), encoding="utf-8") as fh:      # a FIFO or a symlink is refused before it can block
            facts = json.load(fh)
        if not isinstance(facts, dict) or not all(isinstance(facts.get(k), str) and SHA.match(facts[k]) for k in ("head", "base_sha")):
            raise ValueError("the facts need head and base_sha as full shas")
        s, size = steps(facts, repo, gate)
    except (ValueError, IndexError, OSError, RuntimeError, subprocess.SubprocessError) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if not s:
        print("NOT CHECKED: no step result at all; nothing was posted", file=sys.stderr)
        return 2
    if post is not None and any(v.get("result") not in RESULTS for v in s.values()):      # an odd step result is never folded into a pass that gets posted
        print("NOT CHECKED: a step result is not pass, fail or not_checked; nothing was posted", file=sys.stderr)
        return 2
    res = "fail" if any(v["result"] == "fail" for v in s.values()) else "not_checked" if any(v["result"] == "not_checked" for v in s.values()) else "pass"
    print(json.dumps({"head": facts["head"], "base": facts["base_sha"], "result": res, "steps": {k: {a: b for a, b in v.items() if a != "_ran"} for k, v in s.items()}, "pr_size": size}, sort_keys=True))
    for k, v in s.items():
        if v["result"] == "fail":
            print(f"FAIL {k}")
    if post is not None and res == "pass":
        try:
            now = git(repo, "rev-parse", "HEAD")
            if now != facts["head"]:
                raise ValueError("the head moved: the run tested %s, CLONE is at %s" % (facts["head"][:8], now[:8]))
            if send is None:
                sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
                import dume_client      # same import as board_apply.live_client
                send = dume_client.send
            note = "; ".join("%s %s" % (k, s[k].get("_ran") or s[k]["why"]) for k in ("named", "affected") if k in s and str(s[k].get("_ran") or s[k].get("why", "")).startswith("ran "))
            post_record(send, post, facts["head"], res, note)
        except (ValueError, RuntimeError, ImportError) as e:
            print(f"NOT CHECKED: the record was not written: {e}", file=sys.stderr)
            return 2
    return {"pass": 0, "fail": 1}.get(res, 2)


if __name__ == "__main__":
    sys.exit(main())
