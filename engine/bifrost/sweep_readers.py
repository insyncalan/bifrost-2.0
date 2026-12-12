"""G11 rows NEW-N2b (ticket 2015) and NEW-N2c (ticket 2016): pure readers for the sweep's Build rungs (gather build_progress, verify movement) and QA rungs (gather checks, verify blocking_checks_have_result).
Nothing here reads a file, a clock, git or the ledger, and nothing is written: the caller hands in the results-file entry and the KV row.
A fact that was not read is None = NOT CHECKED, never a pass and never "no movement". A verdict is given only from facts the entry or the row holds.
LIMIT: whether a `read` or `by_eye` check is also owed (qa.required) is not on the row, so the QA verdict is False or None, never True; whether live rows carry gh_state.head_sha is NOT CHECKED.
Row 2016 adds the Ready to Merge and Rework readers (gather merge_queue, verify left_stage) and the Merged reader (gather cut, verify not_left_out_of_a_cut). The Mergify queue state is read from the stored Dum-E commit-checks copy of the PR head (queue_state): a reader the caller injects; without one the gather says `queue=not read`.
The cut reader runs git only through the `check` callable the caller hands in (in_tag.check_tag with an injected run)."""
import datetime
import json
import os
import re

from . import build_progress, qa, qa_record, kv_ledger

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


def build_data(ent, clock=None, head=None):
    """PURE. -> {count, last, action, moved} for the sweep's gather build_progress, or None when the entry cannot be judged (no entry, bad entry).
    Row 2153: `clock` = (hour, since), the clock the sweep judges the rung at (the whole hours of the stage clock and its latest event time), `head` = the row's gh_state.head_sha. An entry whose hour or since is not the clock's is stale and an entry that names another head is for another PR head: both are None (NOT CHECKED), never a verdict. No clock = judged as before (the entry's own hour, no head check). With a clock the head check fails closed (ruling 07-12): a row with no head (head None) or an entry with no head key is None (NOT CHECKED), never a pass; build_results writes the entry's head key."""
    if clock is not None:
        if not isinstance(ent, dict) or not isinstance(clock, tuple) or len(clock) != 2 or ent.get("hour") != clock[0] or ent.get("since") != clock[1]:
            return None
        if isinstance(ent.get("hour"), bool) or isinstance(ent.get("since"), bool):
            return None
        if not isinstance(head, str) or ent.get("head") != head:
            return None
    elif head is not None and isinstance(ent, dict) and "head" in ent and ent["head"] != head:
        return None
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
    """PURE. -> {head, results: {check: result}} for the sweep's gather checks, or None. head = gh_state.head_sha (40 lowercase hex, else None = not read); results = the newest result of each check on that head (qa.latest) from row["qa"][head8]. Lines of another head, lines that are not objects and lines with a check or result that is not text are not counted; a line on this head whose result is text but not exactly one of qa_record.RESULTS makes the whole read None (NOT CHECKED)."""
    gh = kv_ledger.field_of(row, "gh_state")
    head = gh.get("head_sha") if isinstance(gh, dict) else None
    if not isinstance(head, str) or not qa.SHA.match(head):
        return None
    lines = _lines_of(row, head)
    if lines is None:
        return None
    mine = [dict(r, result=NOT_CHECKED_RESULT) if r["result"].strip().lower() == NOT_CHECKED_RESULT else r for r in lines if isinstance(r, dict) and r.get("head") == head and isinstance(r.get("check"), str) and isinstance(r.get("result"), str)]      # row 2190: "NOT CHECKED" or "Not checked" is the same word as "not checked", never a real result
    if any(r["result"] not in qa_record.RESULTS for r in mine):      # row 2153: only the words the producer writes (pass, fail, not checked) are a result; "" or "PASS" = NOT CHECKED, never counted
        return None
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
        if not isinstance(r, str) or r.strip().lower() == NOT_CHECKED_RESULT:      # row 2190: case-insensitive
            return False
    return None


_TAG = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
_SHA = re.compile(r"[0-9a-f]{40}")


QUEUE_CHECK = "Queue: merge"


