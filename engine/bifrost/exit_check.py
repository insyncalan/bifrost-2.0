"""W5-2, Build -> QA exit check (design v2.0, "Stage 2 Build -> 3 QA"). Scripts only: nothing here asks a model, runs a test or writes the ledger.
Five checks on the head the done signal names: (1) the PR is marked Ready for QA on this head and linked to the ticket, (2) every named test is in the change,
(3) tests-first proof: every named test is added or changed in the diff (read from git; no run on the base sha), (4) pre-CI green on this head, (5) the scan is clean.
A fact that was not gathered fails its check as "not checked": never a pass. Named tests are "tests/<file>.py::<name>" (the path from engine/).

    python3 -m bifrost.exit_check <facts.json> [--repo CLONE]      exit 0 pass, 1 fail, 2 could not run; prints {"result", "failing"} as JSON

--repo reads tests_changed from git (merge base of facts.base_sha and head, to head) and replaces a tests_changed in the file.
LIMIT: two classes holding one test name in a file collapse to one entry; async tests are not walked; a renamed file counts all its tests as new; the same test name in another file is told apart by its path only."""
import ast
import json
import re
import subprocess
import sys

try:
    from . import regfile
except ImportError:      # run as a script: python3 engine/bifrost/exit_check.py
    import regfile

SHA = re.compile(r"[0-9a-f]{40}\Z")
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*\Z")
NC = "not checked: "


def _git(repo, *args, ok=(0,)):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=120)
    if p.returncode not in ok:
        raise RuntimeError(f"git {args[0]} failed ({p.returncode}): {p.stderr.strip()[:200]}")
    return p.returncode, p.stdout.strip()


def _ref(x):
    if not isinstance(x, str) or not REF.match(x) or ".." in x:
        raise RuntimeError(f"not a branch name or sha: {str(x)[:40]!r}")
    return x


