"""gh_state_writer: fills the Merged gate (KV 7) inputs (tower-ref/ledger_guard.py stage7_check) into the KV row's gh_state. The stage is NEVER touched here (the move stays KVLedger.move).
facts = {pr, merged_at, head_sha, merge_sha, checks: [[name, conclusion, ts], ...]}: caller-supplied (the collector MERGED event and the PR's check runs); nothing here calls GitHub.
Not covered: the READ APPROVE on the exact head (Keeper reads / WO READ lines) lives outside the row. A fact that is absent is a NOT CHECKED note and its key stays as it was, never guessed."""
import copy
import datetime
import math
import re

from .merge_event import DriverError

_SHA40 = re.compile(r"\A[0-9a-f]{40}\Z")
REQUIRED_CHECKS = ("Tests passed", "Scan")
BIFROST_REPO = "insyncalan/bifrost-2.0"
BIFROST_CHECK = "Bifrost CI"   # the one workflow of the bifrost repo: its success counts as the 'Tests passed' input ONLY; 'Scan' stays required
FACT_KEYS = ("merged_at", "head_sha", "merge_sha", "checks")


NON_PR_KEYS = ("issue_state", "tag")   # about the issue / release, not the PR; every other gh_state key (pr, pr_state, merged_at, head_sha, merge_sha, checks, unknown) is dropped when the PR changes


def _ts(x):
    """epoch seconds from a number or an ISO text; None when not readable (never guessed)."""
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x) if math.isfinite(x) else None      # nan / inf order nothing: not readable
    if isinstance(x, str) and x.strip():
        try:
            f = float(x)
            return f if math.isfinite(f) else None
        except ValueError:
            pass
        try:
            d = datetime.datetime.fromisoformat(x.strip().replace("Z", "+00:00"))
            return (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).timestamp()
        except ValueError:
            return None
    return None


def _ordered_checks(ck):
    """-> (runs ordered by ts ascending, stable; None, why). The gate takes the LAST 'Tests passed' run, so the order must be chronological. A repeated name with an unreadable ts = not usable."""
    if not (isinstance(ck, (list, tuple)) and ck and all(isinstance(r, (list, tuple)) and len(r) >= 2 for r in ck)):
        return None, "a list of [name, conclusion, ts] is needed"
    rs = [list(r) for r in ck]
    ts = [_ts(r[2]) if len(r) > 2 else None for r in rs]
    names = [r[0] for r in rs]
    for i, t in enumerate(ts):
        if t is None and names.count(names[i]) > 1:
            return None, "run %r has no readable ts, order not known" % (names[i],)
    order = sorted(range(len(rs)), key=lambda i: float("-inf") if ts[i] is None else ts[i])
    return [rs[i] for i in order], ""


def _present(x):
    return x not in (None, "", [], {})


def _bifrost_runs(runs):
    """(runs for the row, why, scan note) for a bifrost PR. The runs named 'Bifrost CI' are recorded under the name 'Tests passed'; the LAST one must be a success, else (None, why, None) = NOT CHECKED. 'Scan' runs are kept as given; no Scan run gives a note (the checks are still recorded, the gate will list Scan)."""
    bci = [r for r in runs if r[0] == BIFROST_CHECK]
    if not bci:
        return None, "no '%s' run, the bifrost repo's one check" % BIFROST_CHECK, None
    if bci[-1][1] != "success":
        return None, "'%s' is %s, not success" % (BIFROST_CHECK, bci[-1][1]), None
    out = [["Tests passed"] + list(r[1:]) if r[0] == BIFROST_CHECK else r for r in runs if r[0] in (BIFROST_CHECK, "Scan")]
    note = None if any(r[0] == "Scan" for r in out) else "no 'Scan' run for the bifrost PR (the Merged gate (KV 7) needs it)"
    return out, "", note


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
    old = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    same = _present(old.get("pr")) and str(old["pr"]) == str(rpr)
    if same:
        g = copy.deepcopy(old)
        left = "left as it is"
    elif not _present(old.get("pr")) and _present(old.get("head_sha")) and str(old["head_sha"]) == str(facts.get("head_sha")):
        # row 2250: a gh_state with NO pr but the SAME head as the facts (head_sha, repo, checks recorded for that head) keeps its keys; it is not an earlier PR's
        g = copy.deepcopy(old)
        left = "left as it is"
    else:
        # an earlier PR's gh_state (or one with no pr): only the keys that are not about a PR survive; every PR key starts absent
        g = {k: copy.deepcopy(v) for k, v in old.items() if k in NON_PR_KEYS}
        left = "not recorded for PR %s" % rpr
    notes = []
    if same and _present(facts.get("head_sha")) and _present(g.get("head_sha")) and str(facts["head_sha"]) != str(g["head_sha"]):
        # the SAME PR with a NEW head: what was recorded for the old head (checks, merge sha, merge time and state) is not about this head: drop it, the facts must bring it again
        for k in ("checks", "merge_sha", "merged_at", "pr_state"):
            g.pop(k, None)
        left = "not recorded for the new head %s" % str(facts["head_sha"])[:8]
    g["pr"] = rpr
    if _present(facts.get("merged_at")):
        g["merged_at"] = facts["merged_at"]
        g["pr_state"] = "merged"
    else:
        notes.append("merged_at not given: pr_state and merged_at %s" % left)
    for k in ("head_sha", "merge_sha"):
        v = facts.get(k)
        if isinstance(v, str) and _SHA40.match(v):
            g[k] = v
        elif _present(v):
            notes.append("%s is not 40 lowercase hex characters: left as it is" % k)
        else:
            notes.append("%s not given: %s" % (k, left))
    bf = facts.get("repo") == BIFROST_REPO      # optional per-ticket field; absent or any other value = the clark default (both required)
    if bf:
        g["repo"] = BIFROST_REPO
    else:
        g.pop("repo", None)
    runs, why = _ordered_checks(facts.get("checks"))
    if runs is not None and bf:
        runs, why, scan_note = _bifrost_runs(runs)
        if scan_note:
            notes.append(scan_note + ": checks recorded partially (Bifrost CI as Tests passed only)")
    elif runs is not None:
        absent = [n for n in REQUIRED_CHECKS if not any(r[0] == n for r in runs)]
        if absent:
            runs, why = None, "no %s run, the Merged gate (KV 7) needs Tests passed and Scan" % " or ".join("'%s'" % n for n in absent)
    if runs is not None:
        g["checks"] = {"runs": runs, "source": BIFROST_CHECK, "repo": BIFROST_REPO} if bf else {"runs": runs}
    else:
        notes.append("checks not given or not usable (%s): %s" % (why, left))
    return g, notes


