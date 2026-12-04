"""read_record: the READ APPROVE the Merged gate (KV 7) needs (tower-ref/ledger_guard.py stage7_check), kept IN the KV row as the optional field `read_record` = {sha8, verdict, by, commenter, at} (commenter = the account that POSTED the READ comment; the gate counts the record only when commenter equals by).
parse_read_line / read_record_patch are PURE; write_read_record is the guarded write helper (dry by default; the row's stage and every other field stay as they are). Nothing here calls GitHub: the caller supplies the READ line text, its time and the PR author.
The reader is the name in the line text right after the paren ('READ 12 abcd1234 APPROVE (Name, ...'); a line with no name = NOT CHECKED."""
import copy
import math
import re
import time
import unicodedata
from datetime import datetime, timezone

# ANCHORED at the start of the FIRST line (POLICY: `READ <PR> <sha8> APPROVE|CHANGES <one line>`): no prefix, no quote marker, no match inside embedded text or on a later line; the rest of that one line is kept for the name
READ = re.compile(r"^READ ([0-9]+) ([0-9a-f]{8}) (APPROVE|CHANGES)(?:[ \t]+([^\n]*))?$")
NAME = re.compile(r"^\s*\(\s*([^,;)\n]+)")
VERDICTS = ("APPROVE", "CHANGES")
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")      # a GitHub login: ASCII letters, digits and hyphen, at most 39
_HEX40 = re.compile(r"[0-9a-f]{40}\Z")
NC, REF = "NOT CHECKED: ", "REFUSED: "
RELAY_LOGINS = ("dume", "insyncalan")      # casefolded: the bot accounts that relay a person's READ line. Defined HERE (live_gates imports read_record, so the other way round would be a cycle); live_gates.RELAY_LOGINS is this tuple. A relay login is never a reader (a bot account is not a person), but may be the commenter who relays a person's READ.


NOT_READERS = ("repost", "reposted", "correction", "re-read", "reread", "repeat", "copy")      # a marker after the paren is NOT a person: such a line is a repost of someone's read


def fold_text(s):
    """PURE. The ONE shared fold of a name or text: NFKC, every format character (category Cf: ZWSP U+200B, ZWNJ, ZWJ, BOM, word joiner, soft hyphen ...) removed, trimmed. No login-shape or ASCII restriction (clean_name adds that); not casefolded (callers add .casefold() where they compare). gh_facts and live_gates use this, never a copy."""
    t = unicodedata.normalize("NFKC", "".join(c for c in s if unicodedata.category(c) != "Cf"))
    return "".join(c for c in t if unicodedata.category(c) != "Cf").strip()


def clean_name(s):
    """PURE. The name as stored: fold_text (NFKC, Cf removed, trimmed); None unless the result is ASCII and matches a GitHub login (so a mixed-script or confusable name is refused, never folded). The gate patch (rr_name in tower-patch/stage7_read_record.patch) and live_kv/check_read_record.py use the same rule."""
    if not isinstance(s, str):
        return None
    t = fold_text(s)
    return t if t.isascii() and LOGIN.fullmatch(t) else None


def norm_name(s):
    """PURE. clean_name, casefolded: the form two names are compared in. None = not a valid login (NOT CHECKED, never counted)."""
    t = clean_name(s)
    return t.casefold() if t is not None else None


def signer_kind(name):
    """PURE. 'relay' when `name` is a relay login or a relay login with a '[bot]' suffix (after the fold, any case); 'plain' when it is not a plain login (clean_name); else None. The one rule the read gate (live_gates) and the operator tool (live_kv/check_read_record.py) share: an APPROVE by 'relay' or 'plain' never counts, a CHANGES by them still blocks."""
    f = fold_text(name).casefold() if isinstance(name, str) else ""
    if f in RELAY_LOGINS or (f.endswith("[bot]") and f[:-5].strip() in RELAY_LOGINS):
        return "relay"
    return "plain" if clean_name(name) is None else None


