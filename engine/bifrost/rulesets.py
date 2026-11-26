"""Item 1.9: one versioned, hashed ruleset file per gate; a schema; a validator; a lookup of what voids an approval.
Standard library only (the schema is checked by this code, no jsonschema package needed)."""
import hashlib
import json
from pathlib import Path

from .common import CONFIG
from .roles import ROLES

ROOT = Path(__file__).resolve().parent.parent
RULESETS = ROOT / "rulesets"
GATES = ("LINT", "BUILDER", "CI_SCAN", "PT_MAP_CI", "READ", "MERGE_ARGOS", "DONE", "TAG")
SOURCES = ("page", "proposal")
# What only the machine's code knows, written out here so that validate() needs no node (rollout plan section 5: `counts` events known to the machine AND refused by the generator).
# A list, not a reading of core.mjs as text: a list that falls behind fails tests/test_validator_doors_25_11.py (KnownNames: each is compared with the running machine), a pattern over
# source text can go wrong silently. The other names of the machine (27 today) come from the gate files themselves, so they are read there: known_events().
HANDLED_EVENTS = frozenset("""
    ACTIVITY AMENDMENT_APPROVED ARGOS_RESULT BALANCE_COUNT BODY_EDITED BUILDER_ASSIGNED BUILDER_RELEASED BUILD_KEPT BUILD_LOG BUILD_NOT_CHECKED BUILD_STAYS BY_EYE_NOTE CHASE CHECK_GREEN
    CHECK_RED CHECK_SKIPPED CI_SCAN_GREEN CLEAR_HOLD CLEAR_WAITING_ON CLOSE CREATED CUT_ALERT CUT_DONE CUT_STARTED DEEP_DIVE DISPOSED DONE_CHECK DRIFT_DETECTED EVIDENCE_READ HEADER_EDITED HOLD HOLD_OLD
    ISSUE_OBSERVED LOOP_RESOLVED MAP_DRAFTED MERGED MERGE_FACT_IMPORTED MERGE_REFUSED MERGE_STATE MIGRATED NAMED_TEST_FLAKY NAMED_TEST_STABLE NEW_COMMIT OWNER_SET PARTS_SET PART_COUNT_CHANGED PART_FOLLOWUP_MISSING PIN PIN_EXPIRED POINT_MARKED_PROPOSAL
    PR_CLOSED_UNMERGED PR_OPENED PR_REVERTED PR_SET READY_ESCALATED READY_SIGNED READ_APPROVE READ_CHANGES RELEASE_FACT_IMPORTED RELEASE_SET REOPEN RESUME REVIEW_APPROVE REVIEW_CHANGES SCOPE_CHANGE SET_HOLD
    SET_WAITING_ON SHARD_FAILED SIZE_REASON STAGE_RETURN STALLED STUCK_ALERT STUCK_CHECK SWEEP_PAUSED SWEEP_RESUMED TAG_CHECK TAG_OBSERVED TEST_RENAMED_OR_REMOVED UNASSIGNED_ALERT UNPIN VERDICT WRONG_TAG
""".split())
SWEEP_RESUMERS = ("Head", "Human")                                          # who may sign SWEEP_RESUMED (core.mjs EVENT_SIGNERS)
LOOP_RESOLVERS = ("FDE", "Product Manager", "Head", "Human", "wanda")      # who may sign LOOP_RESOLVED (core.mjs EVENT_SIGNERS)
ENTRY_REFUSALS = ("SIGNER_NOT_HEAD", "STAMP_NOT_CURRENT", "DONE_CHECK_NAMES_OTHER_HEAD", "PARTIAL_ROW_RAISED", "READER_IS_AUTHOR", "SIZE_BAND_EXCEEDED")      # machine.mjs ENTRY_TESTS
STAGES_WITH_HOURS = ("2", "3", "4", "5", "6", "7")                          # never 0 or 1: the scheduler would read the block in place of 3.1 and 3.2 (UNASSIGNED_ALERT, BALANCE_COUNT) and silence them

