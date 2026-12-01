"""live_gates: the gate values of a row whose PR is OPEN (stages 2 to 6), kept IN the KV row as the optional field `live_gates` = {pr, head_sha, at, gates, basis}, the same evidence pattern as gh_state (stage 7) and read_record.
open_gates / live_gates_patch are PURE; write_live_gates is the guarded write helper (dry by default; the row's stage and every other field stay as they are). Nothing here calls GitHub: the caller supplies the facts of the row's open PR.
facts = {pr, head_sha, merge_state, checks: {runs: [[name, conclusion_or_status, ts]], statuses: [[name, state, ts]]}, reads: [GitHub issue-comment objects], pr_author (optional), repo (optional)}.
An owner or pr_author written as one text with ',' ';' or ' and ' is split into names (after the fold; a comma inside a '(role)' does not split); a READ line signed with a relay login names no reader.
A gate with no evidence is the string NC; a login (dume, insyncalan) or the NC text as owner or pr_author is NOT a name: the COMMENT path of the read gate is then NOT CHECKED (only a read_record can decide); there is never a pass without evidence.
LIMITATION: a READ comment edited after posting keeps its created_at and the facts carry no updated_at, so an APPROVE edited into a CHANGES (or the reverse) is judged by the time of the FIRST post."""
import copy
import math
import re
import time

from . import gh_state_writer, kv_ledger, read_record

NC = "not checked"
GATE_IDS = ("ci_scan", "pointmap", "ci", "read", "merge", "argos")
STAGES = (2, 3, 4, 5, 6)      # the raw KV stages of the OLD numbering (stage_numbering absent or 1) that have an open PR
OPEN_ENGINE_STAGES = (2, 3, 4)      # the same rows by ENGINE stage (Build, QA, Ready to Merge); under stage_numbering 2 the raw 5 and 6 are Merged and Released and have no open PR
MERGE_STATES = ("CLEAN", "DIRTY", "BEHIND", "BLOCKED", "UNKNOWN", "UNSTABLE", "DRAFT", "HAS_HOOKS")   # GitHub's mergeStateStatus values; all but CLEAN, DIRTY and BEHIND read as wait (not mergeable yet, not proven bad); only CLEAN can pass
RELAY_LOGINS = read_record.RELAY_LOGINS      # casefolded: the bot accounts that post a READ line for a lead; a comment from one of them counts for the reader named in the line (the owner and the PR author never count, relayed or not)
REFRESH_S = 600      # unchanged facts still refresh `at` once the stored one is this old, so a quiet PR stays under the feed's 1800 s limit
_SHA40 = re.compile(r"\A[0-9a-f]{40}\Z")
_PASS = ("success",)
_FAIL = ("failure", "cancelled", "timed_out", "action_required", "startup_failure", "error")
_WAIT = ("queued", "in_progress", "pending", "waiting", "requested")
CI_NAME, SCAN_NAME, MAP_NAME, ARGOS_NAME = "Tests passed", "Scan", "bifrost-point-map", "argos"


def open_stage(row):
    """PURE. The stage value the live gates are decided by, or None when the row is not one with an open PR (row 1878): numbering 1 (stage_numbering absent or 1) = the raw KV stage when it is in STAGES, exactly as before (a bool never counts);
    numbering 2 = the ENGINE stage of the row when it is 2, 3 or 4 (a raw 5 or 6 is Merged or Released there, never an open PR); any other numbering, or no row = None."""
    n = kv_ledger.numbering_of(row)
    if n == 1:
        s = row.get("stage")
        return s if s in STAGES and not isinstance(s, bool) else None
    if n == 2:
        e = kv_ledger.engine_view(row)[0]
        return e if e in OPEN_ENGINE_STAGES else None
    return None


def _val(s):
    return "pass" if s in _PASS else "fail" if s in _FAIL else "wait" if s in _WAIT else None


_SEV = {"pass": 0, "wait": 1, "fail": 2}


