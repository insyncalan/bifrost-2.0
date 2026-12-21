"""P0 / C15 (row 1824): the merge-event writer. A merge on GitHub reaches the ledger (stage 5) and, through ledger.submit's own board_queue call, the board, in one step. SHADOW first:
unless live is exactly True nothing is written ("true", 1, "yes" are shadow); live with no writer raises DriverError; a fact that was not gathered (None) or a write that raises is NOT CHECKED, listed, never a pass, and the rest go on.
Pure: no clock, no GitHub, no Dum-E client; the caller gathers facts and hands in the writer. Nothing here is wired to a live caller.

events: [{pr, sha, merged_by, ts, outside_pipeline, title|None}] (the shape collector.py:113-116 reads from the payload); facts_of(event) -> {"ticket", "approvals": {...}} or None (not gathered).
The ticket is the ticket FIELD of the facts; a hand merge with no field reads it from the squash title "Row N: ..." (ruling 15:46); the branch name is never read.
done: {(ticket, sha)} already written. The write item is the ledger envelope (source "github", source_id "pr:N:merged:<sha>", the collector's id, so a queued and a hand path of one PR are one event).
-> {"shadow", "writes", "events": [envelope], "checked": [(ticket, sha)], "skipped": [{ticket, why}], "not_checked": [{ticket, why}], "hand_not_checked": n}"""
import datetime
import json
import re
from pathlib import Path

from . import back_move

SWEEP = Path(__file__).resolve().parent.parent / "rules" / "sweep.json"
APPROVAL_PARTS = ("pr", "sha", "lint_hash", "review_hash", "tests", "read_approve_head", "scan", "point_map", "argos", "done_check")
NOT_CHECKED = "not checked"
_ROW = re.compile(r"\ARow ([0-9]+)\b")
ALERT_STAGES = ("2", "4", "4R")
EXTERNAL = "MERGED_EXTERNAL"
FALLBACK = "MERGED"


class DriverError(RuntimeError):
    pass


def _text(x):
    return isinstance(x, str) and bool(x.strip())


def _int(x):
    return isinstance(x, int) and not isinstance(x, bool)


PR_MAX = 99999999


def _pr(x):
    """Row 2082: a PR number is an int from 1 to 99999999 (not a bool); -1, 0, 10**400 and 100000000 are not."""
    return _int(x) and 1 <= x <= PR_MAX


def approvals_of(facts):
    """AP8: every part, as read; a part not read is the text 'not checked', never a pass and never left out."""
    got = facts.get("approvals") if isinstance(facts, dict) else None
    got = got if isinstance(got, dict) else {}
    return {p: got[p] if got.get(p) not in (None, "") else NOT_CHECKED for p in APPROVAL_PARTS}


def ticket_of(ev, facts):
    """AP3: the ticket field; for a hand merge only, the squash title 'Row N: ...'. None = not checked."""
    t = facts.get("ticket") if isinstance(facts, dict) else None
    if _text(t):
        return t.strip()
    m = _ROW.match(ev.get("title") or "") if ev.get("outside_pipeline") is True and isinstance(ev.get("title"), str) else None
    return m.group(1) if m else None


def build_envelope(ev, facts, ticket, etype="MERGED"):
    hand = ev.get("outside_pipeline") is True
    body = {"type": etype, "result": "pass", "head": None, "evidence": {"pr": ev["pr"], "sha": ev["sha"]}, "pr": ev["pr"], "sha": ev["sha"], "approvals": approvals_of(facts)}
    if hand:
        body["hand_merge"] = True
    if "merge_sha" in ev:      # a collector event: the gh_state facts (bifrost #596), None = not checked
        body["gh_state_facts"] = {k: ev.get(k) for k in ("pr", "merged_at", "head_sha", "merge_sha", "checks")}
    return {"ticket": ticket, "source": "github", "source_id": "pr:%d:merged:%s" % (ev["pr"], ev["sha"]), "event": body, "actor": ev["merged_by"], "role": "GitHub", "ts": ev["ts"]}


def _ev_problem(ev):
    if not isinstance(ev, dict):
        return "the event is not an object"
    if not _int(ev.get("pr")):
        return "no pr number"
    if not _text(ev.get("sha")):
        return "no merge_commit_sha"
    if not _text(ev.get("merged_by")):
        return "no merged_by"
    if not _int(ev.get("ts")) or ev["ts"] <= 0:
        return "no merge time (whole seconds above 0)"
    return None


