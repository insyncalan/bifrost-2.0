"""W5-5 glue, QA on the QA Server -> the verdict -> the engine event. Pure except read_run (reads the files of one run).
 - read_run(run_dir, ticket, head, run_id, finished_at): the QA Server run (`qa_run.sh <pr>`, files in qa-runs/facts/<pr>-<head8>/) -> a test_honesty result line.
   verdict.txt last line `QA <pr> <head8> PASS|QA_FAILED|NOT_CHECKED <names>` gives the exit code (0, 1, 2); test_honesty.json is the script output. A missing or unreadable file is
   "not checked", never a pass.
 - ci_line(runs, ...): GitHub check-runs [{name, status, conclusion}] -> one `ci` result line. success counts as pass, failure and timed_out as fail, cancelled and anything
   not finished as not checked, skipped as nothing. Mac checks and Mergify's own checks are ignored (a Mac shard never blocks). No counted run = not checked.
 - verdict_event(need, lines, head, ticket): qa.latest + qa.verdict -> the engine event {"type": "QA_PASSED"|"QA_FAILED", ...} or None while a check is owed.
 The ci and scope failure order: a ci failure and a scope failure on one head are both QA_FAILED; the event does not name which came first (LIMIT).
 LIMIT: run_id and finished_at come from the mtime of verdict.txt, valid for in-place runs (qa_run.sh writes in place); a copied folder gets the copy time, and two runs can share a run_id (whole seconds).
 Run live by the QA Lead on his real facts folders (9ff38c6b): #410 gives a test_honesty pass and #411 a fail; the scope and CI paths and these unit tests were not run there.
 NOT MEASURED: the QA Server file formats are as relayed by the QA Lead (17:51), checked on fixture runs of #410 and #411 only by his report; scope, CI intake, the risk read,
 by-eye, Mac and the Dum-E hand-off are not run on the server."""
import os
from datetime import datetime, timezone

from . import qa as _qa
from . import regfile
from . import qa_results as _res

CODES = {"PASS": 0, "QA_FAILED": 1, "NOT_CHECKED": 2}
IGNORED = ("mac", "mergify")
CI_CHECK = "engine"                                              # the one check-run of bifrost-ci.yml (job `engine`); read from the workflow and a real check-runs REST read


def _text(path):
    try:
        return regfile.read_regular_text(path)      # a FIFO or other non-regular file, or one over 8 MB, is "not read", never a hang
    except (OSError, ValueError):
        return None


def server_verdict(run_dir, ticket=None, head=None):
    """-> (VERDICT word, [failing check names]) from verdict.txt, or (None, []) when it is missing, not a QA line, a word other than PASS, QA_FAILED or NOT_CHECKED, or (when
    ticket and head are given) a line for another ticket or head. The PASS rest is free text and gives no names (a PASS line that names tests:<module> or npm_ci is
    contradicting itself: (None, [])); the QA_FAILED and NOT_CHECKED rest is space-separated names: test_honesty, tests:<module>, npm_ci."""
    v = _text(os.path.join(run_dir, "verdict.txt"))
    words = v.strip().splitlines()[-1].split() if v and v.strip() else []
    if len(words) < 4 or words[0] != "QA" or words[3] not in CODES:
        return None, []
    if (ticket is not None and words[1] != str(ticket)) or (head is not None and words[2] != str(head)[:8]):
        return None, []
    names = [w for w in words[4:] if w == "npm_ci" or (w.startswith("tests:") and len(w) > 6)]
    if words[3] == "PASS":
        return (None, []) if names else ("PASS", [])
    return words[3], words[4:]


def run_stamp(run_dir):
    """-> (run_id, finished_at): the file has neither, so both come from the mtime of verdict.txt (whole seconds; ISO time with its offset)."""
    try:
        t = os.stat(os.path.join(run_dir, "verdict.txt")).st_mtime
    except OSError:
        return None                                              # no file: not checked, never a raise
    return int(t), datetime.fromtimestamp(int(t), timezone.utc).isoformat()


def read_run(run_dir, ticket, head, run_id, finished_at):
    """-> the test_honesty result line of one QA Server run, or None when the ticket, head, run id or time are bad."""
    word, _ = server_verdict(run_dir, ticket, head)
    code = CODES.get(word)
    out = _text(os.path.join(run_dir, "test_honesty.json"))
    return _res.result("test_honesty", code, out, ticket, head, run_id, finished_at)


def server_line(run_dir, ticket, head, run_id, finished_at):
    """-> the `server` line of a run: fail when the run says QA_FAILED for a changed test module or npm ci (the check lines do not carry that), pass for PASS, else None.
    verdict_event reads it through qa.latest, so a newer run replaces an older one."""
    word, names = server_verdict(run_dir, ticket, head)
    if word == "QA_FAILED" and any(n == "npm_ci" or n.startswith("tests:") for n in names):
        res = "fail"
    elif word == "PASS":
        res = "pass"
    else:
        return None
    return {"check": "server", "ticket": str(ticket), "head": head, "result": res, "run_id": run_id, "finished_at": finished_at}


def ci_line(runs, ticket, head, run_id, finished_at):
    """-> the ci result line from GitHub check-runs."""
    seen = []
    for r in runs if isinstance(runs, list) else []:
        if not isinstance(r, dict):
            continue
        name = str(r.get("name", "")).lower()
        if r.get("head_sha") != head or any(w in name for w in IGNORED) or r.get("conclusion") == "skipped":
            continue
        if name != CI_CHECK:
            continue                                             # an unknown check name says nothing
        seen.append(r.get("conclusion") if r.get("status") == "completed" else None)
    if any(c in ("failure", "timed_out") for c in seen):
        res = "fail"
    elif seen and all(c == "success" for c in seen):
        res = "pass"
    else:
        res = "not checked"
    return {"check": "ci", "ticket": str(ticket), "head": head, "result": res, "run_id": run_id, "finished_at": finished_at}


def verdict_event(need, lines, head, ticket):
    """lines: result lines, plus `server` lines from server_line(); a non-list or a non-dict line is not checked (None, no event). A newest `server` line that failed is QA_FAILED.
    LIMIT: the event does not name the failing checks; a newer NOT_CHECKED run does not clear an older fail (conservative)."""
    if not isinstance(lines, list) or not all(isinstance(x, dict) for x in lines):
        return None
    server_failed = _qa.latest(lines).get(head, {}).get("server") == "fail"
    v = "QA_FAILED" if server_failed and isinstance(head, str) and _qa.SHA.match(head) else _qa.verdict(_res.need_with_extras(need, lines) if isinstance(need, dict) else need, _qa.latest(lines), head)
    return None if v is None else {"type": v, "ticket": str(ticket), "head_sha": head}