def _last(items, names, now):
    """-> (value, why): the state of the newest entry of one of `names` in [[name, state, ts], ...]. An entry whose ts is after now is ignored. Entries with the same newest ts: the WORST state (fail, then wait, then pass), whatever the input order; a state not read among them = NC. No entry, or an order that is not known = NC."""
    if not isinstance(items, (list, tuple)):
        return NC, "no check data"
    rs = [r for r in items if isinstance(r, (list, tuple)) and len(r) >= 2 and r[0] in names]
    if not rs:
        return NC, "no '%s' run or status recorded" % names[0]
    ts = [gh_state_writer._ts(r[2]) if len(r) > 2 else None for r in rs]
    if len(rs) > 1 and any(t is None for t in ts):
        return NC, "'%s' ran more than once and a ts is not readable: order not known" % names[0]
    keep = [i for i, t in enumerate(ts) if t is None or t <= now]
    if not keep:
        return NC, "'%s' has only entries timed after now" % names[0]
    top = max((ts[i] for i in keep if ts[i] is not None), default=None)
    last = [rs[i] for i in keep if ts[i] == top]
    vals = [_val(r[1]) for r in last]
    if any(v is None for v in vals):
        return NC, "'%s' is %s: not a state this gate reads" % (names[0], last[vals.index(None)][1])
    w = max(vals, key=_SEV.get)
    return w, "'%s' is %s" % (names[0], last[vals.index(w)][1])


def _fold(text):
    """PURE. The form a name is compared in, ONE path: NFKC (a fullwidth letter or parenthesis becomes its plain form), every format character (category Cf) removed, trimmed, casefolded."""
    if text.isascii():      # the same result as the fold below for ASCII (no composed form, no format character): skips the per-character pass
        return text.strip().casefold()
    return read_record.fold_text(text).casefold()


def _cut(text):
    """PURE. (whole, head) of the FOLDED text: head is the part before the first '(' (the role in parentheses is cut AFTER the fold, so a fullwidth parenthesis cuts too)."""
    f = _fold(text)
    return f, f.split("(", 1)[0].strip()


_NOT_NAMES = frozenset(_fold(x) for x in RELAY_LOGINS + (NC,))


def _usable(text):
    """PURE. True when `text` (one owner or author entry) can be a person's NAME: a non-blank str that is not the NC marker and not a bot account login of RELAY_LOGINS, compared after _fold, as a whole AND before a '(' (cut after the fold). A login (with or without a role in parentheses) or the text 'not checked' is never an owner or author name."""
    if not isinstance(text, str) or not _fold(text):
        return False
    return not any(t in _NOT_NAMES for t in _cut(text))


_SEPS = frozenset(",;&/\u3001")      # the separators of a list written as one text (after the fold, so a fullwidth comma is a comma and AND is and)


def _pieces(text):
    """PURE. The folded entries of a text that lists several names with ',' ';' '&' '/' U+3001 or the word 'and' (also right after or before one of those): split at those marks OUTSIDE parentheses (a comma inside a role in parentheses does not split), after the fold. An empty piece is dropped. ONE pass, no regex per character: linear."""
    f, out, depth, start = _fold(text), [], 0, 0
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
            w = 1 if c in _SEPS else 3 if c == "a" and f.startswith("and", i) and edge(i - 1) and edge(i + 3) else 0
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


def _names(owner):
    """-> set of folded names of an owner given as a text, a 'Name (role)' text, a text that lists names ('A, B', 'A and B', 'A; B', 'A, B and C': split after the fold, see _pieces) or a list of those; None when no name can be read. A piece that is not a usable name (_usable: blank, not a text, the NC text, a relay login) gives no name, and neither does a piece with nothing before its '(' (a role alone, '(dume)'); a login or the NC text is never an owner/author name. Each piece gives its folded whole and the folded part before its '('. A '(' never closed ends at the next separator."""
    out = set()
    for o in (owner if isinstance(owner, (list, tuple)) else [owner]):
        if not isinstance(o, str):
            continue
        for piece in _pieces(o):
            if not _usable(piece):
                continue
            whole, head = _cut(piece)
            if not head:
                continue
            out.add(whole)
            out.add(head)
    return out or None


def _bad_name(name):
    """PURE. 'relay' when `name` is a relay login or a relay login with a '[bot]' suffix (after the fold, any case); 'plain' when it is not a plain login (read_record.clean_name); else None."""
    f = read_record.fold_text(name).casefold() if isinstance(name, str) else ""
    if f in RELAY_LOGINS or (f.endswith("[bot]") and f[:-5].strip() in RELAY_LOGINS):
        return "relay"
    return "plain" if read_record.clean_name(name) is None else None


def _record_signer(rr):
    """PURE. None when the stored record's `by` (and its `commenter`, when given) is a plain login that is not a relay login; 'relay' when `by` is a relay login or a relay login with a '[bot]' suffix (compared after the fold, any case); 'plain' when `by` or a given `commenter` is not a plain login (read_record.clean_name)."""
    by = rr.get("by")
    k = _bad_name(by)
    if k:
        return k
    if rr.get("commenter") is not None and read_record.clean_name(rr.get("commenter")) is None:
        return "plain"
    return None


