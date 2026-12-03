#!/usr/bin/env python3
"""qa_scope (row N17, clark-plan 2012, G11): the producer of the `scope` check line of the QA chain. It reads the facts file that tools/qa_facts_make.py wrote (row N7b), derives the files the ticket put
in scope from the ticket body (`## Scope in and out`, the `In:` line and the DoD test ids) and the files the head really changes (git diff in start.repo), and adds ONE `scope` line per ticket to the `order`
and `apply` lines of the facts. Dry first, fail closed, no new tick.

    python3 tools/qa_scope.py --facts FILE [--write]

Runs in the same wrapper pass as qa_facts_make, after it (N7b rewrites the whole file each run) and before qa_tick. Never turns the apply or any live switch on.
Per ticket: the line is qa_results.result("scope", code, {ok, ticket, changed, extra}, ...): every changed file named in the body (or a DoD test file, or under a named directory) and none guarded = pass;
a file outside = `extra` (code 1: still a pass that carries extra_files, the read is then required); a guarded path (GUARDED) is always extra. This tool never writes a fail.
Anything it cannot read (no body, bad head, no repo, base that is not `git merge-base origin/main <head>`, git failure, empty diff, no In paths, not exactly one Scope section and one In: line, too large input)
is NOT CHECKED for that ticket: no scope line, and a scope line already in the file for it is dropped. Dry is the default: it prints and writes nothing. --write rewrites the whole file (temp file, fsync,
os.replace, 0600) and only if the file did not change since it was read.
Exit 0 = all done, 1 = a REFUSED, 2 = anything NOT CHECKED. Every printed line goes through exit_tick.safe_line.
LIMIT: not run against a live facts file or a live checkout of the box (NOT CHECKED); start.repo must be a checkout that has the head and origin/main; the tower mirror is not used.
LIMIT: the In text is written by the ticket author; the brake is that any extra file requires the read. No fail rule (a path of the Out text touched by the diff is not a fail here)."""
import argparse
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import qa_feed, qa_named, qa_results  # noqa: E402
import exit_tick  # noqa: E402

GUARDED = (".github/", "CODEOWNERS", "tools/qa_server/", "engine/bifrost/qa", "tools/qa_scope.py", "tools/qa_tick.py", "tools/qa_facts_make.py", "tools/qa_submit.py", "tools/qa_tick_run.py", "tools/exit_tick.py")
GUARDED_FILES = frozenset(g for g in GUARDED if g.endswith(".py") and g.startswith("tools/"))
MAX_FACTS = 16 << 20
MAX_BODY = 1 << 20
MAX_DIFF_PATHS = 2000
MAX_PATH = 300
MAX_IN_PATHS = 200
MAX_GIT = 8 << 20
GIT_TIMEOUT = 120
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
HEADING = re.compile(r"##[ \t]+scope in and out[ \t]*\Z", re.I)
STOP = ("Facts", "Out:", "Rule used")
CUT = re.compile(r"\. (?=[A-Z])")


class NotChecked(Exception):
    pass


class TooLarge(NotChecked):
    pass