def _drive(items, live, write, done):
    """items: [(ev, ticket|None, why|None, envelope|None)] already built; shared by the merge, external and backfill drivers."""
    if live is True and not callable(write):
        raise DriverError("live needs a writer (write)")
    rep = {"shadow": live is not True, "writes": 0, "events": [], "checked": [], "skipped": [], "not_checked": [], "hand_not_checked": 0}
    seen = set(done)
    for ev, ticket, why, env in items:
        if why:
            rep["not_checked"].append({"ticket": ticket, "why": why})
            if isinstance(ev, dict) and ev.get("outside_pipeline") is True:
                rep["hand_not_checked"] += 1
            continue
        key = (ticket, ev["sha"])
        if key in seen or marker_recorded(seen, ticket, *env_identity(env)):
            continue                                                  # written already (by merge sha, or by the row's merge_event marker): 0 writes
        if live is True:
            try:
                out = write(env)
            except Exception as e:                                    # not added to done: the next sweep takes it again
                rep["not_checked"].append({"ticket": ticket, "why": "the event was not written: %s: %s" % (type(e).__name__, e)})
                continue
            if not (isinstance(out, dict) and out.get("applied") is False):       # a writer that says applied=False (the KV row is merged already) wrote nothing
                rep["writes"] += 1
        seen.add(key)
        rep["events"].append(env)
        rep["checked"].append(key)
    return rep


def drive_merge_events(events, facts_of, live=False, write=None, done=()):
    """AP1, AP2, AP3, AP7, AP8."""
    items = []
    for ev in events:
        bad = _ev_problem(ev)
        if bad:
            items.append((ev, None, "not checked: %s, nothing is guessed" % bad, None))
            continue
        try:
            facts = facts_of(ev)
        except Exception as e:
            facts = None
        if not isinstance(facts, dict):
            items.append((ev, None, "the facts were not gathered, the merge was not written", None))
            continue
        t = ticket_of(ev, facts)
        if t is None:
            items.append((ev, None, "no ticket field in the facts (and no 'Row N:' title on a hand merge); the branch name is never read", None))
            continue
        items.append((ev, t, None, build_envelope(ev, facts, t)))
    return _drive(items, live, write, done)


def ledger_has_merged(con, ticket):
    return con.execute("SELECT 1 FROM event_log WHERE ticket = ? AND kind IN ('MERGED', 'MERGED_EXTERNAL') LIMIT 1", (str(ticket),)).fetchone() is not None


def backfill_merged(rows, facts_of, live=False, write=None, done=()):
    """AP9: rows [{ticket, merged, has_merged, pr, sha, merged_by, ts, title}]; only a row GitHub shows as merged (merged is True) with a ticket and no MERGED in the ledger (has_merged False) gets the AP1 event. Others are untouched (listed in skipped)."""
    pick, rep_skip = [], []
    for r in rows:
        t = r.get("ticket") if isinstance(r, dict) else None
        if not isinstance(r, dict) or r.get("merged") is not True or r.get("has_merged") is not False:
            rep_skip.append({"ticket": t, "why": "not shown as merged by GitHub, or the ledger has a MERGED (or that was not read): not touched"})
            continue
        pick.append(dict(r, outside_pipeline=r.get("outside_pipeline") is True))
    rep = drive_merge_events(pick, lambda ev: facts_of(ev), live, write, done)
    rep["skipped"] += rep_skip
    return rep


# ---- MERGED_EXTERNAL: a merged PR row straight to stage 5, no body_hash (tech debt and rows merged before a ledger row exists)

def external_type(rules, stage):
    """Which event takes a ticket at `stage` to 5 from the transition table: MERGED_EXTERNAL when the table has that row, else the plain MERGED row (T26/T27) when it has one, else None (the gap)."""
    for name in (EXTERNAL, FALLBACK):
        for r in rules["rows"]:
            if r["event"] == name and r["to"] == "5" and stage in r["from"] and not r["when"] and not r["ctx"]:
                return name
    return None


def drive_external_merges(rows, facts_of, stage_of, live=False, write=None, done=(), rules=None):
    """rows: [{ticket, pr, sha, merged_by, ts}] merged PRs; stage_of(ticket) -> "none"|"0".."6"|"4R" or None (not read = not checked).
    A row already at stage 5 or 6 is a no-op (skipped, 0 writes). No body_hash is read or required. A stage the table cannot take to 5 is NOT CHECKED with the gap named (the row is a rules/transitions.json change, outside this row's scope)."""
    rules = rules if rules is not None else back_move.load_rules()
    items, skipped = [], []
    for r in rows:
        bad = _ev_problem(r)
        t = r.get("ticket") if isinstance(r, dict) else None
        if bad or not _text(t):
            items.append((r, t if _text(t) else None, "not checked: %s" % (bad or "no ticket"), None))
            continue
        try:
            st = stage_of(t)
        except Exception:
            st = None
        if st is None:
            items.append((r, t, "the stage was not read, nothing written", None))
            continue
        if st in ("5", "6"):
            skipped.append({"ticket": t, "why": "already at stage %s: no-op" % st})
            continue
        et = external_type(rules, st)
        if et is None:
            items.append((r, t, "the transition table has no %s (or MERGED) row from stage %s to 5" % (EXTERNAL, st), None))
            continue
        try:
            facts = facts_of(r)
        except Exception:
            facts = None
        env = build_envelope(dict(r, outside_pipeline=True), facts if isinstance(facts, dict) else {}, t, et)
        env["event"]["merged_external"] = True
        env["event"]["target_stage"] = "5"
        items.append((r, t, None, env))
    rep = _drive(items, live, write, done)
    rep["skipped"] += skipped
    return rep