def _read(row, facts, head, stage, now):
    """-> (value, why) of the READ gate. Only reads on the EXACT head decide: the row's read_record (read_record_write.py) and the READ comments in facts.reads are both candidates, the NEWEST BY TIME wins (record `at`, comment created_at; equal time: CHANGES wins). A read of another head never beats a read on this head; with no read on this head at all it gives fail 'stale (head moved)'.
    A comment counts only when (a) its commenter login equals the reader named in the line OR is one of RELAY_LOGINS, (b) neither the named reader nor the commenter is the row owner or the PR author (relayed or not), (c) the named reader is not a repost marker, not a relay login (a bot account is not a person) and has a plain name, (d) its time is readable and not after now; the row must have an owner and the facts a PR author, else no comment counts. A READ line 'READ <PR> <sha8> RETRACTED (Name, ...)' on this head, by that named reader himself or a relay login, at or after his APPROVE (equal time: the retraction wins) cancels that APPROVE; when every read on the head is cancelled the gate is not checked; a CHANGES or a fresh APPROVE after the retraction counts; a retraction on another head is ignored. A read_record whose `at` is not readable cannot be ordered and is not used (alone: not checked). A READ line that does not count = not checked; no READ at all = wait at stage 3/4, else not checked."""
    on, other, retracted, skipped, bad_rr, untimed = [], [], [], 0, None, []
    rr = row.get("read_record")
    if isinstance(rr, dict) and isinstance(rr.get("sha8"), str) and rr.get("sha8") and (rr.get("pr") in (None, "") or str(rr["pr"]) == str(row.get("pr"))):
        if rr["sha8"] != head[:8]:
            other.append((0, False, None, rr["sha8"], "read_record"))
        elif rr.get("verdict") in read_record.VERDICTS:
            at = read_record.at_value(rr.get("at"))
            bad = _record_signer(rr) if rr["verdict"] == "APPROVE" else None      # only an APPROVE is ignored: a CHANGES by anybody still blocks (an ignored CHANGES is the unsafe direction)
            if bad:
                skipped += 1
                bad_rr = bad
            elif at is None:      # no readable time: the record cannot be ordered against the comments, so it is not used (alone it gives not checked)
                skipped += 1
                if rr["verdict"] == "CHANGES":
                    untimed.append(str(rr.get("by")))
            else:
                if rr["verdict"] == "CHANGES" and not at > 0:
                    untimed.append(str(rr.get("by")))
                on.append((at, rr["verdict"] == "CHANGES", rr["verdict"], rr["sha8"], "read_record of %s" % rr.get("by"), _key(rr.get("by"))))
        else:
            skipped += 1
    owners = _names(row.get("owner"))
    author = facts.get("pr_author")
    authors = _names(author) if isinstance(author, str) and author.strip().casefold() != NC else None      # the text NC = author not read: same as an absent key (no comment counts)
    reads = facts.get("reads")
    for c in (reads if isinstance(reads, list) else []):
        body = c.get("body") if isinstance(c, dict) else None
        p = read_record.parse_read_line(body)
        u = c.get("user")
        login = read_record.clean_name(u.get("login")) if isinstance(u, dict) else None
        at = read_record.at_value(c.get("created_at"))
        if p is None:
            t = parse_retraction(body)
            if t is not None and t["pr"] == str(row.get("pr")) and t["sha8"] == head[:8]:
                rby = read_record.clean_name(t["by"])
                if rby is not None and login is not None and at is not None and 0 < at <= now and (login.casefold() == rby.casefold() or login.casefold() in RELAY_LOGINS):
                    retracted.append((at, _key(rby)))      # a retraction by the named reader himself or a relay for him; owner and author rules are not needed to cancel
            continue
        if p["pr"] != str(row.get("pr")):
            continue
        if p["verdict"] == "CHANGES" and p["sha8"] == head[:8] and (at is None or not 0 < at <= now):      # a CHANGES with no readable (or a future) time can never be ordered: it must not let an APPROVE pass
            untimed.append(p["by"] or "(no name)")
        if p["verdict"] == "CHANGES" and at is not None and 0 < at <= now and (_bad_name(p["by"]) or login is None):      # ONE RULE: ANY CHANGES blocks when its named reader or its poster is a relay, [bot] or non-plain name (such a name never counts as an APPROVE)
            nm = p["by"] or "(no name)"
            (on if p["sha8"] == head[:8] else other).append((at, True, "CHANGES", p["sha8"], nm, _key(nm)))
            continue
        by = read_record.clean_name(p["by"])
        ok = by is not None and login is not None and by.casefold() not in read_record.NOT_READERS and by.casefold() not in _NOT_NAMES and bool(owners) and bool(authors) and at is not None and 0 < at <= now
        if ok:
            ok = (login.casefold() == by.casefold() or login.casefold() in RELAY_LOGINS) and not ({by.casefold(), login.casefold()} & (owners | authors))
        if not ok:
            skipped += 1
            continue
        (on if p["sha8"] == head[:8] else other).append((at, p["verdict"] == "CHANGES", p["verdict"], p["sha8"], by, _key(by)))
    live = [x for x in on if not (x[2] == "APPROVE" and any(k == x[5] and rat >= x[0] for rat, k in retracted))]      # a retraction on this head by the same named reader, not older than the APPROVE (equal time: the retraction wins), cancels it
    if on and not live:
        return NC, "the APPROVE on head %s was retracted by its reader" % head[:8]
    if live:
        at, _, verdict, _, by, _ = max(live, key=lambda x: (x[0], x[1]))     # newest by time; equal time: CHANGES wins
        if verdict == "APPROVE" and untimed:
            return NC, "READ CHANGES by %s has no readable time: not checked" % untimed[0]
        return ("pass" if verdict == "APPROVE" else "fail"), "READ %s by %s on head %s" % (verdict, by, head[:8])
    if other:
        return "fail", "stale (head moved): the newest READ is on head %s, the head is %s" % (max(other, key=lambda x: x[0])[3], head[:8])
    if not isinstance(reads, list) and not skipped:
        return NC, "no usable read_record on the row and no READ comments given"
    if bad_rr:
        return NC, ("read_record by %s (a relay login) does not count" if bad_rr == "relay" else "read_record by %s is not a plain login: does not count") % rr.get("by")
    if skipped:
        return NC, "%d READ line(s) or record not counted (reader is the owner or the PR author, commenter is neither the named reader nor a relay account, a missing owner or PR author, or a time not readable)" % skipped
    if stage in (3, 4):
        return "wait", "no READ on head %s yet" % head[:8]
    return NC, "no READ on head %s" % head[:8]


