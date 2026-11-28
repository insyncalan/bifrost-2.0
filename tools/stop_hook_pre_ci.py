"""W10-3, the Stop hook that runs pre-CI When the agent tries to stop: run the pre-CI command; exit 0 = allow, exit 1 with at least one line starting "FAIL <step>" = BLOCK the stop and
name every failing step (all "FAIL " lines of the whole output); exit 1 with no such line (a crash with a traceback) and anything else (exit 2, a crash, a timeout, no command) = "not checked": allow and say so, never a pass and never a block on a guess.
After 8 blocks in a row the stop is allowed with a note (the loop cap, DEV-RULES-13 R13; Claude Code ends the turn after 8 consecutive blocks too). A green run resets the count, and so does a stop that
is not a continuation (stop_hook_active false): only consecutive blocks are counted.
    python3 tools/stop_hook_pre_ci.py [--cmd "<command>"] [--state DIR] [--timeout SECONDS]      hook JSON on stdin; prints {"decision": "block", "reason": ...} to block, else nothing
In the command, {facts} becomes a facts.json the hook writes from git into a private temporary folder that is removed when the run ends (nothing of it stays in the state folder) (head = HEAD, base_sha = origin/main, named_tests = the test functions added or changed under engine/tests since the merge base (the pre-CI's own rule); not derivable = not checked) and {repo} the session folder. The command runs with that folder as its working directory, EVERY command does, not only one with placeholders, so a relative path in PRE_CI_CMD or --cmd resolves against the session folder. Write the placeholders bare, never inside quotes: each is shell-quoted by the hook (shlex), a quote around it would break it. GREEN THEREFORE MEANS: the tests changed on this branch pass, NOT the ticket's named tests (those are the PR flow, the W5-2 exit check). The "FAIL <step>" line format is the 28-11 ruling, not read from pre_ci.py. The command is split with shlex and run without a shell: pipes and env settings in PRE_CI_CMD do not work.
After the 8th allow the count stays at 8 until a green run or a stop that is not a continuation resets it. Standard library only; in the state folder it writes only the counter file <state>/<session id>.count (atomic); the facts file is a private temporary one removed after each run.
Hook format (relayed 28-11 from a read of code.claude.com/docs/en/hooks.md by a Sonnet agent, the last 1,722 characters unread; I did not read the page): stdin JSON has session_id, transcript_path, cwd,
hook_event_name, stop_hook_active (true when Claude is already continuing from a stop hook) and last_assistant_message; block = exit 2 (stderr goes to Claude) or exit 0 with stdout {"decision": "block",
"reason": text}; no output and exit 0 = allow. This script uses the JSON form. Register: settings.json hooks.Stop[].hooks[] = {type: command, command, timeout}, no matcher (hook-file edit: not in this PR).
NOT CHECKED: pre_ci.py is plan row W5-7 and is not on main, so its real name, flags, exit codes and output are not known: the command comes from PRE_CI_CMD or --cmd (wire it when it lands), the 0 / 1 /
other exit contract is the design's, and the failing names are its "FAIL " lines."""
import ast
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile

CAP = 8
TIMEOUT = 300


def _count(path):
    try:
        with open(path, encoding="utf-8") as fh:
            n = int(fh.read().strip())
        return n if n >= 0 else 0
    except (OSError, ValueError):
        return 0


def _write(path, n):
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(str(n))
        os.replace(tmp, path)
    except OSError:
        pass                                                       # an unwritable counter: the next run reads 0, the cap still ends a loop that does write


def _git(repo, *args):
    q = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=30)
    return q.returncode, q.stdout


