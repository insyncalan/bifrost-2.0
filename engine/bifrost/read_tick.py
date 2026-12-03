"""read_tick: PURE glue between the facts files of tools/gh_facts_collect.py and the READ writer. No clock, no file, no network, no GitHub client.
entries_of turns the READ comments held by one ticket's facts into the `--reads` entries tools/read_record_write.py takes ({ticket, pr, comment: {id, user: {login}, body, created_at}, pr_author}); the parse and every refusal stay in read_record (parse_read_line, entry_fields, read_record_patch). The commenter is the login of the comment object the facts hold, never a field a caller sets.
LIMIT: the shared account posts every comment, so the commenter proves nothing; only the NAMED reader is checked (ruling 17:53).
LIMIT: the Merged gate (KV 7) counts a read_record only when by == commenter (ruling 17:58, not loosened): with the shared account a record this tick writes (commenter = the shared login, by = the named reader) is NOT counted by that gate.
qa_reads_of maps the KV read_record to the `reads` list of the QA facts (qa_reads.drive_reads).
Stage numbering caveat: kv_stage_of as stored under either numbering; 2 to 6 like the collector, ruling Jarvis 16:52."""
import re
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
    """PURE. The folded names of one author/owner text, by the SAME name rule as the read gate (live_gates._names, a private helper imported on purpose: a text that lists names 'A, B' / 'A and B' / 'A; B' is a LIST, each piece gives its whole and its part before '('); None when no name can be read."""
    return live_gates._names(v)


def entries_of(ticket, facts, owner=_NOT_GIVEN):
    """PURE. (entries, notes): entries_and_cancelled without the cancelled list."""
    return entries_and_cancelled(ticket, facts, owner)[:2]


def entries_and_cancelled(ticket, facts, owner=_NOT_GIVEN):
    """PURE. (entries, notes, cancelled): cancelled = [(by as written, sha8, created_at, retraction comment object, retracter's name)] of the APPROVE comments a RETRACTED cancelled (the first three are what read_record.is_retracted_record matches a stored record against). Else as the text below.
    (entries, notes) for one ticket's facts dict. notes are lines '<ticket>: NOT CHECKED: ...' (nothing written for that PR), '<ticket>: REFUSED: ...' (that one comment is dropped, the rest go on) or '<ticket>: skipped: ...'.
Named-reader rule (ruling 17:53): a READ comment whose NAMED reader (the name after the paren, fold_text, casefolded) is the PR author ('Built by' names: every name of the text, split as the read gate splits it), the row owner (owner= the KV row's owner; left out = not compared here) or a relay/bot login is REFUSED for that comment only; a pr_author or given owner that is not a name = NOT CHECKED for the READ comments on the head (none written). The commenter login is not checked and is kept as the comment object gives it. A facts file whose comments were not read in full (reads not a list, 'reads' in not_checked) gives no entry. Only comments on the facts' own head become entries; the pr_author that is not a name is passed as None (the writer then says NOT CHECKED)."""
    t = str(ticket)
    if not isinstance(facts, dict):
        return [], ["%s: NOT CHECKED: the facts are not an object" % t], []
    if facts.get("ticket") != t:
        return [], ["%s: NOT CHECKED: the facts name ticket %s" % (t, facts.get("ticket"))], []
    reads = facts.get("reads")
    nc = facts.get("not_checked")
    if not isinstance(reads, list) or (isinstance(nc, list) and "reads" in nc):
        why = (facts.get("not_checked_why") or {}).get("reads") if isinstance(facts.get("not_checked_why"), dict) else None
        return [], ["%s: NOT CHECKED: the PR comments were not read in full%s" % (t, ": " + why if isinstance(why, str) else "")], []
    pr, head8 = facts.get("pr"), facts.get("head8")
    if isinstance(pr, bool) or not isinstance(pr, int) or not isinstance(head8, str):
        return [], ["%s: NOT CHECKED: the facts have no PR number or head" % t], []
    author = facts.get("pr_author")
    author = author if isinstance(author, str) and author != "not checked" else None
    banned = [_name_set(author)] + ([] if owner is _NOT_GIVEN else [_name_set(owner)])
    out, skipped, ref, nc, notes_x = [], 0, [], 0, []
    cancels = []      # (at, folded reader, comment id) of the accepted RETRACTED comments on this head
    for c in reads:
        body = c.get("body") if isinstance(c, dict) else None
        p = read_record.parse_read_line(body)
        if p is None and read_record.headless_nonascii_changes(body) == str(pr):
            notes_x.append("%s: NOT CHECKED: not a READ line" % t)      # a CHANGES line with a non-ASCII number and no head blocks nothing here, but is never passed silently (the wording of tools/read_record_write.py)
            continue
        if p is None:
            t_ = live_gates.parse_retraction(body)      # same retraction rule as the read gate (live_gates._read)
            if t_ is not None and t_["pr"] == str(pr) and t_["sha8"] == head8:
                cid_ = c.get("id")
                rby = _fold(t_["by"]) if t_["by"] else None
                u_ = c.get("user")
                login = _fold(u_ if isinstance(u_, str) else u_.get("login") if isinstance(u_, dict) and isinstance(u_.get("login"), str) else "")
                at_ = read_record.at_value(c.get("created_at"))
                if rby is None or rby in BOTS or rby in read_record.NOT_READERS:
                    ref.append("%s: REFUSED: RETRACTED comment %s names no reader or a relay/bot login: ignored" % (t, cid_))
                elif any(b is None for b in banned):
                    nc += 1
                elif any(rby in b for b in banned):
                    ref.append("%s: REFUSED: RETRACTED comment %s names %s, the PR's author or the row's owner: ignored" % (t, cid_, t_["by"]))
                elif at_ is None or not (login == rby or login in live_gates.RELAY_LOGINS):
                    notes_x.append("%s: skipped: RETRACTED comment %s is not by its named reader or a relay login, or has no readable time" % (t, cid_))
                else:
                    cancels.append((at_, rby, cid_, _comment(c), t_["by"]))
            continue
        if p["sha8"] != head8:
            skipped += 1
            continue
        e = {"ticket": t, "pr": pr, "comment": _comment(c), "pr_author": author}
        cid = e["comment"]["id"]
        by = _fold(p["by"]) if p["by"] else None
        if by is None:
            out.append(e)      # no named reader: the writer says NOT CHECKED
        elif by in BOTS:
            ref.append("%s: REFUSED: comment %s names the relay/bot login %s as the reader" % (t, cid, p["by"]))
        elif any(b is None for b in banned):
            nc += 1
        elif any(by in b for b in banned):
            ref.append("%s: REFUSED: comment %s names %s as the reader, the PR's author or the row's owner" % (t, cid, p["by"]))
        else:
            out.append(e)
    live, gone, gone_l = [], 0, []
    for e in out:      # a RETRACTED of the same named reader, not older than his APPROVE (equal time: the retraction wins), cancels that APPROVE (the rule of live_gates._read); a CHANGES is never cancelled
        pe = read_record.parse_read_line(e["comment"]["body"])
        k = _fold(pe["by"]) if pe["by"] else None
        a = read_record.at_value(e["comment"]["created_at"])
        if pe["verdict"] == "APPROVE" and k is not None and a is not None and any(ck == k and cat >= a for cat, ck, *_ in cancels):
            gone += 1
            rt = min((x for x in cancels if x[1] == k and x[0] >= a), key=lambda x: x[0])      # the earliest retraction that cancels it
            gone_l.append((pe["by"], pe["sha8"], e["comment"]["created_at"], rt[3], rt[4]))
        else:
            live.append(e)
    out = live
    out.sort(key=lambda e: (read_record.at_value(e["comment"]["created_at"]) or 0, e["comment"]["id"] if isinstance(e["comment"]["id"], int) else 0))
    notes = ["%s: skipped: %d READ comment(s) on another head" % (t, skipped)] if skipped else []
    if nc:
        notes.append("%s: NOT CHECKED: the PR author or the row owner is not readable: %d READ comment(s) cannot be compared with the named reader" % (t, nc))
    notes = notes + notes_x
    if gone and not out:
        notes.append("%s: NOT CHECKED: %d APPROVE retracted, no standing read: stored record, if any, is left as it is" % (t, gone))
    return out, notes + ref, gone_l


