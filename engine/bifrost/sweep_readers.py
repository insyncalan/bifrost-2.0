"""G11 row NEW-N2b (ticket 2015): pure readers for the sweep's Build rungs (gather build_progress, verify movement) and QA rungs (gather checks, verify blocking_checks_have_result).
Nothing here reads a file, a clock, git or the ledger, and nothing is written: the caller hands in the results-file entry and the KV row.
A fact that was not read is None = NOT CHECKED, never a pass and never "no movement". A verdict is given only from facts the entry or the row holds.
LIMIT: whether a `read` or `by_eye` check is also owed (qa.required) is not on the row, so the QA verdict is False or None, never True; whether live rows carry gh_state.head_sha is NOT CHECKED."""
from . import build_progress, qa, kv_ledger

NOT_CHECKED_RESULT = "not checked"


def build_progress_of(ent):
    """PURE. One results-file entry {named, results, hour, history} -> build_progress.step's answer {action, moved, count, last}. Raises ValueError (the caller says NOT CHECKED). The one judge: build_progress_tick and the sweep both call it."""
    if not isinstance(ent, dict):
        raise ValueError("no entry in the results file")
    hist = ent.get("history")
    if not isinstance(hist, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in hist):
        raise ValueError("history is not a list of counts")
    named = ent.get("named")
    if isinstance(named, list) and not all(isinstance(x, str) for x in named):
        raise ValueError("the entry's named list must hold text only")
    count = build_progress.passing(named, ent.get("results"))
    got = build_progress.step(ent.get("hour"), hist, count, len(set(named)) if count is not None else None)
    if got["action"] == "not checked":
        raise ValueError("the named-test results were not read")
    return got


def build_data(ent):
    """PURE. -> {count, last, action, moved} for the sweep's gather build_progress, or None when the entry cannot be judged (no entry, bad entry)."""
    try:
        got = build_progress_of(ent)
    except (ValueError, TypeError, OverflowError):
        return None
    return {"count": got["count"], "last": got["last"], "action": got["action"], "moved": got["moved"]}


def movement(data):
    """PURE. Verdict of verify `movement`: moved True = True; False only when the judge says action "stop" (entry hour at or past the stop hour, no rise); anything else (a stale entry before the stop hour, baseline, already done, not read) = None."""
    if not isinstance(data, dict):
        return None
    if data.get("moved") is True:
        return True
    return False if data.get("moved") is False and data.get("action") == "stop" else None


def _lines_of(row, head):
    """-> the list of qa lines of the row on this head, or None when the qa field or qa[head8] is not what qa_record writes. No qa field = [] (checks not started)."""
    qa_field = kv_ledger.field_of(row, "qa")
    if qa_field is None:
        return []
    if not isinstance(qa_field, dict):
        return None
    got = kv_ledger.qa_results_of(row, head[:8])
    if got is None:
        return []
    return got if isinstance(got, list) else None


def checks_data(row):
    """PURE. -> {head, results: {check: result}} for the sweep's gather checks, or None. head = gh_state.head_sha (40 lowercase hex, else None = not read); results = the newest result of each check on that head (qa.latest) from row["qa"][head8]. Lines of another head, lines that are not objects and lines with a check or result that is not text are not counted."""
    gh = kv_ledger.field_of(row, "gh_state")
    head = gh.get("head_sha") if isinstance(gh, dict) else None
    if not isinstance(head, str) or not qa.SHA.match(head):
        return None
    lines = _lines_of(row, head)
    if lines is None:
        return None
    mine = [r for r in lines if isinstance(r, dict) and r.get("head") == head and isinstance(r.get("check"), str) and isinstance(r.get("result"), str)]
    try:
        return {"head": head, "results": dict(qa.latest(mine).get(head, {}))}
    except (ValueError, TypeError, OverflowError):      # a run_id or finished_at that qa.latest cannot order
        return None


def blocking_verdict(data):
    """PURE. Verdict of verify `blocking_checks_have_result`: False when one of qa.ALWAYS has no result (or "not checked") on the head; None when all have one (a `read` or `by_eye` may still be owed and the row does not say: never a pass); None when the data was not read."""
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, dict):
        return None
    for c in qa.ALWAYS:
        r = results.get(c)
        if not isinstance(r, str) or r == NOT_CHECKED_RESULT:
            return False
    return None
