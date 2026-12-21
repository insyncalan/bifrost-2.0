#!/usr/bin/env python3
"""queue_tick --kv --check-name NAME [--state DIR] [--repo REPO] [--reader-rule exact|same_name] [--send]: the live caller of the `queue` label (row 1887, G11 R2).
For every KV row at engine stage 4 (Ready to Merge) with an integer `pr`, not in rework and not held, the tick reads the PR (pr.get), its checks (commit.checks) and its comments (issue.comments.list) through the injected send and decides the READ with live_gates.open_gates: the row's read_record plus the READ and RETRACTED comments, owner and PR author excluded, newest read wins (CHANGES wins a tie), a retraction withdraws the APPROVE, a read on another head is stale. The `queue` label is added only when that read gate is pass AND the check of --check-name is green on the head. --check-name is REQUIRED (no default: e.g. --check-name engine for insyncalan/bifrost-2.0, --check-name 'Tests passed' --repo code for clark); missing = usage error, exit 2, nothing called. Right before issue.label.add (--send) the head is read AGAIN with pr.get; a head that moved = not_ready, no label.
The KV holds ONE read (read_record); the other reads and the retractions come from issue.comments.list. A comments read not shown complete = NOT CHECKED (never a pass). The reply shows only the last comments: when count == shown the reply suffices (no store call); when count > shown the full list is read from the store the reply names (full_list_raw: detail.store, key like comments.bifrost-2.0.648) through the injectable store_get(key) -> dict|None (default: the wo venv python runs ~/wo/dume_store.py get KEY; see STORE_PYTHONS): complete true in the reply AND the store, len(store.comments) == count, store.fetched_at not before the request second (>= int(request time): the store stamps whole seconds), else NOT CHECKED 'N comments, M shown: full list not read: <reason>', no label. A reader who is the row owner, or the PR author by --reader-rule, loses the record (comments may still decide).
A CHANGES comment for this PR blocks the label when it is newer than the record, or older but by a reader other than the record's `by` (compared by read_record.norm_name); an older CHANGES by the record's own reader is cleared by the record APPROVE, and an own later APPROVE clears only that reader's own CHANGES. A CHANGES with a colon after the verb (also after spaces or a tab), or with a name that cannot be read, has no reader and always blocks. The head may be 7 to 40 hex, bold, or absent.
Held = a truthy `hold`, a `stopped` field or work == 'hold'. A stage-4 row without an integer pr is not touched. A row outside the stage rules or a key whose read failed = NOT CHECKED (exit 2). A row with no read_record is not_ready without any call.
Dry by default: the PR and the checks are read through the injected send, the label call is NOT made (the line says `would label`). --send calls issue.label.add through the injected send and remembers the key queue:<pr>:<head8> in <STATE>/queue-done.json; a rerun skips a key in that file without any call. --send needs --state. The tick never writes the KV, never writes a ledger event and never removes a label.
Output: one line per row `queue <ticket> pr <n> <done|would label|not_ready|not_checked|REFUSED> <reason>` and a last line `queue tick labelled=N would=N not_ready=N not_checked=N refused=N`.
Exit 0 = every row done or not ready, 1 = a rule refused a read_record (REFUSED), 2 = anything NOT CHECKED (a row, the KV, the done file, a client that failed).
REPLY SHAPES (read through engine/bifrost/gh_facts.py, samples in engine/tests/gh_facts_samples.py): pr.get = detail.pr {state, draft, head_sha, built_by | body_head+body_len}; the PR author is the Built by line (gh_facts._built_by_author), never a GitHub login; commit.checks = detail {sha, check_runs [{name, status, conclusion, completed_at}], check_total, complete, statuses_complete} with sha equal to the PR head (a run carries no head_sha of its own: it takes the payload sha); issue.comments.list = detail {count, complete, last [...]}. A reply of any other shape = NOT CHECKED, never a label.
KEYS: every read key carries a per-run nonce (time_ns) and the checks, comments, re-read and label keys carry the head8 they act on; Dum-E dedups a key (same key = the earlier result, JetStream Nats-Msg-Id), so a run at another head or time never gets an old result and a new head is a new label key.
LIMIT: the shape of issue.label.add, the user/body fields of the comments in `last` (the sample has them trimmed), a built_by on a real PR read, and whether Dum-E takes REPO as its repo argument, are NOT CHECKED here (no live run)."""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import gh_facts, held_row, kv_ledger, live_gates, qa_reads, queue_label, read_record  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exit_tick  # noqa: E402      # the one open_regular + _load: a FIFO input file is refused, never opened

