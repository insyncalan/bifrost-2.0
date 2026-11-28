"""P6, mapper: the result of the scope or test-honesty script (the parsed `--json` output and the exit code) -> the QA_CHECK_RESULT envelope qa.py reads.
Pure: no subprocess, no file, no clock; the caller runs the script and hands in what it printed and its exit code (0 pass, 1 fail, 2 not checked).

Names: the checks are `scope` and `test_honesty` ("test honesty", the name pre_ci prints, is taken as the same check). The scope script's key `extra` becomes
`extra_files`, the key qa.verdict reads. Scope exit 1 with extra files is a pass that carries them (the design: an extra file makes the read required, it
does not fail QA; the verdict then waits for the read); scope exit 1 without any extra file is a fail. Honesty exit 1 is a fail carrying files, deleted,
skips, asserts and errors. Exit 2, an exit code the scripts do not use, output that is not a JSON object, a missing or non-boolean `ok`, or an exit code that
disagrees with `ok` or with the lists is "not checked": never a pass (qa.verdict leaves a not-checked blocking check open).
Own ticket: when the script output has a `ticket` (scope_check does, honesty_check does not) it must be the ticket asked for, else "not checked".
LIMITS: the clark scripts are not run or changed here; their output shape is read from clark origin/main (scope_check: ok, ticket, changed, extra;
honesty_check: ok, files, deleted, skips, asserts, errors)."""
import json
from datetime import datetime

from . import build as _build
from . import qa as _qa

NAMES = {"scope": "scope", "test_honesty": "test_honesty", "test honesty": "test_honesty"}
LISTS = {"scope": ("changed", "extra"), "test_honesty": ("files", "deleted", "skips", "asserts", "errors")}
BAD = ("deleted", "skips", "asserts", "errors")                        # any of these makes the honesty check fail


def _facts(check, out):
    """The script output as a dict with every list there, or None when it cannot be read."""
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
    """-> the QA_CHECK_RESULT envelope (qa._env shape, source qa, source_id <ticket>:result:<check>:<run_id> with the canonical check name, role QA, ts =
    finished_at). `code`: the script's exit code, `out`: its parsed --json output (or the JSON text or bytes), `finished_at`: ISO time. Parity with qa.ci_result:
    None (no envelope) for a ticket that is not a non-empty str or int, a head that is not a full sha, a run id that is not a whole number, or a finished_at that
    is not an ISO time after 1970. An unknown check name raises ValueError. Anything the script said that cannot be read, that disagrees with its exit code, or
    that names another ticket than the one asked for is "not checked" (the facts are dropped; a ticket mismatch says both tickets in `evidence`)."""
    name = NAMES.get(check) if isinstance(check, str) else None
    if name is None:
        raise ValueError(f"the mapper reads scope and test_honesty, not {check!r}")
    if not isinstance(ticket, (str, int)) or isinstance(ticket, bool) or not str(ticket).strip() or not _build._sha(head) \
            or not isinstance(run_id, int) or isinstance(run_id, bool):
        return None
    try:
        ts = int(datetime.fromisoformat(finished_at).timestamp())
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    ticket = str(ticket)
    facts = _facts(name, out) if code in (0, 1) and not isinstance(code, bool) else None
    verdict, more = "not checked", {}
    if facts is not None and "ticket" in facts and str(facts["ticket"]) != ticket:
        more = {"evidence": f"the script's own ticket {facts['ticket']!r} is not the ticket asked for {ticket!r}"}
    elif facts is not None:
        if name == "scope":
            extra = facts["extra"]
            if code == 0 and facts["ok"] and not extra:
                verdict = "pass"
            elif code == 1 and not facts["ok"]:
                verdict = "pass" if extra else "fail"                  # extras: the read decides (verdict makes it required)
            more = {"changed": facts["changed"], "extra_files": extra}
        else:
            bad = any(facts[k] for k in BAD)
            if code == 0 and facts["ok"] and not bad:
                verdict = "pass"
            elif code == 1 and not facts["ok"] and bad:
                verdict = "fail"
            more = {k: facts[k] for k in LISTS[name]}
        if verdict == "not checked":
            more = {}                                                  # the script and its exit code disagree: no fact is kept as a result
    body = dict({"kind": "QA_CHECK_RESULT", "check": name, "head": head, "result": verdict, "run_id": run_id, "finished_at": finished_at, "exit_code": code}, **more)
    return _qa._env(ticket, f"{ticket}:result:{name}:{run_id}", ts, body, head, role="QA")