def _git(args, repo):
    """-> the stdout text of `git -C repo <args>`; raises on failure, timeout or output over MAX_GIT (a read; never read to the end)."""
    p = subprocess.Popen(["git", "-C", repo] + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    box = []

    def rd():
        try:
            box.append(p.stdout.read(MAX_GIT + 1))
        except Exception as ex:
            box.append(ex)
    t = threading.Thread(target=rd, daemon=True)
    deadline = time.monotonic() + GIT_TIMEOUT
    try:
        t.start()
        t.join(GIT_TIMEOUT)
        if t.is_alive():
            p.kill()
            t.join()
            raise NotChecked("git timed out")
        data = box[0] if box else b""
        if not isinstance(data, bytes):
            raise NotChecked("git output not read")
        if len(data) > MAX_GIT:
            raise TooLarge("git output over the limit")
        try:
            p.wait(timeout=max(0.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise NotChecked("git timed out")
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
            t.join()
        p.stdout.close()
    if p.returncode != 0:
        raise NotChecked("git exit %d" % p.returncode)
    return data.decode("utf-8", "surrogateescape")


def git_merge_base(repo, head):
    out = _git(["merge-base", "origin/main", head], repo).strip()
    if not out:
        raise NotChecked("no merge-base")
    return out


def git_numstat(repo, base, head):
    return _git(["diff", "--numstat", "-z", "--no-renames", "%s...%s" % (base, head)], repo)


def body_in_text(body):
    """-> the In text of the ONE Scope section. Raises NotChecked (the count of sections or In: lines)."""
    fence, secs, cur = False, [], None
    for ln in body.splitlines():
        if ln.lstrip().startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        if ln.startswith("## ") or ln.rstrip() == "##":
            cur = [] if HEADING.match(ln) else None
            if cur is not None:
                secs.append(cur)
            continue
        if cur is not None:
            cur.append(ln)
    if len(secs) != 1:
        raise NotChecked("the body has %d Scope sections" % len(secs))
    sec = secs[0]
    idx = [i for i, ln in enumerate(sec) if ln.startswith("In:")]
    if len(idx) != 1:
        raise NotChecked("the body has %d In: lines" % len(idx))
    text = [sec[idx[0]][3:]]
    for ln in sec[idx[0] + 1:]:
        if not ln.strip() or ln.startswith(STOP):
            break
        text.append(ln)
    return CUT.split(" ".join(text), 1)[0]


def _clean(tok):
    return tok.strip().strip("()[]<>\"'").strip("`").rstrip(".,;:").strip()


def in_paths(body):
    """-> (paths, [entries not taken as a path]). Raises NotChecked."""
    text = body_in_text(body)
    paths, odd = [], []
    for raw in re.split(r"[\s,]+", text):
        tick = raw.strip("()[]<>\"'.,;:").startswith("`")
        t = _clean(raw)
        if not t or "(" in raw and not t:
            continue
        if "/" not in t and not (tick and "." in t.strip(".")):
            continue
        segs = [s for s in t.split("/") if s]
        bad = (t in (".", "/", "*") or ".." in t or "*" in t or "//" in t or "://" in t or t.startswith("/") or (t.endswith("/") and len(segs) < 2) or not segs
               or t.strip(".") == "")
        if bad:
            odd.append(t)
        elif t not in paths:
            paths.append(t)
    for i in qa_named.dod_ids(body):
        f = i.split("::")[0].strip()
        if f.endswith(".py") and "/" in f and ".." not in f and f not in paths:
            paths.append(f)
    if not paths:
        raise NotChecked("no In paths")
    if len(paths) > MAX_IN_PATHS:
        raise TooLarge("too large: %d In paths" % len(paths))
    return paths, odd


def guarded(p):
    return p.startswith(".github/") or p == "CODEOWNERS" or p.endswith("/CODEOWNERS") or p.startswith("tools/qa_server/") or p.startswith("engine/bifrost/qa") or p in GUARDED_FILES


def in_scope(p, named):
    return any(p == n or (n.endswith("/") and p.startswith(n)) for n in named)


def _steps(e):
    got = []
    for s in ("order", "apply"):
        st = e.get(s)
        if not isinstance(st, dict) or not isinstance(st.get("lines"), list):
            raise NotChecked("no %s lines" % s)
        got.append(st)
    return got


def _ticket(t, e, now, merge_base, numstat):
    """-> (the scope line, [printed words]) or raises NotChecked. The order and apply lines are changed by the caller."""
    start, named = e.get("start"), e.get("named")
    body = named.get("body") if isinstance(named, dict) else None
    if not isinstance(body, str) or not body.strip():
        raise NotChecked("no body")
    head = start.get("head") if isinstance(start, dict) else None
    if not isinstance(head, str) or not SHA40.match(head):
        raise NotChecked("no head")
    repo = start.get("repo")
    if not isinstance(repo, str) or not repo.strip():
        raise NotChecked("no repo")
    if len(body) > MAX_BODY or len(body.encode("utf-8", "replace")) > MAX_BODY:
        raise TooLarge("too large: the body is over 1 MiB")
    paths, odd = in_paths(body)
    try:
        base = merge_base(repo, head)
    except TooLarge:
        raise
    except Exception:
        raise NotChecked("diff not read")
    if not isinstance(base, str) or start.get("base") != base:
        raise NotChecked("base differs")
    try:
        _, changed = qa_feed.parse_numstat(numstat(repo, base, head))
    except TooLarge:
        raise
    except Exception:
        raise NotChecked("diff not read")
    if not changed:
        raise NotChecked("empty diff")
    if len(changed) > MAX_DIFF_PATHS or any(len(p) > MAX_PATH or "\n" in p or "\r" in p for p in changed):
        raise TooLarge("too large: the diff")
    changed = sorted(set(changed))
    extra = [p for p in changed if guarded(p) or not in_scope(p, paths)]
    code = 1 if extra else 0
    iso = datetime.fromtimestamp(now, timezone.utc).isoformat()
    line = qa_results.result("scope", code, {"ok": not extra, "ticket": t, "changed": changed, "extra": extra}, t, head, int(now), iso)
    if not isinstance(line, dict) or line.get("result") != "pass":
        raise NotChecked("the line was not made")
    word = "ticket %s: scope pass, %d changed, 0 extra" % (t, len(changed)) if not extra else \
        "ticket %s: scope pass with extra, %d changed, %d extra (the read is required)" % (t, len(changed), len(extra))
    if odd:
        word += "; not taken as a path: " + ", ".join(odd)
    return line, word


def _read(path):
    """-> (the parsed object, (ino, size, mtime_ns)). Raises OSError/ValueError for a REFUSED file, NotChecked for unreadable content."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FACTS:
            raise ValueError("not a regular file")
        raw = b""
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            raw += chunk
            if len(raw) > MAX_FACTS:
                raise ValueError("too big")
    finally:
        os.close(fd)
    def _no(x):
        raise ValueError("constant " + x)
    try:
        obj = json.loads(raw.decode("utf-8"), parse_constant=_no)
    except RecursionError:
        raise NotChecked("--facts is nested too deep")
    except (UnicodeDecodeError, ValueError) as e:
        raise NotChecked("--facts is not readable json (%s)" % type(e).__name__)
    if not isinstance(obj, dict):
        raise NotChecked("--facts is not an object of ticket -> facts")
    return obj, (st.st_ino, st.st_size, st.st_mtime_ns)


def _write(path, obj, key):
    try:
        st = os.lstat(path)
    except OSError:
        raise NotChecked("--facts changed while it was read, nothing written")
    if not stat.S_ISREG(st.st_mode) or (st.st_ino, st.st_size, st.st_mtime_ns) != key:
        raise NotChecked("--facts changed while it was read, nothing written")
    fd, tmp = tempfile.mkstemp(prefix=".qa_scope.", dir=os.path.dirname(os.path.abspath(path)))
    try:
        os.fchmod(fd, 0o600)
        data = json.dumps(obj, indent=1).encode("utf-8")
        while data:
            data = data[os.write(fd, data):]
        os.fsync(fd)
        os.close(fd)
        fd = -1
        os.replace(tmp, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def run(path, write=False, now=None, merge_base=git_merge_base, numstat=git_numstat, _between=None):
    """-> (exit code, [lines to print])."""
    sl = exit_tick.safe_line
    now = int(time.time()) if now is None else int(now)
    try:
        obj, key = _read(path)
    except NotChecked as e:
        return 2, [sl("NOT CHECKED: --facts %s: %s" % (path, e))]
    except (OSError, ValueError):
        return 1, [sl("REFUSED: --facts %s is not a regular file or is bigger than 16 MiB" % path)]
    out, scoped, nc = [], 0, 0
    for t in sorted(obj, key=lambda x: (len(str(x)), str(x))):
        e = obj[t]
        try:
            if not isinstance(e, dict):
                raise NotChecked("the entry is not an object")
            if not str(t).isdigit() or not str(t).isascii():
                raise NotChecked("the ticket id is not digits")
            dropped = []
            for s_ in ("order", "apply"):
                st = e.get(s_)
                if isinstance(st, dict) and isinstance(st.get("lines"), list):
                    dropped += [x for x in st["lines"] if isinstance(x, dict) and x.get("check") == "scope"]
                    st["lines"] = [x for x in st["lines"] if not (isinstance(x, dict) and x.get("check") == "scope")]
            if dropped:
                out.append("ticket %s: scope line of the facts file dropped: made from the diff and the ticket body only" % t)
            order, apply_ = _steps(e)
            line, word = _ticket(str(t), e, now, merge_base, numstat)
            order["lines"].append(dict(line))
            apply_["lines"].append(dict(line))
            scoped += 1
            out.append(word)
        except NotChecked as ex:
            nc += 1
            out.append("NOT CHECKED: ticket %s: scope: %s" % (t, ex))
        except Exception as ex:
            nc += 1
            out.append("NOT CHECKED: ticket %s: scope: %s" % (t, type(ex).__name__))
    written = "-"
    if write:
        try:
            if _between is not None:
                _between()
            _write(path, obj, key)
            written = path
        except NotChecked as ex:
            out.append("NOT CHECKED: %s" % ex)
            nc += 1
        except OSError as ex:
            out.append("NOT CHECKED: --facts not written (%s)" % type(ex).__name__)
            nc += 1
    head = ("added scope to %d tickets in %s" % (scoped, path)) if written != "-" else "would add scope to %d tickets" % scoped
    summary = "qa_scope tickets=%d scoped=%d not_checked=%d written=%s" % (len(obj), scoped, nc, written)
    lines = [head] + out + [summary]
    return (2 if nc else 0), [sl(x) for x in lines]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--facts", required=True)
    ap.add_argument("--write", action="store_true", help="rewrite the facts file with the scope lines (default: dry, prints only)")
    ap.add_argument("--now", type=int, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    code, lines = run(a.facts, write=a.write, now=a.now)
    for x in lines:
        print(x)
    return code


if __name__ == "__main__":
    sys.exit(main())