# the keys of a gate file and of its blocks that something reads, or that say something (M21145 (b)); the machine's list (generate.mjs KEYS) is compared with it in tests/test_unknown_key_25_11.py
KEYS = {
  "": ["gate", "version", "kind", "stage_from", "stage_to", "approves", "recorded_as", "signed_by_roles", "voided_by", "not_voided_by", "entry_refusals", "loop", "required_checks", "required_at_merge", "size_band", "timers", "stage_hours", "stage_hours_note", "return_again_after_h", "circuit_breaker", "circuit_breaker_note", "stall_after_h", "stall_note"],
  "loop": ["stage", "counts", "same", "cap", "escalate_to", "resolved_by", "holds", "keep_until", "action", "source"],
  "voided_by": ["event", "text", "to_stage", "notify", "blocked_by", "source"],
  "not_voided_by": ["event", "text", "source"],
  "entry_refusals": ["event", "text", "blocked_by", "source"],
  "size_band": ["normal_under", "split_over"]
}


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def hash_of(body):
    return hashlib.sha256(canon(body).encode()).hexdigest()


def load_all(folder=None):
    out = {}
    for f in sorted(Path(folder or RULESETS).glob("*.json")):
        if f.name == "schema.json":
            continue
        body = json.loads(f.read_text(encoding="utf-8"))
        out[body.get("gate", f.stem)] = body
    return out


def _isstr(v):
    return isinstance(v, str) and v.strip() != ""


def _lines(rs, key):
    got = rs.get(key) if isinstance(rs, dict) else None
    return [v for v in got if isinstance(v, dict)] if isinstance(got, list) else []


def known_events(bodies):
    """Every event name the machine built on these gate files knows: the handled ones and every name of a voided_by or not_voided_by line (generate.mjs ruleset_events)."""
    return HANDLED_EVENTS | {v["event"] for rs in bodies for key in ("voided_by", "not_voided_by") for v in _lines(rs, key) if _isstr(v.get("event"))}


def validate_loop(lp, stage_from, known=HANDLED_EVENTS):
    """The `loop` block of a gate file (24-11, Anthropic loop rules: do / verify / count / cap / escalate). The cap is written on purpose: null means a queue that is
    recorded and never escalated; a whole number from 1 escalates at that many counted failures to a ROLE, never a name."""
    p = []
    if not isinstance(lp, dict):
        return ["loop must be an object"]
    if lp.get("stage") != stage_from or isinstance(lp.get("stage"), bool):
        p.append("loop.stage must equal the gate's stage_from")
    c = lp.get("counts")
    if not isinstance(c, list) or not all(_isstr(x) for x in c):
        p.append("loop.counts must be a list of event names (it may be empty)")
    else:
        p.extend(f"loop.counts names an event the machine does not know: {x}" for x in c if x not in known)
    if "same" not in lp or not (lp["same"] is None or _isstr(lp["same"])):
        p.append("loop.same must be a field name or null")
    if "cap" not in lp:
        p.append("loop.cap is required (null must be written on purpose)")
    cap = lp.get("cap")
    if cap is not None and (not isinstance(cap, int) or isinstance(cap, bool) or cap < 1):
        p.append("loop.cap must be a whole number from 1, or null")
    if cap is not None:
        if lp.get("escalate_to") not in ROLES:
            p.append("loop.escalate_to must be a role when there is a cap")
        rb = lp.get("resolved_by")
        if not isinstance(rb, list) or not rb or not all(x in LOOP_RESOLVERS for x in rb):
            p.append("loop.resolved_by must list roles that may sign LOOP_RESOLVED when there is a cap")
        if isinstance(c, list) and not c:
            p.append("loop.counts must name an event when there is a cap")
    else:
        if lp.get("escalate_to") is not None or lp.get("resolved_by") not in (None, []):
            p.append("a loop with cap null has no escalate_to and no resolved_by")
    if "holds" in lp and not isinstance(lp["holds"], bool):
        p.append("loop.holds must be true or false (false: it escalates and holds nothing)")
    k = lp.get("keep_until")
    if k is not None and (not isinstance(k, int) or isinstance(k, bool) or not isinstance(stage_from, int) or not stage_from < k <= 7 or cap is None):
        p.append("loop.keep_until must be a stage above the loop's own, for a loop with a cap")
    if not _isstr(lp.get("action")):
        p.append("loop.action is required (the sentence blocked_by shows)")
    if lp.get("source") not in SOURCES and not _isstr(lp.get("source")):
        p.append("loop.source is required")
    return p