def queue_state(detail, head=None):
    """PURE. Queue state of a PR from the stored Dum-E commit-checks copy of its head sha (detail = {sha, check_runs [{name, status, conclusion}], check_total, complete, labels (optional)}) -> (state, reason): state True = queued, False = not queued, None = NOT CHECKED with the reason text.
    Queued = a check run named `Queue: merge` that is NOT completed; a label named exactly `queue` (case-insensitive) is a SECOND source (also queued). Not queued = the checks were read complete (and are for `head` when given) and neither source says queued.
    Anything unreadable, malformed, incomplete or for another sha is (None, reason), never False."""
    if not isinstance(detail, dict):
        return None, "no checks copy"
    if head is not None and detail.get("sha") != head:
        return None, "checks copy is not for the head sha"
    labels = detail.get("labels")
    if isinstance(labels, list) and any(isinstance(x, str) and x.lower() == "queue" for x in labels):
        return True, "label"
    runs = detail.get("check_runs")
    if not isinstance(runs, list) or not all(isinstance(r, dict) for r in runs):
        return None, "checks copy malformed"
    if detail.get("complete") is not True or detail.get("check_total") != len(runs):
        return None, "checks copy not complete"
    if labels is not None and not isinstance(labels, list):
        return None, "labels malformed"
    for r in runs:
        if r.get("name") == QUEUE_CHECK:
            st = r.get("status")
            if not isinstance(st, str):
                return None, "queue check has no status"
            return st != "completed", "check"
    return False, "no queue check"


def queue_data(got, queue=None):
    """PURE. `got` = what KVLedger.get gives on a FRESH read, (row, revision) or None -> {stage, pr, queued, queue_reason} for the sweep's gather merge_queue (stage = the engine stage, "4R" for sub_state rework; pr = filled in by the caller with sweep_tick.pr_of; queued = True/False/None from queue_state of `queue`, the stored checks copy the caller read, None = NOT CHECKED when `queue` is None or unreadable, queue_reason = the reason), or None when the read failed, the row is not an object or its stage is outside the stage rules."""
    row = got[0] if isinstance(got, tuple) and len(got) == 2 else None
    if not isinstance(row, dict):
        return None
    try:
        st = kv_ledger.row_engine_stage(row)[0]
    except (kv_ledger.NotChecked, ValueError):
        return None
    if st is None:
        return None
    if st == 4 and row.get("sub_state") == "rework":
        st = "4R"
    queued, why = queue_state(queue, (row.get("gh_state") or {}).get("head_sha") if isinstance(row.get("gh_state"), dict) else None) if queue is not None else (None, "no queue reader")
    return {"stage": st, "pr": None, "queued": queued, "queue_reason": why}


def queue_words(data):
    """PURE. The person-facing queue text of a merge_queue gather: `queue: in the merge queue`, `queue: not in the merge queue: <reason>` or `queue: queue state not read: <reason>` (NOT CHECKED, never a pass). The stage-4 verdict itself stays left_stage (sweep.json: act none)."""
    q = data.get("queued") if isinstance(data, dict) else None
    why = data.get("queue_reason") if isinstance(data, dict) else None
    if q is True:
        return "queue: in the merge queue"
    if q is False:
        return "queue: not in the merge queue: %s" % why
    return "queue: queue state not read: %s" % (why or "no reason")


def left_stage(data):
    """PURE. Verdict of verify `left_stage`: False while the fresh stage is 4 or "4R" (still in the lane), True when it is any other whole stage (it left), None when the data has no stage."""
    st = data.get("stage") if isinstance(data, dict) else None
    if st == "4R" or (isinstance(st, int) and not isinstance(st, bool) and st == 4):
        return False
    if isinstance(st, int) and not isinstance(st, bool):
        return True
    return None


def cut_tag(cut):
    """PURE. The tag of a cut that counts (an object, ubuntu exactly "pass", not skipped, tag text v<digits>.<digits>.<digits>), else None."""
    if not isinstance(cut, dict) or cut.get("skipped") is True or cut.get("ubuntu") != "pass":
        return None
    tag = cut.get("tag")
    return tag if isinstance(tag, str) and _TAG.fullmatch(tag) else None


def cut_when(cut):
    """PURE (row 2190). The `when` of a cut file (tools/cut_run.py writes ISO text with an offset, or whole seconds) as whole seconds, or None (missing, not text, no offset, not a time)."""
    v = cut.get("when") if isinstance(cut, dict) else None
    if isinstance(v, int) and not isinstance(v, bool):
        return v if 0 <= v < 10 ** 11 else None      # whole seconds
    if not isinstance(v, str):
        return None
    try:
        d = datetime.datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return int(d.timestamp()) if d.tzinfo is not None else None


