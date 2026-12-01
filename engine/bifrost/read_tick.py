"""read_tick: PURE glue between the facts files of tools/gh_facts_collect.py and the READ writer. No clock, no file, no network, no GitHub client.
entries_of turns the READ comments held by one ticket's facts into the `--reads` entries tools/read_record_write.py takes ({ticket, pr, comment: {id, user: {login}, body, created_at}, pr_author}); the parse and every refusal stay in read_record (parse_read_line, entry_fields, read_record_patch). The commenter is the login of the comment object the facts hold, never a field a caller sets.
qa_reads_of maps the KV read_record to the `reads` list of the QA facts (qa_reads.drive_reads).
Stage numbering caveat: kv_stage_of as stored under either numbering; 2 to 6 like the collector, ruling Jarvis 16:52."""
from . import gh_facts, kv_ledger, live_gates, read_record

NC = read_record.NC
STAGES = (2, 3, 4, 5, 6)   # the KV `stage` of a row whose READ comments are written; same set as the collector's `rows[t]["stage"] not in (2, 3, 4, 5, 6)` in tools/gh_facts_collect.py ticket_for_pr (a test pins the two equal)


def stage_ok(row):
    """PURE. True when the row's KV stage (kv_ledger.kv_stage_of, as stored) is 2 to 6 (STAGES)."""
    return kv_ledger.kv_stage_of(row) in STAGES


def _comment(c):
    """-> the comment object as the writer reads it, or None. A plain-text user is read as the login."""
    if not isinstance(c, dict):
        return None
    u = c.get("user")
    if isinstance(u, str):
        u = {"login": u}
    return {"id": c.get("id"), "user": u, "body": c.get("body"), "created_at": c.get("created_at")}


_NOT_GIVEN = object()
BOTS = frozenset(live_gates.RELAY_LOGINS) | frozenset(gh_facts.BOT_LOGINS)      # casefolded bot/relay accounts


def _fold(s):
    """PURE. the one shared fold (read_record.fold_text), casefolded."""
    return read_record.fold_text(s).casefold()


def _name_set(v):
    """PURE. frozenset of the folded forms of one author/login/owner text (the whole and the part before '('), or None when it is not a name (not a text, blank, or the 'not checked' text)."""
    if not isinstance(v, str) or not _fold(v) or _fold(v) == _fold(read_record.NC.strip(": ")):
        return None
    f = _fold(v)
    return frozenset({f, f.split("(", 1)[0].strip()} - {""})


def entries_of(ticket, facts, owner=_NOT_GIVEN):
    """PURE. (entries, notes) for one ticket's facts dict. notes are lines '<ticket>: NOT CHECKED: ...' (nothing written for that PR), '<ticket>: REFUSED: ...' (that one comment is dropped, the rest go on) or '<ticket>: skipped: ...'.
Commenter rule (AP2): a READ comment whose commenter login (fold_text, casefolded) is the PR author ('Built by' name), the GitHub login that opened the PR (facts pr_login), the row owner (owner= the KV row's owner; left out = not compared here) or a relay/bot login is REFUSED, and so is one whose named reader is a relay/bot login; a pr_author, pr_login or given owner that is not a name = NOT CHECKED for that comment. A facts file whose comments were not read in full (reads not a list, 'reads' in not_checked) gives no entry. Only comments on the facts' own head become entries; the pr_author that is not a name is passed as None (the writer then says NOT CHECKED)."""
    t = str(ticket)
    if not isinstance(facts, dict):
        return [], ["%s: NOT CHECKED: the facts are not an object" % t]
    if facts.get("ticket") != t:
        return [], ["%s: NOT CHECKED: the facts name ticket %s" % (t, facts.get("ticket"))]
    reads = facts.get("reads")
    nc = facts.get("not_checked")
    if not isinstance(reads, list) or (isinstance(nc, list) and "reads" in nc):
        why = (facts.get("not_checked_why") or {}).get("reads") if isinstance(facts.get("not_checked_why"), dict) else None
        return [], ["%s: NOT CHECKED: the PR comments were not read in full%s" % (t, ": " + why if isinstance(why, str) else "")]
    pr, head8 = facts.get("pr"), facts.get("head8")
    if isinstance(pr, bool) or not isinstance(pr, int) or not isinstance(head8, str):
        return [], ["%s: NOT CHECKED: the facts have no PR number or head" % t]
    author = facts.get("pr_author")
    author = author if isinstance(author, str) and author != "not checked" else None
    banned = [_name_set(author), _name_set(facts.get("pr_login"))] + ([] if owner is _NOT_GIVEN else [_name_set(owner)])
    out, skipped, ref, nc = [], 0, [], 0
    for c in reads:
        p = read_record.parse_read_line(c.get("body")) if isinstance(c, dict) else None
        if p is None:
            continue
        if p["sha8"] != head8:
            skipped += 1
            continue
        e = {"ticket": t, "pr": pr, "comment": _comment(c), "pr_author": author}
        cid = e["comment"]["id"]
        u = e["comment"]["user"]
        login = u.get("login") if isinstance(u, dict) else None
        if not isinstance(login, str) or not _fold(login):
            out.append(e)      # no login: the writer says NOT CHECKED
            continue
        lg = _fold(login)
        by = _fold(p["by"]) if p["by"] else None
        if lg in BOTS:
            ref.append("%s: REFUSED: comment %s is from the relay/bot login %s: a relay never posts a READ for the record" % (t, cid, login))
        elif by is not None and by in BOTS:
            ref.append("%s: REFUSED: comment %s names the relay/bot login %s as the reader" % (t, cid, p["by"]))
        elif any(b is None for b in banned):
            nc += 1
        elif any(lg in b for b in banned):
            ref.append("%s: REFUSED: comment %s is posted by %s, the PR's author, opener or the row's owner" % (t, cid, login))
        else:
            out.append(e)
    out.sort(key=lambda e: (read_record.at_value(e["comment"]["created_at"]) or 0, e["comment"]["id"] if isinstance(e["comment"]["id"], int) else 0))
    notes = ["%s: skipped: %d READ comment(s) on another head" % (t, skipped)] if skipped else []
    if nc:
        notes.append("%s: NOT CHECKED: the PR author, the PR login or the row owner is not readable: %d READ comment(s) cannot be compared with the commenter" % (t, nc))
    return out, notes + ref


def qa_reads_of(row):
    """PURE. The QA `reads` list of a KV row: [{sha8, verdict, reader, id: 'rr:<sha8>:<int(at)>', ts: int(at)}] from read_record {sha8, verdict, by, commenter, at}; [] when there is no read_record or its sha8, verdict, by or at is not usable (qa_reads: id non-blank, ts a whole number above 0)."""
    rr = row.get("read_record") if isinstance(row, dict) else None
    if not isinstance(rr, dict):
        return []
    sha8, v, by = rr.get("sha8"), rr.get("verdict"), rr.get("by")
    at = read_record.at_value(rr.get("at"))
    if not isinstance(sha8, str) or not sha8 or v not in read_record.VERDICTS or not isinstance(by, str) or not by.strip() or at is None or int(at) <= 0:
        return []
    return [{"sha8": sha8, "verdict": v, "reader": by, "id": "rr:%s:%d" % (sha8, int(at)), "ts": int(at)}]