def plan(row, facts):
    """PURE. dict(changed, new (the row to write, or None), notes, refused (nothing may be written: no row / pr mismatch)). The row's other fields and its stage are copied as they are."""
    g, notes = gh_state_patch(row, facts)
    if g is None:
        return dict(changed=False, new=None, notes=notes, refused=True)
    if g == (row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}):
        return dict(changed=False, new=None, notes=notes, refused=False)
    return dict(changed=True, new=dict(row, gh_state=g), notes=notes, refused=False)


NOPLAN = ("not-planned", "not_planned", "duplicate", "superseded", "shipped")      # mirror of tower-ref/ledger_guard.py NOPLAN


def missing_for_stage7(row):
    """PURE. The gate inputs that live IN the row and are missing, as the gate's own messages (tower-ref/ledger_guard.py stage7_check): pr, merged, head sha, Tests passed, merge sha.
    The READ APPROVE on the head (Keeper reads) is outside the row and is not listed here."""
    old = row if isinstance(row, dict) else {}
    g = dict(old.get("gh_state") or {})
    pr = old.get("pr") or g.get("pr")
    if not pr:
        disp = old.get("disposition")
        if isinstance(disp, dict) and disp.get("kind") in NOPLAN and isinstance(disp.get("reason"), str) and disp["reason"].strip():
            return []
        return ["no PR on the row and no disposition (not-planned|duplicate|superseded|shipped with a stated reason): a row with no PR cannot be 'merged'"]
    miss = []
    if g.get("pr") and str(g["pr"]) != str(pr):
        miss.append("row pr %s differs from gh_state.pr %s: PR not checked" % (pr, g["pr"]))
    elif (g.get("pr_state") or "").split(" ")[0] != "merged" or not g.get("merged_at"):
        miss.append("PR %s is not merged (gh_state.pr_state %r)" % (pr, g.get("pr_state")))
    ck = g.get("checks")
    if not g.get("head_sha"):
        miss.append("PR %s head sha not recorded" % pr)
    bf = BIFROST_REPO in (g.get("repo"), (ck or {}).get("repo") if isinstance(ck, dict) else None)
    names = ("Tests passed", BIFROST_CHECK) if bf else ("Tests passed",)
    runs = [r for r in ((ck or {}).get("runs") or []) if isinstance(r, (list, tuple)) and r and r[0] in names]
    if not isinstance(ck, dict):
        miss.append("Tests on PR %s: not checked (no check data on the row)" % pr)
    elif not runs:
        miss.append("Tests on PR %s: no 'Tests passed' run recorded (not checked)" % pr)
    elif runs[-1][1] != "success":
        miss.append("Tests on PR %s is %s, not success" % (pr, runs[-1][1]))
    if bf and isinstance(ck, dict):
        scan = [r for r in (ck.get("runs") or []) if isinstance(r, (list, tuple)) and r and r[0] == "Scan"]
        if not scan:
            miss.append("Scan on PR %s: no 'Scan' run recorded (not checked)" % pr)
        elif scan[-1][1] != "success":
            miss.append("Scan on PR %s is %s, not success" % (pr, scan[-1][1]))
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