def ledger_stage_of(con):
    def stage(ticket):
        r = con.execute("SELECT stage, sub_state FROM ticket_state WHERE ticket = ?", (str(ticket),)).fetchone()
        return "none" if r is None else "4R" if r["sub_state"] == "Rework" else str(r["stage"])
    return stage


# ---- the KV writer (no shadow: a merge is written to the KV, not to sqlite)

MERGE_STEP = "merged"      # engine 5; plan_move writes KV 7 on a numbering-1 row and refuses a numbering-2 row (row 1878: waits for the Merged gate (KV 7) piece)


def merge_allowed(rules, stage, hand, evidence=False):
    """PURE. True when the transition table has a MERGED row to 5 from engine `stage` (T26 from 4; T27 from 1, 2, 3 only for a hand merge), or, only when `evidence` is True (row 2198: the merged PR on the row's exact head), the MERGED_EXTERNAL row (T42: merged PR to 5, no body_hash; taken from engine stage 4 (Ready to Merge) ONLY since row 2373, though the table row lists more stages: a built row goes through S3 QA and S4, never straight 2 to 5)."""
    return any(r["event"] == "MERGED" and r["to"] == "5" and str(stage) in r["from"] and (not r["effect"].get("outside_pipeline") or hand) for r in rules["rows"]) or evidence is True and str(stage) == "4" and any(r["event"] == EXTERNAL and r["to"] == "5" and str(stage) in r["from"] for r in rules["rows"])


