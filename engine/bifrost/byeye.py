"""byeye: PURE glue for the by-eye line of row 1891 part B (ruling 17:20: "R6B by-eye: Q1 a; Q2 a; Q3 a"). No clock, no file, no network.
The line is the FIRST line of a PR comment: `BYEYE <PR> <sha8> OK (<Name>, widths 1400 900)`, posted by the agent that looked at the screens. The name rules are the READ rules (read_tick.entries_and_cancelled): the named reader is never the PR author, never the row owner, never a relay/bot login; a name that cannot be read is NOT CHECKED, never counted.
oks_of(ticket, facts, owner) -> (oks, notes): oks = [{sha8, reader, id, ts}] for the facts' own head, the shape qa_reads.by_eye_line takes; qa_reads makes the `by_eye` check line, and qa_apply stores it in the row's qa[head8] list (no new KV field, Q2 a).
LIMIT: the shared account posts every comment, so the commenter proves nothing; only the NAMED reader is checked (same as READ, ruling 17:53).
LIMIT: only the line is read here. That a fresh Sonnet reader looked at the screens at widths 1400 and 900 (Q3 a) is the reader's word, not checked by this code.
LIMIT: the line carries no verdict but OK; a failed by-eye is a READ CHANGES or no line, so a missing line stays an owed check, never a pass."""
from . import read_record, read_tick

parse_byeye_line = read_record.parse_byeye_line      # lives in read_record so gh_facts can use it without a cycle (read_tick imports gh_facts)


def oks_of(ticket, facts, owner=read_tick._NOT_GIVEN):
    """PURE. (oks, notes) for one ticket's facts dict (key `byeyes`: the BYEYE comment objects of the PR, as gh_facts._byeyes keeps them). notes are '<ticket>: NOT CHECKED: ...', '<ticket>: REFUSED: ...' (that one comment is dropped) or '<ticket>: skipped: ...'."""
    t = str(ticket)
    if not isinstance(facts, dict):
        return [], ["%s: NOT CHECKED: the facts are not an object" % t]
    if facts.get("ticket") != t:
        return [], ["%s: NOT CHECKED: the facts name ticket %s" % (t, facts.get("ticket"))]
    items = facts.get("byeyes")
    nc = facts.get("not_checked")
    if not isinstance(items, list) or (isinstance(nc, list) and "reads" in nc):
        return [], ["%s: NOT CHECKED: the PR comments were not read in full" % t]
    pr, head8 = facts.get("pr"), facts.get("head8")
    if isinstance(pr, bool) or not isinstance(pr, int) or not isinstance(head8, str):
        return [], ["%s: NOT CHECKED: the facts have no PR number or head" % t]
    author = facts.get("pr_author")
    author = author if isinstance(author, str) and author != "not checked" else None
    banned = [read_tick._name_set(author)] + ([] if owner is read_tick._NOT_GIVEN else [read_tick._name_set(owner)])
    oks, notes, other, unreadable = [], [], 0, 0
    for c in items:
        p = parse_byeye_line(c.get("body") if isinstance(c, dict) else None)
        if p is None or p["pr"] != str(pr):
            continue
        if p["sha8"] != head8:
            other += 1
            continue
        by, cid = read_tick._fold(p["by"]), c.get("id")
        at = read_record.at_value(c.get("created_at"))
        if by in read_tick.BOTS or by in read_record.NOT_READERS:
            notes.append("%s: REFUSED: BYEYE comment %s names the relay/bot login or a marker %s as the looker" % (t, cid, p["by"]))
        elif any(b is None for b in banned):
            unreadable += 1
        elif any(by in b for b in banned):
            notes.append("%s: REFUSED: BYEYE comment %s names %s, the PR's author or the row's owner" % (t, cid, p["by"]))
        elif isinstance(cid, bool) or not isinstance(cid, int) or at is None or int(at) <= 0:
            notes.append("%s: skipped: BYEYE comment %s has no id or no readable time" % (t, cid))
        else:
            oks.append({"sha8": p["sha8"], "reader": p["by"], "id": cid, "ts": int(at)})
    oks.sort(key=lambda r: (r["ts"], r["id"]))
    if other:
        notes.insert(0, "%s: skipped: %d BYEYE comment(s) on another head" % (t, other))
    if unreadable:
        notes.append("%s: NOT CHECKED: the PR author or the row owner is not readable: %d BYEYE comment(s) cannot be compared with the named looker" % (t, unreadable))
    return oks, notes
