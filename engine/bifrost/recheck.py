"""Row 1924 piece C (AP10): the check of one ticket again. PURE: the row, the body and the stamps are handed in, nothing is read or written here.
Checks, one line each: the stage of the row (only engine stage 0 and 1 can pass), the Ready lint of the body, the five-items hash of the body against the row's ready_hash, the stamp against that hash.
Verdict: FAIL if any check failed, else NOT CHECKED if any check was not read, else PASS. A check that was not read is never a pass."""
import json

from . import kv_ledger, ready

PASS, FAIL, NC = "PASS", "FAIL", "NOT CHECKED"
EXIT = {PASS: 0, FAIL: 1, NC: 2}


def _stage(row):
    if not isinstance(row, dict):
        return NC, "stage: no row for the ticket"
    try:
        s = kv_ledger.row_engine_stage(row)[0]
    except kv_ledger.NotChecked as e:
        return NC, "stage: %s" % e
    if s is None:
        return NC, "stage: no row for the ticket"
    if s >= 2:
        return NC, "stage: engine stage %s, this check covers stages 0 and 1 only" % s
    return PASS, "stage: engine stage %s" % s


def verdict(ticket, row, body, stamps):
    """row: the KV row dict or None; body: the ticket body or None; stamps: {ticket: hash} or None (None = not read). -> (lines, verdict). Each line is 'PASS|FAIL|NOT CHECKED <check>: <detail>'."""
    t = str(ticket)
    res = [_stage(row)]
    if not isinstance(body, str):
        res += [(NC, "lint: the body was not read"), (NC, "hash: the body was not read"), (NC, "stamp: the body was not read")]
    else:
        ok, n, codes = ready.ready_lint(body)
        res.append((PASS if ok else FAIL, "lint: %d test cases%s" % (n, "" if ok else ", failing " + ",".join(codes))))
        now = ready.five_items_hash(body)
        want = row.get("ready_hash") if isinstance(row, dict) else None
        if now is None:
            res += [(FAIL, "hash: the body has no five-items section"), (FAIL, "stamp: the body has no five-items section")]
        else:
            if not isinstance(row, dict):
                res.append((NC, "hash: no row to compare with"))
            elif want in (None, ""):
                res.append((NC, "hash: the row has no ready_hash"))
            else:
                res.append((PASS if want == now else FAIL, "hash: body %s, row %s" % (now[:12], str(want)[:12])))
            if not isinstance(stamps, dict):
                res.append((NC, "stamp: the stamps file was not read"))
            elif stamps.get(t) is None:
                res.append((FAIL, "stamp: none for the ticket"))
            else:
                res.append((PASS if stamps[t] == now else FAIL, "stamp: names %s, body %s" % (str(stamps[t])[:12], now[:12])))
    marks = [r[0] for r in res]
    v = FAIL if FAIL in marks else NC if NC in marks else PASS
    return ["%s %s" % r for r in res], v


LOG_FILE = "recheck-log.jsonl"      # not controls-log.jsonl: that file holds real flips only


def log_line(ts, ticket, by, before, v):
    """The one log line of a recheck (same keys as the other controls); `before` is the one-line summary of the row."""
    return json.dumps({"ts": ts, "cmd": "recheck", "target": str(ticket), "by": by, "reason": "recheck", "before": before, "after": v}, sort_keys=True)