NAME = "queue-tick"
REQUESTER = "queue_tick"
DEFAULT_REPO = "insyncalan/bifrost-2.0"       # the repo handed to every dume op; queue_label itself always says "code" (the clark repo)
READER_RULE = "same_name"                         # open question 1: "exact" = queue_label.should_label (reader text != PR author), "same_name" = qa_reads.same_name (whole word)
DONE_FILE = "queue-done.json"


def held(row):
    return bool(row.get("hold")) or held_row.stopped_or_work_hold(row)


def candidates(rows):
    """PURE. ([(ticket, pr, row)] at engine stage 4, not rework, not held, integer pr; [NOT CHECKED lines]) in ticket order. Other rows are not touched."""
    out, nc = [], []
    stages, outside = kv_ledger.engine_stages_split(rows)
    nc.extend(kv_ledger.outside_lines(outside))
    for t in sorted(stages, key=lambda x: (len(str(x)), str(x))):
        r = rows[t]
        pr = r.get("pr")
        if stages[t] != 4 or r.get("sub_state") == "rework" or held(r) or isinstance(pr, bool) or not isinstance(pr, int):
            continue
        out.append((str(t), pr, r))
    return out, nc


def reads_of(row):
    """PURE. (reads, None) | (None, 'NOT CHECKED: ...') | (None, 'REFUSED: ...'). No read_record = ([], None) = no read, never a pass. The one read has the shape should_label takes: {sha8, verdict, reader, id, ts}."""
    rr = row.get("read_record")
    if rr is None:
        return [], None
    if not isinstance(rr, dict):
        return None, read_record.NC + "the read_record is not an object"
    sha8, verdict = rr.get("sha8"), rr.get("verdict")
    if not (isinstance(sha8, str) and len(sha8) == 8):
        return None, read_record.NC + "the read_record has no 8-character sha8"
    if verdict not in read_record.VERDICTS:
        return None, read_record.REF + "verdict %r is not APPROVE or CHANGES" % (verdict,)
    if "head" not in rr:
        return None, read_record.NC + "the read_record has no head (old shape)"
    head = rr["head"]
    if not (isinstance(head, str) and re.fullmatch(r"[0-9a-f]{40}", head) and head.startswith(sha8)):
        return None, read_record.REF + "the read_record head %r is not a 40-hex head starting with its sha8 %s" % (head, sha8)
    by = read_record.clean_name(rr.get("by"))
    if by is None:
        return None, read_record.NC + "the read_record has no plain reader login"
    commenter = read_record.norm_name(rr.get("commenter"))
    if commenter is None:
        return None, read_record.NC + "the read_record has no commenter (the gate does not count it)"
    if verdict == "APPROVE" and read_record.signer_kind(by) == "relay":
        return None, read_record.REF + "'%s' is a relay login, not a reader: the gate does not count the record" % by      # live_gates._record_signer: a relay-signed APPROVE never counts (read_record.py:292)
    if commenter != by.casefold() and commenter not in read_record.RELAY_LOGINS:      # live_gates.py:159: the commenter is the reader OR a relay login that relays the reader's READ
        return None, read_record.REF + "commenter %s is not the reader %s: the gate does not count the record" % (rr.get("commenter"), by)
    at = read_record.at_value(rr.get("at"))
    if at is None:
        return None, read_record.NC + "the read_record has no readable at"
    return [{"sha8": sha8, "head": head, "verdict": verdict, "reader": by, "id": "rr:%s:%s" % (sha8, int(at)), "ts": int(at)}], None


def load_done(state):
    """-> set of keys; a missing file = empty; an unreadable one raises ValueError (NOT CHECKED: idempotency cannot be proven)."""
    if not state:
        return set()
    p = Path(state) / DONE_FILE
    if not p.exists():
        return set()
    try:
        v = exit_tick._load(p)
    except (OSError, ValueError) as e:
        raise ValueError("the done file cannot be read: %s" % type(e).__name__)
    if not isinstance(v, list) or not all(isinstance(k, str) for k in v):
        raise ValueError("the done file is not a list of keys")
    return set(v)


def save_done(state, keys):
    p = Path(state) / DONE_FILE
    tmp = p.with_name(DONE_FILE + ".tmp")
    tmp.write_text(json.dumps(sorted(keys)))
    os.replace(tmp, p)


def _ok(res):
    return (res or {}).get("status") in ("done", "noop")


