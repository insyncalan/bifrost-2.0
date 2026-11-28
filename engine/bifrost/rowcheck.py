"""P2-18a-1 (and -11: unknown `to`, empty sweep texts, check_reached): the row validator for
rules/transitions.json, engine/rules/sweep.json and engine/rules/qa.json.

Strict keys and types; every problem is ONE line: "<file>: <row>: <key> <what is wrong>". Pure functions, standard library only (no rulesets, xengine,
scheduler or lint), so the old validators can go later. Each function returns a list of lines; empty = valid.
The key sets are the ones the shipped files use (read from them, none invented).
Replaces: rulesets.KEYS/validate/validate_loop, readapi.gate_files_why and load_reached (mapping: docs/p2-18-old-to-new-mapping.md)."""
import json
from pathlib import Path

STR, INT, LIST, DICT, BOOL = "a string", "a whole number", "a list", "an object", "true or false"

# name: (type word, required). ctx, effect and the when values are open objects; the when KEYS are closed.
TRANS_TOP = {"states": (DICT, True), "final": (LIST, True), "rows": (LIST, True)}
TRANS_ROW = {"id": (STR, True), "from": (LIST, True), "event": (STR, True), "when": (DICT, True), "ctx": (DICT, True),
             "to": (STR, True), "effect": (DICT, True), "design": (STR, True)}
TRANS_WHEN = ("result", "hand_tag", "actor", "stop", "route", "reason")
TRANS_EFFECT = ("split", "new_ticket", "branch", "pr_draft", "read_required", "keep_clock", "work", "round", "to", "no_reset", "void_results", "log", "clear", "lead",
                "new_ticket_state", "new_window_h", "by_eye_required", "bundle", "lock", "retro_feed", "done_check_failed", "new_lead", "p0_fix_ticket",
                "outside_pipeline", "start_clock", "listed", "tech_debt_ticket", "comment", "rerun_checks")
SWEEP_TOP = {"about": (STR, True), "clocks": (DICT, True), "live": (LIST, True), "rungs": (LIST, True)}
SWEEP_RUNG = {"stage": (INT, True), "hour": (None, True), "gather": (STR, True), "act": (STR, True), "verify": (STR, True), "action": (DICT, True)}
SWEEP_HOUR = {"every": (INT, True), "from": (INT, True)}
SWEEP_ACTION = {"log": (STR, False), "pass": (DICT, False), "fail": (DICT, False)}
SWEEP_OUTCOME = {"event": (None, True), "escalate": (LIST, True), "stop": (STR, False), "ends": (BOOL, False), "once": (BOOL, False)}
QA_TOP = {"about": (STR, True), "size": (DICT, True), "size_note": (STR, True), "risk_paths": (DICT, True), "risks": (LIST, True), "sizes": (LIST, True),
          "blocking": (LIST, True), "never_blocks": (DICT, True), "risk_note": (STR, True), "ci_checks": (DICT, True), "ci_checks_note": (STR, True),
          "ordered": (LIST, True), "ordered_note": (STR, True), "caps": (DICT, True), "caps_note": (STR, True)}
QA_CAPS = {"build": (INT, True), "read": (INT, True), "merge_refusals": (INT, True)}
QA_SIZE = {"S": (INT, True), "M": (INT, True)}

_PY = {STR: str, INT: int, LIST: list, DICT: dict, BOOL: bool}


def _is(v, word):
    if word is None:
        return True
    if word in (INT, BOOL):                                   # True is no whole number
        return type(v) is _PY[word]
    return isinstance(v, _PY[word])


def _block(b, spec, file, where, out, closed=True):
    """Keys and types of one object `b` against `spec`; adds one line per problem to `out`."""
    pre = f"{file}: {where}: " if where else f"{file}: "
    for k in b:
        if k not in spec:
            if closed:
                out.append(f"{pre}unknown key {json.dumps(k, ensure_ascii=False)}")
    for k, (word, req) in spec.items():
        if k not in b:
            if req:
                out.append(f"{pre}missing key {k}")
        elif not _is(b[k], word):
            out.append(f"{pre}{k} must be {word}")


def _object(body, file, out):
    if not isinstance(body, dict):
        out.append(f"{file}: not a JSON object")
        return False
    return True