RETRACT = re.compile(r"^READ (\d+) ([0-9a-f]{8}) RETRACTED(?:[ \t]+([^\n]*))?$")


def parse_retraction(text):
    """PURE. {pr, sha8, by} from a 'READ <PR> <sha8> RETRACTED (Name, ...)' line (first line, anchored like a READ line), or None. The feed treats RETRACTED as cancelling an APPROVE; read_record.READ matches only APPROVE and CHANGES, so the verb is read here."""
    m = RETRACT.match(text.strip().split("\n", 1)[0].rstrip()) if isinstance(text, str) else None
    if not m:
        return None
    n = read_record.NAME.match(m.group(3) or "")
    return dict(pr=m.group(1), sha8=m.group(2), by=(n.group(1).strip() or None) if n else None)


def _key(name):
    return (read_record.norm_name(name) or str(name).strip().casefold()) if isinstance(name, str) and name.strip() else None


def _same_pr(a, b):
    """The PR of the row and the PR of the facts are the same number: both given (a missing one is never the text 'None'), as text or number."""
    ok = lambda x: x not in (None, "") and not isinstance(x, bool)
    return ok(a) and ok(b) and str(a) == str(b)


def open_gates(row, facts, now=None):
    """PURE. {gates: {ci_scan, pointmap, ci, read, merge, argos}, basis: {gate: one-line reason}} for a row of stage 2 to 6 from the facts of its OPEN PR; {} for any other stage.
    Every gate is NC when its fact is missing, the facts name another PR than the row's, or the head is not a full 40 character sha."""
    now = time.time() if now is None else now
    stage = open_stage(row)
    if stage is None:
        return {}
    if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
        return dict(gates={g: NC for g in GATE_IDS}, basis={g: "not checked: the time now is not a finite number" for g in GATE_IDS})

    def allnc(why):
        return dict(gates={g: NC for g in GATE_IDS}, basis={g: "not checked: " + why for g in GATE_IDS})
    if not isinstance(facts, dict):
        return allnc("no facts for the open PR")
    if row.get("pr") in (None, ""):
        return allnc("the row has no pr")
    if not _same_pr(row["pr"], facts.get("pr")):
        return allnc("facts are for PR %s, the row's PR is %s" % (facts.get("pr"), row["pr"]))
    head = facts.get("head_sha")
    if not isinstance(head, str) or not _SHA40.match(head):
        return allnc("the head sha is not given as 40 lowercase hex characters")
    ck = facts.get("checks")
    runs = ck.get("runs") if isinstance(ck, dict) else None
    sts = ck.get("statuses") if isinstance(ck, dict) else None
    ci_names = (CI_NAME, gh_state_writer.BIFROST_CHECK) if facts.get("repo") == gh_state_writer.BIFROST_REPO else (CI_NAME,)   # the bifrost repo's one workflow counts as the Tests passed input, as in gh_state_writer
    g, b = {}, {}
    for gid, src, names in (("ci_scan", runs, (SCAN_NAME,)), ("pointmap", runs, (MAP_NAME,)), ("ci", runs, ci_names), ("argos", sts, (ARGOS_NAME,))):
        g[gid], why = _last(src, names, now)
        b[gid] = why if g[gid] != NC else "not checked: " + why
    g["read"], why = _read(row, facts, head, stage, now)
    b["read"] = why if g["read"] != NC else "not checked: " + why
    ms = facts.get("merge_state")
    if ms not in MERGE_STATES:
        g["merge"], b["merge"] = NC, "not checked: merge state %r not given" % (ms,)
    elif ms in ("DIRTY", "BEHIND") or g["ci"] == "fail":
        g["merge"], b["merge"] = "fail", "merge state %s, Tests passed %s" % (ms, g["ci"])
    elif g["ci"] == "pass" and g["read"] == "pass" and ms == "CLEAN":
        g["merge"], b["merge"] = "pass", "Tests passed pass, READ pass, merge state CLEAN"
    else:
        g["merge"], b["merge"] = "wait", "merge state %s, Tests passed %s, READ %s" % (ms, g["ci"], g["read"])
    return dict(gates={k: g[k] for k in GATE_IDS}, basis={k: b[k] for k in GATE_IDS})