def _test_bodies(repo, ref, path):
    """{name: source} of the test* functions of PATH at REF ({} when the file is not there or does not parse)."""
    code, src = _git(repo, "show", f"{ref}:{path}")
    if code or not src:
        return {}
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return {}
    return {n.name: ast.get_source_segment(src, n) for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test")}


def _changed_tests(repo, base, head):
    """The test functions ADDED OR CHANGED under engine/tests between the merge base of BASE and HEAD and HEAD, as "tests/<file>.py::<name>" (the pre-CI's format), sorted: the
    same rule as tools/pre_ci.py (exit_check.tests_changed), so every name is "in the change" for its honesty step. A test that is in a changed file but untouched is NOT listed. [] when none or when git cannot say."""
    try:
        code, mb = _git(repo, "merge-base", base, head)
        if code:
            return []
        mb = mb.strip()
        code, names = _git(repo, "diff", "--name-only", mb, head, "--", "engine/tests")
        if code:
            return []
        out = set()
        for path in names.splitlines():
            if path.endswith(".py"):
                before, after = _test_bodies(repo, mb, path), _test_bodies(repo, head, path)
                out |= {f"{path[len('engine/'):]}::{n}" for n, body in after.items() if before.get(n) != body}
        return sorted(out)
    except (OSError, subprocess.TimeoutExpired):
        return []


def _facts(repo, tmp):
    """Write facts.json from git in REPO -> (path, None) or (None, why): head = HEAD, base_sha = origin/main, both full 40-hex. A field git cannot give is not checked, never a fail."""
    sha = {}
    for key, rev in (("head", "HEAD"), ("base_sha", "origin/main")):
        try:
            q = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "-q", rev], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None, f"git could not run for {key}"
        out = q.stdout.strip()
        if q.returncode or not re.fullmatch(r"[0-9a-f]{40}", out):
            return None, f"{key} ({rev}) is not available in {repo}"
        sha[key] = out
    named = _changed_tests(repo, sha["base_sha"], sha["head"])
    if named:
        sha["named_tests"] = named                                 # none changed: the field is left out, the pre-CI says not checked
    path = os.path.join(tmp, "facts.json")
    try:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as fh:
            json.dump(sha, fh)
    except OSError as e:
        return None, f"facts file not written ({type(e).__name__})"
    return path, None


def decide(hook_in, cmd, state_dir, timeout=TIMEOUT):
    """-> (block_reason or None, note or None). block_reason is None when the stop is allowed; note is for stderr."""
    sid = hook_in.get("session_id") if isinstance(hook_in, dict) else None
    if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", sid):
        return None, "not checked: the hook input has no usable session id"
    if not cmd:
        return None, "not checked: no pre-CI command is set (PRE_CI_CMD or --cmd)"
    counter = os.path.join(state_dir, f"{sid}.count")
    if hook_in.get("stop_hook_active") is not True:
        _write(counter, 0)                                         # not a continuation of a stop hook: a new chain of blocks starts
    repo = hook_in.get("cwd") if isinstance(hook_in.get("cwd"), str) and os.path.isdir(hook_in.get("cwd")) else os.getcwd()
    tmp = tempfile.TemporaryDirectory(prefix="stop-hook-facts-")   # the facts file lives here (0700 folder, file 0600) and is removed on every path out
    try:
        if "{facts}" in cmd or "{repo}" in cmd:
            facts, why = _facts(repo, tmp.name)
            if why:
                return None, f"not checked: {why}"
            cmd = cmd.replace("{facts}", shlex.quote(facts)).replace("{repo}", shlex.quote(repo))
        try:
            p = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=timeout, cwd=repo)
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            return None, f"not checked: pre-CI did not run ({type(e).__name__})"
    finally:
        tmp.cleanup()
    if p.returncode == 0:
        _write(counter, 0)
        return None, None
    if p.returncode != 1:
        return None, f"not checked: pre-CI exited {p.returncode}"
    steps = [ln.strip() for ln in ((p.stdout or "") + "\n" + (p.stderr or "")).splitlines() if ln.startswith("FAIL ")]
    if not steps:
        return None, "not checked: pre-CI exited 1 with no FAIL line (a crash, not a failing step)"
    n = _count(counter)
    names = "\n".join(steps)
    if n >= CAP:
        return None, f"stop allowed after {CAP} blocks, pre-CI still failing:\n{names}"
    _write(counter, n + 1)
    return f"pre-CI failed (block {n + 1} of {CAP}). Fix these steps, then stop again:\n{names}", None


def main(argv, stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr):
    args = {"--cmd": os.environ.get("PRE_CI_CMD", ""), "--state": os.path.join(tempfile.gettempdir(), "stop-hook-pre-ci"), "--timeout": str(TIMEOUT)}
    it = iter(argv)
    for a in it:
        if a in args:
            args[a] = next(it, args[a])
    try:
        hook_in = json.loads(stdin.read() or "{}")
        timeout = int(args["--timeout"])
        os.makedirs(args["--state"], exist_ok=True)
    except (ValueError, OSError):
        stderr.write("not checked: the hook input, the timeout or the state folder was not usable\n")
        return 0
    reason, note = decide(hook_in, args["--cmd"], args["--state"], timeout)
    if note:
        stderr.write(note + "\n")
    if reason:
        stdout.write(json.dumps({"decision": "block", "reason": reason}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