def tests_changed(repo, base, head):
    """Test functions added or changed under engine/tests between the merge base and the head -> sorted ["tests/<file>.py::<name>"]."""
    base, head = _ref(base), _ref(head)
    mb = _git(repo, "merge-base", base, head)[1]
    out = set()
    for line in _git(repo, "diff", "--name-only", mb, head, "--", "engine/tests")[1].splitlines():
        if not line.endswith(".py"):
            continue

        def funcs(ref):
            code, src = _git(repo, "show", f"{ref}:{line}", ok=(0, 128))
            if code or not src:
                return {}
            try:
                tree = ast.parse(src)
            except SyntaxError:
                return {}
            return {n.name: ast.get_source_segment(src, n) for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test")}
        before, after = funcs(mb), funcs(head)
        out |= {f"{line[len('engine/'):]}::{n}" for n, body in after.items() if before.get(n) != body}
    return sorted(out)


def base_is_merge_base(repo, base, head):
    """AP1 (row 2180): fetch origin, then base must be `git merge-base origin/main head`, else RuntimeError ("not checked: ..."). A repo with no `origin/main` ref at all (no remote: a stub or a mirror) is not compared (LIMIT)."""
    base, head = _ref(base), _ref(head)
    if _git(repo, "remote", "get-url", "origin", ok=(0, 2, 128))[0] == 0:
        _git(repo, "fetch", "-q", "origin")
    if _git(repo, "rev-parse", "--verify", "-q", "origin/main", ok=(0, 1))[0] != 0:
        return
    want = _git(repo, "merge-base", "origin/main", head)[1]
    if _git(repo, "rev-parse", base)[1] != want:
        raise RuntimeError("not checked: base_sha is not the merge-base of origin/main and the head (stale base)")


def _has_ticket(v):
    """a ticket that was given: a non-blank str or a plain int (not bool); None, the string "None" and the like are not"""
    if isinstance(v, bool) or v is None:
        return False
    return (isinstance(v, int)) or (isinstance(v, str) and bool(v.strip()) and v != "None")


def exit_check(f):
    """f: ticket, head, ready_for_qa {head, pr, ticket}, named_tests, tests_in_change, tests_changed, pre_ci {head, result}, scan {head, result}.
    -> {"result": "pass" | "fail", "failing": [{"check", "why"}], "head", "pr", "actor", "time"}: the last four echo the done signal (the PR, the head, who gave it and when);
    one that was not given is "not checked: ...", never invented."""
    head, bad = f.get("head"), []
    known = isinstance(head, str) and bool(SHA.match(head))                # no head is never a match: None equals None proves nothing

    def no(check, why):
        bad.append({"check": check, "why": why})
    sig = f.get("ready_for_qa")
    if not known:
        no("done_signal", NC + "the head is not a full sha")
    elif not sig:
        no("done_signal", "the PR is not marked Ready for QA")
    elif sig.get("head") != head:
        no("done_signal", f"Ready for QA was given on {str(sig.get('head'))[:8]}, not on this head")
    elif not _has_ticket(sig.get("ticket")) or not _has_ticket(f.get("ticket")):
        no("done_signal", NC + "the ticket is missing on the done signal or on the facts")     # None equals None proves nothing
    elif not sig.get("pr") or str(sig.get("ticket")) != str(f.get("ticket")):
        no("done_signal", "the PR is not linked to the ticket")
    named = f.get("named_tests")
    named = named if isinstance(named, list) and named else []
    if not named:
        no("named_tests_in_change", NC + "the ticket's named tests were not read")
    else:
        gone = [t for t in named if t not in set(f.get("tests_in_change") or [])]
        if gone:
            no("named_tests_in_change", "not in the change: " + ", ".join(gone))
    changed = f.get("tests_changed")
    if not named or not isinstance(changed, list):
        no("tests_first", NC + "the named tests or the tests changed in the diff were not read")
    else:
        missing = [t for t in named if t not in set(changed)]
        if missing:
            no("tests_first", "not added or changed in the diff: " + ", ".join(missing))
    for key, check, want in (("pre_ci", "pre_ci_green", "pass"), ("scan", "scan_clean", "clean")):
        rec = f.get(key)
        if not known or not isinstance(rec, dict):
            no(check, NC + "no record for this head")
        elif rec.get("head") != head:
            no(check, f"the record is of {str(rec.get('head'))[:8]}, an other head")
        elif rec.get("result") != want:
            no(check, f"{key}: {rec.get('result')}")
    def echo(v, what):
        return v if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip() else NC + what + " not given"
    sig = sig if isinstance(sig, dict) else {}
    return {"result": "fail" if bad else "pass", "failing": bad, "head": head if known else NC + "no head", "pr": echo(sig.get("pr"), "the PR"),
            "actor": echo(sig.get("actor"), "the actor"), "time": echo(sig.get("time"), "the time")}


def build_event(got):
    """The BUILD_EXIT_CHECKED event body for ledger.submit, pass and fail alike: the PR, head, actor and time of the done signal go in `evidence`."""
    return {"type": "BUILD_EXIT_CHECKED", "result": got["result"], "head": got["head"], "evidence": {"pr": got["pr"], "actor": got["actor"], "time": got["time"]}}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        repo = None
        if "--repo" in argv:
            i = argv.index("--repo")
            repo = argv[i + 1]
            del argv[i:i + 2]
        if len(argv) != 1:
            raise ValueError("usage: python3 -m bifrost.exit_check <facts.json> [--repo CLONE]")
        f = json.loads(regfile.read_regular_text(argv[0]))
        if not isinstance(f, dict):
            raise ValueError("the facts file must hold a JSON object")
        if repo:
            base_is_merge_base(repo, f.get("base_sha"), f.get("head"))
            f = dict(f, tests_changed=tests_changed(repo, f.get("base_sha"), f.get("head")))
        got = exit_check(f)
    except (ValueError, IndexError, OSError, RuntimeError, subprocess.SubprocessError, AttributeError, TypeError, KeyError, RecursionError) as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(json.dumps(got, sort_keys=True))
    return 0 if got["result"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