def entry_fields(e):
    """PURE. (fields, None) or (None, note) for one reads-file entry: {line, commenter, at} taken from the entry's GitHub comment object `comment` = {id, user: {login}, body, created_at}, the shape the GitHub issue-comments API returns. The commenter is the comment's author LOGIN, never a free file field: no comment object, no id or no valid login = NOT CHECKED; a file field `commenter`, `line` or `at` that disagrees with the comment = REFUSED. Nothing here calls GitHub: that the object is a real comment is not checked."""
    c = e.get("comment") if isinstance(e, dict) else None
    if not isinstance(c, dict):
        return None, NC + "the entry has no GitHub comment object: a commenter field alone is not tied to a login"
    cid = c.get("id")
    if isinstance(cid, bool) or not isinstance(cid, int):
        return None, NC + "the comment object has no id"
    u = c.get("user")
    login = clean_name(u.get("login")) if isinstance(u, dict) else None
    if login is None:
        return None, NC + "the comment object has no valid author login"
    body = c.get("body")
    if not isinstance(body, str):
        return None, NC + "the comment object has no body"
    if "commenter" in e and norm_name(e["commenter"]) != login.casefold():
        return None, REF + "entry commenter %r differs from the comment's author login %s" % (e["commenter"], login)
    if "line" in e and e["line"] != body:
        return None, REF + "entry line differs from the comment body"
    if "at" in e and (at_value(e["at"]) is None or at_value(e["at"]) != at_value(c.get("created_at"))):
        return None, REF + "entry at differs from the comment's created_at"
    return dict(line=body, commenter=login, at=c.get("created_at")), None


_CHG = re.compile(r"^READ ([0-9]+)(?:[ \t]+\*{0,2}([0-9A-Fa-f]{7,40})\*{0,2})?[ \t]+\*{0,2}CHANGES\*{0,2}(?:[ \t]*(:)|[ \t]|$)[:\s]*([^\n]*)$")      # tolerant sibling used for BLOCKING and the CHANGES label only: colon after CHANGES (spaces or tabs may sit before the colon), head of 7 to 40 hex, bold head; an APPROVE never comes from here


_CHGX = re.compile(_CHG.pattern.replace("READ ([0-9]+)", r"READ (\S+)", 1))      # same line shape as _CHG, the PR token is any run of non-space characters (read by _ascii_number)


def _ascii_number(token):
    """PURE. The ASCII value text of a PR token written in any Unicode decimal digits (full-width, Arabic-Indic ...): an optional leading '+' or '-', then digits only (unicodedata.digit of each character), leading zeros stripped ('-' kept); None for any other character or no digit. No int(): a huge token costs one pass, never a conversion."""
    if not isinstance(token, str):
        return None
    sign = token[:1] if token[:1] in ("+", "-") else ""
    digits = []
    for ch in token[len(sign):]:
        d = unicodedata.digit(ch, None) if ch.isdecimal() else None
        if d is None:
            return None
        digits.append(str(d))
    if not digits:
        return None
    return ("-" if sign == "-" else "") + ("".join(digits).lstrip("0") or "0")


def _changes_match(body):
    """PURE. (match, strict) of the first line against _CHG, else _CHGX; (None, None) when neither."""
    if not isinstance(body, str):
        return None, None
    line = body.strip().split("\n", 1)[0].rstrip()
    m = _CHG.match(line)
    if m:
        return m, True
    m = _CHGX.match(line)
    return (m, False) if m else (None, None)


def blocking_changes(body):
    """PURE. (pr text, head hex lower-cased or None, reader name or None) of a first line READ <PR> [head] CHANGES in the tolerant forms, else None. The reader is read as parse_read_line reads it, except that a colon after CHANGES (directly or after spaces/tabs) makes it the colon form: reader None. The PR number is ASCII digits (as before) or, only when the line names a head (7 to 40 hex), any Unicode decimal digits read as their ASCII value; a non-ASCII number with no head is None (see headless_nonascii_changes). The ONE rule for the queue tick and for gh_facts; an APPROVE never comes from here."""
    m, strict = _changes_match(body)
    if not m:
        return None
    pr = m.group(1)
    if not strict:
        pr = _ascii_number(pr) if m.group(2) else None
        if pr is None:
            return None
    n = None if m.group(3) else NAME.match(m.group(4))      # ruling 2: after the colon the text is a comment, never a reader name
    return pr, (m.group(2) or "").lower() or None, (n.group(1).strip() if n else None) or None


def headless_nonascii_changes(body):
    """PURE. The ASCII PR text of a first line READ <PR> CHANGES whose PR is written in non-ASCII digits and that names NO head (not blocking, so it must be reported), else None."""
    m, strict = _changes_match(body)
    if not m or strict or m.group(2):
        return None
    return _ascii_number(m.group(1))


def tolerant_changes(body):
    """PURE. blocking_changes: the one rule for the queue tick and for gh_facts."""
    return blocking_changes(body)


