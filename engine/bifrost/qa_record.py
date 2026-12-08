"""G11 row R4 (plan row 1889): the QA results log on the KV row, and the live `apply` function for qa_apply.drive_apply.

The KV row has no event log (kv_ledger.py), so the QA record lives IN the row, in two optional fields:
  qa        = {head sha8: [{check, head, result, run_id, finished_at[, extra_files]}, ...]}   the lines of each check, read back by kv_ledger.qa_results_of. One line a (check, run_id) on a head: the dedup key is "<check>:<head8>:<run_id>" (as qa_submit's source_id). The full `head` is kept in each line because qa.latest and qa.verdict key by the full head.
  qa_events = [{type, head8, ts, results: ["<check>:<run_id>", ...][, cause, server_run_id]}, ...]   the verdicts, newest last, the last KEEP_EVENTS kept. cause "server" marks a QA_FAILED that came from a QA server fail, server_run_id is the run_id of the newest server line of that head in the facts (that line is NOT in the ledger or in qa, only the event).
SCHEMA ROOM FOR A LATER by_eye LINE: qa[head8] is a plain list of lines whose `check` is any of qa_order.ALL_CHECKS, and the verdict is made from whatever lines are stored, so a later line with check "by_eye" (ruling 17:21, Q2 a: by-eye OK is a line in qa[head8]) is added to the same list with no schema change. Nothing here writes or reads a by_eye line specially; a by_eye line that is handed in is stored like any other check line.

qa_patch(row, ticket, order, event, now) is PURE. write_qa_record(kvl, ...) is the guarded write (dry by default; ONE write carries the results, the verdict log and the stage move, compare-and-set on the revision, as read_record.write_read_record). make_apply(...) gives the callable for drive_apply(apply=...).
Rules: the verdict is made here from the STORED lines with the engine's own qa.verdict (never from the caller's event, except a server fail, which is the one QA_FAILED the lines cannot carry: qa_apply LIMIT). A line or event on another head than the row's head never counts and is never stored. A `server` line never reaches the row (drive_apply keeps it out of the order). The move is only from engine stage 3: QA_PASSED -> 4 (T17), QA_FAILED -> 2 (T16). A rerun of the same facts changes nothing.
Every note starts "REFUSED: " (a rule says no) or "NOT CHECKED: " (an input is missing); other notes are plain "no change" text. No clock: the caller gives `now` (whole seconds).
LIMIT: whether the tower guard accepts the fields qa and qa_events and the 3 -> 2 move is NOT CHECKED here (the guard is not in this repo; tower-ref is a read-only copy)."""
import copy
from datetime import datetime

from . import kv_ledger, qa, qa_order, qa_results

NC, REF = "NOT CHECKED: ", "REFUSED: "
KEEP_EVENTS = 10
RESULTS = ("pass", "fail", "not checked")


def line_key(ln):
    """The dedup key of a stored line: <check>:<head8>:<run_id>."""
    h = ln.get("head") if isinstance(ln.get("head"), str) else ""
    return "%s:%s:%s" % (ln.get("check"), h[:8], ln.get("run_id"))


def _at(v):
    """finished_at as whole seconds when it is an ISO text (as qa_submit does for the ledger); anything else stays as given."""
    if isinstance(v, str):
        try:
            return int(datetime.fromisoformat(v).timestamp())
        except ValueError:
            return v
    return v


def _readable_at(v):
    """True when a stored finished_at is a real time: whole seconds or an ISO text (a bool, None, a garbage text, nan or inf are not)."""
    v = _at(v)
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        return False
    try:
        return float(v) not in (float("inf"), float("-inf")) and v == v
    except OverflowError:
        return False


def _unreadable_winners(bodies, need):
    """-> checks the verdict needs (`need` = qa_results.need_with_extras, the same set qa.verdict uses, so a read that extra_files requires counts) that a bad time makes unsafe to pass: the NEWEST stored line (the one qa.latest uses) has no readable finished_at (it would sort as the oldest), or an unreadable line stands LATER in the stored list than that winner, or an unreadable line is a fail (it sorts as the oldest and would be ignored by qa.latest). A bad-time line that is older in the list than a readable winner and is no fail (a replaced line) holds nothing."""
    best = {}
    for i, b in enumerate(bodies):
        c = b.get("check")
        if c not in best or qa._when(b) > qa._when(bodies[best[c]]):
            best[c] = i
    must = {"test_honesty", "scope", "ci"} | {c for c, v in need.items() if v is True}
    out = set()
    for c in must:
        if c not in best:
            continue
        for i, b in enumerate(bodies):
            if b.get("check") == c and not _readable_at(b.get("finished_at")) and (i >= best[c] or b.get("result") == "fail"):
                out.add(c)
    return sorted(out)