def live_gates_patch(row, facts, now=None):
    """PURE. (new live_gates dict or None, [notes]); every note starts 'REFUSED: ' (a rule says no) or 'NOT CHECKED: ' (an input is missing). None with no note = no change.
    Refused: the row's stage is not 2 to 6, or facts.pr is not the row's pr. The unchanged test ignores `at`."""
    now = time.time() if now is None else now
    if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
        return None, [read_record.NC + "the time now is not a finite number"]
    if not isinstance(row, dict):
        return None, [read_record.NC + "the ticket has no row"]
    if not isinstance(facts, dict):
        return None, [read_record.NC + "facts are not an object"]
    if open_stage(row) is None:
        if kv_ledger.numbering_of(row) is None:
            return None, [read_record.NC + "stage_numbering %r is not 1 or 2" % (row.get("stage_numbering"),)]
        if kv_ledger.numbering_of(row) == 2:
            return None, [read_record.REF + "the row's stage is %r under stage_numbering 2, live gates are for the engine stages 2 to 4" % (row.get("stage"),)]
        return None, [read_record.REF + "the row's stage is %r, live gates are for stages 2 to 6" % (row.get("stage"),)]
    if row.get("pr") in (None, ""):
        return None, [read_record.NC + "the row has no pr"]
    if not _same_pr(row["pr"], facts.get("pr")):
        return None, [read_record.REF + "facts are for PR %s, the row's PR is %s" % (facts.get("pr"), row["pr"])]
    r = open_gates(row, facts, now)
    new = dict(pr=row["pr"], head_sha=facts.get("head_sha"), at=int(now), gates=r["gates"], basis=r["basis"])
    old = row.get("live_gates")
    if isinstance(old, dict) and {k: v for k, v in old.items() if k != "at"} == {k: v for k, v in new.items() if k != "at"}:
        oat = old.get("at")
        if isinstance(oat, (int, float)) and not isinstance(oat, bool) and 0 <= now - oat < REFRESH_S:
            return None, ["already recorded: no change"]      # unchanged and fresh; an `at` older than REFRESH_S is rewritten so the feed (1800 s limit) keeps showing it
    return new, []


def write_live_gates(kvl, ticket, facts, by, cmd, reason, apply=False, now=None):
    """I/O: read the row and its revision, patch, and (apply only) write through kvl.guard.write, compare-and-set on that revision, logged. -> dict(ticket, changed, applied, rev, notes, new, refused). Dry by default."""
    got = kvl.get(ticket)
    old, rev = got if got else (None, None)
    rec, notes = live_gates_patch(old, facts, now)
    refused = any(n.startswith((read_record.NC, read_record.REF)) for n in notes)
    new = dict(copy.deepcopy(old), live_gates=rec) if rec is not None else None
    res = dict(ticket=str(ticket), changed=rec is not None, applied=False, rev=None, notes=notes, new=new, refused=refused)
    if rec is not None and apply is True:
        res["rev"] = kvl._run(kvl.guard.write(kvl.b, str(ticket), new, by=by, cmd=cmd, mode="update", last=rev, old=old, reason=reason, log_path=kvl.log_path))
        res["applied"] = True
    return res