def cut_data(cut, ticket, row, repo, check, why=None):
    """-> {tag, in_tag: True|False} for the sweep's gather cut, or None (NOT CHECKED). Row 2190: a cut with no readable `when`, or made before the row's `entered` (the ticket was merged after it), is None for that ticket. Needs a stage 5 row with a 40-hex gh_state.merge_sha, a cut that counts (cut_tag), a repo, and ONE answer of `check(rows, tag, repo)` (in_tag.check_tag with an injected run): `released` = True, `not_in_tag` = False, `not_checked`, a malformed answer or an Exception = None. KeyboardInterrupt and SystemExit propagate. Row 2326: `why`, when a list, gets ONE reason text appended whenever the answer is None (which input was not read); the answer itself is unchanged."""
    def no(text):
        if isinstance(why, list):
            why.append(text)
        return None
    tag = cut_tag(cut)
    gh = kv_ledger.field_of(row, "gh_state")
    sha = gh.get("merge_sha") if isinstance(gh, dict) else None
    if tag is None:
        return no("the cut has no tag")
    if not repo:
        return no("no --repo")
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        return no("no merge_sha" if sha is None else "merge_sha is not a git sha")
    when = cut_when(cut)
    ent = row.get("entered") if isinstance(row, dict) else None
    if when is None:
        return no("the cut has no readable when")
    if not isinstance(ent, int) or isinstance(ent, bool):
        return no("the row has no entered")
    if when < ent:
        return no("the row entered after the cut was made")
    try:
        if kv_ledger.row_engine_stage(row)[0] != 5:
            return no("the row is not at stage 5")
        res = check([{"ticket": ticket, "merge_sha": sha}], tag, repo)
    except Exception as e:      # noqa: BLE001  (git or a bad row: NOT CHECKED, never a traceback)
        return no("the tag check raised %s" % type(e).__name__)
    if not isinstance(res, dict):
        return no("the tag check gave no answer")
    if res.get("released") == [ticket]:
        return {"tag": tag, "in_tag": True}
    nit = res.get("not_in_tag")
    if isinstance(nit, list) and len(nit) == 1 and isinstance(nit[0], dict) and nit[0].get("ticket") == ticket:
        return {"tag": tag, "in_tag": False}
    return no("the tag check named the ticket in neither list")


def not_left_out_of_a_cut(data):
    """PURE. Verdict of verify `not_left_out_of_a_cut`: False when in_tag is True (in the cut tag and still Merged: left out), True when in_tag is False (waits for the next cut), None otherwise."""
    v = data.get("in_tag") if isinstance(data, dict) else None
    return (not v) if isinstance(v, bool) else None


DONECHECK_FORMAT = 2
DONECHECK_RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "rules", "donecheck.json")
_TICKET = re.compile(r"[0-9]+", re.ASCII)
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)$")
_LINE_END = re.compile(r"\r\n|\r|\n")


