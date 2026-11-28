"""W5-5 glue, QA on the QA Server -> the verdict -> the engine event. Pure except read_run (reads the files of one run).
 - read_run(run_dir, ticket, head, run_id, finished_at): the QA Server run (`qa_run.sh <pr>`, files in qa-runs/facts/<pr>-<head8>/) -> a test_honesty result line.
   verdict.txt last line `QA <pr> <head8> PASS|QA_FAILED|NOT_CHECKED <names>` gives the exit code (0, 1, 2); test_honesty.json is the script output. A missing or unreadable file is
   "not checked", never a pass.
 - ci_line(runs, ...): GitHub check-runs [{name, status, conclusion}] -> one `ci` result line. success counts as pass, failure and timed_out as fail, cancelled and anything
   not finished as not checked, skipped as nothing. Mac checks and Mergify's own checks are ignored (a Mac shard never blocks, Alan 23-11). No counted run = not checked.
 - verdict_event(need, lines, head, ticket): qa.latest + qa.verdict -> the engine event {"type": "QA_PASSED"|"QA_FAILED", ...} or None while a check is owed.
 The ci and scope failure order: a ci failure and a scope failure on one head are both QA_FAILED; the event does not name which came first (LIMIT).
 LIMIT: run_id and finished_at come from the mtime of verdict.txt, valid for in-place runs (qa_run.sh writes in place); a copied folder gets the copy time, and two runs can share a run_id (whole seconds).
 Run live by the QA Lead on his real facts folders (9ff38c6b): #410 gives a test_honesty pass and #411 a fail; the scope and CI paths and these unit tests were not run there.
 NOT MEASURED: the QA Server file formats are as relayed by the QA Lead (17:51), checked on fixture runs of #410 and #411 only by his report; scope, CI intake, the risk read,
 by-eye, Mac and the Dum-E hand-off are not run on the server."""
import os
from datetime import datetime, timezone

from . import qa as _qa
from . import qa_results as _res

CODES = {"PASS": 0, "QA_FAILED": 1, "NOT_CHECKED": 2}
IGNORED = ("mac", "mergify")


def _text(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


def server_verdict(run_dir):
    """-> (VERDICT word, [failing check names]) from verdict.txt, or (None, []) when it is missing or not a QA line. The PASS rest is free text and gives no names; the
    QA_FAILED and NOT_CHECKED rest is space-separated names: test_honesty, tests:<module>, npm_ci."""
    v = _text(os.path.join(run_dir, "verdict.txt"))
    words = v.strip().splitlines()[-1].split() if v and v.strip() else []
    if len(words) < 4 or words[0] != "QA" or words[3] not in CODES:
        return None, []
    return words[3], ([] if words[3] == "PASS" else words[4:])


def run_stamp(run_dir):
    """-> (run_id, finished_at): the file has neither, so both come from the mtime of verdict.txt (whole seconds; ISO time with its offset)."""
    t = os.stat(os.path.join(run_dir, "verdict.txt")).st_mtime
    return int(t), datetime.fromtimestamp(int(t), timezone.utc).isoformat()


def read_run(run_dir, ticket, head, run_id, finished_at):
    """-> the test_honesty result line of one QA Server run, or None when the ticket, head, run id or time are bad."""
    word, _ = server_verdict(run_dir)
    code = CODES.get(word)
    out = _text(os.path.join(run_dir, "test_honesty.json"))
    return _res.result("test_honesty", code, out, ticket, head, run_id, finished_at)


def ci_line(runs, ticket, head, run_id, finished_at):
    """-> the ci result line from GitHub check-runs."""
    seen = []
    for r in runs if isinstance(runs, list) else []:
        name = str(r.get("name", "")).lower()
        if any(w in name for w in IGNORED) or r.get("conclusion") == "skipped":
            continue
        seen.append(r.get("conclusion") if r.get("status") == "completed" else None)
    if any(c in ("failure", "timed_out") for c in seen):
        res = "fail"
    elif seen and all(c == "success" for c in seen):
        res = "pass"
    else:
        res = "not checked"
    return {"check": "ci", "ticket": str(ticket), "head": head, "result": res, "run_id": run_id, "finished_at": finished_at}


def verdict_event(need, lines, head, ticket, server_failed=False):
    """server_failed: the run's verdict is QA_FAILED for a reason the check lines do not carry (a changed test module or npm ci), which is QA_FAILED on its own."""
    v = "QA_FAILED" if server_failed and isinstance(head, str) and _qa.SHA.match(head) else _qa.verdict(need, _qa.latest(lines), head)
    return None if v is None else {"type": v, "ticket": str(ticket), "head_sha": head}
