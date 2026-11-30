"""gh_state_writer: fills the stage 7 gate inputs (tower-ref/ledger_guard.py stage7_check) into the KV row's gh_state. The stage is NEVER touched here (the move stays KVLedger.move).
facts = {pr, merged_at, head_sha, merge_sha, checks: [[name, conclusion, ts], ...]}: caller-supplied (the collector MERGED event and the PR's check runs); nothing here calls GitHub.
Not covered: the READ APPROVE on the exact head (Keeper reads / WO READ lines) lives outside the row. A fact that is absent is a NOT CHECKED note and its key stays as it was, never guessed."""
import copy
import re

from .merge_event import DriverError

_SHA40 = re.compile(r"\A[0-9a-f]{40}\Z")
REQUIRED_CHECKS = ("Tests passed", "Scan")
FACT_KEYS = ("merged_at", "head_sha", "merge_sha", "checks")


def _present(x):
    return x not in (None, "", [], {})


def gh_state_patch(row, facts):
    """PURE. (new gh_state dict merged over the row's own, [NOT CHECKED notes]); (None, notes) when nothing may be written (no row, row has no pr, or facts.pr is not the row's pr)."""
    if not isinstance(row, dict):
        return None, ["the ticket has no row"]
    if not isinstance(facts, dict):
        return None, ["facts are not an object"]
    rpr = row.get("pr")
    if not _present(rpr):
        return None, ["the row has no pr"]
    if str(facts.get("pr")) != str(rpr):
        return None, ["PR %s does not name this row" % facts.get("pr")]
    g = copy.deepcopy(row.get("gh_state")) if isinstance(row.get("gh_state"), dict) else {}
    notes = []
    g["pr"] = rpr
    if _present(facts.get("merged_at")):
        g["merged_at"] = facts["merged_at"]
        g["pr_state"] = "merged"
    else:
        notes.append("merged_at not given: pr_state and merged_at left as they are")
    for k in ("head_sha", "merge_sha"):
        v = facts.get(k)
        if isinstance(v, str) and _SHA40.match(v):
            g[k] = v
        elif _present(v):
            notes.append("%s is not 40 lowercase hex characters: left as it is" % k)
        else:
            notes.append("%s not given: left as it is" % k)
    ck = facts.get("checks")
    if isinstance(ck, (list, tuple)) and ck and all(isinstance(r, (list, tuple)) and len(r) >= 2 for r in ck):
        absent = [n for n in REQUIRED_CHECKS if not any(r[0] == n for r in ck)]
        if absent:
            notes.append("checks has no %s run (the stage 7 gate needs Tests passed and Scan): left as it is" % " or ".join("'%s'" % n for n in absent))
        else:
            g["checks"] = {"runs": [list(r) for r in ck]}
    else:
        notes.append("checks not given (a list of [name, conclusion, ts]): left as it is")
    return g, notes


def plan(row, facts):
    """PURE. dict(changed, new (the row to write, or None), notes, refused (nothing may be written: no row / pr mismatch)). The row's other fields and its stage are copied as they are."""
    g, notes = gh_state_patch(row, facts)
    if g is None:
        return dict(changed=False, new=None, notes=notes, refused=True)
    if g == (row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}):
        return dict(changed=False, new=None, notes=notes, refused=False)
    return dict(changed=True, new=dict(row, gh_state=g), notes=notes, refused=False)


def missing_for_stage7(row):
    """PURE. The gate inputs that live IN the row and are missing, as the gate's own messages (tower-ref/ledger_guard.py stage7_check): pr, merged, head sha, Tests passed, merge sha.
    The READ APPROVE on the head (Keeper reads) is outside the row and is not listed here."""
    old = row if isinstance(row, dict) else {}
    g = dict(old.get("gh_state") or {})
    pr = old.get("pr") or g.get("pr")
    if not pr:
        return ["no PR on the row and no disposition (not-planned|duplicate|superseded with a stated reason): a row with no PR cannot be 'merged'"]
    miss = []
    if g.get("pr") and str(g["pr"]) != str(pr):
        miss.append("row pr %s differs from gh_state.pr %s: PR not checked" % (pr, g["pr"]))
    elif (g.get("pr_state") or "").split(" ")[0] != "merged" or not g.get("merged_at"):
        miss.append("PR %s is not merged (gh_state.pr_state %r)" % (pr, g.get("pr_state")))
    ck = g.get("checks")
    if not g.get("head_sha"):
        miss.append("PR %s head sha not recorded" % pr)
    runs = [r for r in ((ck or {}).get("runs") or []) if isinstance(r, (list, tuple)) and r and r[0] == "Tests passed"]
    if not isinstance(ck, dict):
        miss.append("Tests on PR %s: not checked (no check data on the row)" % pr)
    elif not runs:
        miss.append("Tests on PR %s: no 'Tests passed' run recorded (not checked)" % pr)
    elif runs[-1][1] != "success":
        miss.append("Tests on PR %s is %s, not success" % (pr, runs[-1][1]))
    if not g.get("merge_sha"):
        miss.append("merge commit sha of PR %s not recorded" % pr)
    return miss


def write_gh_state(kvl, ticket, facts, by, cmd, reason, apply=False):
    """I/O: read the row and its revision, plan, and (apply only) write through kvl.guard.write, compare-and-set on that revision, logged. -> dict(ticket, changed, applied, rev, notes). Dry by default."""
    live = apply is True      # only exactly True writes ("true", 1, "yes" are shadow, as in merge_event)
    if live and not callable(getattr(getattr(kvl, "guard", None), "write", None)):
        raise DriverError("apply needs a writer (kvl.guard.write)")
    got = kvl.get(ticket)
    old, rev = got if got else (None, None)
    p = plan(old, facts)
    res = dict(ticket=str(ticket), changed=p["changed"], applied=False, rev=None, notes=p["notes"], new=p["new"], refused=p["refused"])
    if p["changed"] and live:
        res["rev"] = kvl._run(kvl.guard.write(kvl.b, str(ticket), p["new"], by=by, cmd=cmd, mode="update", last=rev, old=old, reason=reason, log_path=kvl.log_path))
        res["applied"] = True
    return res