def donecheck_rules(path=None):
    """-> (authors, by) from engine/rules/donecheck.json, or None when the file is missing or malformed (NOT CHECKED)."""
    try:
        with open(path or DONECHECK_RULES) as f:
            cfg = json.load(f)
        authors, by = cfg["authors"], cfg["by"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    if not isinstance(authors, list) or not authors or not all(isinstance(a, str) and a for a in authors):
        return None
    if not isinstance(by, str) or not re.fullmatch(r"[A-Za-z]+", by):
        return None
    return authors, by


def _verdict_lines(body):
    """PURE. The lines of one comment body that are outside a fenced code block, split on \\n, \\r\\n and \\r only (U+2028 and the other unicode breaks are NOT line ends here)."""
    fence = None
    for line in _LINE_END.split(body):
        m = _FENCE.match(line)
        if fence is None:
            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
                fence = m.group(1)
                continue
            yield line
        elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not m.group(2).strip(" \t"):
            fence = None


def branch_data(refs, ticket, pr=None, pr_conflict=False):
    """Row 2129: -> {"branch_exists": True, "branch": "row-<ticket>"} read from `refs`, the stored Dum-E copy of the repo refs (PROPOSED shape: a dict whose keys are branch names; read once by the caller), or None = not read = NOT CHECKED. It never returns False: an absent branch is NOT CHECKED, never fail (ticket AP3, PM ruling Q2).
    None when: the copy is not a dict, or is empty (an empty copy is not a read); the ticket is not a plain ASCII number; the key row-<ticket> is absent (the key must match exactly: git branch names are case-sensitive, "Row-1" or "row-1 " is not row-1); the key is present with a null, empty, blank or non-text sha; `pr_conflict` is True (the row names its PR twice with two numbers, or with a malformed value: the row is contradictory, not read). Present with a valid sha string = True. `pr` is the row's PR number, kept for the caller's line, it does not change the result. Pure: no file, no gh."""
    if not isinstance(refs, dict) or not refs or pr_conflict:
        return None
    if not (isinstance(ticket, str) and ticket.isascii() and ticket.isdigit()):
        return None      # not a plain number: no branch name is built from it
    name = "row-%s" % ticket
    if name in refs and isinstance(refs[name], str) and refs[name].strip():
        return {"branch_exists": True, "branch": name}
    return None      # absent, or no usable sha under the key: NOT CHECKED, never False


_CREATED_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", re.ASCII)


def _comment_time(v):
    """PURE. The created_at text tools/sweep_comments.py writes (UTC, YYYY-MM-DDTHH:MM:SSZ) as a sortable text, or None (missing or unreadable)."""
    if isinstance(v, str) and _CREATED_AT.fullmatch(v):
        try:
            datetime.datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            return None
        return v
    return None


def _comment_seconds(at):
    return int(datetime.datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp())


def donecheck_data(ticket, comments, entered=None):
    """PURE (rows 2134, 2157). -> {"verdict": "pass" | "fail" | None} for the sweep's gather donecheck, or None (NOT CHECKED) when the comments of `ticket` are not readable.
    `comments` = {"version": 2, "comments": {ticket: [{"author", "created_at", "body"}, ...]}} oldest first (tools/sweep_comments.py writes it); a file of any other version, including the old {ticket: [body, ...]} form, is None. No gh call is made here.
    `ticket` is stripped and must be ASCII digits, else None. Only a comment whose author is in engine/rules/donecheck.json counts; the rules file unreadable = None.
    A verdict line starts at the START of a line (at most 3 spaces of indent, no other whitespace), outside a fenced code block, and reads exactly: APPROVE-DONECHECK or NOT-COMPLETE-DONECHECK, one or more spaces, the bare ticket id, an optional commit sha (7 to 40 lowercase hex), `by <name from the rules file>`, an optional (parenthesised note with no nested parentheses). Anything else on the line, any non-ASCII whitespace outside the note, and a line without `by <name>` does not count.
    A comment with no readable created_at (the UTC text YYYY-MM-DDTHH:MM:SSZ) is not counted; comments are read oldest first by created_at (stable), not by list position.
    Row 2190: when `entered` (the row's stage entry, whole seconds) is given, a comment made before it is stale and does not count (a ticket merged again is not passed by an old comment): the verdict is then None, NOT CHECKED.
    The NEWEST counted line wins (the last comment, then the last line of it): APPROVE = "pass", NOT-COMPLETE = "fail". No counted line = verdict None."""
    if not isinstance(ticket, str):
        return None
    ticket = ticket.strip(" \t\r\n")      # ASCII whitespace only: a no-break space is not stripped and fails the digit test
    if not _TICKET.fullmatch(ticket):
        return None
    if not isinstance(comments, dict) or comments.get("version") != DONECHECK_FORMAT or isinstance(comments.get("version"), bool):
        return None
    by_ticket = comments.get("comments")
    if not isinstance(by_ticket, dict) or ticket not in by_ticket or not isinstance(by_ticket[ticket], list):
        return None
    if not all(isinstance(c, dict) for c in by_ticket[ticket]):      # a body-only entry is the old form
        return None
    rules = donecheck_rules()
    if rules is None:
        return None
    authors, by = rules
    pat = re.compile(r"(APPROVE|NOT-COMPLETE)-DONECHECK +" + ticket + r"(?: +[0-9a-f]{7,40})? +by +" + re.escape(by) + r"(?: +\((?:[^()\s\x00-\x1f\x7f]| )*\))? *")
    verdict = None
    timed = []
    for i, c in enumerate(by_ticket[ticket]):
        if not isinstance(c, dict) or not isinstance(c.get("body"), str) or c.get("author") not in authors:
            continue
        at = _comment_time(c.get("created_at"))
        if at is not None and not (isinstance(entered, int) and not isinstance(entered, bool) and _comment_seconds(at) < entered):      # no readable created_at, or made before the stage entry: the comment does not count (a stale one cannot pass)
            timed.append((at, i, c))
    timed.sort(key=lambda x: (x[0], x[1]))      # the stored order is not trusted: oldest first by created_at, stable
    for _, _, c in timed:
        for line in _verdict_lines(c["body"]):
            m = pat.fullmatch(line.lstrip(" ")) if len(line) - len(line.lstrip(" ")) <= 3 else None
            if m:
                verdict = "pass" if m.group(1) == "APPROVE" else "fail"
    return {"verdict": verdict}


def donecheck_verdict(data):
    """PURE. Verdict of verify `done_check_passes`: True for "pass", False for "fail", None otherwise."""
    v = data.get("verdict") if isinstance(data, dict) else None
    return True if v == "pass" else False if v == "fail" else None