def unreadable_times(lines, head, need):
    """-> sorted checks with a RAW facts line of `head` whose finished_at is not readable (see _readable_at). Looks at the lines BEFORE qa_order.build_order keeps one a check, so a bad-time fail that build_order dropped is still seen. Checks looked at: test_honesty, scope, ci, every check `need` (with extra_files, as qa_results.need_with_extras) requires, and a `server` line that failed. A line of another head, a non-object and a check that is not needed are ignored."""
    ls = [x for x in lines if isinstance(x, dict) and x.get("head") == head] if isinstance(lines, list) else []
    nx = qa_results.need_with_extras(need if isinstance(need, dict) else {}, ls)
    must = {"test_honesty", "scope", "ci"} | {c for c, v in nx.items() if v is True}
    return sorted({x.get("check") for x in ls if not _readable_at(x.get("finished_at")) and (x.get("check") in must or (x.get("check") == "server" and x.get("result") == "fail"))})


def server_run_id(lines, head):
    """The run_id of the newest `server` line of `head` in the facts lines (qa._when order, as qa.latest), or None. A bool or empty id is none."""
    srv = [x for x in lines if isinstance(x, dict) and x.get("check") == "server" and x.get("head") == head]
    if not srv:
        return None
    rid = max(srv, key=qa._when).get("run_id")
    return None if rid in (None, "") or isinstance(rid, bool) else rid


def _body(ln):
    b = {k: ln.get(k) for k in ("check", "head", "result", "run_id")}
    b["finished_at"] = _at(ln.get("finished_at"))
    if ln.get("extra_files"):
        b["extra_files"] = ln["extra_files"]                       # the read is then required (qa_results.need_with_extras)
    return b


def _sorted_ids(bodies):
    return sorted("%s:%s" % (b.get("check"), b.get("run_id")) for b in bodies)