def unknown_keys(rs):
    """A typo is never ignored in silence (the Head 25-11 14:18, M21145)."""
    p = []
    for place, known in KEYS.items():
        got = rs.get(place) if place else rs
        for i, block in enumerate(got if isinstance(got, list) else [got]):
            if isinstance(block, dict):
                at = "" if not place else f"{place}[{i}]: " if isinstance(got, list) else f"{place}: "
                p.extend(f"{at}unknown key {k!r}: no rule reads it" for k in block if k not in known)
    return p


def validate_breaker(b):
    """The `circuit_breaker` block (updated build plan item 6): null = OFF, written on purpose; or exactly n, window_h and resumed_by."""
    if b is None:
        return []
    if not isinstance(b, dict) or set(b) != {"n", "window_h", "resumed_by"}:
        return ["circuit_breaker must be null (off) or an object of exactly n, window_h and resumed_by"]
    p = [f"circuit_breaker.{k} must be a whole number from 1" for k in ("n", "window_h") if not isinstance(b[k], int) or isinstance(b[k], bool) or not 1 <= b[k] < 2 ** 53]
    if not isinstance(b["resumed_by"], list) or not b["resumed_by"] or not all(isinstance(x, str) and x in SWEEP_RESUMERS for x in b["resumed_by"]):
        p.append("circuit_breaker.resumed_by must list roles that may sign SWEEP_RESUMED (Head, Human)")
    return p