def parse_read_line(text):
    """PURE. {pr, sha8, verdict, by} from one READ line, or None when the text is not a READ line. by = the name right after '(' up to the first comma/semicolon, or None when there is no name."""
    m = READ.match(text.strip().split("\n", 1)[0].rstrip()) if isinstance(text, str) else None
    if not m:
        return None
    n = NAME.match(m.group(4) or "")
    by = n.group(1).strip() if n else None
    return dict(pr=m.group(1), sha8=m.group(2), verdict=m.group(3), by=by or None)


BYEYE = re.compile(r"^BYEYE ([0-9]+) ([0-9a-f]{8}) OK \(([^,;()\n]+), widths 1400 900\)[ \t]*$")


def parse_byeye_line(text):
    """PURE. {pr, sha8, by} from the FIRST line of text, or None when it is not a BYEYE line (anchored at the start, exactly `OK (<Name>, widths 1400 900)`: another width list or verdict is no match)."""
    if not isinstance(text, str):
        return None
    m = BYEYE.match(text.strip().split("\n", 1)[0].rstrip())
    by = fold_text(m.group(3)) if m else ""      # fold_text also drops zero-width and other format characters, and str.strip drops a no-break space: a name that is only those is no name
    return {"pr": m.group(1), "sha8": m.group(2), "by": by} if by else None


