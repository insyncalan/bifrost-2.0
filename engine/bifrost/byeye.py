"""byeye: PURE glue for the by-eye line of row 1891 part B (ruling 17:20: "R6B by-eye: Q1 a; Q2 a; Q3 a"). No clock, no file, no network.
The line is the FIRST line of a PR comment: `BYEYE <PR> <sha8> OK (<Name>, widths 1400 900)`, posted by the agent that looked at the screens. The name rules are the READ rules (read_tick.entries_and_cancelled): the named reader is never the PR author, never the row owner (no owner given = NOT CHECKED), never a relay/bot login, never a look-alike spelling of those (skeleton compare), never a word for nobody, never a name in two scripts; a name that cannot be read is NOT CHECKED, never counted.
oks_of(ticket, facts, owner) -> (oks, notes): oks = [{sha8, reader, id, ts}] for the facts' own head, the shape qa_reads.by_eye_line takes; qa_reads makes the `by_eye` check line, and qa_apply stores it in the row's qa[head8] list (no new KV field, Q2 a).
LIMIT: the shared account posts every comment, so the commenter proves nothing; only the NAMED reader is checked (same as READ, ruling 17:53).
LIMIT: only the line is read here. That a fresh Sonnet reader looked at the screens at widths 1400 and 900 (Q3 a) is the reader's word, not checked by this code.
LIMIT: look-alikes are matched by accent, a small table of Cyrillic/Greek/Latin-extended twins and a '[bot]' suffix only: a digit swap ('b0b' for 'Bob') passes; the table is not all of Unicode.
LIMIT: the looker must pass read_record.clean_name like a READ reader (ASCII, GitHub login shape): 'nobody looked', 'not checked' (spaces), 'dume[bot]' and any non-ASCII name are refused, so a real name with a space or an accent is refused too; the mixed-script check stays as a second guard.
LIMIT: the words for nobody (NOBODY, one closed list) also refuse a real name 'Me', 'I', 'Na' or 'Nil'.
LIMIT: the line carries no verdict but OK; a failed by-eye is a READ CHANGES or no line, so a missing line stays an owed check, never a pass."""
import unicodedata

from . import read_record, read_tick

NOBODY = ("nobody", "noone", "no one", "none", "nil", "n/a", "na", "unknown", "anyone", "anybody", "someone", "somebody", "tbd", "nothing", "me", "i", "unchecked", "notchecked", "notgiven")      # words, not a looker: "nobody looked" is not a by-eye
LOOKALIKE = {"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "ј": "j", "ѕ": "s", "һ": "h", "ԁ": "d", "ԛ": "q", "ԝ": "w", "ӏ": "l", "к": "k", "м": "m", "н": "h", "т": "t", "в": "b", "ο": "o", "α": "a", "ν": "v", "ρ": "p", "τ": "t", "υ": "u", "ι": "i", "κ": "k", "ε": "e", "β": "b", "η": "n", "χ": "x", "ω": "w", "ɑ": "a", "ɡ": "g", "ǀ": "l", "ⅼ": "l", "ı": "i", "ø": "o", "ł": "l", "đ": "d", "ħ": "h", "ᴀ": "a", "ʙ": "b", "ᴄ": "c", "ᴅ": "d", "ᴇ": "e", "ɢ": "g", "ʜ": "h", "ɪ": "i", "ᴊ": "j", "ᴋ": "k", "ʟ": "l", "ᴍ": "m", "ɴ": "n", "ᴏ": "o", "ᴘ": "p", "ʀ": "r", "ᴛ": "t", "ᴜ": "u", "ᴠ": "v", "ᴡ": "w", "ʏ": "y", "ᴢ": "z"}      # Cyrillic/Greek/Latin-extended letters drawn like a Latin one


def _skeleton(name):
    """PURE. The fold of a name with every accent removed (NFKD, combining marks dropped), a trailing '[bot]' dropped, every look-alike letter written as its Latin twin and every separator dropped: 'Аlan' (Cyrillic А), 'Alán' and 'alan[bot]' all have the skeleton of 'Alan'."""
    t = read_record.fold_text(name).casefold()
    t = unicodedata.normalize("NFKD", t[:-5] if t.endswith("[bot]") else t)
    return "".join(LOOKALIKE.get(c, c) for c in t if (c.isalnum() or c in "/") and unicodedata.category(c) != "Mn")


BOT_SKELETONS = frozenset(_skeleton(b) for b in read_tick.BOTS)      # the one bot list (read_tick.BOTS), compared by skeleton: separators and case are dropped


def _mixed(name):
    """PURE. True when the letters of one name come from more than one script (a Latin name with one Cyrillic letter): a person's name is not written that way."""
    scripts = {unicodedata.name(c, "?").split(" ")[0] for c in name if c.isalpha()}
    return len(scripts) > 1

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
    owner_names = None if owner is read_tick._NOT_GIVEN else read_tick._name_set(owner)      # no owner given = not readable: the looker cannot be compared with it (NOT CHECKED), never waved through
    banned = [read_tick._name_set(author), owner_names]
    skel = [None if b is None else {_skeleton(n) for n in b} for b in banned]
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
        if by in read_tick.BOTS or by in read_record.NOT_READERS or _skeleton(p["by"]) in BOT_SKELETONS:      # row 2195: the bot compare strips - _ and case (Dum-E, d-u-m-e, dume_), no allow-list
            notes.append("%s: REFUSED: BYEYE comment %s names the relay/bot login or a marker %s as the looker" % (t, cid, p["by"]))
        elif read_record.clean_name(p["by"]) is None:
            notes.append("%s: REFUSED: BYEYE comment %s names %r, which is not a login-shaped name (the READ name rule, clean_name)" % (t, cid, p["by"]))
        elif _skeleton(p["by"]) in {_skeleton(n) for n in NOBODY} or not _skeleton(p["by"]):
            notes.append("%s: REFUSED: BYEYE comment %s names no looker (%s)" % (t, cid, p["by"]))
        elif _mixed(p["by"]):
            notes.append("%s: REFUSED: BYEYE comment %s names %s, a name written in more than one script" % (t, cid, p["by"]))
        elif any(b is None for b in banned):
            unreadable += 1
        elif any(by in b or _skeleton(p["by"]) in sk for b, sk in zip(banned, skel)):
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