def validate(rs, among=None):
    """-> list of problems (empty = valid). `among` = the gate files of the folder it stands in ({gate: body}, load_all(folder)); without it, the shipped ones: they say which event names other files bring."""
    p = []
    if not isinstance(rs, dict):
        return ["the ruleset is not an object"]
    p.extend(unknown_keys(rs))
    if rs.get("gate") not in GATES:
        p.append(f"gate {rs.get('gate')!r} is not one of the nine gates")
    if not isinstance(rs.get("version"), int) or isinstance(rs.get("version"), bool) or rs["version"] < 1:
        p.append("version must be a whole number from 1")
    if rs.get("kind") not in ("gate", "derived"):
        p.append("kind must be 'gate' or 'derived'")
    for k in ("stage_from", "stage_to"):
        if not isinstance(rs.get(k), int) or isinstance(rs.get(k), bool) or not 0 <= rs[k] <= 7:
            p.append(f"{k} must be a stage number 0 to 7")
    if _isstr(rs.get("approves")) is False:
        p.append("approves is required")
    rec = rs.get("recorded_as")
    if not isinstance(rec, list) or not rec or not all(_isstr(x) for x in rec):
        p.append("recorded_as must be a non-empty list of evidence keys")
    sig = rs.get("signed_by_roles")
    if not isinstance(sig, list) or not all(x in ROLES for x in sig or []) or (rs.get("kind") == "gate" and not sig):
        p.append("signed_by_roles must list roles (a gate needs at least one; a derived stage may list none)")
    for k in ("required_checks", "required_at_merge"):                     # M21057: [] would open the gate with no check at all (READ.json's required_checks are the machine's required_at_merge)
        if k in rs and (not isinstance(rs[k], list) or not rs[k] or not all(_isstr(x) for x in rs[k])):
            p.append(f"{k} must be a list of check names, at least one")
    if "size_band" in rs:
        band = [rs["size_band"].get(k) for k in ("normal_under", "split_over")] if isinstance(rs["size_band"], dict) else [None]
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in band):
            p.append("size_band must have whole numbers normal_under and split_over")
        elif not 0 <= band[0] <= band[1]:
            p.append("size_band must go up from 0: normal_under, then split_over")
    if "return_again_after_h" in rs and (not isinstance(rs["return_again_after_h"], int) or isinstance(rs["return_again_after_h"], bool) or rs["return_again_after_h"] < 1):
        p.append("return_again_after_h must be whole hours from 1")
    if "circuit_breaker" in rs:
        p.extend(validate_breaker(rs["circuit_breaker"]) if rs.get("gate") == "BUILDER" else ["circuit_breaker is read in BUILDER.json only"])
    if "stall_after_h" in rs:
        sa = rs["stall_after_h"]
        if not (isinstance(sa, dict) and all(isinstance(k, str) and k in ("1", "2", "3", "4", "5") and isinstance(v, int) and not isinstance(v, bool) and v >= 1 for k, v in sa.items())):
            p.append("stall_after_h must map a stage (1 to 5) to whole hours from 1")
    if "stage_hours" in rs:
        sh = rs["stage_hours"]
        if not (isinstance(sh, dict) and all(k in STAGES_WITH_HOURS and isinstance(v, list) and len(v) == 3
                                             and all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in v) and v[0] <= v[1] <= v[2] for k, v in sh.items())):
            p.append("stage_hours must map a stage (2 to 7; 0 and 1 keep their own clocks, 3.1 and 3.2) to three whole hours that do not go down: first check, second, third")
    if "timers" in rs and not (isinstance(rs["timers"], dict) and all(isinstance(v, int) and not isinstance(v, bool) for v in rs["timers"].values())):
        p.append("timers must be an object of whole hours")
    elif "timers" in rs:
        p.extend(f"timers.{k}: no clock has that name" for k in rs["timers"] if k not in CONFIG["timers"])
        p.extend(f"timers.{k} must be whole hours from 1" for k, v in rs["timers"].items() if v < 1)      # 0: the scheduler divides by it
    if "loop" in rs:
        others = [b for b in (load_all() if among is None else among).values() if b.get("gate") != rs.get("gate")]
        p.extend(validate_loop(rs["loop"], rs.get("stage_from"), known_events([rs, *others])))
    vb = rs.get("voided_by")
    if not isinstance(vb, list) or not vb:
        p.append("voided_by must list at least one change")
    else:
        seen = set()
        for i, v in enumerate(vb):
            w = f"voided_by[{i}]"
            if not isinstance(v, dict):
                p.append(f"{w} is not an object")
                continue
            if not _isstr(v.get("event")):
                p.append(f"{w}.event is missing")
            elif v["event"] in seen:
                p.append(f"{w}.event {v['event']} is listed twice")
            else:
                seen.add(v["event"])
            if not _isstr(v.get("text")):
                p.append(f"{w}.text is missing")
            ts = v.get("to_stage")
            if not (ts == "stays" or (isinstance(ts, int) and not isinstance(ts, bool) and 0 <= ts <= 7)):
                p.append(f"{w}.to_stage must be a stage 0 to 7 or 'stays'")
            if not isinstance(v.get("notify"), list) or not all(x in ROLES for x in v["notify"]):
                p.append(f"{w}.notify must be a list of roles")
            if not _isstr(v.get("blocked_by")):
                p.append(f"{w}.blocked_by is missing")
            if v.get("source") not in SOURCES:
                p.append(f"{w}.source must be 'page' or 'proposal'")
    nv = rs.get("not_voided_by")
    if not isinstance(nv, list):
        p.append("not_voided_by must be a list (it may be empty)")
    else:
        names = {v["event"] for v in _lines(rs, "voided_by") if _isstr(v.get("event"))}
        for i, n in enumerate(nv):
            w = f"not_voided_by[{i}]"
            if not isinstance(n, dict) or not _isstr(n.get("event")) or not _isstr(n.get("text")):
                p.append(f"{w} needs event and text")
            elif n["event"] in names:
                p.append(f"{w}.event {n['event']} is also in voided_by")
            if isinstance(n, dict) and n.get("source") not in SOURCES:
                p.append(f"{w}.source must be 'page' or 'proposal'")
    er = rs.get("entry_refusals", [])
    if not isinstance(er, list):
        p.append("entry_refusals must be a list (it may be absent)")
    else:
        vnames = {v["event"] for v in _lines(rs, "voided_by") if _isstr(v.get("event"))}
        for i, n in enumerate(er):
            w = f"entry_refusals[{i}]"
            if not isinstance(n, dict) or not _isstr(n.get("event")) or not _isstr(n.get("text")) or not _isstr(n.get("blocked_by")):
                p.append(f"{w} needs event, text and blocked_by")
            elif n["event"] in vnames:
                p.append(f"{w}.event {n['event']} is also in voided_by (a refusal at the entry never approved anything, so it voids nothing)")
            elif n["event"] not in ENTRY_REFUSALS:
                p.append(f"{w}.event {n['event']}: the machine has no test for it")
    return p


def void_for(rs, event_kind):
    """The entry of voided_by that this change triggers, or None (a change not on the list never moves the ticket)."""
    for v in rs["voided_by"]:
        if v["event"] == event_kind:
            return v
    return None
