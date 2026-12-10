"""P3 (row 1813, plan C7a): the named-tests file the QA driver hands to pre_ci (tools/qa_server/qa_run.sh reads it: one id a line, no file = not checked). Made from the ticket's DoD lines and the tests the head adds.
Pure, no clock, no GitHub, no git: the caller hands in the ticket body and `added` (tests_changed() of exit_check: ["tests/<file>.py::<name>"]). SHADOW first (plan O8): nothing is written unless live is exactly True.

dod_ids(body) -> ids from the last column of each line that starts with "DoD-" (nothing else in the body).
named_tests(ids, added) -> {"lines", "missing", "refused"}: lines in ticket order, each once, in the form tools/pre_ci.py takes, "tests/<file>.py::<name>". Q1 (Romanoff 30-11 04:15): pre_ci's pattern has no Class segment and
  no engine/ prefix, so engine/tests/f.py::Class::name is written as tests/f.py::name. missing = DoD ids the head does not add; refused = [{id, why}] for an id of the wrong shape (never written).
drive_named(tickets, facts_of, live=False, write=None) -> {"shadow", "items": [{ticket, result, lines, missing, refused, why}], "writes": [ticket], "not_checked": [{ticket, why}]}
  facts_of(ticket) -> {"body": str, "added": list} or None (not read). result: "pass" | "fail" (a missing or refused id) | "not checked" (facts not read, or no DoD ids: never a pass, never an empty file).
  A file is written (write(ticket, lines)) only live and only with at least one line; a live run with no writer is refused; a write that raises is listed in not_checked and the other tickets are still written.
LIMIT: a Class segment is dropped, so two classes holding one test name in a file collapse to one line (same limit as exit_check)."""
import re

NC = "not checked"
MARKER = "NOT CHECKABLE HERE"      # a DoD line whose id column STARTS with this (upper case; words after it are allowed) cannot be checked in this repo: UNCHECKED, never passed
MAX_ID = 300                       # a DoD id longer than this is skipped: UNCHECKED, never passed
ID = re.compile(r"(?:engine/)?tests/(test_[A-Za-z0-9_]+)\.py::(?:[A-Za-z_][A-Za-z0-9_]*::)?(test[A-Za-z0-9_]*)\Z")


def is_marked(col):
    return col.startswith(MARKER)


class DriverError(RuntimeError):
    pass


def dod_scan(body):
    """-> (ids, skipped): ids from the last column of each "DoD-" line; skipped = [{id (cut to 80), why}] for a line marked NOT CHECKABLE HERE or an id longer than MAX_ID. A skipped line is UNCHECKED."""
    if not isinstance(body, str):
        return [], []
    out, skipped = [], []
    for line in body.splitlines():
        if line.startswith("DoD-") and "|" in line:
            i = line.rsplit("|", 1)[1].strip()
            if is_marked(i):
                skipped.append({"id": " ".join(line.split())[:80], "why": "marked %s" % MARKER})
            elif len(i) > MAX_ID:
                skipped.append({"id": " ".join(i.split())[:80], "why": "the DoD id is longer than %d characters" % MAX_ID})
            else:
                out.append(i)
    return out, skipped


def dod_ids(body):
    return dod_scan(body)[0]


def named_tests(ids, added):
    have = set(added) if isinstance(added, (list, tuple, set)) else set()
    lines, missing, refused, seen = [], [], [], set()
    for i in ids:
        m = ID.match(i) if isinstance(i, str) else None
        if not m:
            refused.append({"id": i, "why": "not of the form path.py::name or path.py::Class::name under tests/"})
            continue
        line = f"tests/{m.group(1)}.py::{m.group(2)}"
        if line in seen:
            continue
        seen.add(line)
        (lines if line in have else missing).append(line if line in have else i)
    return {"lines": lines, "missing": missing, "refused": refused}


def drive_named(tickets, facts_of, live=False, write=None):
    live = live is True
    if live and not callable(write):
        raise DriverError("live needs a writer: write(ticket, lines)")
    rep = {"shadow": not live, "items": [], "writes": [], "not_checked": []}

    def nc(t, why):
        rep["items"].append({"ticket": t, "result": NC, "lines": [], "missing": [], "refused": [], "why": why})
        rep["not_checked"].append({"ticket": t, "why": why})
    for t in tickets:
        try:
            f = facts_of(t)
        except Exception as e:
            nc(t, f"facts not read: {str(e)[:80]}")
            continue
        if not isinstance(f, dict) or not isinstance(f.get("body"), str) or not isinstance(f.get("added"), list):
            nc(t, "no ticket body or no added-tests list was read")
            continue
        ids, skipped = dod_scan(f["body"])
        if not ids:
            nc(t, "the ticket body has no DoD test ids" + ("; UNCHECKED: %d line(s) skipped (%s)" % (len(skipped), skipped[0]["why"]) if skipped else ""))
            continue
        r = named_tests(ids, f["added"])
        bad = bool(r["missing"] or r["refused"])
        res = "fail" if bad else (NC if skipped else "pass")      # a skipped line is unchecked: never a pass
        item = {"ticket": t, "result": res, "lines": r["lines"], "missing": r["missing"], "refused": r["refused"], "why": ""}
        if skipped:
            item["unchecked"] = skipped
            item["why"] = "UNCHECKED: %d DoD line(s) skipped (%s)" % (len(skipped), skipped[0]["why"])
        rep["items"].append(item)
        if live and r["lines"]:
            try:
                write(t, list(r["lines"]))
                rep["writes"].append(t)
            except Exception as e:
                rep["not_checked"].append({"ticket": t, "why": f"write failed: {str(e)[:80]}"})
    return rep