def _merged_at(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat().replace("+00:00", "Z") if _int(ts) and ts > 0 else None


def env_identity(env):
    """PURE. (pr, merged_at, sha) of a merge envelope: what kv_plan writes into the row's merge_event marker and what a marker is compared with."""
    ev = env["event"]
    f = ev.get("gh_state_facts") or {"pr": ev.get("pr"), "merged_at": _merged_at(env.get("ts"))}
    pr = f.get("pr") if _int(f.get("pr")) else ev.get("pr")
    return (pr if _int(pr) else None, f.get("merged_at") if _text(f.get("merged_at")) else None, ev.get("sha") if _text(ev.get("sha")) else None)


CARRIED_FACTS = ("pr", "merged_at", "head_sha", "merge_sha", "checks")      # row 2277: the 5 facts a hand merge carries


def carried_envelope(ticket, carried, ts):
    """PURE. Row 2277: the merge envelope of a PR merged by hand (outside the Bifrost merge tick) from the 5 facts the caller carries: pr (whole number above 0), merged_at (non-blank text), head_sha and merge_sha (40 lowercase hex), checks (a non-empty list). -> (envelope, []) with hand_merge True and the 5 facts in gh_state_facts (the shape kv_plan and kv_writer take), or (None, [names of the facts that are missing or not usable]). Writes nothing, calls nothing."""
    c = carried if isinstance(carried, dict) else {}
    bad = [k for k in CARRIED_FACTS if not _carried_ok(k, c.get(k))]
    if not _text(ticket):
        bad = ["ticket"] + bad
    if not _int(ts) or ts <= 0:
        bad = bad + ["ts"]
    if bad:
        return None, bad
    ev = {"pr": c["pr"], "sha": c["merge_sha"], "merge_sha": c["merge_sha"], "merged_at": c["merged_at"], "head_sha": c["head_sha"], "checks": c["checks"],
          "merged_by": "hand-merge", "ts": ts, "outside_pipeline": True}
    return build_envelope(ev, {}, str(ticket).strip()), []


def _carried_ok(name, v):
    if name == "pr":
        return _int(v) and 0 < v <= PR_MAX
    if name == "merged_at":
        return _text(v)
    if name in ("head_sha", "merge_sha"):
        return isinstance(v, str) and bool(_SHA40.match(v))
    return isinstance(v, list) and len(v) > 0      # checks


def marker_of(row):
    """PURE. (pr, merged_at, sha) of the row's top-level merge_event marker, or None when the row has none (or it is not an object)."""
    m = row.get("merge_event") if isinstance(row, dict) else None
    if not isinstance(m, dict):
        return None
    pr, at, sha = m.get("pr"), m.get("merged_at"), m.get("sha")
    return (pr if _int(pr) else None, at if _text(at) else None, sha if _text(sha) else None)


def same_identity(a, b):
    """PURE. Two (pr, merged_at, sha): pr and merged_at equal; the sha too when both carry one (a missing sha on either side is no mismatch)."""
    return a[0] == b[0] and a[1] == b[1] and (a[2] is None or b[2] is None or a[2] == b[2])


def marker_recorded(done, ticket, pr, merged_at, sha):
    """PURE. True when `done` holds a marker entry (ticket, pr, merged_at, sha) of kv_done with this identity (any stage of the row)."""
    return any(len(d) == 4 and d[0] == str(ticket) and same_identity(d[1:], (pr, merged_at, sha)) for d in done)


def _stale_sub_state(row, env):
    """PURE. Row 2411: True for a numbering 2 row at KV stage 5 or 6 that still holds a sub_state, whose pr is the PR of this merge event (an int on both sides)."""
    if not (isinstance(row, dict) and "sub_state" in row and row.get("stage_numbering") == 2 and row.get("stage") in (5, 6) and not isinstance(row.get("stage"), bool)):
        return False
    pr = (env.get("event") or {}).get("pr")
    return _int(pr) and _int(row.get("pr")) and row["pr"] == pr


def kv_plan(row, env, rules):
    """PURE. (the row to write or None = no-op, [notes]). Raises kv_ledger.NotChecked for a refusal: no row, stage outside the rules, a stage the table cannot take to 5, numbering 2, a pr that is not the row's."""
    from . import gh_state_writer, kv_ledger
    t = env["ticket"]
    if _stale_sub_state(row, env):      # row 2411: a stage 5 or 6 row of THIS merged PR that kept a sub_state (the engine view rejects the pair): the merge write sent again clears it, nothing else changes
        return {k: v for k, v in row.items() if k != "sub_state"}, ["cleared the stale sub_state %r of the merged row" % (row.get("sub_state"),)]
    st = kv_ledger.row_engine_stage(row, t)[0]
    if st is None:
        raise kv_ledger.NotChecked("ticket %s has no row in the KV" % t)
    if st in (5, 6):
        return None, []                                           # merged already: idempotent, same PR or not
    ev = env["event"]
    ident = env_identity(env)
    mk = marker_of(row)
    if mk is not None and same_identity(mk, ident):
        return None, ["already recorded: no change"]              # a row sent back after this very merge (the marker is never cleared): the old event is not written again
    flag = ev.get("merged_pr_evidence")
    if flag and flag is not True:
        raise kv_ledger.NotChecked("ticket %s: merged_pr_evidence %r is not True" % (t, flag))
    if flag is True:                                              # row 2198: the merged PR must be on the row's own head, both 40 lowercase hex
        eh, rh = (ev.get("gh_state_facts") or {}).get("head_sha"), (row.get("gh_state") or {}).get("head_sha") if isinstance(row.get("gh_state"), dict) else None
        if not (_text(eh) and _SHA40.match(eh)) or not (_text(rh) and _SHA40.match(rh)) or eh != rh:
            raise kv_ledger.NotChecked("ticket %s: the merged PR head %r is not the row head %r (or one is not 40 lowercase hex)" % (t, eh, rh))
    if not merge_allowed(rules, st, ev.get("hand_merge") is True, flag is True):
        raise kv_ledger.NotChecked("ticket %s: the transition table has no MERGED row from engine stage %s%s" % (t, st, " for a queued merge" if st in (1, 2, 3) else ""))
    mv = kv_ledger.plan_move(row, t, MERGE_STEP)                  # numbering 2: NotChecked, kept
    new = mv["new"]
    facts = ev.get("gh_state_facts") or {"pr": ev.get("pr"), "merged_at": _merged_at(env.get("ts")), "merge_sha": ev.get("sha")}
    gp = gh_state_writer.plan(new, facts)
    if gp["refused"]:
        raise kv_ledger.NotChecked("ticket %s: %s" % (t, "; ".join(gp["notes"])))
    out = gp["new"] if gp["changed"] else new
    return dict(out, merge_event={"pr": ident[0], "merged_at": ident[1], "sha": ident[2]}), gp["notes"]      # the marker: one top-level key, written with the move, never cleared (a rework merge replaces it)


def kv_writer(kvl, by="merge-event", cmd="merge-event", rules=None):
    """The live writer: ONE Dum-E queue request through kvl.send_stage (row 2276; the row's revision read with kvl.get, sent as if_rev; no in-process guard.write), the stage move and the gh_state facts in one row. Returns {"applied": bool, "rev", "notes"}; a refusal raises (listed by _drive, retried)."""
    rules = rules if rules is not None else back_move.load_rules()

    def write(env):
        got = kvl.get(env["ticket"])
        row, rev = got if got else (None, None)
        new, notes = kv_plan(row, env, rules)
        if new is None:
            return {"applied": False, "rev": None, "notes": notes}
        reason = "merge of PR %s (%s)%s" % (env["event"].get("pr"), env["event"].get("sha"), " on head %s" % str((env["event"].get("gh_state_facts") or {}).get("head_sha"))[:8] if env["event"].get("merged_pr_evidence") is True else "")
        from . import stage_queue
        kvl.send_stage(env["ticket"], new.get("stage"), new.get("sub_state"), stage_queue.with_sub_state_clear(row, new, stage_queue.diff_fields(row, new)), rev, cmd, reason, by=by)      # row 2276: one Dum-E request, no guard.write
        r = None
        return {"applied": True, "rev": r, "notes": notes}
    return write


def kv_done(rows):
    """PURE. Hand it back as `done`: {(ticket, merge_sha)} of the KV rows at engine 5/6 with a gh_state.merge_sha, PLUS (ticket, pr, merged_at, sha) of every row's merge_event marker at ANY stage (the marker is additive: a row sent back for rework keeps it; see marker_recorded)."""
    from . import kv_ledger
    out = set()
    for t, r in rows.items():
        mk = marker_of(r)
        if mk is not None:
            out.add((str(t),) + mk)
        try:
            st = kv_ledger.row_engine_stage(r, t)[0]
        except kv_ledger.NotChecked:
            continue
        g = r.get("gh_state") if isinstance(r, dict) else None
        if st in (5, 6) and isinstance(g, dict) and _text(g.get("merge_sha")):
            out.add((str(t), g["merge_sha"]))
    return out


def _utc_seconds(x):
    """PURE. The time text `x` (ISO, a zone required) as UTC whole seconds ending Z, or None when it is not a time."""
    try:
        d = datetime.datetime.fromisoformat(x.strip().replace("Z", "+00:00")) if _text(x) else None
    except ValueError:
        return None
    try:
        return d.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if d is not None and d.tzinfo else None
    except (ValueError, OverflowError):      # a time at the edge of the calendar that UTC cannot hold
        return None


def backfill_plan(rows):
    """PURE. {"missing": [{ticket, marker, row}], "not_checked": [text], "lines": [text]} over {ticket: row}: each row at engine 5/6 with no merge_event marker gets {pr, merged_at, sha} from its gh_state (pr, merged_at, merge_sha). Writes nothing.
    NOT CHECKED (never silent) for: a row `pr` that is present and not an int; a merge_event key whose marker is unreadable (never overwritten); a row the engine cannot read whose raw stage is in the merged range (7/8 under numbering 1 or absent, 5/6 under 2) or whose stage_numbering is present and not 1 or 2. Any other unreadable row, and a non-dict row, stay silent (not merged)."""
    from . import kv_ledger
    out = {"missing": [], "not_checked": [], "lines": []}
    for t, r in rows.items():
        try:
            st = kv_ledger.row_engine_stage(r, t)[0]
        except kv_ledger.NotChecked as e:
            if "stage_numbering" in r and kv_ledger.numbering_of(r) is None or r.get("stage") in ((5, 6) if kv_ledger.numbering_of(r) == 2 else (7, 8)) and not isinstance(r.get("stage"), bool):
                out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, e))
            continue
        mk = marker_of(r)
        if st not in (5, 6) or mk is not None and None not in mk[:2]:
            continue
        if "merge_event" in r:      # a marker without a readable pr or merged_at is never overwritten
            out["not_checked"].append("NOT CHECKED: ticket %s: merge_event marker present but unreadable" % t)
            continue
        g = r.get("gh_state") if isinstance(r.get("gh_state"), dict) else {}
        at = _utc_seconds(g.get("merged_at"))
        why = ("the row pr %r is not an int" % (r["pr"],) if "pr" in r and not _int(r["pr"]) else "gh_state has no readable pr" if not _int(g.get("pr")) else "gh_state pr is outside 1 to %d" % PR_MAX if not _pr(g["pr"]) else "the row pr %s is not the gh_state pr %s" % (r.get("pr"), g["pr"]) if _int(r.get("pr")) and r["pr"] != g["pr"]
               else "gh_state has no readable merged_at" if at is None else "gh_state has no merge_sha" if not _text(g.get("merge_sha")) else "the merge_sha is not a full 40-hex sha" if not _sha40(g.get("merge_sha")) else None)
        if why:
            out["not_checked"].append("NOT CHECKED: ticket %s: %s" % (t, why))
            continue
        mk = {"pr": g["pr"], "merged_at": at, "sha": g["merge_sha"]}
        out["missing"].append({"ticket": str(t), "marker": mk, "row": r})
        out["lines"].append("ticket %s: would write merge_event pr=%s merged_at=%s sha=%s" % (t, mk["pr"], at, mk["sha"]))
    return out


