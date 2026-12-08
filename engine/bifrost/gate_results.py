"""gate_results (clark-plan #2121): the result of each Bifrost 2.0 gate, kept IN the KV row as the optional field `gate_results` = {gate_id: {result, at, basis}}, written by the engine
at each move and tick, so the tower page reads only the ledger row (no GitHub call). result is pass, fail or not_checked; a gate nobody wrote is simply absent (the page says not checked).

PURE: gate_ids, results_patch, pickup_results, tick_results. I/O: write_gate_results (read the row and its revision, patch, and with apply=True one guarded write, compare-and-set on that revision,
logged; dry by default; the row's stage and every other field stay as they are). Nothing here calls GitHub: the callers hand over the facts.
A read that errored or was partial is NEVER pass: an entry that carries `error`, `read_ok` False or a result that is not pass/fail/not_checked is stored as not_checked with the reason in basis.
LIMIT: the producers for stages 5 and 6 (donecheck, release_tag) and for read_approve_on_head / merge_clean after the Ready check are the tick's own (stage 4 comes from live_gates); donecheck and release_tag have
no producer yet (follow-up row, Romanoff ruling 06-12): the writer accepts them, nothing calls it for them."""
import copy
import math
import re
import time

from . import kv_ledger, live_gates

NC = "not checked: "
REF = "REFUSED: "
PASS, FAIL, NOT_CHECKED = "pass", "fail", "not_checked"
RESULTS = (PASS, FAIL, NOT_CHECKED)
STAGE_OF = {      # gate id -> the Bifrost 2.0 stage it sits on (16 gates: 3 + 4 + 5 + 2 + 1 + 1)
    "lint": 1, "review_stamp": 1, "no_file_clash": 1,
    "branch_exists": 2, "pr_cites_row": 2, "scan": 2, "builder_tests": 2,
    "engine": 3, "closes_guard": 3, "point_map": 3, "test_exists": 3, "release_label": 3,
    "read_approve_on_head": 4, "merge_clean": 4,
    "donecheck": 5,
    "release_tag": 6,
}
GATE_IDS = tuple(STAGE_OF)
REFRESH_S = live_gates.REFRESH_S      # an unchanged result is rewritten once its `at` is this old, so the page sees a recent time
CLARK_JOBS = {"closes_guard": "bifrost-closes-guard", "test_exists": "bifrost-test-exists", "release_label": "bifrost-release-label"}


def _entry(raw):
    """-> (result, basis) of one handed-in entry; anything doubtful is not_checked, never pass."""
    if not isinstance(raw, dict):
        return NOT_CHECKED, NC + "no entry"
    basis = str(raw.get("basis") or "")[:300]
    if raw.get("error"):
        return NOT_CHECKED, NC + "the read errored: " + str(raw["error"])[:200]
    if raw.get("read_ok") is False:
        return NOT_CHECKED, NC + "the read was partial" + (": " + basis if basis else "")
    if raw.get("result") not in RESULTS:
        return NOT_CHECKED, NC + "result %r is not pass, fail or not_checked" % (raw.get("result"),)
    return raw["result"], basis


def results_patch(row, results, now=None):
    """PURE. (new gate_results dict or None, [notes]). Notes start 'REFUSED: ' (a rule says no: no row, an unknown gate id) or 'NOT CHECKED: ' (an input is missing). None with no note = no
    change (every result unchanged and its `at` fresh). Other gates already on the row are kept."""
    now = time.time() if now is None else now
    if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
        return None, [NC + "the time now is not a finite number"]
    if not isinstance(row, dict):
        return None, [NC + "the ticket has no row"]
    if not isinstance(results, dict) or not results:
        return None, [NC + "no results given"]
    unknown = sorted(str(g) for g in results if g not in STAGE_OF)
    if unknown:
        return None, [REF + "unknown gate id(s): " + ", ".join(unknown)]
    old = row.get("gate_results")
    old = old if isinstance(old, dict) else {}
    new, changed = copy.deepcopy(old), False
    for gid in GATE_IDS:
        if gid not in results:
            continue
        result, basis = _entry(results[gid])
        was = old.get(gid) if isinstance(old.get(gid), dict) else None
        oat = was.get("at") if was else None
        fresh = isinstance(oat, (int, float)) and not isinstance(oat, bool) and 0 <= now - oat < REFRESH_S
        if was and was.get("result") == result and was.get("basis") == basis and fresh:
            continue
        new[gid] = {"result": result, "at": int(now), "basis": basis}
        changed = True
    return (new, []) if changed else (None, ["already recorded: no change"])


def write_gate_results(kvl, ticket, results, by, cmd, reason, apply=False, now=None):
    """I/O: read the row and its revision, patch, and (apply only) write through kvl.guard.write, compare-and-set on that revision, logged. A stale revision or a guard refusal writes nothing and
    comes back as refused=True with the reason in notes. -> dict(ticket, changed, applied, rev, notes, new, refused). Dry by default."""
    got = kvl.get(ticket)
    old, rev = got if got else (None, None)
    rec, notes = results_patch(old, results, now)
    refused = any(n.startswith((NC, REF)) for n in notes)
    new = dict(copy.deepcopy(old), gate_results=rec) if rec is not None else None
    res = dict(ticket=str(ticket), changed=rec is not None, applied=False, rev=None, notes=notes, new=new, refused=refused)
    if rec is not None and apply is True:
        try:
            res["rev"] = kvl._run(kvl.guard.write(kvl.b, str(ticket), new, by=by, cmd=cmd, mode="update", last=rev, old=old, reason=reason, log_path=kvl.log_path))
            res["applied"] = True
        except kv_ledger.NotChecked:
            raise
        except Exception as e:      # a stale revision or a refusal of the guard: nothing was written, the guard logged it
            res.update(changed=False, applied=False, refused=True, new=None, notes=notes + [REF + "the write was refused, nothing written: %s: %s" % (type(e).__name__, str(e)[:200])])
    return res


