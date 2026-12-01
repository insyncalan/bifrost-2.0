"""live_gates: the gate values of a row whose PR is OPEN (stages 2 to 6), kept IN the KV row as the optional field `live_gates` = {pr, head_sha, at, gates, basis}, the same evidence pattern as gh_state (stage 7) and read_record.
open_gates / live_gates_patch are PURE; write_live_gates is the guarded write helper (dry by default; the row's stage and every other field stay as they are). Nothing here calls GitHub: the caller supplies the facts of the row's open PR.
facts = {pr, head_sha, merge_state, checks: {runs: [[name, conclusion_or_status, ts]], statuses: [[name, state, ts]]}, reads: [GitHub issue-comment objects], pr_author (optional), repo (optional)}.
A gate with no evidence is the string NC; there is never a pass without evidence."""
import copy
import math
import re
import time

from . import gh_state_writer, read_record

NC = "not checked"
GATE_IDS = ("ci_scan", "pointmap", "ci", "read", "merge", "argos")
STAGES = (2, 3, 4, 5, 6)
MERGE_STATES = ("CLEAN", "DIRTY", "BEHIND", "BLOCKED", "UNKNOWN", "UNSTABLE", "DRAFT", "HAS_HOOKS")   # GitHub's mergeStateStatus values; all but CLEAN, DIRTY and BEHIND read as wait (not mergeable yet, not proven bad); only CLEAN can pass
REFRESH_S = 600      # unchanged facts still refresh `at` once the stored one is this old, so a quiet PR stays under the feed's 1800 s limit
_SHA40 = re.compile(r"\A[0-9a-f]{40}\Z")
_PASS = ("success",)
_FAIL = ("failure", "cancelled", "timed_out", "action_required", "startup_failure", "error")
_WAIT = ("queued", "in_progress", "pending", "waiting", "requested")
CI_NAME, SCAN_NAME, MAP_NAME, ARGOS_NAME = "Tests passed", "Scan", "bifrost-point-map", "argos"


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
    """-> (value, why) of the READ gate. (1) The row's read_record (read_record_write.py) first: on this head APPROVE = pass, CHANGES = fail; on another head = fail 'stale (head moved)'; one that names another PR is not used.
    (2) With no usable read_record: the READ comments in facts.reads. A line counts only when the reader NAMED in it is not the row's owner, not the PR author (when given) and not a repost marker (the commenter login is NOT compared: it is shared) and its time is readable and not in the future. The newest counted line on this head decides; only counted lines on another head = fail (stale); a READ line that is not counted = not checked; no READ line = wait at stage 3/4, else not checked."""
    rr = row.get("read_record")
    if isinstance(rr, dict) and isinstance(rr.get("sha8"), str) and rr.get("sha8") and (rr.get("pr") in (None, "") or str(rr["pr"]) == str(row.get("pr"))):
        if rr["sha8"] != head[:8]:
            return "fail", "stale (head moved): the row's read_record is on head %s, the head is %s" % (rr["sha8"], head[:8])
        if rr.get("verdict") in read_record.VERDICTS:
            return ("pass" if rr["verdict"] == "APPROVE" else "fail"), "read_record %s by %s on head %s" % (rr["verdict"], rr.get("by"), head[:8])
        return NC, "the row's read_record has no APPROVE or CHANGES verdict"
    reads = facts.get("reads")
    if not isinstance(reads, list):
        return NC, "no read_record on the row and no READ comments given"
    owners = _names(row.get("owner"))
    author = facts.get("pr_author")
    on, other, skipped = [], [], 0
    for c in reads:
        body = c.get("body") if isinstance(c, dict) else None
        p = read_record.parse_read_line(body)
        if p is None or p["pr"] != str(row.get("pr")):
            continue
        by = read_record.clean_name(p["by"])
        at = read_record.at_value(c.get("created_at"))
        ok = (by is not None and by.casefold() not in read_record.NOT_READERS
              and by.casefold() not in (owners or ()) and not (isinstance(author, str) and by.casefold() in (_names(author) or ()))
              and at is not None and 0 < at <= now)
        if not ok:
            skipped += 1
            continue
        (on if p["sha8"] == head[:8] else other).append((at, p["verdict"] == "CHANGES", p["verdict"], p["sha8"], by))
    if (on or other) and not owners:
        return NC, "the row has no owner: the reader cannot be compared with it"
    if (on or other) and not (isinstance(author, str) and author.strip()):
        return NC, "the PR author is not given: the reader cannot be compared with it"
    if on:
        at, _, verdict, _, by = max(on, key=lambda x: (x[0], x[1]))     # equal time: CHANGES wins
        return ("pass" if verdict == "APPROVE" else "fail"), "READ %s by %s on head %s" % (verdict, by, head[:8])
    if other:
        return "fail", "stale (head moved): the newest READ is on head %s, the head is %s" % (max(other)[3], head[:8])
    if skipped:
        return NC, "%d READ line(s) not counted (the named reader is the owner, the PR author or a repost marker, or the time is not readable)" % skipped
    if stage in (3, 4):
        return "wait", "no READ line on head %s yet" % head[:8]
    return NC, "no READ line on head %s" % head[:8]


def _same_pr(a, b):
    """The PR of the row and the PR of the facts are the same number: both given (a missing one is never the text 'None'), as text or number."""
    ok = lambda x: x not in (None, "") and not isinstance(x, bool)
    return ok(a) and ok(b) and str(a) == str(b)


def open_gates(row, facts, now=None):
    """PURE. {gates: {ci_scan, pointmap, ci, read, merge, argos}, basis: {gate: one-line reason}} for a row of stage 2 to 6 from the facts of its OPEN PR; {} for any other stage.
    Every gate is NC when its fact is missing, the facts name another PR than the row's, or the head is not a full 40 character sha."""
    now = time.time() if now is None else now
    if not isinstance(row, dict) or row.get("stage") not in STAGES or isinstance(row.get("stage"), bool):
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
    g["read"], why = _read(row, facts, head, row["stage"], now)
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
    if row.get("stage") not in STAGES or isinstance(row.get("stage"), bool):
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