def check_transitions(body, file="transitions.json"):
    out = []
    if not _object(body, file, out):
        return out
    _block(body, TRANS_TOP, file, "", out)
    rows = body.get("rows")
    if not isinstance(rows, list):
        return out
    seen = set()
    for n, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            out.append(f"{file}: row {n}: not an object")
            continue
        rid = r.get("id")
        where = f"row {rid}" if isinstance(rid, str) and rid else f"row {n}"
        _block(r, TRANS_ROW, file, where, out)
        if isinstance(rid, str):
            if rid in seen:
                out.append(f"{file}: {where}: id is used twice")
            seen.add(rid)
        to = r.get("to")
        if isinstance(to, str) and to != "=" and isinstance(body.get("states"), dict) and to not in body["states"]:
            out.append(f"{file}: {where}: to {json.dumps(to, ensure_ascii=False)} is not a state in states (use = to stay)")
        if isinstance(r.get("when"), dict):
            out.extend(f"{file}: {where}: when: unknown key {json.dumps(k, ensure_ascii=False)}" for k in r["when"] if k not in TRANS_WHEN)
        if isinstance(r.get("effect"), dict):
            out.extend(f"{file}: {where}: effect: unknown key {json.dumps(k, ensure_ascii=False)}" for k in r["effect"] if k not in TRANS_EFFECT)
    return out


def check_sweep(body, file="sweep.json"):
    out = []
    if not _object(body, file, out):
        return out
    _block(body, SWEEP_TOP, file, "", out)
    rungs = body.get("rungs")
    if not isinstance(rungs, list):
        return out
    for n, r in enumerate(rungs, 1):
        if not isinstance(r, dict):
            out.append(f"{file}: row {n}: not an object")
            continue
        h = r.get("hour")
        hw = f"from {h.get('from')}" if isinstance(h, dict) else f"{h}"
        where = f"row {n} (stage {r.get('stage')} hour {hw})"
        _block(r, SWEEP_RUNG, file, where, out)
        out.extend(f"{file}: {where}: {k} must not be empty" for k in ("gather", "act", "verify") if isinstance(r.get(k), str) and not r[k].strip())
        if isinstance(h, dict):
            _block(h, SWEEP_HOUR, file, where + ": hour", out)
        elif "hour" in r and type(h) is not int:
            out.append(f"{file}: {where}: hour must be a whole number or an object of every and from")
        a = r.get("action")
        if isinstance(a, dict):
            _block(a, SWEEP_ACTION, file, where + ": action", out)
            for side in ("pass", "fail"):
                if isinstance(a.get(side), dict):
                    _block(a[side], SWEEP_OUTCOME, file, f"{where}: action.{side}", out)
    return out


def check_qa(body, file="qa.json"):
    out = []
    if not _object(body, file, out):
        return out
    _block(body, QA_TOP, file, "", out)
    if isinstance(body.get("size"), dict):
        _block(body["size"], QA_SIZE, file, "size", out)
    if isinstance(body.get("caps"), dict):
        _block(body["caps"], QA_CAPS, file, "caps", out)
        out.extend(f"{file}: caps: {k} must be at least 1" for k in QA_CAPS if type(body["caps"].get(k)) is int and body["caps"][k] < 1)
    return out


def check_reached(body, file="transitions.json", start="none"):
    """P2-18a-11 (replaces load_reached): one line for each state of `states` that no chain of rows reaches from `start`. Reads from, to only
    (a `when` or `ctx` that blocks a row is not seen here: `node xstate/routes.mjs` is the exact check). Bad shapes give no lines (check_transitions says them)."""
    if not isinstance(body, dict) or not isinstance(body.get("states"), dict) or not isinstance(body.get("rows"), list):
        return []
    rows = [r for r in body["rows"] if isinstance(r, dict) and isinstance(r.get("from"), list) and isinstance(r.get("to"), str)]
    seen, todo = {start}, [start]
    while todo:
        s = todo.pop()
        for r in rows:
            if s in r["from"] and r["to"] != "=" and r["to"] not in seen:
                seen.add(r["to"])
                todo.append(r["to"])
    return [f"{file}: state {k} is not reached from {start}" for k in body["states"] if k not in seen]


CHECKS = {"transitions.json": check_transitions, "sweep.json": check_sweep, "qa.json": check_qa}
SHIPPED = (("transitions.json", "rules/transitions.json"), ("sweep.json", "engine/rules/sweep.json"), ("qa.json", "engine/rules/qa.json"))


def check_file(path):
    """One file, by its name. -> list of one-line problems."""
    p = Path(path)
    if p.name not in CHECKS:
        return [f"{p.name}: no row check for this file"]
    try:
        body = json.loads(p.read_text(encoding="utf-8"))
    except OSError:
        return [f"{p.name}: cannot be read"]
    except ValueError:
        return [f"{p.name}: not JSON"]
    out = CHECKS[p.name](body, p.name)
    return out + check_reached(body, p.name) if p.name == "transitions.json" else out


def check_shipped(root):
    """The three shipped files under the repo `root`. -> list of one-line problems (empty = all pass)."""
    out = []
    for _, rel in SHIPPED:
        out.extend(check_file(Path(root) / rel))
    return out