def backfill_apply(kvl, plan, by="merge-marker-backfill"):
    """Write each planned marker: ONE compare-and-set write per row (kvl.guard.write, mode update, last=rev, old=row), only the merge_event key. A row that differs from the planned row, or whose write is refused, is 'changed' and left. -> {"written", "changed", "not_checked", "lines"}; a read of the row that is NOT CHECKED is listed in not_checked, not changed."""
    from . import kv_ledger
    out = {"written": [], "changed": [], "not_checked": [], "lines": []}
    for m in plan["missing"]:
        t = m["ticket"]
        try:
            got = kvl.get(t)
            if got is None or got[0] != m["row"]:
                raise ValueError("the row changed since it was read")
            kvl._run(kvl.guard.write(kvl.b, t, dict(got[0], merge_event=m["marker"]), by=by, cmd=by, mode="update", last=got[1], old=got[0], reason="merge marker backfill of PR %s" % m["marker"]["pr"], log_path=kvl.log_path))
        except kv_ledger.NotChecked as e:
            out["not_checked"].append(t)
            out["lines"].append("NOT CHECKED: ticket %s: %s" % (t, e))
            continue
        except Exception as e:
            out["changed"].append(t)
            out["lines"].append("ticket %s: changed, not written (%s)" % (t, e))
            continue
        out["written"].append(t)
        out["lines"].append("ticket %s: merge_event written" % t)
    return out


