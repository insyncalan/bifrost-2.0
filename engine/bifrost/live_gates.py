"""live_gates: the gate values of a row whose PR is OPEN (stages 2 to 6), kept IN the KV row as the optional field `live_gates` = {pr, head_sha, at, gates, basis}, the same evidence pattern as gh_state (stage 7) and read_record.
open_gates / live_gates_patch are PURE; write_live_gates is the guarded write helper (dry by default; the row's stage and every other field stay as they are). Nothing here calls GitHub: the caller supplies the facts of the row's open PR.
facts = {pr, head_sha, merge_state, checks: {runs: [[name, conclusion_or_status, ts]], statuses: [[name, state, ts]]}, reads: [GitHub issue-comment objects], pr_author (optional), repo (optional)}.
A gate with no evidence is the string NC; there is never a pass without evidence."""
import copy
import re
import time

from . import gh_state_writer, read_record

NC = "not checked"
GATE_IDS = ("ci_scan", "pointmap", "ci", "read", "merge", "argos")
STAGES = (2, 3, 4, 5, 6)
MERGE_STATES = ("CLEAN", "DIRTY", "BEHIND", "BLOCKED", "UNKNOWN")
_SHA40 = re.compile(r"\A[0-9a-f]{40}\Z")
_PASS = ("success",)
_FAIL = ("failure", "cancelled", "timed_out", "action_required", "startup_failure", "error")
_WAIT = ("queued", "in_progress", "pending", "waiting", "requested")
CI_NAME, SCAN_NAME, MAP_NAME, ARGOS_NAME = "Tests passed", "Scan", "bifrost-point-map", "argos"


def _val(s):
    return "pass" if s in _PASS else "fail" if s in _FAIL else "wait" if s in _WAIT else None


def _last(items, names):
    """-> (value, why): the state of the newest entry of one of `names` in [[name, state, ts], ...]; no entry or an order that is not known = NC."""
    if not isinstance(items, (list, tuple)):
        return NC, "no check data"
    rs = [r for r in items if isinstance(r, (list, tuple)) and len(r) >= 2 and r[0] in names]
    if not rs:
        return NC, "no '%s' run or status recorded" % names[0]
    if len(rs) > 1:
        ts = [gh_state_writer._ts(r[2]) if len(r) > 2 else None for r in rs]
        if any(t is None for t in ts):
            return NC, "'%s' ran more than once and a ts is not readable: order not known" % names[0]
        rs = [rs[i] for i in sorted(range(len(rs)), key=lambda i: ts[i])]
    v = _val(rs[-1][1])
    if v is None:
        return NC, "'%s' is %s: not a state this gate reads" % (names[0], rs[-1][1])
    return v, "'%s' is %s" % (names[0], rs[-1][1])


def _read(row, facts, head, stage, now):
    """-> (value, why) of the READ gate: the newest READ line on THIS head decides; a READ only on another head = fail (stale); none = wait at stage 3/4, else NC."""
    reads = facts.get("reads")
    if not isinstance(reads, list):
        return NC, "no READ comments given"
    owner = row.get("owner")
    author = facts.get("pr_author")
    on, other, skipped = [], [], 0
    for c in reads:
        body = c.get("body") if isinstance(c, dict) else None
        p = read_record.parse_read_line(body)
        if p is None or p["pr"] != str(row.get("pr")):
            continue
        u = c.get("user")
        login = read_record.clean_name(u.get("login")) if isinstance(u, dict) else None
        by = read_record.clean_name(p["by"])
        at = read_record.at_value(c.get("created_at"))
        ok = (login is not None and by is not None and login.casefold() == by.casefold() and by.casefold() not in read_record.NOT_READERS
              and by.casefold() != (read_record.norm_name(owner) or "") and not (isinstance(author, str) and by.casefold() == (read_record.norm_name(author) or author.strip().casefold()))
              and at is not None and 0 < at <= now)
        if not ok:
            skipped += 1
            continue
        (on if p["sha8"] == head[:8] else other).append((at, p["verdict"] == "CHANGES", p["verdict"], p["sha8"], by))
    if on:
        at, _, verdict, _, by = max(on, key=lambda x: (x[0], x[1]))     # equal time: CHANGES wins
        return ("pass" if verdict == "APPROVE" else "fail"), "READ %s by %s on head %s" % (verdict, by, head[:8])
    if other:
        return "fail", "stale (head moved): the newest READ is on head %s, the head is %s" % (max(other)[3], head[:8])
    tail = " (%d READ line(s) not counted: reader is the commenter's other name, the owner or the PR author, or the time is not readable)" % skipped if skipped else ""
    if stage in (3, 4):
        return "wait", "no READ line on head %s yet%s" % (head[:8], tail)
    return NC, "no READ line on head %s%s" % (head[:8], tail)


def open_gates(row, facts, now=None):
    """PURE. {gates: {ci_scan, pointmap, ci, read, merge, argos}, basis: {gate: one-line reason}} for a row of stage 2 to 6 from the facts of its OPEN PR; {} for any other stage.
    Every gate is NC when its fact is missing, the facts name another PR than the row's, or the head is not a full 40 character sha."""
    now = time.time() if now is None else now
    if not isinstance(row, dict) or row.get("stage") not in STAGES or isinstance(row.get("stage"), bool):
        return {}

    def allnc(why):
        return dict(gates={g: NC for g in GATE_IDS}, basis={g: "not checked: " + why for g in GATE_IDS})
    if not isinstance(facts, dict):
        return allnc("no facts for the open PR")
    if row.get("pr") in (None, ""):
        return allnc("the row has no pr")
    if str(facts.get("pr")) != str(row["pr"]):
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
        g[gid], why = _last(src, names)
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
    if not isinstance(row, dict):
        return None, [read_record.NC + "the ticket has no row"]
    if not isinstance(facts, dict):
        return None, [read_record.NC + "facts are not an object"]
    if row.get("stage") not in STAGES or isinstance(row.get("stage"), bool):
        return None, [read_record.REF + "the row's stage is %r, live gates are for stages 2 to 6" % (row.get("stage"),)]
    if row.get("pr") in (None, ""):
        return None, [read_record.NC + "the row has no pr"]
    if str(facts.get("pr")) != str(row["pr"]):
        return None, [read_record.REF + "facts are for PR %s, the row's PR is %s" % (facts.get("pr"), row["pr"])]
    r = open_gates(row, facts, now)
    new = dict(pr=row["pr"], head_sha=facts.get("head_sha"), at=int(now), gates=r["gates"], basis=r["basis"])
    old = row.get("live_gates")
    if isinstance(old, dict) and {k: v for k, v in old.items() if k != "at"} == {k: v for k, v in new.items() if k != "at"}:
        return None, ["already recorded: no change"]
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