def _from_failing(check, gid_to_check):
    """entry_check -> {gate: entry} for the gates mapped in gid_to_check ({gate id: entry_check check name})."""
    if not isinstance(check, dict) or check.get("result") not in ("pass", "fail") or not isinstance(check.get("failing"), list):
        return {g: {"result": NOT_CHECKED, "basis": NC + "the entry check was not read"} for g in gid_to_check}
    bad = {x.get("check"): str(x.get("why") or "") for x in check["failing"] if isinstance(x, dict)}
    out = {}
    for g, c in gid_to_check.items():
        if c not in bad:
            out[g] = {"result": PASS, "basis": "entry check: %s passed" % c}
        elif bad[c].startswith(NC):
            out[g] = {"result": NOT_CHECKED, "basis": bad[c]}
        else:
            out[g] = {"result": FAIL, "basis": "entry check: " + bad[c]}
    return out


def pickup_results(check, branch_status=None, branch=None, repo=None):
    """PURE. The results a pickup move leaves: the stage 1 gates (lint, review_stamp, no_file_clash) from the entry check, and branch_exists from the Dum-E answer of the branch order
    (done or noop = pass; conflict = fail; anything else, or no order, = not_checked)."""
    out = _from_failing(check, {"lint": "lint", "review_stamp": "review_stamp", "no_file_clash": "file_clash"})
    if branch_status in ("done", "noop"):
        out["branch_exists"] = {"result": PASS, "basis": "Dum-E %s for %s%s" % (branch_status, branch or "the branch", " in %s" % repo if repo else "")}
    elif branch_status == "conflict":
        out["branch_exists"] = {"result": FAIL, "basis": "Dum-E conflict for %s: the ref exists at another sha" % (branch or "the branch")}
    else:
        out["branch_exists"] = {"result": NOT_CHECKED, "basis": NC + "the branch order was not answered done or noop (answer %r)" % (branch_status,)}
    return out


def _nc(why):
    return why if why.startswith(NC) else NC + why


def _word(v):
    return {"pass": PASS, "fail": FAIL}.get(v, NOT_CHECKED)


def tick_results(row, facts, now=None):
    """PURE. The results of the tick for a row with an OPEN PR (live_gates.open_stage not None) from the same facts as live_gates: scan, engine, point_map, closes_guard, test_exists,
    release_label (check runs), read_approve_on_head and merge_clean (live_gates read and merge; a wait is not_checked with the reason), and pr_cites_row when the facts carry pr_title and
    pr_body (the row number in the title and a `Built by:` first line in the body; else not_checked). {} when the row has no open PR stage."""
    now = time.time() if now is None else now
    og = live_gates.open_gates(row, facts, now)
    if not og:
        return {}
    g, b = og["gates"], og["basis"]
    out = {}
    for gid, lg_id in (("scan", "ci_scan"), ("engine", "ci"), ("point_map", "pointmap"), ("read_approve_on_head", "read"), ("merge_clean", "merge")):
        v = g.get(lg_id)
        out[gid] = {"result": _word(v), "basis": b.get(lg_id, "") if v in ("pass", "fail") else (_nc(b.get(lg_id, "")) if v != "wait" else "waiting: " + b.get(lg_id, ""))}
    ck = (facts or {}).get("checks") if isinstance(facts, dict) else None
    runs = ck.get("runs") if isinstance(ck, dict) else None
    for gid, name in CLARK_JOBS.items():
        if not live_gates._same_pr(row.get("pr"), (facts or {}).get("pr")) or not isinstance((facts or {}).get("head_sha"), str) or not live_gates._SHA40.match(facts["head_sha"]):
            out[gid] = {"result": NOT_CHECKED, "basis": NC + "the facts are not for this row's PR and a full head sha"}
            continue
        v, why = live_gates._last(runs, (name,), now)
        out[gid] = {"result": _word(v), "basis": why if v in ("pass", "fail") else _nc(why)}
    title, body = (facts or {}).get("pr_title"), (facts or {}).get("pr_body")
    if not live_gates._same_pr(row.get("pr"), (facts or {}).get("pr")):
        out["pr_cites_row"] = {"result": NOT_CHECKED, "basis": NC + "the facts are for another PR than the row's"}
    elif isinstance(title, str) and isinstance(body, str):
        row_no = str(row.get("row") or "")
        cites = bool(row_no) and re.search(r"(?i)\brow\s*%s(?!\d)|#%s(?!\d)" % (re.escape(row_no), re.escape(row_no)), title) is not None      # whole number: row 5 is not Row 50 or #51
        built = body.lstrip().lower().startswith("built by:")
        out["pr_cites_row"] = {"result": PASS if cites and built else FAIL, "basis": "title cites the row: %s; body starts 'Built by:': %s" % (cites, built)}
    else:
        out["pr_cites_row"] = {"result": NOT_CHECKED, "basis": NC + "the facts carry no PR title and body"}
    return out
