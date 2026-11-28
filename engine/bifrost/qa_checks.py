"""P6, wiring script: runs the ordered scope and test-honesty checks and writes the result lines the tick reads.

  python3 -m bifrost.qa_checks run-orders --orders DIR --repo R --base B --facts DIR --tools DIR --ticket-specs DIR [--now SECONDS]

run_order reads ONE order file (qa.orders: <orders>/<check>/<ticket>-<head>.json {ticket, head, check, blocking, ordered_at}), runs the clark script of the
check (scope: scope_check.py, test_honesty: honesty_check.py, both from --tools, with --repo --base --head --json, scope also --ticket FILE) through an injectable
runner (argv, timeout) -> (exit code, stdout), maps the answer with qa_map.result and writes <facts>/qa-results/<ticket>-<head>-<check>.json: a JSON list holding
ONE line (the QA_CHECK_RESULT envelope), written whole (part file, then replace). A decided line (pass, fail) is never run or written again; a "not checked" line
is replaced by the next run. A runner that raises or times out gives a "not checked" line, never a pass. Refused with ValueError, nothing run: a check that is
not scope or test_honesty, a head that is not a full sha, an order file that is not an order, a scope order with no ticket spec file.

OPEN (not decided here; each is a required argument, nothing is invented):
 1. THE SHAPE THE TICK READS. tick runs `qa.main results` on each <facts>/qa-results/*.json: a JSON list of the collector's lines, and qa.ci_result takes only
    lines {name: "CI_RESULT", ticket, head_sha, check, run_id, finished_at, result, evidence} whose check run the rules name under ci_checks (ci, mac). A
    QA_CHECK_RESULT envelope for scope or test_honesty is dropped by that reader (it prints nothing, queues nothing). The files written here are therefore
    NOT yet taken in by the tick as it is. Needs a ruling: a reader for these envelopes in qa results (and the same-id check against a second line), or
    another door (sweep.queue straight from this script).
 2. base: where the base sha of a ticket comes from (--base is one value for the whole run).
 3. the ticket spec: where each ticket's scope file comes from (--ticket-specs DIR holds <ticket>.json, made by someone).
 4. the clone: which checkout is at the head (--repo; the caller fetches the PR head first).
 5. the run id and the clock (--now; the run id is that number).
LIMITS: tested with fakes only; the real scripts were not run here. Exit codes and output shape of the scripts are as qa_map documents."""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

from . import build as _build
from . import qa_map as _map

SCRIPTS = {"scope": "scope_check.py", "test_honesty": "honesty_check.py"}
TIMEOUT = 600
_PART = ".part"


def subprocess_runner(argv, timeout):
    """The real runner: argv list, no shell. -> (exit code, stdout). Raises on a timeout or a missing program (run_order says that as "not checked")."""
    p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            o = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError(f"the order file cannot be read: {type(e).__name__}") from e
    if not isinstance(o, dict):
        raise ValueError("the order file is not an object")
    return o


def _target(facts_dir, ticket, head, check):
    return os.path.join(facts_dir, "qa-results", f"{ticket}-{head}-{check}.json")


def _held(path):
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return None
    return got[0] if isinstance(got, list) and len(got) == 1 and isinstance(got[0], dict) else None


def _decided(line):
    return bool(line) and (line.get("event") or {}).get("result") in ("pass", "fail")


def pending(order_path, facts_dir):
    """True when the order has no decided line yet (no file, an unreadable file, or a "not checked" line)."""
    o = _read(order_path)
    return not _decided(_held(_target(facts_dir, o.get("ticket"), o.get("head"), o.get("check"))))


def run_order(order_path, repo, base, ticket_spec, facts_dir, runner=subprocess_runner, now=None, run_id=None, tools_dir=None, timeout=TIMEOUT):
    """-> the line written (or the decided one already there). ValueError for what the module docstring lists as refused."""
    o = _read(order_path)
    ticket, head, check = o.get("ticket"), o.get("head"), o.get("check")
    if check not in SCRIPTS:
        raise ValueError(f"the wiring script runs scope and test_honesty, not {check!r}")
    if not _build._sha(head):
        raise ValueError("the order head is not a full sha")
    if not isinstance(ticket, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", ticket):
        raise ValueError("the order names no usable ticket")
    if not tools_dir or not repo or not _build._sha(base):
        raise ValueError("the tools folder, the repo and a full base sha are required")
    if check == "scope" and not (isinstance(ticket_spec, str) and ticket_spec and os.path.isfile(ticket_spec)):
        raise ValueError("a scope order needs its ticket spec file")
    now = int(time.time()) if now is None else int(now)
    run_id = now if run_id is None else run_id
    target = _target(facts_dir, ticket, head, check)
    held = _held(target)
    if _decided(held):
        return held
    argv = [sys.executable, os.path.join(tools_dir, SCRIPTS[check]), "--repo", repo, "--base", base, "--head", head, "--json"]
    if check == "scope":
        argv += ["--ticket", ticket_spec]
    try:
        code, out = runner(argv, timeout)
    except Exception:                                                  # a runner that raised or timed out: not checked, never a pass
        code, out = None, ""
    line = _map.result(check, code, out, ticket=ticket, head=head, run_id=run_id, finished_at=datetime.fromtimestamp(now, timezone.utc).isoformat())
    os.makedirs(os.path.dirname(target), exist_ok=True)
    part = f"{target}.{os.getpid()}{_PART}"
    with open(part, "w", encoding="utf-8") as fh:
        json.dump([line], fh, sort_keys=True)
    os.replace(part, target)
    return line


def main(argv=None, runner=subprocess_runner):
    """python3 -m bifrost.qa_checks run-orders --orders DIR --repo R --base B --facts DIR --tools DIR --ticket-specs DIR [--now SECONDS]
    Walks <orders>/<check>/*.json (not taken/), runs each order that has no decided line, prints one JSON line per order run
    ({ticket, check, head, exit, result | said}). Exit 0, or 2 when an order was refused or the arguments are wrong."""
    from . import sweep
    try:
        plain, opts = sweep.options(sys.argv[1:] if argv is None else argv, ("--orders", "--repo", "--base", "--facts", "--tools", "--ticket-specs", "--now"), flags=())
        need = ("--orders", "--repo", "--base", "--facts", "--tools", "--ticket-specs")
        if plain != ["run-orders"] or any(k not in opts for k in need):
            raise ValueError("usage: python3 -m bifrost.qa_checks run-orders " + " ".join(f"{k} X" for k in need) + " [--now SECONDS]")
        now = int(opts["--now"]) if "--now" in opts else int(time.time())
    except ValueError as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    code = 0
    for check in sorted(SCRIPTS):
        folder = os.path.join(opts["--orders"], check)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            path = os.path.join(folder, name)
            if not name.endswith(".json") or not os.path.isfile(path):
                continue
            say = {"check": check, "order": name}
            try:
                if not pending(path, opts["--facts"]):
                    continue
                o = _read(path)
                spec = os.path.join(opts["--ticket-specs"], f"{o.get('ticket')}.json") if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(o.get("ticket"))) else None
                line = run_order(path, opts["--repo"], opts["--base"], spec, opts["--facts"], runner=runner, now=now, run_id=now, tools_dir=opts["--tools"])
                say.update(ticket=o["ticket"], head=o["head"], exit=0, result=line["event"]["result"])
            except Exception as e:
                code = 2
                say.update(exit=2, said=f"{type(e).__name__}: {e}"[:300])
            print(json.dumps(say, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