def at_value(at):
    """PURE. at as a finite float (number or ISO text), or None when not readable."""
    if isinstance(at, bool):
        return None
    if isinstance(at, (int, float)):
        return float(at) if math.isfinite(at) else None
    if isinstance(at, str) and at.strip():
        try:
            d = datetime.fromisoformat(at.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    return None


def is_retracted_record(rr, retracted):
    """PURE. True when the stored read_record rr is exactly one of the retracted APPROVEs: retracted = [(by, sha8, at, ...)] (extra items ignored) (by as written in the READ line, at a number or ISO time); same reader (norm_name), same sha8, same at, verdict APPROVE. None/empty/unreadable = False."""
    if not isinstance(rr, dict) or not retracted or rr.get("verdict") != "APPROVE":
        return False
    b, a = norm_name(rr.get("by")), at_value(rr.get("at"))
    return b is not None and a is not None and any(norm_name(t[0]) == b and t[1] == rr.get("sha8") and at_value(t[2]) == a for t in retracted)


NC_TEXT = "not checked"      # the text 'not checked' written in an owner or author field: never a name


def _fold(text):
    """PURE. The form a name is compared in, ONE path: NFKC (a fullwidth letter or parenthesis becomes its plain form), every format character (category Cf) removed, trimmed, casefolded."""
    if text.isascii():      # the same result as the fold below for ASCII (no composed form, no format character): skips the per-character pass
        return text.strip().casefold()
    return fold_text(text).casefold()


def _cut(text, fold=True):
    """PURE. (whole, head) of the FOLDED text: head is the part before the first '(' (the role in parentheses is cut AFTER the fold, so a fullwidth parenthesis cuts too)."""
    f = _fold(text) if fold else fold_text(text)
    return f, f.split("(", 1)[0].strip()


_NOT_NAMES = frozenset(_fold(x) for x in RELAY_LOGINS + (NC_TEXT,))


def _usable(text):
    """PURE. True when `text` (one owner or author entry) can be a person's NAME: a non-blank str that is not the NC marker and not a bot account login of RELAY_LOGINS, compared after _fold, as a whole AND before a '(' (cut after the fold). A login (with or without a role in parentheses) or the text 'not checked' is never an owner or author name."""
    if not isinstance(text, str) or not _fold(text):
        return False
    return not any(t in _NOT_NAMES for t in _cut(text))


_SEPS = frozenset(",;&/\u3001")      # the separators of a list written as one text (after the fold, so a fullwidth comma is a comma and AND is and)


def _pieces(text, fold=True):
    """PURE. The folded entries of a text that lists several names with ',' ';' '&' '/' U+3001 or the word 'and' (also right after or before one of those): split at those marks OUTSIDE parentheses (a comma inside a role in parentheses does not split), after the fold. An empty piece is dropped. ONE pass, no regex per character: linear."""
    f, out, depth, start = (_fold(text) if fold else fold_text(text)), [], 0, 0      # fold=False: NFKC and no format characters but the CASE is kept (the exact reader rule)
    g = f if fold else "".join(c.lower() if len(c.lower()) == 1 else c for c in f)      # same length as f: the word and the separators are found whatever the case
    n, stack, matched = len(f), [], set()
    for j, ch in enumerate(f):      # which '(' has its ')' (an unclosed one never opens a group, so it ends at the next separator)
        if ch == "(":
            stack.append(j)
        elif ch == ")" and stack:
            matched.add(stack.pop())
    edge = lambda k: k < 0 or k >= n or f[k].isspace() or f[k] in _SEPS      # the character before / after the word 'and': a start, an end, a space or a separator
    i = 0
    while i < n:
        c = f[i]
        if depth == 0:
            w = 1 if c in _SEPS else 3 if c in "aA" and g.startswith("and", i) and edge(i - 1) and edge(i + 3) else 0
            if w:
                out.append(f[start:i])
                i += w
                start = i
                continue
        if c == "(" and i in matched:
            depth += 1
        elif c == ")" and depth:
            depth -= 1
        i += 1
    out.append(f[start:])
    return [p.strip() for p in out if p.strip()]


def owner_names(owner, fold=True):
    """fold=False keeps the case of every name (only the exact reader rule uses it). -> set of folded names of an owner given as a text, a 'Name (role)' text, a text that lists names ('A, B', 'A and B', 'A; B', 'A, B and C': split after the fold, see _pieces) or a list of those; None when no name can be read. A piece that is not a usable name (_usable: blank, not a text, the NC text, a relay login) gives no name, and neither does a piece with nothing before its '(' (a role alone, '(dume)'); a login or the NC text is never an owner/author name. Each piece gives its folded whole and the folded part before its '('. A '(' never closed ends at the next separator."""
    out = set()
    for o in (owner if isinstance(owner, (list, tuple)) else [owner]):
        if not isinstance(o, str):
            continue
        for piece in _pieces(o, fold):
            if not _usable(piece):
                continue
            whole, head = _cut(piece, fold)
            if not head:
                continue
            out.add(whole)
            out.add(head)
    return out or None


def read_record_patch(row, read, now=None, retracted=None):
    """PURE. (new read_record dict or None, [notes]); every note starts 'REFUSED: ' (a rule says no) or 'NOT CHECKED: ' (an input is missing). None with no note of those kinds = no change.
    read = {pr, sha8, verdict, by, commenter, at, pr_author} and optionally head (the full 40-hex head; it must equal the row's head, else REFUSED; the stored record always carries it beside sha8); commenter missing = NOT CHECKED (never defaulted to by). Names go through clean_name/norm_name (NFKC, no format characters, ASCII login only; anything else = NOT CHECKED).
    at must be a finite number > 0 and <= now (like the gate): else REFUSED. Which read is kept on the same head (the Merged gate (KV 7), keeper CHANGES rule among reads that carry an `at`: the latest `at` decides, on EQUAL at CHANGES wins): a newer at replaces the stored record; an older at never; an equal at replaces it only when the new one is CHANGES and the stored one is APPROVE. So an APPROVE counts only while no CHANGES (any reader) has at >= its at. Not decided here but by the gate (ruling (a)): a keeper-state CHANGES (rank 0, no `at`) on the same final head blocks a record APPROVE whatever its `at`; this writer does not see keeper state and still stores the record."""
    if not isinstance(row, dict):
        return None, [NC + "the ticket has no row"]
    if not isinstance(read, dict):
        return None, [NC + "read is not an object"]
    rpr = row.get("pr")
    if rpr in (None, ""):
        return None, [NC + "the row has no pr"]
    if str(read.get("pr")) != str(rpr):
        return None, [REF + "read is on PR %s, the row's PR is %s" % (read.get("pr"), rpr)]
    g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    head = g.get("head_sha")
    if not isinstance(head, str) or not head:
        return None, [NC + "the row's head sha is not recorded"]
    sha8 = read.get("sha8")
    if not isinstance(sha8, str) or sha8 != head[:8]:
        return None, [REF + "read is on head %s, the row's head is %s" % (sha8, head[:8])]
    rhead = read.get("head", head)      # row 2049: the record stores the FULL head; a READ that names one must name the row's head
    if not isinstance(rhead, str) or not _HEX40.match(rhead) or not rhead.startswith(sha8) or rhead != head:
        return None, [REF + "the read's head %r is not the row's full 40-hex head %s" % (rhead, head)]
    verdict = read.get("verdict")
    if verdict not in VERDICTS:
        return None, [REF + "verdict %r is not APPROVE or CHANGES" % (verdict,)]
    by = read.get("by")
    if not isinstance(by, str) or not by.strip():
        return None, [NC + "the reader's name is not in the READ line"]
    by = clean_name(by)
    if by is None:
        return None, [NC + "the reader's name is not a plain GitHub login (format characters, mixed scripts or confusables are not folded)"]
    if by.lower() in NOT_READERS:
        return None, [REF + "'%s' is a repost/correction marker, not a reader: a repost line never enters the reads file" % by]
    if fold_text(by).casefold() in RELAY_LOGINS:
        return None, [REF + "'%s' is a relay login, not a reader: a record signed by it is not stored" % by]
    owner = row.get("owner")
    if owner in (None, "") or not isinstance(owner, str):
        return None, [NC + "the row has no owner: the reader cannot be compared with it"]
    if by.casefold() in ((owner_names(owner) or ()) if verdict == "APPROVE" else (norm_name(owner) or owner.strip().casefold(),)):      # row 1892: an APPROVE by any name listed in an owner text is refused (the one splitter of the read gate); a CHANGES keeps the whole-text compare of main
        return None, [REF + "reader %s is the row's owner" % by]
    author = read.get("pr_author")
    if not isinstance(author, str) or not author.strip():
        return None, [NC + "the PR author is not given: the reader cannot be compared with it"]
    if by.casefold() in ((owner_names(author) or ()) if verdict == "APPROVE" else (norm_name(author) or author.strip().casefold(),)):
        return None, [REF + "reader %s is the PR's author" % by]
    commenter = read.get("commenter")
    if not isinstance(commenter, str) or not commenter.strip():
        return None, [NC + "the commenter (who posted the READ comment) is not given"]
    commenter = clean_name(commenter)
    if commenter is None:
        return None, [NC + "the commenter is not a plain GitHub login (format characters, mixed scripts or confusables are not folded)"]
    at = at_value(read.get("at"))
    if at is None:
        return None, [NC + "at is not readable (a number or ISO time)"]
    if not 0 < at <= (time.time() if now is None else now):
        return None, [REF + "at %s is not a time above 0 and not after now" % at]
    new = dict(sha8=sha8, head=rhead, verdict=verdict, by=by, commenter=commenter, at=int(at) if at == int(at) else at)      # stored as a NUMBER (epoch seconds): the gate orders reads by a numeric ts (rank 1, like the WO reads)
    old = row.get("read_record")
    if is_retracted_record(old, retracted) and old.get("sha8") == sha8:
        return new, []      # ONLY the tick passes `retracted`: the stored record IS a retracted APPROVE (exact by, sha8, at), so a standing read replaces it whatever its time
    if isinstance(old, dict) and old.get("sha8") == sha8:
        oat = at_value(old.get("at"))
        completes = at == oat and verdict == old.get("verdict") and norm_name(old.get("by")) == norm_name(by) and (norm_name(old.get("commenter")) is None or ("head" not in old and norm_name(old.get("commenter")) == norm_name(commenter)))      # an old record (no commenter, or no head) is completed by the SAME read only: a head-less record with a commenter is never completed by another commenter's line
        if oat is not None and (at < oat or (at == oat and not completes and not (verdict == "CHANGES" and old.get("verdict") == "APPROVE"))):
            return None, ["an equal or newer read is already recorded on head %s (equal at: only a CHANGES replaces an APPROVE): no change" % sha8]
        if old == new:
            return None, ["already recorded: no change"]
    return new, []


def write_read_record(kvl, ticket, read, by, cmd, reason, apply=False, retracted=None):
    """I/O: read the row and its revision, patch, and (apply only) write through kvl.guard.write, compare-and-set on that revision, logged. -> dict(ticket, changed, applied, rev, notes, new, refused). Dry by default."""
    got = kvl.get(ticket)
    old, rev = got if got else (None, None)
    rec, notes = read_record_patch(old, read, retracted=retracted)
    refused = any(n.startswith((NC, REF)) for n in notes)
    new = dict(copy.deepcopy(old), read_record=rec) if rec is not None else None
    res = dict(ticket=str(ticket), changed=rec is not None, applied=False, rev=None, notes=notes, new=new, refused=refused)
    if rec is not None and apply:
        res["rev"] = kvl._run(kvl.guard.write(kvl.b, str(ticket), new, by=by, cmd=cmd, mode="update", last=rev, old=old, reason=reason, log_path=kvl.log_path))
        res["applied"] = True
    return res