def kv_merge_tick(kvl, col_events, shadow=False, write=None, facts_of=None, verdict_of=None, write_failed=None, failed_done=None):
    """The live tick call: collector events -> drive_collector_merges with live=True and the KV writer. shadow=True is the test hook only (nothing written). `write` replaces the default kv_writer(kvl) (tests). verdict_of (row 2062) gates each merge by its done-check verdict (merge_done_check): a fail writes the failed event to write_failed (or to an explicit `write`), never the merge; failed_done is the set of failed events already written. done = what the KV rows already carry."""
    done = kv_done(kvl.rows()) if kvl is not None else set()
    w = write if write is not None else (kv_writer(kvl) if kvl is not None else None)
    if verdict_of is not None:      # row 2062: the done-check gate; no seam = no gate (nothing live is wired)
        from . import merge_done_check
        w = merge_done_check.gated_writer(w, verdict_of, failed_done if failed_done is not None else set(), write_failed if write_failed is not None else (write if write is not None else None))
    rep = drive_collector_merges(col_events, live=shadow is not True, write=w, done=done, facts_of=facts_of)
    if kvl is not None and hasattr(kvl, "failed_lines"):
        rep["not_checked"] = [{"ticket": None, "why": x} for x in kvl.failed_lines()] + rep["not_checked"]
    return rep


# ---- stage 2: read the collector's MERGED event (collector._ev shape), then drive_merge_events

_SHA40 = re.compile(r"\A[0-9a-f]{40}\Z")
_CONCLUSION = {"pass": "success"}      # the collector keeps only pass / fail / not checked; "pass" is exactly conclusion "success"; the other words are passed on as they are, never turned into a conclusion we do not have


def _sha40(x):
    return x if isinstance(x, str) and _SHA40.match(x) else None


def _epoch(t):
    try:
        return int(datetime.datetime.fromisoformat(t).timestamp())
    except Exception:
        return None


def event_of_collector(c, checks=None):
    """A collector MERGED event -> the drive_merge_events input. A time that cannot be read gives ts None (NOT CHECKED, nothing guessed); the title is not in the collector event.
    Also carries the gh_state facts (bifrost #596): merged_at (ISO UTC from ts), head_sha (the event's head_sha, 40 hex or None), merge_sha (its evidence, 40 hex or None), checks (the list given, or None = not checked)."""
    ts = _epoch(c.get("time"))
    merged_at = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat().replace("+00:00", "Z") if ts is not None else None
    return {"pr": c.get("pr"), "sha": c.get("evidence"), "merged_by": c.get("actor"), "ts": ts, "outside_pipeline": c.get("outside_pipeline") is True, "title": None, "ticket": c.get("ticket"),
            "merged_at": merged_at, "head_sha": _sha40(c.get("head_sha")), "merge_sha": _sha40(c.get("evidence")), "checks": checks}


def checks_of_collector(col_events, head):
    """The CI_RESULT events (github) for this head -> [[name, conclusion, ts]] in time order, or None when there is none (NOT CHECKED, not an empty list)."""
    if head is None:
        return None
    rows = []
    for c in col_events:
        if isinstance(c, dict) and c.get("name") == "CI_RESULT" and c.get("source") == "github" and c.get("head_sha") == head and isinstance(c.get("check"), str):
            t = _epoch(c.get("time"))
            if t is not None:
                rows.append([c["check"], _CONCLUSION.get(c.get("result"), c.get("result")), t])
    return sorted(rows, key=lambda r: r[2]) or None


def drive_collector_merges(col_events, live=False, write=None, done=(), facts_of=None):
    """col_events: collector events; only name 'MERGED' from source 'github' is read, the rest are counted in "ignored" (CI_RESULT events are read for the checks of a merge by head sha). The ticket is the event's own ticket field (facts_of(ev) may give fuller approvals). Report of drive_merge_events plus "ignored".
    Each written envelope's event carries "gh_state_facts": {pr, merged_at, head_sha, merge_sha, checks}."""
    evs, ignored = [], 0
    col_events = list(col_events)
    for c in col_events:
        if isinstance(c, dict) and c.get("name") == "MERGED" and c.get("source") == "github":
            evs.append(event_of_collector(c, checks_of_collector(col_events, _sha40(c.get("head_sha")))))
        else:
            ignored += 1
    rep = drive_merge_events(evs, facts_of or (lambda ev: {"ticket": ev.get("ticket")}), live, write, done)
    rep["ignored"] = ignored
    return rep


