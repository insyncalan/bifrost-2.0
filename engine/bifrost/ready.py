"""P4 Ready check lint (part 1, no engine wiring). Pure functions, standard library only, no I/O, no network.
The five items live in one section of the ticket body headed `## Five items`; only that section is hashed (lint.ready_hash) and locked.
    Size: S|M|L
    Split: <note or links; an L ticket needs one>
    Risk: visible UI | data | security | none
    Test cases:
    1. <testable statement> | test: <test name>      (10 to 15 lines)
The Sonnet assessment is a recorded result (READY_ASSESSMENT_RESULT); the call itself is a stub until it is wired."""
import re

from . import lint

SIZES = ("S", "M", "L")
RISKS = ("visible UI", "data", "security", "none")
MIN_CASES, MAX_CASES = 10, 15
NO_SPLIT = ("", "n/a", "na", "none", "-", "one piece")

FIELD = re.compile(r"^\s*(?:[-*]\s*)?[*_]*(size|split|risk)[*_]*\s*:\s*[*_]*\s*(.*?)\s*$", re.I)
PART = re.compile(r"^\s*(?:(?:#{1,6}\s*|\*\*\s*|__\s*)part\b|part\s+\d+\s*[:.\-]?\s*$)", re.I)
CASES_HEAD = re.compile(r"^\s*(?:#{1,6}\s*)?[*_]*test cases[*_]*\s*:?[*_]*\s*(?:\(.*\))?$", re.I)
CASE = re.compile(r"^\s*(\d+)[.)]\s+(.*\S)\s*$")
TEST_NAME = re.compile(r"^(?:test\s*:\s*([\w./:#\[\]-]+)|(?!test\s*:)([\w./:#\[\]-]+))$", re.I)


def _fail(code, item, text):
    return {"code": code, "item": item, "text": text}


def _fields(lines):
    out = {"size": [], "split": [], "risk": []}
    for ln in lines:
        m = FIELD.match(ln)
        if m:
            out[m.group(1).lower()].append(m.group(2).strip(" *_"))
    return out


def _cases(lines):
    cases, on = [], False
    for ln in lines:
        if CASES_HEAD.match(ln):
            on = True
        elif on:
            m = CASE.match(ln)
            if m:
                cases.append((int(m.group(1)), m.group(2)))
    return cases


def _case_has_test(text):
    if "|" not in text:
        return False
    return TEST_NAME.match(text.rsplit("|", 1)[1].strip()) is not None


def ready_lint(body):
    """-> {'ok', 'hash', 'failures': [{'code','item','text'}], 'size', 'risk', 'cases'}. Same body, same result, every time (no clock, no model)."""
    h = lint.ready_hash(body)
    text = lint.five_items_text(body)
    if not text:
        return {"ok": False, "hash": h, "failures": [_fail("NO_SECTION", 0, "no '## Five items' section")], "size": None, "risk": None, "cases": 0}
    lines = text.split("\n")
    f, fails = _fields(lines), []
    size = f["size"][0].split()[0] if len(f["size"]) == 1 and f["size"][0].split() else None
    if size not in SIZES:
        fails.append(_fail("SIZE", 1, "Size must be one line, S, M or L (found: %s)" % (f["size"] or "none")))
        size = None
    parts = [l for l in lines if PART.match(l)]
    if parts:
        fails.append(_fail("PART_SECTION", 2, "no part sections inside one ticket (found: %s)" % parts[0]))
    if size == "L":
        split = f["split"][0] if len(f["split"]) == 1 else ""
        if split.lower() in NO_SPLIT:
            fails.append(_fail("SPLIT_L", 2, "an L ticket needs a split note or links to the split tickets"))
    cases = _cases(lines)
    if not MIN_CASES <= len(cases) <= MAX_CASES:
        fails.append(_fail("CASES_COUNT", 3, "%d test cases; need %d to %d" % (len(cases), MIN_CASES, MAX_CASES)))
    bad = [n for n, t in cases if not _case_has_test(t)]
    if bad:
        fails.append(_fail("CASE_TEST", 3, "test case(s) %s do not name a test ('statement | test: name')" % ", ".join(map(str, bad))))
    risk = None
    if len(f["risk"]) == 1:
        v = f["risk"][0].lower()
        risk = next((r for r in RISKS if v == r.lower() or v.startswith(r.lower() + " ") or v.startswith(r.lower() + "(")), None)
    if risk is None:
        fails.append(_fail("RISK", 4, "Risk must be one line from: %s (found: %s)" % (", ".join(RISKS), f["risk"] or "none")))
    return {"ok": not fails, "hash": h, "failures": fails, "size": size, "risk": risk, "cases": len(cases)}


def five_items_changed(old_body, new_body):
    """True only when the five-item section changed (the lock). Any other edit is not a body change for the Ready check."""
    return lint.ready_hash(old_body) != lint.ready_hash(new_body)


# ---- the Sonnet assessment: a recorded result, the call itself stubbed ----
VERDICTS = ("pass", "fail")
HASH_RE = re.compile(r"^v[0-9a-f]{8}$")


def assessment_result(row, hash, verdict, items, model, at):
    """The READY_ASSESSMENT_RESULT record. items: [{'item': 1..4, 'ok': bool, 'note': str}]. Raises ValueError on a bad shape."""
    if not isinstance(row, int) or isinstance(row, bool):
        raise ValueError("row must be an integer")
    if not isinstance(hash, str) or not HASH_RE.match(hash):
        raise ValueError("hash must be v<8 hex>")
    if verdict not in VERDICTS:
        raise ValueError("verdict must be one of %s" % (VERDICTS,))
    clean = []
    for it in items:
        if it.get("item") not in (1, 2, 3, 4) or not isinstance(it.get("ok"), bool) or not isinstance(it.get("note", ""), str):
            raise ValueError("bad item: %r" % (it,))
        clean.append({"item": it["item"], "ok": it["ok"], "note": it.get("note", "")})
    failing = [i for i in clean if not i["ok"]]
    if verdict == "pass" and failing:
        raise ValueError("verdict pass with a failing item")
    if verdict == "fail" and not failing:
        raise ValueError("verdict fail needs at least one failing item")
    return {"event": "READY_ASSESSMENT_RESULT", "row": row, "hash": hash, "verdict": verdict, "items": clean, "model": model, "at": at}


def assess(body, row, runner=None, now="", model="sonnet"):
    """Stub: no runner, no call (NotImplementedError). A runner(body) -> {'verdict', 'items'} is injected by tests; the real Sonnet call comes with P2."""
    if runner is None:
        raise NotImplementedError("the Sonnet assessment call is not wired (needs P2)")
    got = runner(body)
    return assessment_result(row, lint.ready_hash(body), got["verdict"], got["items"], model, now)