def _pr_view(res):
    """PURE. (head, author, why_not_open, why_unread). Real layout only: detail.pr {state, draft, head_sha, built_by | body_head + body_len}. head = the 40-hex head_sha, author = the Built by name (gh_facts._built_by_author) or None, why_not_open = text when draft or not open, why_unread = text when the read cannot be used (any other shape)."""
    d = gh_facts.detail_of(res)
    p = d.get("pr") if isinstance(d, dict) else None
    if not isinstance(p, dict):
        return None, None, None, "pr.get failed or has no detail.pr: %s" % str((res or {}).get("status") if isinstance(res, dict) else None)[:40]
    head = p.get("head_sha")
    if not isinstance(head, str) or not queue_label._HEX40.match(head):
        return None, None, None, "pr.get gave no 40-hex head_sha"
    author, _ = gh_facts._built_by_author(p)
    state = "PR is a draft or not open" if p.get("draft") is not False or p.get("state") != "open" else None
    return head, author, state, None


def _checks(res, head):
    """PURE. (runs, None) | (None, why). Real layout: detail {sha, check_runs, check_total, complete, statuses_complete}; usable only when shown complete and for this head. A run has no head_sha of its own: it takes the payload sha."""
    cd = gh_facts.detail_of(res)
    why = gh_facts.checks_why(res, cd)
    if why:
        return None, why
    if not isinstance(cd, dict) or cd.get("sha") != head:
        return None, "the checks are for another commit (payload sha %s, PR head %s)" % ((cd or {}).get("sha") if isinstance(cd, dict) else None, head[:8])
    runs = cd.get("check_runs")
    if not all(isinstance(r, dict) for r in runs):
        return None, "the check_runs layout is not readable"
    return [dict(r, head_sha=head) for r in runs], None


def _clean(items, keep_approve=False):
    """PURE. The comment objects live_gates reads: every comment except a READ APPROVE (AP2: a comment APPROVE is not a read for the label; a RETRACTED line is not a READ line and stays); a plain string user becomes {login}."""
    out = []
    for c in items:
        if not isinstance(c, dict):
            continue
        p = read_record.parse_read_line(c.get("body"))
        if p is not None and p.get("verdict") == "APPROVE" and not keep_approve:
            continue
        if isinstance(c.get("user"), str):
            c = dict(c, user={"login": c["user"]})
        out.append(c)
    return out