# ---- AP4, AP5: a merged ticket still at stage 2 or 4 after the threshold

def load_sweep(path=None):
    return json.loads(Path(path or SWEEP).read_text(encoding="utf-8"))


def alert_stale_merges(con, now, merges, rules):
    """merges: [{ticket, sha, merge_ts, lead}]; rules: the parsed sweep.json. -> {"flags": [{ticket, reason, lead, key}], "not_checked": [{ticket, why}]}.
    A flag per ticket whose ledger stage is 2, 4 or 4R and now - merge_ts is MORE than rules["merge_alert_minutes"] minutes (exactly the threshold gives none). A missing or non-integer threshold is NOT CHECKED: no flag from a guessed default."""
    out = {"flags": [], "not_checked": []}
    mins = rules.get("merge_alert_minutes") if isinstance(rules, dict) else None
    if not _int(mins) or mins <= 0:
        out["not_checked"].append({"ticket": None, "why": "merge_alert_minutes is missing or not a whole number in sweep.json, no alert from a default"})
        return out
    stage = ledger_stage_of(con)
    for m in merges:
        t, ts = str(m.get("ticket")), m.get("merge_ts")
        if not _int(ts) or not _text(m.get("sha")):
            out["not_checked"].append({"ticket": t, "why": "no merge time or sha"})
            continue
        st = stage(t)
        if st == "none":
            out["not_checked"].append({"ticket": t, "why": "no ledger row"})
        elif st in ALERT_STAGES and now - ts > mins * 60:
            out["flags"].append({"ticket": t, "lead": m.get("lead"), "key": "merge_stale:%s:%s" % (t, m["sha"]),
                                 "reason": "merged on GitHub, still at stage %s more than %d minutes after the merge" % (st, mins)})
    return out


def send_stale_alerts(con, now, flags, sender, deadline):
    """Each flag through notifier.notify with its key (a second sweep sends nothing new). -> {ticket: status}."""
    from . import notifier
    return {f["ticket"]: notifier.notify(con, {"ticket": f["ticket"], "reason": f["reason"], "lead": f["lead"]}, now, sender, deadline=deadline, key=f["key"])["status"] for f in flags}


# ---- row 2219: the done-check after a recorded merge (T28). Never before the merge write, never able to block or undo it.

DC_DEADLINE = "T28 listed"
DC_MAX_TRIES = 48      # a NOT CHECKED merge is read again at each live run, this many times


def kv_done_check_writer(kvl):
    """-> record(ticket, payload): ONE compare-and-set write of the row's `done_check` key, nothing else of the row changes (stage, merge_event, gh_state stay). The same payload again writes nothing. A missing row or a refusal raises."""
    def record(ticket, payload):
        got = kvl.get(str(ticket))
        row, rev = got if got else (None, None)
        if not isinstance(row, dict):
            raise RuntimeError("NOT CHECKED: ticket %s has no row in the KV" % ticket)
        if row.get("done_check") == payload:
            return {"applied": False}
        kvl._run(kvl.guard.write(kvl.b, str(ticket), dict(row, done_check=payload), by="merge-done-check", cmd="merge-done-check", mode="update", last=rev, old=row,
                                 reason="done-check of the merge of PR %s" % payload.get("pr"), log_path=kvl.log_path))
        return {"applied": True}
    return record


def _dc_eval(ent, doc_of, check_of):
    """-> (status, aps, reason): status pass | fail | not_checked. Every failure to read is NOT CHECKED."""
    try:
        if ent.get("head") is None:      # row 2219: an event head that is not 40 lowercase hex is unusable, never "no head to compare" (= skip = pass)
            return "not_checked", [], "the event head sha is missing or not 40 lowercase hex"
        d = doc_of(ent["pr"])
        res = check_of(d, ent["pr"], ent["ticket"], head=ent.get("head"))
        st = res["verdict"] if res["verdict"] in ("pass", "fail", "not_checked") else "not_checked"
        return st, [list(a) for a in res.get("aps") or []], str(res.get("reason") or "")
    except Exception as e:      # noqa: BLE001
        return "not_checked", [], "%s: %s" % (type(e).__name__, " ".join(str(e).split())[:200])


def _dc_reason(ent):
    aps = "; ".join("AP%s %s %s" % (a[0] or "map", a[1], a[2]) for a in ent["aps"])
    return "DONE-CHECK PR %s row %s merged %.8s: %s" % (ent["pr"], ent["ticket"], ent["sha"], aps or ent["reason"])


def _dc_payload(ent):
    p = {"result": ent["status"], "pr": ent["pr"], "sha": ent["sha"]}
    if ent["status"] == "fail":
        from . import merge_done_check
        p["envelope"] = merge_done_check.failed_envelope({"ticket": ent["ticket"], "event": {"pr": ent["pr"], "sha": ent["sha"]}, "ts": ent.get("ts")})
        p["aps"] = ent["aps"]
    return p


