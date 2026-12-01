"""read_tick: PURE glue between the facts files of tools/gh_facts_collect.py and the READ writer. No clock, no file, no network, no GitHub client.
entries_of turns the READ comments held by one ticket's facts into the `--reads` entries tools/read_record_write.py takes ({ticket, pr, comment: {id, user: {login}, body, created_at}, pr_author}); the parse and every refusal stay in read_record (parse_read_line, entry_fields, read_record_patch). The commenter is the login of the comment object the facts hold, never a field a caller sets.
qa_reads_of maps the KV read_record to the `reads` list of the QA facts (qa_reads.drive_reads).
Stage numbering caveat: kv_stage_of as stored under either numbering; 2 to 6 like the collector, ruling Jarvis 16:52."""
from . import kv_ledger, read_record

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


def entries_of(ticket, facts):
    """PURE. (entries, notes) for one ticket's facts dict. notes are lines '<ticket>: NOT CHECKED: ...' (nothing written for that PR) or '<ticket>: skipped: ...'. A facts file whose comments were not read in full (reads not a list, 'reads' in not_checked) gives no entry. Only comments on the facts' own head become entries; the pr_author that is not a name is passed as None (the writer then says NOT CHECKED)."""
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
    out, skipped = [], 0
    for c in reads:
        p = read_record.parse_read_line(c.get("body")) if isinstance(c, dict) else None
        if p is None:
            continue
        if p["sha8"] != head8:
            skipped += 1
            continue
        out.append({"ticket": t, "pr": pr, "comment": _comment(c), "pr_author": author})
    out.sort(key=lambda e: (read_record.at_value(e["comment"]["created_at"]) or 0, e["comment"]["id"] if isinstance(e["comment"]["id"], int) else 0))
    notes = ["%s: skipped: %d READ comment(s) on another head" % (t, skipped)] if skipped else []
    return out, notes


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