def _epoch(v):
    """PURE. seconds since the epoch of a number, a numeric STRING of epoch seconds (the store's fetched_at, e.g. '1796133505', a fraction allowed) or an ISO-8601 text ('...Z' or an offset), else None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        t = v.strip()
        if t.replace(".", "", 1).isdigit() and t.isascii():
            return float(t)
        try:
            d = datetime.datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).timestamp()
    return None


STORE_PYTHON_ENV = "QUEUE_TICK_STORE_PYTHON"
# first existing executable wins: env override (if set), then the wo venv pythons. The system python3 has no nats module and is never used.
STORE_PYTHONS = (("env", STORE_PYTHON_ENV), ("path", "~/wo/venv/bin/python"), ("path", "~/wo-venv/bin/python"))


def _is_exe(p):
    return os.path.isfile(p) and os.access(p, os.X_OK)


def _store_python(exists=None, environ=None):
    """The interpreter for the store reader: the first existing one of STORE_PYTHONS. None exists = RuntimeError (NOT CHECKED); never sys.executable."""
    exists = exists or _is_exe
    environ = os.environ if environ is None else environ
    for kind, v in STORE_PYTHONS:
        p = environ.get(v) if kind == "env" else os.path.expanduser(v)
        if p and exists(p):
            return p
    raise RuntimeError("no store reader python")


def default_store_get(key, runner=None, exists=None, environ=None):
    """Reads one dume_store object: <wo venv python> ~/wo/dume_store.py get KEY -> the JSON object (interpreter from STORE_PYTHONS: env QUEUE_TICK_STORE_PYTHON, ~/wo/venv/bin/python, ~/wo-venv/bin/python). Raises on any failure (no interpreter, non-zero exit, no JSON); the tick turns that into NOT CHECKED. runner and exists are injectable so tests start no process. Never run for real in tests."""
    py = _store_python(exists, environ)
    path = os.path.join(os.path.expanduser("~"), "wo", "dume_store.py")
    r = (runner or subprocess.run)([py, path, "get", key], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError("dume_store get exit %d" % r.returncode)
    return json.loads(r.stdout)


def full_list_raw(rd, store_get, asked_at):
    """(raw comment objects, None) | (None, why): the ONE store reader (also used by tools/gh_facts_collect.py, row 1902). rd = the list reply detail with count > shown. Ruling 18:00: read the store object the reply names; needs complete True in the reply AND in the store, len(store.comments) == count, fetched_at not before the request second (fetched_at >= int(asked_at); the store's fetched_at is whole seconds)."""
    if rd.get("complete") is not True:
        return None, "the reply is not complete (complete %s)" % rd.get("complete")
    key = rd.get("store")
    if not isinstance(key, str) or not key:
        return None, "the reply names no store"
    try:
        doc = (store_get or default_store_get)(key)
    except Exception as e:  # noqa: BLE001  (any failure is NOT CHECKED, never a guess)
        return None, "the store read failed (%s)" % type(e).__name__
    if not isinstance(doc, dict):
        return None, "the store %s is missing" % key
    items = doc.get("comments")
    if doc.get("complete") is not True:
        return None, "the store is not complete (complete %s)" % doc.get("complete")
    if not isinstance(items, list) or not all(isinstance(c, dict) for c in items):
        return None, "the store comments are not readable"
    if len(items) != rd["count"]:
        return None, "the store has %d comments, the reply says %d" % (len(items), rd["count"])
    at = _epoch(doc.get("fetched_at"))
    if at is None:
        return None, "the store has no readable fetched_at"
    if not at >= int(asked_at):
        return None, "the store is older than the request (fetched_at %s)" % doc.get("fetched_at")
    return items, None


def _full_list(rd, store_get, asked_at, keep_approve=False):
    """(comment objects as live_gates reads them, None) | (None, why): full_list_raw, then _clean."""
    items, why = full_list_raw(rd, store_get, asked_at)
    return (None, why) if why else (_clean(items, keep_approve), None)


def _comments(res, store_get=None, asked_at=0.0, keep_approve=False):
    """PURE except store_get. (list of comment objects, None) | (None, why). The list reply shows the last 3 comments. When count == shown and the reply is complete, the reply's comments suffice and NO store is read. When count > shown the full list is read from the store the reply names (_full_list; every failure says 'N comments, M shown: full list not read: <reason>'). A read not shown complete is not usable. AP2 of the R2 row: the APPROVE comes from the row's read_record ONLY; a comment can block (CHANGES, RETRACTED) but never approve. The user of a comment is a plain string (the Dum-E shape) or {login}; a string becomes {login} for live_gates."""
    rd = gh_facts.detail_of(res)
    cnt = rd.get("count") if isinstance(rd, dict) else None
    last = rd.get("last") if isinstance(rd, dict) else None
    if isinstance(last, list) and isinstance(cnt, int) and not isinstance(cnt, bool) and len(last) < cnt:
        items, why = _full_list(rd, store_get, asked_at, keep_approve)
        if why:
            return None, "%d comments, %d shown: full list not read: %s" % (cnt, len(last), why)
        return items, None
    why = gh_facts.comments_why(res, rd)
    if why:
        if isinstance(rd, dict) and isinstance(rd.get("last"), list) and isinstance(rd.get("count"), int) and not isinstance(rd.get("count"), bool):
            why = "%d comments, %d shown (complete %s): %s" % (rd["count"], len(rd["last"]), rd.get("complete"), why)
        return None, why
    items = rd.get("last") if isinstance(rd, dict) else None
    if not isinstance(items, list):
        return None, "the comments layout is not readable"
    return _clean(items, keep_approve), None


def _read_line(body):
    """PURE. read_record.parse_read_line of the body with the 8-hex sha of its first line lower-cased first (parse_read_line itself takes lowercase hex only; an uppercase sha8 names the same head and must not slip past the block)."""
    if not isinstance(body, str):
        return None
    first, sep, rest = body.strip().partition("\n")
    return read_record.parse_read_line(_SHA_UP.sub(lambda m: m.group(1) + m.group(2).lower(), first) + sep + rest)


_SHA_UP = re.compile(r"^(READ [0-9]+ )([0-9A-Fa-f]{8})(?= )")


_READ_NOHEAD = re.compile(r"^READ ([0-9]+) CHANGES(?:[ \t]+([^\n]*))?$")      # sibling of read_record.READ for a CHANGES line that names NO head (no 8-hex token after the PR number); verb CHANGES only, an APPROVE without a head never counts


def _no_head_changes(body):
    """PURE. The PR number (text) of a first line 'READ <PR> CHANGES ...' with no sha8, else None."""
    m = _READ_NOHEAD.match(body.strip().split("\n", 1)[0].rstrip()) if isinstance(body, str) else None
    return m.group(1) if m else None


_BOLD_LEAD = re.compile(r"(\*\*|__)?(READ [0-9]+(?:[ \t]+(?:\*\*)?[0-9A-Fa-f]{7,40}(?:\*\*)?)?[ \t]+)(\*\*|__)?CHANGES(?:\*\*|__)?(?=[ \t:]|$)")      # a bold mark (two stars or two underscores, never three) at the start of the first line and/or around the verb CHANGES


def _tolerant_changes(body):
    """PURE. read_record.tolerant_changes (one rule, row 1893 AP3) of the body whose first line has the bold marks taken out ONLY at its start and directly around the verb CHANGES (row 1931, ruling Q1); the reader name and the reason are never touched, *** is not bold. For blocking only: an APPROVE never comes from this form."""
    if isinstance(body, str):
        first, sep, rest = body.strip().partition("\n")
        first = first.rstrip()
        m = _BOLD_LEAD.match(first)
        if m and (m.group(1) or m.group(3)):
            body = m.group(2) + "CHANGES" + first[m.end():] + sep + rest
    return read_record.tolerant_changes(body)


def _newer_changes(row, comments, head):
    """PURE. (True, comment id) of the first comment whose first line is a READ CHANGES line for this PR (any signer, the owner and the PR author included) that names this head (its sha8 or a 7 to 40 hex head, bold allowed, is a prefix of `head`, case-folded) or names no head, and that either is not older than the record's `at` (equal time: CHANGES wins, as in live_gates), or has a time or record `at` that cannot be read, or is older but its reader is not the record's `by` (norm_name compare). A colon after CHANGES (also after spaces or tabs) or an unreadable name gives no reader, so such an older CHANGES blocks. A CHANGES that names another head or another PR is skipped. (False, None) = none. Other verbs (RETRACTED, APPROVE) are not looked at here."""
    rr = row.get("read_record")
    rat = read_record.at_value(rr.get("at")) if isinstance(rr, dict) else None
    rby = rr.get("by") if isinstance(rr, dict) else None
    rby = read_record.norm_name(rby)
    for c in comments:
        p = _read_line(c.get("body"))
        tc = _tolerant_changes(c.get("body"))
        if p is not None and p.get("verdict") == "CHANGES":
            pr, hd, by = p["pr"], p["sha8"], p.get("by")
        elif p is None and tc is not None:
            pr, hd, by = tc
        else:
            continue
        if pr != str(row.get("pr")) or (hd is not None and not head.lower().startswith(hd)):
            continue
        t = read_record.at_value(c.get("created_at"))
        if rat is None or t is None or t >= rat:
            return True, c.get("id")
        if by is None or rby is None or read_record.norm_name(by) != rby:      # AP2: an older CHANGES by another (or unreadable) reader blocks; only the record reader's own older CHANGES is cleared by that reader's APPROVE
            return True, c.get("id")
    return False, None


def _record_excluded(row, author, reader_rule):
    """PURE. why text when the reader of the row's read_record may not read this row, else None: the row owner (always, folded as live_gates folds names) or the PR author (reader_rule: exact = same text, same_name = whole word). open_gates does not apply these to a read_record, only to comments."""
    rr = row.get("read_record")
    by = read_record.clean_name(rr.get("by")) if isinstance(rr, dict) else None
    if by is None:
        return None
    owners = live_gates._names(row.get("owner")) or set()
    if by.casefold() in owners:
        return "the reader %s is the row owner" % by
    if author and (qa_reads.same_name(by, author) if reader_rule == "same_name" else by == author):
        return "the reader %s is the PR author" % by
    return None


FILES_OP = "pr.diff"      # row 2399 (Romanoff read on 6fbd1cb0: pr.files is no Dum-E op): detail = {pr, truncated, file_list: [{filename, previous_filename?}]}, as tools/pickup_inputs.py and engine/tower/daily_cut.py read it
COMMENT_OP = "issue.comment"      # row 2399, PROPOSAL: detail of the call is not read, only its status
MERGIFY_BODY = "@mergifyio queue"
GRANT_LOGINS = frozenset({"wanda"})      # row 2399 (Wanda 01:19): the per-head WO-GRANT is posted by wanda only, no relay login


def _files(res):
    """PURE. (set of paths, None) | (None, why). A pr.diff reply that is truncated, or has no file_list, is NOT CHECKED (never 'not guarded'); a renamed file counts under its old and its new name."""
    rd = gh_facts.detail_of(res)
    fl = rd.get("file_list") if isinstance(rd, dict) else None
    if not isinstance(rd, dict) or rd.get("truncated") is not False or not isinstance(fl, list) or not fl:
        return None, "the changed-file list is not shown complete (truncated or no file_list)"
    out = set()
    for f in fl:
        names = [f.get("filename"), f.get("previous_filename")] if isinstance(f, dict) else [None]
        if not isinstance(names[0], str) or not names[0] or not (names[1] is None or isinstance(names[1], str)):
            return None, "a changed file has no readable name"
        for x in names:
            if x:
                out.add(x.lstrip("/"))
    return out, None


def guarded_paths(files, codeowners):
    """PURE. The files that sit on a path of the CODEOWNERS text of the PR's base: `/dir/` and `/dir` match everything below, `/file` the file, a pattern with * through fnmatch. Comments and blank lines are skipped."""
    import fnmatch
    pats = [ln.split()[0] for ln in codeowners.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    hit = set()
    for f in files:
        for p in pats:
            q = p.lstrip("/")
            if "*" in q or "?" in q:
                if fnmatch.fnmatch(f, q) or fnmatch.fnmatch(f, q.rstrip("/") + "/*"):
                    hit.add(f)
            elif q and (f == q.rstrip("/") or f.startswith(q.rstrip("/") + "/")):
                hit.add(f)
    return hit


def _granted(comments, pr, head):
    """PURE. True when a comment by a GRANT_LOGINS login starts with `WO-GRANT-<pr> <head8>` for THIS head (a grant of another head or PR does not count)."""
    pat = re.compile(r"^WO-GRANT-%s %s(?![0-9a-f])" % (re.escape(str(pr)), head[:8]))
    for c in comments:
        u = c.get("user") if isinstance(c, dict) else None
        login = u.get("login") if isinstance(u, dict) else None
        body = c.get("body") if isinstance(c, dict) else None
        if isinstance(login, str) and isinstance(body, str) and login.casefold() in GRANT_LOGINS and pat.match(body.strip()):
            return True
    return False


def decide(row, pr, send, repo, check_name, reader_rule, now, nonce, live, label=queue_label.DEFAULT_LABEL, store_get=None, clock=None, required=(), guard=None, mergify=False):
    """-> (status, reason, head): status done | not_ready | not_checked. The reader gate is live_gates.open_gates over the facts of the PR (pr.get, commit.checks, issue.comments.list through send) and the row (read_record, owner); the check of check_name must also be green on that head (queue_label.should_label); with live (--send) the head is read AGAIN with pr.get right before issue.label.add and a head that moved gives not_ready, no label.
    Row 2399 (all opt-in, off by default): required = more check names that must be green on the head; guard = the CODEOWNERS text of the base (a guarded PR needs 2 non-builder APPROVEs and the per-head WO-GRANT; text not read = NOT CHECKED, nothing labelled); mergify = also post `@mergifyio queue` once per head."""
    call = lambda op, payload, key: send(op, repo, pr, payload, REQUESTER, key)
    out = lambda st, why, head=None: (st, why, head)
    head, author, closed, why = _pr_view(call("pr.get", {}, "queue-read:%s:%s" % (pr, nonce)))
    if why:
        return out("not_checked", why)
    if closed:
        return out("not_ready", closed, head)
    if author is None:
        return out("not_checked", "pr.get gave no PR author: the non-author rule cannot be proven", head)
    r = call("commit.checks", {"sha": head}, "queue-checks:%s:%s:%s" % (pr, head[:8], nonce))
    runs, why = _checks(r, head)
    if why:
        return out("not_checked", "commit.checks: " + why, head)
    asked_at = (clock or time.time)()      # the request time, taken just before the list op: the store must not be fetched before its second
    every, why = _comments(call("issue.comments.list", {}, "queue-comments:%s:%s:%s" % (pr, head[:8], nonce)), store_get, asked_at, keep_approve=True)
    if why:
        return out("not_checked", "issue.comments.list: " + why, head)
    comments = _clean(every)      # row 1887 AP2: the label decision never counts a comment APPROVE; `every` (with the APPROVE lines) only counts the second read of a guarded PR (row 2399, ASKED of Wanda)
    bad = _record_excluded(row, author, reader_rule)
    rowx = dict(row)
    if bad:
        rowx.pop("read_record", None)      # an excluded reader's record is not a read; comments may still decide
    facts = dict(pr=pr, head_sha=head, pr_author=author, reads=comments, checks={"runs": [], "statuses": []})
    g = live_gates.open_gates(rowx, facts, now, reader_rule=reader_rule)
    if not g:
        return out("not_checked", "the row has no open-PR stage for live_gates", head)
    rg, basis = g["gates"]["read"], g["basis"]["read"]
    if rg != "pass":
        basis = basis[len("not checked: "):] if basis.startswith("not checked: ") else basis
        st = "not_checked" if rg == live_gates.NC and not bad and "was retracted" not in basis else "not_ready"      # a retracted APPROVE = no read yet, not a read that failed
        return out(st, ("%s; %s" % (bad, basis)) if bad else basis, head)
    if guard is not None:
        if not isinstance(guard, str) or not guard.strip():
            return out("not_checked", "the CODEOWNERS of the base was not read: guarded or not cannot be told", head)
        files, why = _files(call(FILES_OP, {}, "queue-files:%s:%s:%s" % (pr, head[:8], nonce)))
        if why:
            return out("not_checked", FILES_OP + ": " + why, head)
        if guarded_paths(files, guard):
            appr = []
            live_gates.open_gates(rowx, dict(facts, reads=every), now, reader_rule=reader_rule, approvers=appr)
            if len(appr) < 2:
                return out("not_ready", "a guarded PR needs 2 non-builder APPROVEs on head %s, it has %d" % (head[:8], len(appr)), head)
            if not _granted(every, pr, head):
                return out("not_ready", "a guarded PR needs the per-head WO-GRANT-%s %s comment" % (pr, head[:8]), head)
    found, cid = _newer_changes(rowx, comments, head)
    if found:
        return out("not_ready", "a newer CHANGES comment (id %s) after the record APPROVE" % cid, head)
    go, why = queue_label.should_label([{"sha8": head[:8], "head": head, "verdict": "APPROVE", "reader": "live_gates"}], runs, head, check_name=check_name, author=author)
    if not go:
        return out("not_ready", why, head)
    for nm in required:
        go, why = queue_label.should_label([{"sha8": head[:8], "head": head, "verdict": "APPROVE", "reader": "live_gates"}], runs, head, check_name=nm, author=author)
        if not go:
            return out("not_ready", "required check %r: %s" % (nm, why), head)
    why = "%s; check %r success" % (basis, check_name)
    if not live:
        return out("done", why, head)
    head2, _, _, why2 = _pr_view(call("pr.get", {}, "queue-reread:%s:%s:%s" % (pr, head[:8], nonce)))
    if why2:
        return out("not_checked", "re-read before the label: " + why2, head)
    if head2 != head:
        return out("not_ready", "head moved %s -> %s after the read, no label" % (head[:8], head2[:8]), head)
    r = call("issue.label.add", {"labels": [label]}, "queue:%s:%s" % (pr, head2[:8]))      # the head of the FRESH re-read (equal to head here) names the key
    if not _ok(r):
        return out("not_checked", "issue.label.add failed: %s" % str((r or {}).get("status"))[:40], head)
    if mergify:
        r = call(COMMENT_OP, {"body": MERGIFY_BODY}, "mergify:%s:%s" % (pr, head2[:8]))      # once per head: the key names the head
        if not _ok(r):
            return out("not_checked", "%s failed: %s (the label is set, the comment is not)" % (COMMENT_OP, str((r or {}).get("status"))[:40]), head)
    return out("done", why, head)


def run(rows, send, check_name, live=False, repo=DEFAULT_REPO, done=(), reader_rule=READER_RULE, label=queue_label.DEFAULT_LABEL, failed=(), now=None, nonce=None, store_get=None, clock=None, required=(), guard=None, mergify=False):
    """-> {lines, rc, labelled, would, not_ready, not_checked, refused, keys}. send is the injected Dum-E function send(op, repo, target, payload, requester, key): the ONLY way out; no GitHub client here.
    Dry (live not exactly True; the CLI flag is --send): issue.label.add is never sent and the head is not re-read. keys = the new done keys (--send only). Never writes the KV."""
    live = live is True
    nonce = time.time_ns() if nonce is None else nonce      # one per run: a key of this run is never a key of an earlier run
    now = time.time() if now is None else now
    cands, nc = candidates(rows)
    lines, keys = [], set()
    cnt = dict(labelled=0, would=0, not_ready=0, not_checked=0, refused=0)
    for x in list(failed) + nc:
        lines.append(x)
        cnt["not_checked"] += 1
    for t, pr, row in cands:
        head = "queue %s pr %s " % (t, pr)
        reads, why = reads_of(row)
        if why is not None:
            kind = "REFUSED" if why.startswith(read_record.REF) else "not_checked"
            cnt["refused" if kind == "REFUSED" else "not_checked"] += 1
            lines.append(head + kind + " " + why.split(": ", 1)[1])
            continue
        if not reads:
            cnt["not_ready"] += 1
            lines.append(head + "not_ready no read_record on the row")
            continue
        if "queue:%s:%s" % (pr, reads[0]["sha8"]) in done:
            lines.append(head + "done already labelled (done file), no call")
            continue
        try:
            st, reason, hsha = decide(row, pr, send, repo, check_name, reader_rule, now, nonce, live, label, store_get, clock, required, guard, mergify)
        except Exception as e:  # a client that raises: this ticket only
            st, reason, hsha = "not_checked", "the client raised %s" % type(e).__name__, None
        if st == "done" and live:
            cnt["labelled"] += 1
            keys.add("queue:%s:%s" % (pr, hsha[:8]))
            lines.append(head + "done " + reason)
        elif st == "done":
            cnt["would"] += 1
            lines.append(head + "would label " + reason)
        elif st == "not_ready":
            cnt["not_ready"] += 1
            lines.append(head + "not_ready " + reason)
        else:
            cnt["not_checked"] += 1
            lines.append(head + "not_checked " + reason)
    lines.append("queue tick labelled=%(labelled)d would=%(would)d not_ready=%(not_ready)d not_checked=%(not_checked)d refused=%(refused)d" % cnt)
    rc = 2 if cnt["not_checked"] else (1 if cnt["refused"] else 0)
    return dict(cnt, lines=lines, rc=rc, keys=keys)


def _codeowners(repo):
    """The CODEOWNERS text on origin/main of THIS checkout, only for the bifrost repo; any other repo or a failed git call gives "" (= not read, the tick labels nothing: NOT CHECKED)."""
    if repo != DEFAULT_REPO:
        return ""
    try:
        p = subprocess.run(["git", "-C", str(Path(__file__).resolve().parents[1]), "show", "origin/main:.github/CODEOWNERS"], capture_output=True, timeout=30)
        return p.stdout.decode("utf-8") if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return ""


def main(argv=None, send=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--state", help="directory of queue-done.json (needed for --send)")
    ap.add_argument("--check-name", required=True, help="the check that must be green on the head; no default (engine for insyncalan/bifrost-2.0, 'Tests passed' with --repo code for clark)")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--reader-rule", choices=("exact", "same_name"), default=READER_RULE)
    ap.add_argument("--require-check", action="append", default=[], help="row 2399: one more check that must be green on the head (repeat)")
    ap.add_argument("--guard", action="store_true", help="row 2399: guarded paths (the base's .github/CODEOWNERS, read from this checkout's origin/main) need 2 non-builder reads and the per-head WO-GRANT")
    ap.add_argument("--mergify-comment", action="store_true", help="row 2399: post `@mergifyio queue` once per head after the label (--send only)")
    ap.add_argument("--send", action="store_true", help="call issue.label.add (dry without it)")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:      # usage error (e.g. no --check-name): exit 2, nothing called
        return e.code if isinstance(e.code, int) else 2
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if a.send and not a.state:
        print("usage: --send needs --state DIR (the done file)", file=sys.stderr)
        return 2
    try:
        done = load_done(a.state)
    except ValueError as e:
        print("NOT CHECKED: %s" % e, file=sys.stderr)
        return 2
    if send is None:
        try:
            from tower import dume_client
            send = dume_client.send
        except ImportError:
            print("NOT CHECKED: the Dum-E client is not available here (tower python only)", file=sys.stderr)
            return 2
    kvl = kv_ledger.cli_open(NAME)
    if kvl is None:
        return 2
    try:
        rows = kvl.rows()
        failed = kvl.failed_lines()
    except kv_ledger.NotChecked as e:
        print(str(e), file=sys.stderr)
        return 2
    finally:
        kvl.close()
    rep = run(rows, send, a.check_name, live=a.send, repo=a.repo, done=done, reader_rule=a.reader_rule, failed=failed, required=tuple(a.require_check), guard=_codeowners(a.repo) if a.guard else None, mergify=a.mergify_comment)
    print("\n".join(rep["lines"]))
    if a.send and rep["keys"]:
        try:
            save_done(a.state, done | rep["keys"])
        except OSError as e:
            print("NOT CHECKED: the done file was not written (%s): a rerun may label again (Dum-E dedups by key)" % type(e).__name__, file=sys.stderr)
            return 2
    return rep["rc"]


if __name__ == "__main__":
    import os  # noqa: E402
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("queue_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