def done_check_wire(merged, state, doc_of, check_of, live=False, record=None, notify=None, save=None):
    """The merge events that were just recorded (collector MERGED events) -> the done-check of each from its stored pr doc. -> {"lines": [...], "not_checked": n}.
    state {"<ticket>:<merge sha>": entry} is the dedup (row + merge sha) and the retry list; entry = {ticket, pr, sha, head, ts, status pass|fail|not_checked, aps, reason, recorded, sent, tries}. dry (live False): the lines say what would be written and sent; state, KV and sender are not touched.
    live: the entry is saved (save(state)) BEFORE the KV write, the KV write (record(ticket, payload)) comes before the send, a failed send leaves sent False and is tried again at the next run, notify(ticket, reason, key) -> status 'sent'|'duplicate' is the notifier's.
    A pass is recorded and sends nothing. NOT CHECKED (unreadable doc, mirror pending, hostile input) is listed with its reason, never recorded as a pass, never sent; it is read again at the next live run up to DC_MAX_TRIES."""
    lines, nc = [], [0]

    def say_nc(why):
        nc[0] += 1
        lines.append("NOT CHECKED: done-check %s" % why)

    def step(key, ent, new):
        if ent["status"] == "not_checked" and not new:
            if ent["tries"] >= DC_MAX_TRIES:
                return
            ent["tries"] += 1
            ent["status"], ent["aps"], ent["reason"] = _dc_eval(ent, doc_of, check_of)
        if ent["status"] == "not_checked":
            say_nc("PR %s row %s merge %.8s: %s" % (ent["pr"], ent["ticket"], ent["sha"], ent["reason"]))
            return
        if live and save is not None:
            save(state)
        if not ent["recorded"]:
            try:
                record(ent["ticket"], _dc_payload(ent))
            except Exception as e:      # noqa: BLE001
                say_nc("PR %s row %s: the row was not written (%s), tried again at the next run" % (ent["pr"], ent["ticket"], " ".join(str(e).split())[:200]))
                return
            ent["recorded"] = True
            if save is not None:
                save(state)
            lines.append("done-check %s: PR %s row %s merge %.8s recorded on the row" % (ent["status"], ent["pr"], ent["ticket"], ent["sha"]))
        if ent["status"] == "fail" and not ent["sent"]:
            try:
                st = notify(ent["ticket"], _dc_reason(ent), key)
            except Exception as e:      # noqa: BLE001
                st = "failed (%s)" % type(e).__name__
            ent["sent"] = st in ("sent", "duplicate")
            if save is not None:
                save(state)
            lines.append("DONE-CHECK to Wanda: PR %s row %s: %s" % (ent["pr"], ent["ticket"], st))
            if not ent["sent"]:
                say_nc("PR %s row %s: the send to Wanda failed, the event stays, sent again at the next run" % (ent["pr"], ent["ticket"]))

    seen = set()
    for c in merged:
        x = event_of_collector(c) if isinstance(c, dict) else {}
        ticket, pr, sha = (c.get("ticket") if isinstance(c, dict) else None), x.get("pr"), x.get("merge_sha")
        if not isinstance(ticket, str) or not ticket.strip() or not _pr(pr) or sha is None:
            say_nc("a merge event with ticket %r pr %r merge sha %r cannot be keyed" % (ticket, pr, sha))
            continue
        key = "%s:%s" % (ticket, sha)
        if key in state or key in seen:
            continue      # the dedup: row + merge sha
        seen.add(key)
        ent = {"ticket": ticket, "pr": pr, "sha": sha, "head": x.get("head_sha"), "ts": x.get("ts"), "status": "not_checked", "aps": [], "reason": "", "recorded": False, "sent": False, "tries": 1}
        ent["status"], ent["aps"], ent["reason"] = _dc_eval(ent, doc_of, check_of)
        if not live:
            if ent["status"] == "not_checked":
                say_nc("PR %s row %s merge %.8s: %s" % (pr, ticket, sha, ent["reason"]))
            elif ent["status"] == "pass":
                lines.append("DONE-CHECK dry: PR %s row %s merge %.8s would be recorded as a pass, nothing sent" % (pr, ticket, sha))
            else:
                lines.append("DONE-CHECK dry: PR %s row %s would get one MERGE_DONE_CHECK_FAILED and send: %s" % (pr, ticket, _dc_reason(ent)))
            continue
        state[key] = ent
        step(key, ent, True)
    if live:
        for key, ent in sorted(state.items()):
            if key in seen or not isinstance(ent, dict):
                continue
            if ent.get("status") == "not_checked" or not ent.get("recorded") or (ent.get("status") == "fail" and not ent.get("sent")):
                step(key, ent, False)
        if save is not None:
            save(state)
    return {"lines": lines, "not_checked": nc[0]}
