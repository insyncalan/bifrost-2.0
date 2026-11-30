"""read_record: the READ APPROVE the stage 7 gate needs (tower-ref/ledger_guard.py stage7_check), kept IN the KV row as the optional field `read_record` = {sha8, verdict, by, commenter, at} (commenter = the account that POSTED the READ comment; the gate counts the record only when commenter equals by).
parse_read_line / read_record_patch are PURE; write_read_record is the guarded write helper (dry by default; the row's stage and every other field stay as they are). Nothing here calls GitHub: the caller supplies the READ line text, its time and the PR author.
The reader is the name in the line text right after the paren ('READ 12 abcd1234 APPROVE (Name, ...'); a line with no name = NOT CHECKED."""
import copy
import math
import re
from datetime import datetime, timezone

# ANCHORED at the start of the FIRST line (POLICY: `READ <PR> <sha8> APPROVE|CHANGES <one line>`): no prefix, no quote marker, no match inside embedded text or on a later line; the rest of that one line is kept for the name
READ = re.compile(r"^READ (\d+) ([0-9a-f]{8}) (APPROVE|CHANGES)(?:[ \t]+([^\n]*))?$")
NAME = re.compile(r"^\s*\(\s*([^,;)\n]+)")
VERDICTS = ("APPROVE", "CHANGES")
NC, REF = "NOT CHECKED: ", "REFUSED: "


NOT_READERS = ("repost", "reposted", "correction", "re-read", "reread", "repeat", "copy")      # a marker after the paren is NOT a person: such a line is a repost of someone's read


def parse_read_line(text):
    """PURE. {pr, sha8, verdict, by} from one READ line, or None when the text is not a READ line. by = the name right after '(' up to the first comma/semicolon, or None when there is no name."""
    m = READ.match(text.strip().split("\n", 1)[0].rstrip()) if isinstance(text, str) else None
    if not m:
        return None
    n = NAME.match(m.group(4) or "")
    by = n.group(1).strip() if n else None
    return dict(pr=m.group(1), sha8=m.group(2), verdict=m.group(3), by=by or None)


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


def read_record_patch(row, read):
    """PURE. (new read_record dict or None, [notes]); every note starts 'REFUSED: ' (a rule says no) or 'NOT CHECKED: ' (an input is missing). None with no note of those kinds = no change.
    read = {pr, sha8, verdict, by, commenter, at, pr_author}; commenter missing = NOT CHECKED (never defaulted to by)."""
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
    verdict = read.get("verdict")
    if verdict not in VERDICTS:
        return None, [REF + "verdict %r is not APPROVE or CHANGES" % (verdict,)]
    by = read.get("by")
    if not isinstance(by, str) or not by.strip():
        return None, [NC + "the reader's name is not in the READ line"]
    by = by.strip()
    if by.lower() in NOT_READERS:
        return None, [REF + "'%s' is a repost/correction marker, not a reader: a repost line never enters the reads file" % by]
    owner = row.get("owner")
    if owner in (None, "") or not isinstance(owner, str):
        return None, [NC + "the row has no owner: the reader cannot be compared with it"]
    if by.lower() == owner.lower():
        return None, [REF + "reader %s is the row's owner" % by]
    author = read.get("pr_author")
    if not isinstance(author, str) or not author.strip():
        return None, [NC + "the PR author is not given: the reader cannot be compared with it"]
    if by.lower() == author.strip().lower():
        return None, [REF + "reader %s is the PR's author" % by]
    commenter = read.get("commenter")
    if not isinstance(commenter, str) or not commenter.strip():
        return None, [NC + "the commenter (who posted the READ comment) is not given"]
    commenter = commenter.strip()
    at = at_value(read.get("at"))
    if at is None:
        return None, [NC + "at is not readable (a number or ISO time)"]
    new = dict(sha8=sha8, verdict=verdict, by=by, commenter=commenter, at=int(at) if at == int(at) else at)      # stored as a NUMBER (epoch seconds): the gate orders reads by a numeric ts (rank 1, like the WO reads)
    old = row.get("read_record")
    if isinstance(old, dict) and old.get("sha8") == sha8:
        oat = at_value(old.get("at"))
        if oat is not None and at < oat:
            return None, ["a newer read is already recorded on head %s: no change" % sha8]
        if old == new:
            return None, ["already recorded: no change"]
    return new, []


def write_read_record(kvl, ticket, read, by, cmd, reason, apply=False):
    """I/O: read the row and its revision, patch, and (apply only) write through kvl.guard.write, compare-and-set on that revision, logged. -> dict(ticket, changed, applied, rev, notes, new, refused). Dry by default."""
    got = kvl.get(ticket)
    old, rev = got if got else (None, None)
    rec, notes = read_record_patch(old, read)
    refused = any(n.startswith((NC, REF)) for n in notes)
    new = dict(copy.deepcopy(old), read_record=rec) if rec is not None else None
    res = dict(ticket=str(ticket), changed=rec is not None, applied=False, rev=None, notes=notes, new=new, refused=refused)
    if rec is not None and apply:
        res["rev"] = kvl._run(kvl.guard.write(kvl.b, str(ticket), new, by=by, cmd=cmd, mode="update", last=rev, old=old, reason=reason, log_path=kvl.log_path))
        res["applied"] = True
    return res