def retraction_entry(ticket, facts, cancelled, stored):
    """PURE. (entry, line) or (None, None). When no read stands and the STORED read_record is exactly one of the retracted APPROVEs (read_record.is_retracted_record), the entry of a CHANGES by the retracting reader on the retraction comment (its id, commenter and time as given), which replaces the stored APPROVE (a newer-or-equal CHANGES; nothing is ever deleted); else (None, None): nothing is written for a stored record that is not the retracted one."""
    if not cancelled or not read_record.is_retracted_record(stored, cancelled):
        return None, None
    b, s, a = stored.get("by"), stored.get("sha8"), read_record.at_value(stored.get("at"))
    x = next(x for x in cancelled if read_record.is_retracted_record(stored, [x]))
    c, who = x[3], x[4]
    body = "READ %s %s CHANGES (%s, retracted APPROVE)" % (facts.get("pr"), s, who)
    e = {"ticket": str(ticket), "pr": facts.get("pr"), "comment": dict(c, body=body), "pr_author": facts.get("pr_author") if isinstance(facts.get("pr_author"), str) and facts.get("pr_author") != "not checked" else None}
    return e, "%s: retracted: APPROVE of %s replaced by a CHANGES record by %s (retraction comment %s)" % (ticket, b, who, c.get("id"))


def qa_reads_of(row):
    """PURE. The QA `reads` list of a KV row: [{sha8, verdict, reader, id: 'rr:<sha8>:<int(at)>', ts: int(at)}] from read_record {sha8, verdict, by, commenter, at}; [] when there is no read_record or its sha8, verdict, by or at is not usable (qa_reads: id non-blank, ts a whole number above 0)."""
    rr = row.get("read_record") if isinstance(row, dict) else None
    if not isinstance(rr, dict):
        return []
    sha8, v, by = rr.get("sha8"), rr.get("verdict"), rr.get("by")
    at = read_record.at_value(rr.get("at"))
    head = rr.get("head")
    if not isinstance(head, str) or not re.fullmatch(r"[0-9a-f]{40}", head) or not isinstance(sha8, str) or not head.startswith(sha8):
        return []      # row 2049: no usable full head (old shape) = no QA read
    if not isinstance(sha8, str) or not sha8 or v not in read_record.VERDICTS or not isinstance(by, str) or not by.strip() or at is None or int(at) <= 0:
        return []
    return [{"sha8": sha8, "head": head, "verdict": v, "reader": by, "id": "rr:%s:%d" % (sha8, int(at)), "ts": int(at)}]
