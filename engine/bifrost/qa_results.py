"""W5-4, the script checks of QA: the mapper, the wiring script and the results reader (the P6 items D6, D7, D8 by name, rebuilt small on the clean base).
The two script checks are `scope` and `test_honesty` (exit 0 pass, 1 fail, 2 not checked; `--json` output with `ok` and lists). A result line is
{"check", "ticket", "head", "result": pass|fail|not checked, "run_id", "finished_at", "exit_code", ...the script's lists}.
 - result(): script exit code + parsed output -> a result line. Unreadable output, exit 2, an exit code that disagrees with `ok` or the lists, or output that names
   another ticket is "not checked": never a pass. Scope exit 1 with extra files is a pass that carries `extra_files` (the read is then required, see read_required).
 - run_checks(): runs the ordered checks through an injectable runner and writes one file per order, <dir>/<ticket>-<head>-<check>.json, atomically; the same order
   again leaves the file as it is. A runner that raises or times out gives a "not checked" line. An unknown check, a head that is no full sha or an empty ticket is refused.
 - take_in(): a line is accepted only if it is a result of scope or test_honesty with a full-sha head, a ticket, a decided or not-checked result, a run id and a finish
   time not after now + 600; every other line (ci, read, by_eye, mac, unknown) is refused, so QA_PASSED cannot be forged through the reader.
Pure except run_checks, which writes the files it is told to. LIMIT: the clark scripts are not run or changed here; their output shape is read from clark main
(scope: ok, ticket, changed, extra; honesty: ok, files, deleted, skips, asserts, errors)."""
import json
import os
import re
import tempfile
from datetime import datetime

SHA = re.compile(r"[0-9a-f]{40}\Z")
TICKET = re.compile(r"[0-9]{1,7}\Z")      # row 2044 AP1: a ticket is 1 to 7 digits; it goes into a file name
CHECKS = ("scope", "test_honesty")
LISTS = {"scope": ("changed", "extra"), "test_honesty": ("files", "deleted", "skips", "asserts", "errors")}
BAD = ("deleted", "skips", "asserts", "errors")
SKEW = 600


def _facts(check, out):
    if isinstance(out, (str, bytes)):
        try:
            out = json.loads(out)
        except ValueError:
            return None
    if not isinstance(out, dict) or not isinstance(out.get("ok"), bool):
        return None
    if any(not isinstance(out.get(k), list) or any(not isinstance(x, str) for x in out[k]) for k in LISTS[check]):
        return None
    return out


def result(check, code, out, ticket, head, run_id, finished_at):
    """-> the result line. An unknown check raises ValueError; a bad ticket, head, run id or finish time gives None."""
    if check not in CHECKS:
        raise ValueError(f"scope and test_honesty, not {check!r}")
    if not isinstance(ticket, (str, int)) or isinstance(ticket, bool) or not str(ticket).strip() or not isinstance(head, str) or not SHA.match(head) \
            or not isinstance(run_id, int) or isinstance(run_id, bool):
        return None
    try:
        datetime.fromisoformat(finished_at)
    except (TypeError, ValueError):
        return None
    ticket = str(ticket)
    facts = _facts(check, out) if code in (0, 1) and not isinstance(code, bool) else None
    verdict, more = "not checked", {}
    if facts is not None and "ticket" in facts and str(facts["ticket"]) != ticket:
        more = {"evidence": f"the script's own ticket {facts['ticket']!r} is not the ticket asked for {ticket!r}"}
    elif facts is not None:
        if check == "scope":
            extra = facts["extra"]
            if code == 0 and facts["ok"] and not extra:
                verdict = "pass"
            elif code == 1 and not facts["ok"]:
                verdict = "pass" if extra else "fail"            # extras: the read decides
            more = {"changed": facts["changed"], "extra_files": extra}
        else:
            bad = any(facts[k] for k in BAD)
            if code == 0 and facts["ok"] and not bad:
                verdict = "pass"
            elif code == 1 and not facts["ok"] and bad:
                verdict = "fail"
            more = {k: facts[k] for k in LISTS[check]}
        if verdict == "not checked":
            more = {}                                            # the script and its exit code disagree: no fact is kept
    return dict({"check": check, "ticket": ticket, "head": head, "result": verdict, "run_id": run_id, "finished_at": finished_at, "exit_code": code}, **more)


def read_required(line):
    """True when a scope line carries extra files: the read becomes required (the design)."""
    return bool(line.get("check") == "scope" and line.get("extra_files"))


def need_with_extras(need, lines):
    """-> a copy of qa.required()'s `need` with read True when any scope line carries extra files, so QA_PASSED waits for the read."""
    if not isinstance(need, dict):
        raise ValueError("need is not a dict")
    return dict(need, read=True) if any(read_required(x) for x in lines if isinstance(x, dict)) else dict(need)


def run_checks(orders, runner, out_dir, run_id, finished_at):
    """orders: [{"ticket", "head", "check"}]. runner(order) -> (exit code, parsed output). -> the paths written (an existing file is kept, so a rerun is idempotent)."""
    for o in orders:
        if o.get("check") not in CHECKS or not isinstance(o.get("head"), str) or not SHA.match(o["head"]) or not TICKET.match(str(o.get("ticket") or "")):
            raise ValueError(f"order refused: {o!r}")
    paths = []
    for o in orders:
        path = os.path.join(out_dir, f"{o['ticket']}-{o['head']}-{o['check']}.json")
        paths.append(path)
        if os.path.exists(path):
            continue
        try:
            code, out = runner(o)
        except Exception:                                        # a runner that raises or times out: not checked, never a pass
            code, out = None, None
        line = result(o["check"], code, out, o["ticket"], o["head"], run_id, finished_at)
        fd, tmp = tempfile.mkstemp(dir=out_dir)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(line, fh, sort_keys=True)
        os.replace(tmp, path)
    return paths


def take_in(line, now):
    """-> (True, line) for a script-check result the reader accepts, else (False, why)."""
    if not isinstance(line, dict):
        return False, "not an object"
    if line.get("check") not in CHECKS:
        return False, f"check {line.get('check')!r} is not a script check"
    if not isinstance(line.get("head"), str) or not SHA.match(line["head"]):
        return False, "head is not a full sha"
    if not str(line.get("ticket") or "").strip():
        return False, "no ticket"
    if line.get("result") not in ("pass", "fail", "not checked"):
        return False, "result is not pass, fail or not checked"
    if not isinstance(line.get("run_id"), int) or isinstance(line.get("run_id"), bool):
        return False, "run id is not a whole number"
    try:
        at = datetime.fromisoformat(line["finished_at"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return False, "no finish time"
    if at > now + SKEW:
        return False, "finish time is after now"
    return True, line
