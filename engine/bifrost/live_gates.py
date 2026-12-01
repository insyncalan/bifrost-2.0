"""live_gates: the gate values of a row whose PR is OPEN (stages 2 to 6), kept IN the KV row as the optional field `live_gates` = {pr, head_sha, at, gates, basis}, the same evidence pattern as gh_state (stage 7) and read_record.
open_gates / live_gates_patch are PURE; write_live_gates is the guarded write helper (dry by default; the row's stage and every other field stay as they are). Nothing here calls GitHub: the caller supplies the facts of the row's open PR.
facts = {pr, head_sha, merge_state, checks: {runs: [[name, conclusion_or_status, ts]], statuses: [[name, state, ts]]}, reads: [GitHub issue-comment objects], pr_author (optional), repo (optional)}.
A gate with no evidence is the string NC; there is never a pass without evidence."""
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
RELAY_LOGINS = ("dume", "insyncalan")      # casefolded: the bot accounts that post a READ line for a lead; a comment from one of them counts for the reader named in the line (the owner and the PR author never count, relayed or not)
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


def _names(owner):
    """-> set of casefolded names of an owner given as a text, a 'Name (role)' text or a list of those; None when no name can be read."""
    out = set()
    for o in (owner if isinstance(owner, (list, tuple)) else [owner]):
        if not isinstance(o, str) or not o.strip():
            continue
        out.add(read_record.norm_name(o) or o.strip().casefold())
        head = o.split("(", 1)[0].strip()
        if head:
            out.add(read_record.norm_name(head) or head.casefold())
    return out or None


def _read(row, facts, head, stage, now):
    """-> (value, why) of the READ gate. Only reads on the EXACT head decide: the row's read_record (read_record_write.py) and the READ comments in facts.reads are both candidates, the NEWEST BY TIME wins (record `at`, comment created_at; equal time: CHANGES wins). A read of another head never beats a read on this head; with no read on this head at all it gives fail 'stale (head moved)'.
    A comment counts only when (a) its commenter login equals the reader named in the line OR is one of RELAY_LOGINS, (b) neither the named reader nor the commenter is the row owner or the PR author (relayed or not), (c) the named reader is not a repost marker and has a plain name, (d) its time is readable and not after now; the row must have an owner and the facts a PR author, else no comment counts. A READ line that does not count = not checked; no READ at all = wait at stage 3/4, else not checked."""
    on, other, skipped = [], [], 0
    rr = row.get("read_record")
    if isinstance(rr, dict) and isinstance(rr.get("sha8"), str) and rr.get("sha8") and (rr.get("pr") in (None, "") or str(rr["pr"]) == str(row.get("pr"))):
        if rr["sha8"] != head[:8]:
            other.append((0, False, None, rr["sha8"], "read_record"))
        elif rr.get("verdict") in read_record.VERDICTS:
            at = read_record.at_value(rr.get("at"))
            on.append((at if at is not None else 0, rr["verdict"] == "CHANGES", rr["verdict"], rr["sha8"], "read_record of %s" % rr.get("by")))
        else:
            skipped += 1
    owners = _names(row.get("owner"))
    author = facts.get("pr_author")
    authors = _names(author) if isinstance(author, str) else None
    reads = facts.get("reads")
    for c in (reads if isinstance(reads, list) else []):
        body = c.get("body") if isinstance(c, dict) else None
        p = read_record.parse_read_line(body)
        if p is None or p["pr"] != str(row.get("pr")):
            continue
        by = read_record.clean_name(p["by"])
        u = c.get("user")
        login = read_record.clean_name(u.get("login")) if isinstance(u, dict) else None
        at = read_record.at_value(c.get("created_at"))
        ok = by is not None and login is not None and by.casefold() not in read_record.NOT_READERS and bool(owners) and bool(authors) and at is not None and 0 < at <= now
        if ok:
            ok = (login.casefold() == by.casefold() or login.casefold() in RELAY_LOGINS) and not ({by.casefold(), login.casefold()} & (owners | authors))
        if not ok:
            skipped += 1
            continue
        (on if p["sha8"] == head[:8] else other).append((at, p["verdict"] == "CHANGES", p["verdict"], p["sha8"], by))
    if on:
        at, _, verdict, _, by = max(on, key=lambda x: (x[0], x[1]))     # newest by time; equal time: CHANGES wins
        return ("pass" if verdict == "APPROVE" else "fail"), "READ %s by %s on head %s" % (verdict, by, head[:8])
    if other:
        return "fail", "stale (head moved): the newest READ is on head %s, the head is %s" % (max(other, key=lambda x: x[0])[3], head[:8])
    if not isinstance(reads, list) and not skipped:
        return NC, "no usable read_record on the row and no READ comments given"
    if skipped:
        return NC, "%d READ line(s) or record not counted (reader is the owner or the PR author, commenter is neither the named reader nor a relay account, a missing owner or PR author, or a time not readable)" % skipped
    if stage in (3, 4):
        return "wait", "no READ on head %s yet" % head[:8]
    return NC, "no READ on head %s" % head[:8]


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