def qa_patch(row, ticket, order, event, now, server_run=None):
    """PURE. (new row dict or None, [notes], info). new is None when nothing changes or a note refuses. info = {verdict, moved_to, stored, stale}.
    order = {ticket, need, lines} (qa_order.build_order); event = {type, ticket, head_sha} or None (a server fail from drive_apply). server_run = the run_id of the newest server line of the head (server_run_id()), logged as server_run_id on the QA_FAILED entry of a server fail."""
    info = {"verdict": None, "moved_to": None, "stored": 0, "stale": 0}
    if not isinstance(row, dict):
        return None, [NC + "the ticket has no row"], info
    if not (isinstance(order, dict) and isinstance(order.get("lines"), list) and all(isinstance(x, dict) for x in order["lines"]) and qa_order._need_ok(order.get("need"))):
        return None, [NC + "the order needs a need (an object that requires test_honesty, scope, ci) and a lines list of objects"], info
    if str(order.get("ticket", ticket)) != str(ticket):
        return None, [REF + "the order is for ticket %s, not %s" % (order.get("ticket"), ticket)], info
    try:
        st = kv_ledger.row_engine_stage(row, ticket)[0]
    except kv_ledger.NotChecked as e:
        return None, [str(e) if str(e).startswith(NC) else NC + str(e)], info
    g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
    head = g.get("head_sha")
    if not isinstance(head, str) or not qa.SHA.match(head):
        return None, [NC + "the row's head sha is not recorded"], info
    h8 = head[:8]
    old_qa = row.get("qa")
    if old_qa is not None and not (isinstance(old_qa, dict) and all(isinstance(v, list) and all(isinstance(x, dict) for x in v) for v in old_qa.values())):
        return None, [NC + "the row's qa field is not {head8: [result objects]}: left as it is"], info
    old_ev = row.get("qa_events")
    if old_ev is not None and not (isinstance(old_ev, list) and all(isinstance(x, dict) for x in old_ev)):
        return None, [NC + "the row's qa_events field is not a list of objects: left as it is"], info
    fresh = []
    for ln in order["lines"]:
        if ln.get("check") == "server":
            return None, [REF + "a server line never reaches the row (only its QA_FAILED event does)"], info
        if ln.get("check") not in qa_order.ALL_CHECKS:
            return None, [NC + "unknown check %r" % (ln.get("check"),)], info
        if ln.get("result") not in RESULTS or ln.get("run_id") in (None, "") or isinstance(ln.get("run_id"), bool):
            return None, [NC + "a %s line has no readable result or run id" % ln.get("check")], info
        if ln.get("head") == head:
            fresh.append(_body(ln))
        else:
            info["stale"] += 1                                     # a line of another head never counts
    ev = event if isinstance(event, dict) and event.get("type") == "QA_FAILED" else None
    if ev is not None and ev.get("head_sha") != head:
        ev = None
        info["stale"] += 1
    if not fresh and ev is None:
        if info["stale"]:
            return None, [REF + "the facts are for another head than the row's head %s: nothing written" % h8], info
        return None, [NC + "no line and no event to write"], info
    mine = list((old_qa or {}).get(h8, []))
    have = {line_key(x) for x in mine}
    added = [b for b in fresh if line_key(b) not in have and not have.add(line_key(b))]
    stored = mine + added
    info["stored"] = len(added)
    bodies = [x for x in stored if x.get("head") == head]          # a stored line of another head never counts
    if ev is not None:
        verdict, cause = "QA_FAILED", "server"
    else:
        need_x = qa_results.need_with_extras(order["need"], bodies)
        verdict, cause = qa.verdict(need_x, qa.latest(bodies), head), None
    if verdict == "QA_PASSED":
        bad = _unreadable_winners(bodies, need_x)
        if bad:
            info["verdict"] = None
            return None, [NC + "no readable finished_at on the stored line of %s: no verdict, nothing moved" % ", ".join(bad)], info
    info["verdict"] = verdict
    ids = _sorted_ids(bodies)
    logged = (old_ev or [])
    again = verdict is not None and any(e.get("type") == verdict and e.get("head8") == h8 and e.get("results") == ids for e in logged)
    if st != 3:
        if again and not added:
            return None, ["already recorded: no change"], info
        return None, [REF + "the row is at engine stage %s, not 3: nothing moved" % st], info
    new = copy.deepcopy(row)
    if added:
        new["qa"] = dict(old_qa or {}, **{h8: stored})
    if verdict is None:
        if not added:
            return None, ["already recorded: no change"], info
        return new, [], info
    if isinstance(now, bool) or not isinstance(now, int) or now <= 0:
        return None, [NC + "the clock gave %r, not a whole number of seconds above 0: no move, nothing written" % (now,)], info      # row 2234
    to = "4" if verdict == "QA_PASSED" else "2"
    new = kv_ledger.plan_move(new, ticket, to)["new"]
    new["entered"] = now                                           # row 2234: the stage-entry time, the same `now` as the event ts, in the same write as the stage
    entry = {"type": verdict, "head8": h8, "ts": now, "results": ids}
    if cause:
        entry["cause"] = cause
        if server_run is not None:
            entry["server_run_id"] = server_run
    new["qa_events"] = (logged + [entry])[-KEEP_EVENTS:]
    info["moved_to"] = to
    return new, [], info


def write_qa_record(kvl, ticket, order, event, now, by="qa-tick", cmd="qa-tick", apply=False, server_run=None):
    """I/O: read the row and its revision, patch, and (apply only) write once through kvl.guard.write, compare-and-set on that revision. -> dict(ticket, changed, applied, rev, notes, new, refused, verdict, moved_to, stored). Dry by default."""
    got = kvl.get(ticket)
    old, rev = got if got else (None, None)
    new, notes, info = qa_patch(old, ticket, order, event, now, server_run)
    res = dict(ticket=str(ticket), changed=new is not None, applied=False, rev=None, notes=notes, new=new, refused=any(n.startswith((NC, REF)) for n in notes), **info)
    if new is not None and apply:
        why = "QA %s %s" % (info["verdict"] or "results", (new.get("gh_state") or {}).get("head_sha", "")[:8])
        res["rev"] = kvl._run(kvl.guard.write(kvl.b, str(ticket), new, by=by, cmd=cmd, mode="update", last=rev, old=old, reason=why, log_path=kvl.log_path))
        res["applied"] = True
    return res


def make_apply(kvl, now, outcomes, by="qa-tick", cmd="qa-tick", server_run_of=None):
    """-> apply(ticket, order, event) for qa_apply.drive_apply. Every call appends its result dict to `outcomes`. server_run_of(ticket) -> run_id or None (the caller reads it from the facts with server_run_id). A refusal or a missing input raises (drive_apply lists it as not checked and does not mark the key done)."""
    def apply(ticket, order, event):
        r = write_qa_record(kvl, ticket, order, event, now, by=by, cmd=cmd, apply=True, server_run=server_run_of(ticket) if server_run_of and event else None)
        outcomes.append(r)
        if r["refused"]:
            raise RuntimeError("; ".join(r["notes"]))
    return apply
