"""The engine on the database (items 1.8, 4.3): submit an envelope, write the event AND the ticket row in ONE transaction, refused events
to `rejected`, a retry of the same order is a no-op. Rebuild by replaying the events through the same engine. Standard library only.
Box 4.3 (the Human 26-11 Q61 and Q62, FINAL; the Head 13:07): the key of an order is (ticket, order_ref, op, content): 'duplicate' only for the same op with the same content;
anything else under a used order_ref is refused aloud and listed in `rejected` (submit, at the door only: a rebuild folds the log as it is)."""
import json
import re
import sqlite3
import time

from . import db, envelope
from . import common as eng
from .xengine import view


def row_for(ticket, stored):
    """The `tickets` row a stored state makes (the columns of 0001, the 1.3 columns of 0002 and the work-state columns of 0004). The stored state itself is the snapshot."""
    state = view(stored)
    parts = state["parts"] or {}
    merged_pr = {ap: str(state["merged"]["pr"]) for ap in (state["map"]["points"] if state["map"] else state["points"])} if (state["merged"] and state["pr"] and state["pr"]["state"] == "merged") else {}
    verified = {ap: state["done"]["acceptance_verified_sha"] for ap in state["points"]} if (state["done"] and state["done"].get("acceptance_verified_sha")) else {}
    flags = {"held": bool(state["held"]), "pinned": bool(state["pinned"]), "closed": state["closed"]["kind"] if state["closed"] else None,
             "stuck": state["flags"].get("stuck_level"), "label_withheld": bool(state["tag"] and state["tag"].get("verified") is not True and state["stage"] == 7), "done_void": eng.done_void(state)}
    return {"ticket": ticket, "snapshot": db.canon(stored), "stage": state["stage"], "flags": db.canon(flags),
            "state_since": state["stage_since"], "version": state.get("version_events", 0),
            "partial": 1 if parts else 0, "part_x": parts.get("x"), "part_y": parts.get("y"), "follow_up_id": parts.get("follow_up_id"),
            "points_version": state["body_hash"], "ticket_hash": state["body_hash"], "blocked_by": state["blocked_by"],
            "merged_in_pr": db.canon(merged_pr), "acceptance_verified_sha": db.canon(verified), **work_cols(state)}


WORK_COLS = ("work_state", "work_state_since", "evidence_at", "hold_by", "hold_why", "hold_release_condition", "hold_since", "waiting_on_target", "waiting_on_since", "waiting_on_set_by")


def work_cols(state):
    """1.11: the work-state columns of 0004, from the stored state. A state stored before work_state existed reads as queued, or as hold when it is held."""
    held, wait = state.get("held") or {}, state.get("waiting_on") or {}
    return {"work_state": eng.work_state_of(state), "work_state_since": state.get("work_state_since") or 0, "evidence_at": state.get("evidence_ts"),
            "hold_by": held.get("by"), "hold_why": held.get("why") or held.get("reason"), "hold_release_condition": held.get("release_condition"), "hold_since": held.get("since"),
            "waiting_on_target": wait.get("target"), "waiting_on_since": wait.get("since"), "waiting_on_set_by": wait.get("set_by")}


_FIELDS = ("ticket", "snapshot", "stage", "flags", "state_since", "version", "partial", "part_x", "part_y", "follow_up_id", "points_version", "ticket_hash", "blocked_by",
           "merged_in_pr", "acceptance_verified_sha", *WORK_COLS)
_COLS = ", ".join(_FIELDS)
_UPSERT = (f"INSERT INTO tickets ({_COLS}) VALUES ({', '.join(':' + c for c in _FIELDS)}) ON CONFLICT(ticket) DO UPDATE SET "
           + ", ".join(f"{c}=:{c}" for c in _FIELDS if c != "ticket"))

_ENGINE = None


def default_engine():
    """The engine the ledger uses when none is passed: the XState machine (the old engine.py is archived)."""
    global _ENGINE
    if _ENGINE is None:
        from .xengine import XEngine
        _ENGINE = XEngine()
    return _ENGINE


def last_seq(con, ticket):
    return con.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE ticket = ?", (ticket,)).fetchone()[0]


def load_state(con, ticket):
    r = con.execute("SELECT snapshot FROM tickets WHERE ticket = ?", (ticket,)).fetchone()
    return json.loads(r["snapshot"]) if r else None


# Finding 15 of the independent red team (26-11): a second writer got 'database is locked' and its event was recorded nowhere. The write door (submit) asks for the write lock,
# and for its COMMIT, up to BUSY_TRIES times in all (each try waits the connection's own busy timeout, 5 s as db.connect opens it), with a pause of BUSY_PAUSE * n seconds after try n.
# Bounded: after the last try the database's own error is raised as it was, nothing is written and the sender is told (the busy file cannot take a line in `rejected` either).
BUSY_TRIES, BUSY_PAUSE = 5, 0.2


def _wait(n):
    """The pause after try `n` on a busy database (a test's seam)."""
    time.sleep(BUSY_PAUSE * n)


def _is_busy(e):
    """The database is held by another writer or reader (SQLITE_BUSY, 5), not another error of it."""
    code = getattr(e, "sqlite_errorcode", None)
    return (code & 0xFF) == 5 if isinstance(code, int) and not isinstance(code, bool) else "database is locked" in str(e)


def _unlocked(do):
    """`do()`, asked again while the database is busy: BUSY_TRIES tries in all, then its own error."""
    for n in range(1, BUSY_TRIES + 1):
        try:
            return do()
        except sqlite3.OperationalError as e:
            if n >= BUSY_TRIES or not _is_busy(e):
                raise
            _wait(n)


def _commit(con):
    return _unlocked(lambda: con.execute("COMMIT"))      # a COMMIT that found the file busy leaves the transaction as it is: asked again


class Conflict(Exception):
    """The ticket has another last event than the one the caller read: nothing was written."""


# F18 (the Head 25-11 06:10, 06:17, 06:41, 07:10 and 07:17): the events that are facts although a closed row refuses them; they land when the row is opened again
LAND_AT_REOPEN = ("BODY_EDITED", "SCOPE_CHANGE", "POINTS_EDITED", "POINTS_VERSION_CHANGED", "POINT_MARKED_PROPOSAL", "NEWER_STAMP_OTHER_HASH",
                  "READ_CHANGES", "NEW_COMMIT", "CHECK_RED", "CHECK_SKIPPED", "PR_CLOSED_UNMERGED",
                  "READY_CHECK_WITHDRAWN", "TEST_RENAMED_OR_REMOVED", "MERGE_STATE", "MERGEABLE_NOT_CLEAN", "REQUIRED_CHECK_RED", "REQUIRED_CHECK_SKIPPED", "DRIFT_DETECTED",
                  "PART_COUNT_CHANGED", "PARTS_SET", "MAP_DRAFTED", "POINT_MAP_CHANGED")      # 09:17: a changed point map; 07:17 (an AMENDMENT_APPROVED does not land); 07:10: a drift (a revert, and a wrong tag, are accepted on a closed row as an alarm: they land at the Head's REOPEN, below); 06:41; a MERGE_STATE only when it is not clean
_AMENDED = "refused_amendments"                              # on the event that opens the row: the amendments refused while it was closed. Only the ledger writes it
_OPENS = "opens"                                             # on a look that opens a shipped row though it says closed (not planned, duplicate): for _refused_while_closed
_DROPS = "drops"                                             # on a PARTS_SET that drops a part between the parts (ruling g): in a replay only such a one holds the row at 5, an older one folds as it did (M20919)
_LANDS, _LATE = "lands", ("PR_REVERTED", "WRONG_TAG")      # what a closed row records as an alarm (core.mjs LATE_ON_CLOSED)
_KEPT = "kept_scan"                                          # in a fold only, on the MAP_DRAFTED of an old log (R12): it keeps the scan that came before it
_ROW_IN_TITLE = re.compile(r"Row ([0-9]+) part ")


def _title_row_wrong(t, event, before):
    """Box 2.12 Q4 (Wanda 26-11 08:05, WO-M22746; the title form PROVISIONAL, ALAN): the row a part's MERGED title names is the row it is sent to,
    numbers as numbers (Q6: 'Row 09' is row 9). The machine checks the rest of the title and does not know the row's name. At the door only (submit): a rebuild folds. -> the refusal or None."""
    parts = view(before).get("parts") if before else None
    if event.get("kind") != "MERGED" or not isinstance(parts, dict) or not isinstance(parts.get("y"), int) or parts["y"] <= 1:
        return None
    m = _ROW_IN_TITLE.match(event["title"]) if isinstance(event.get("title"), str) else None
    if m is None or (isinstance(t, str) and t.isascii() and t.isdigit() and int(t) == int(m.group(1))):
        return None
    return f"merge refused: the PR title names row {m.group(1)[:40]}, the row is {t[:40]!r}"
_CLOSED, _AFTER = "the ticket is closed (", re.compile(r" \[after event (\d+)\]$")      # the ledger notes on the refusal which event of the row it came after; what `rejected` held before that is told by its time


def _refused_while_closed(con, ticket, opener, kinds=LAND_AT_REOPEN):
    """The orders refused because the row was closed, in the close that event `opener` ends, oldest first: [(rejected id, the event it came after or None, its time, envelope)]."""
    since, ts, shut = 0, 0, None                                        # the opening before this close: its event, its time
    for e in con.execute("SELECT seq, event, ts FROM events WHERE ticket = ? AND seq < ? ORDER BY seq", (ticket, opener)):
        ev = json.loads(e["event"])
        kind, state = ev.get("kind"), ev.get("state")
        if kind == "REOPEN" or (kind == "ISSUE_OBSERVED" and state == "open" and shut == "seen") or ev.get(_OPENS) == "ledger":
            since, ts, shut = e["seq"], e["ts"], None
        elif kind == "CLOSE":
            shut = "head"
        elif kind == "ISSUE_OBSERVED" and state == "closed" and shut is None:
            shut = "seen"
    out = []
    for r in con.execute("SELECT id, ts, reason, payload FROM rejected WHERE ticket = ? AND reason LIKE ? ORDER BY id", (ticket, _CLOSED + "%")):
        m = _AFTER.search(r["reason"])
        if not (int(m.group(1)) > since if m else r["ts"] >= ts):
            continue
        env = json.loads(r["payload"])
        if isinstance(env, dict) and not envelope.problems(env) and env["event"]["kind"] in kinds and not (env["event"]["kind"] == "MERGE_STATE" and env["event"].get("state") == "clean"):
            out.append((r["id"], int(m.group(1)) if m else None, r["ts"], env))
    return out


def _amendments(con, ticket, engine, state, ts):
    """The hashes of the amendments refused because the row was closed that the open row would take now, in the order they were told (one told twice: the last time)."""
    out = []
    for _, _, _, env in _refused_while_closed(con, ticket, last_seq(con, ticket) + 1, ("AMENDMENT_APPROVED",)):
        try:
            engine.decide(state, env["signed_by"], env["event"], ts)
        except eng.Rejected:
            continue
        out.append(env["event"]["hash"])
    return list(dict.fromkeys(reversed(out)))[::-1]


def _told_while_closed(con, ticket, opener, before):
    """What came while the row was closed, in the order it was told: ("refused", id, envelope) and ("late", seq, envelope) of the events a closed row records as an alarm."""
    alarm = (view(before).get("late_alarm") or {}) if before else {}
    events = con.execute("SELECT seq, event, signed_by, order_ref, ts FROM events WHERE ticket = ? AND seq < ? ORDER BY seq", (ticket, opener)).fetchall()
    kinds = [json.loads(e["event"]).get("kind") for e in events]
    late = {}                                                       # the index of the event -> what the alarm says of it
    for x in alarm.get("events") or ([{}] if alarm else []):        # (a row may have had the same kind of event while it was open since)
        at = [n for n in range(len(events)) if n not in late and kinds[n] in _LATE]
        n = x.get("n")
        if n not in at or kinds[n] != x["kind"]:                    # older code kept no number: the newest of that kind and time; older still kept no list: the newest one
            at = [m for m in at if "kind" not in x or (kinds[m], events[m]["ts"]) == (x["kind"], x["ts"])]
            n = at[-1] if at else None
        if n is not None:
            late[n] = x
    late = [(events[n], late[n]) for n in sorted(late)]
    out = [((e["seq"], 0, 0), "late", e["seq"], {"event": json.loads(e["event"]), "signed_by": e["signed_by"], "order_ref": e["order_ref"], "of": x.get("of")}) for e, x in late]
    late = [e for e, _ in late]
    for rid, after, ts, env in _refused_while_closed(con, ticket, opener):
        if after is None:                                           # (older code noted no place: by its time)
            after = max([e["seq"] for e in late if e["ts"] <= ts], default=0)
        out.append(((after, 1, rid), "refused", rid, env))
    return [x[1:] for x in sorted(out, key=lambda x: x[0])]


def _bare(event):
    """The event without the keys that only the ledger writes."""
    return {k: v for k, v in event.items() if k not in (_LANDS, _AMENDED, _DROPS, _OPENS, _KEPT)}


_MADE = re.compile(r" \(refused, ([1-9][0-9]{0,14})(?:, (?:[2-9]|[1-9][0-9]{1,14}))?\)")      # what _free makes of an order, after the order


def _landed(con, ticket, ref, fact):
    """The fact is on record under its order, or under the order the landing made of it: exactly that form, after the order itself was taken, with the number of a refusal of this very order and event (M21058: a typed order that only reads like one is another order)."""
    mine, taken = None, False
    for e in con.execute("SELECT event, order_ref FROM events WHERE ticket = ? AND substr(order_ref, 1, ?) = ? ORDER BY seq", (ticket, len(ref), ref)).fetchall():
        m = None if e["order_ref"] == ref else _MADE.fullmatch(e["order_ref"][len(ref):])
        if e["order_ref"] == ref:
            taken = True
        elif not (m and taken):
            continue
        if not _is_fact(json.loads(e["event"]), fact):
            continue
        if not m:
            return True
        if mine is None:
            mine = {r["id"] for r in con.execute("SELECT id, payload FROM rejected WHERE ticket = ?", (ticket,)) if _holds(r["payload"], ref, fact)}
        if int(m[1]) in mine:
            return True
    return False


def _is_fact(event, fact):
    return db.canon(_bare(event)) == db.canon(fact)


def _same_order(con, ticket, env, holder):
    """Q62 (the Human 26-11, FINAL): the seq at which this very action (the same op, the same content) is on record under this order, or under the order a landing made of it (F18);
    None when the order holds another action. The keys only the ledger writes are no content."""
    fact, ref = _bare(env["event"]), env["order_ref"]
    held = json.loads(holder["event"])
    if isinstance(held, dict) and _is_fact(held, fact):
        return holder["seq"]
    if not _landed(con, ticket, ref, fact):
        return None
    for e in con.execute("SELECT seq, event, order_ref FROM events WHERE ticket = ? AND substr(order_ref, 1, ?) = ? ORDER BY seq", (ticket, len(ref), ref)).fetchall():
        ev = json.loads(e["event"])
        if _MADE.fullmatch(e["order_ref"][len(ref):]) and isinstance(ev, dict) and _is_fact(ev, fact):
            return e["seq"]
    return None


def _order_used(ticket, env, holder):
    """Q61 (the Human 26-11, FINAL; the Head 13:07): the words that refuse another action under a used order: they name the op that holds it."""
    held = json.loads(holder["event"])
    held = str(held.get("kind"))[:60] if isinstance(held, dict) else "an event that cannot be read"
    asked = str(env["event"].get("kind"))[:60]
    what = "the same op with other content" if asked == held else f"{asked} is another op"
    return (f"order {env['order_ref'][:80]!r} of row {ticket[:40]!r} is already used by {held} (event {holder['seq']}): {what}; refused, not a duplicate: "
            "nothing was written, send it under a new order").replace("\n", " ")


def _holds(payload, ref, fact):
    """The refused envelope is of this order and holds this fact."""
    try:
        env = json.loads(payload)
        return env.get("order_ref") == ref and _is_fact(env["event"], fact)
    except (ValueError, AttributeError, KeyError):
        return False


def _free(con, ticket, ref, made):
    """An order that is not on record: `ref`, else `made`, else `made` numbered."""
    n = 1
    while con.execute("SELECT 1 FROM events WHERE ticket = ? AND order_ref = ?", (ticket, ref)).fetchone():
        ref = made if n == 1 and ref != made else f"{made[:-1]}, {max(n, 2)})"
        n += 1
    return ref


def _write(con, t, by, event, ref, ts, engine, before, after):
    if event.get("kind") == "ISSUE_OBSERVED" and event.get("state") == "closed" and before and view(before)["closed"] and not view(after)["closed"]:
        event = {**event, _OPENS: "ledger"}
    if event.get("kind") == "PARTS_SET" and (view(after)["flags"].get("dropped") or view(after)["flags"].get("dropped_closed")):      # dropped_closed: Q1 = B, PROVISIONAL (Wanda 26-11 04:51, ALAN), a drop with a closed PR
        event = {**event, _DROPS: "ledger"}
    row = row_for(t, after)
    odd = sorted(k for k, v in row.items() if v is not None and not isinstance(v, (str, int, float)))      # (the machine asks for types; whatever it lets through must still fit its column)
    if odd:
        raise eng.Rejected(f"the row cannot be stored: {', '.join(odd)} is not text or a number")
    cur = con.execute(
        "INSERT INTO events (ticket, event, signed_by, order_ref, ts, rulesets, from_state, to_state) VALUES (?,?,?,?,?,?,?,?)",
        (t, db.canon(event), by, ref, int(ts), db.canon(engine.versions),
         f"S{view(before)['stage']}" if before else None, f"S{view(after)['stage']}"))
    con.execute(_UPSERT, row)
    return cur.lastrowid


def submit(con, env, engine=None, now=1, seen=None):
    """-> {"status": "accepted"|"rejected"|"duplicate", "seq"|"rejected_id", "reason"}. One transaction for the event and the row.
    'duplicate' only when this order holds the same op with the same content (Q62); another action under a used order is 'rejected', with the op that holds it, and listed (Q61).
    `seen`: the seq of the ticket's last event when the caller read it (0 = none); when that is no longer the last one, and this order is not on record, Conflict."""
    engine = engine or default_engine()
    why = envelope.problems(env)
    if why:
        return {"status": "rejected", "rejected_id": _unlocked(lambda: envelope._reject(con, env, why, now)), "reason": "; ".join(why)}
    t, by, ts = env["ticket"], env["signed_by"], env["ts"]
    _unlocked(lambda: con.execute("BEGIN IMMEDIATE"))                 # finding 15: a busy database is asked again, BUSY_TRIES tries in all
    try:
        dup = con.execute("SELECT seq, event FROM events WHERE ticket = ? AND order_ref = ?", (t, env["order_ref"])).fetchone()
        if dup:                                                       # 4.3: a retry of the same order is safe, nothing is written twice
            same = _same_order(con, t, env, dup)
            if same is not None:                                      # Q62: 'duplicate' only for the same op and the same content, as it is on record
                _commit(con)
                return {"status": "duplicate", "seq": same}
            why = _order_used(t, env, dup)                            # Q61: another action under a used order is refused aloud and listed, never a silent 'duplicate' (at the door only: a rebuild folds)
            rid = envelope._reject(con, env, [why], now)
            _commit(con)
            return {"status": "rejected", "rejected_id": rid, "reason": why}
        if seen is not None and last_seq(con, t) != seen:
            raise Conflict(f"ticket {t}: another event came in after event {seen}")
        before = load_state(con, t)
        try:
            unchecked = None
            before = current(con, t, engine)      # frozen by an older version: what was 'accepted' meanwhile is in the log, not in the row
            event = _bare(env["event"])
            if event.get("kind") == "EVIDENCE_READ" and event.get("row") != t:      # it names its row (PROVISIONAL, Wanda 26-11 03:41); the machine does not know the row's name
                raise eng.Rejected(f"EVIDENCE_READ names the row {str(event.get('row'))[:40]!r}, it is sent to {t!r}")
            if event.get("kind") == "EVIDENCE_READ":      # R9c Q2 (Jarvis 26-11 07:38): a paused row gets no read; the sweep skips it (scheduler.run_once), the door refuses it as for held and waiting
                from . import readapi
                paused = [r["ticket"] for r in readapi.sweep_paused(con)]
                if paused:
                    raise eng.Rejected(f"EVIDENCE_READ: sweep breaker paused (on {', '.join(paused)[:80]}): no sweep reads evidence until SWEEP_RESUMED")
            if before and event.get("kind") == "MERGED":
                before = _scan_order(con, t, engine, before)
                unchecked = _follow_up_p0(con, t, view(before))
            after = engine.decide(before, by, event, ts)
            if _title_row_wrong(t, event, before):                               # 2.12 Q4: after the machine, so its own words come first
                raise eng.Rejected(_title_row_wrong(t, event, before))
            if before and view(before)["closed"] and not view(after)["closed"] and view(before).get("late_alarm") and event.get("kind") == "REOPEN":      # (a look lands no alarm, ruling c) the alarms land below, in the order they were told, not inside this event
                event[_LANDS] = "ledger"
                after = engine.decide(before, by, event, ts)
            if before and view(before)["closed"] and not view(after)["closed"]:      # M20257: an amendment refused meanwhile does not land; MERGED waits until it is asked again
                asked = _amendments(con, t, engine, after, ts)
                if asked:
                    event[_AMENDED] = asked
                    after = engine.decide(before, by, event, ts)
        except eng.Rejected as r:
            rid = envelope._reject(con, env, [r.reason + (f" [after event {last_seq(con, t)}]" if r.reason.startswith(_CLOSED) else "")], now)
            _commit(con)
            return {"status": "rejected", "rejected_id": rid, "reason": r.reason}
        was, is_ = bool(before and view(before)["closed"]), bool(view(after)["closed"])
        try:
            seq = _write(con, t, by, event, env["order_ref"], ts, engine, before, after)
        except eng.Rejected as r:
            rid = envelope._reject(con, env, [r.reason], now)
            _commit(con)
            return {"status": "rejected", "rejected_id": rid, "reason": r.reason}
        for kind, place, late in _told_while_closed(con, t, seq, before if event.get("kind") == "REOPEN" else None) if was and not is_ else ():       # F18: the row is open again: what came meanwhile lands now, in the order it was told (08:21, PROVISIONAL), each as its own event (its own order: a retry is a duplicate)
            fact, ref = _bare(late["event"]), late["order_ref"]
            if kind == "late" and fact["kind"] == "PR_REVERTED" and fact.get("pr") is None and late["of"] is not None and view(after)["merged"] and str(view(after)["merged"]["pr"]) != str(late["of"]):
                fact = {**fact, "pr": late["of"]}                                 # told with no pr: about the one that was the last merged then, never a later one
            if kind == "refused" and _landed(con, t, ref, fact):                  # landed already (the order was sent more than once, or in an earlier close; also under its order with the refusal's number)
                continue
            ref = _free(con, t, f"{ref} (late, {place})" if kind == "late" else ref, f"{ref} (refused, {place})")      # another event came under this order: the fact lands all the same, once
            try:
                state = engine.decide(after, late["signed_by"], fact, ts)
                _write(con, t, late["signed_by"], fact, ref, ts, engine, after, state)
            except eng.Rejected:                                                  # refused on the open row too: it stays in `rejected`
                continue
            after = state
        _commit(con)
        return {"status": "accepted", "seq": seq, "stage": view(after)["stage"], **({"not_checked": unchecked} if unchecked else {})}      # 2.11 Q2 = B (Jarvis 26-11 09:34): a pass of (f) is never silent
    except BaseException:      # an interrupt too: never a transaction left open
        if con.in_transaction:      # (an interrupt just after the COMMIT: what is written is written, and the interrupt is what is said)
            con.execute("ROLLBACK")
        raise


def current(con, ticket, engine):
    """The row as its log makes it: what is stored, or, for a row frozen by older code, its events folded again (raises engine Rejected when they no longer fold)."""
    st = load_state(con, ticket)
    return fold_ticket(con, ticket, engine) if st is not None and st.get("status") == "error" else st


P0_LABEL = "priority:p0"


def _follow_up_p0(con, ticket, st):
    """PLAN 2.11 (build plan :73): a 'Part of' PR merges only if its follow-up ticket exists (stage 0, P0, v1.3). Jarvis 26-11 08:38 (WO-M22793): checked here, before MERGED,
    on the follow-up's stored row (the engine sees one ticket); P0 is the issue label 'priority:p0', any case, as GitHub gave it (gh.labels). At the door only: a rebuild folds
    an old merge as it was accepted. Any row whose PARTS_SET names a follow-up id is checked, x of y or 1 of 1 (Jarvis 26-11 10:57, WO-M23218).
    Jarvis 26-11 09:21 (f): a follow-up id with no stored row passes here; 'exists' is the other 2.11 condition, still owed (not checked here).
    Jarvis 26-11 09:21 (e): the words are 'REFUSED: follow-up row <F> of P0 row <N> is not P0 (label priority:p0): <rule>', F the follow-up, N the row merged."""
    parts = st.get("parts") or {}
    if not (isinstance(parts.get("y"), int) and parts["y"] >= 1 and parts.get("follow_up_id") is not None):
        return
    fid = str(parts["follow_up_id"])
    f = load_state(con, fid)
    if not f:                                       # (f) passes; Q2 = B (Jarvis 26-11 09:34): the answer marks it NOT CHECKED, never a silent pass (key and words Lang's, pinned by his 2.11 c/e test b20; PROVISIONAL: Wanda 26-11 11:11)
        return f"NOT CHECKED: follow-up row {fid} of row {ticket} is not in the ledger: its P0 (label {P0_LABEL}), stage 0 and release 1.3 are not checked".replace("\n", " ")
    f = view(f)
    gh, rel = f.get("gh") or {}, f.get("release")
    if f.get("stage") != 0:
        rule = f"a 'Part of' merge needs its follow-up at stage 0; row {fid} is at stage {f.get('stage')}"
    elif not isinstance(gh.get("labels"), list):
        rule = "a 'Part of' merge needs its follow-up labelled priority:p0; its labels were never read"
    elif not any(isinstance(x, str) and x.lower() == P0_LABEL for x in gh["labels"]):
        rule = f"a 'Part of' merge needs its follow-up labelled priority:p0; its labels are {json.dumps(gh['labels'], ensure_ascii=False)[:120]}"
    elif not (isinstance(rel, str) and (rel == "1.3" or rel.startswith("1.3."))):
        rule = f"a 'Part of' merge needs its follow-up in release 1.3; row {fid} has {'release ' + rel if isinstance(rel, str) else 'no release'}"
    else:
        return
    raise eng.Rejected(f"REFUSED: follow-up row {fid} of P0 row {ticket} is not P0 (label {P0_LABEL}): {rule}".replace("\n", " "))


def _scan_order(con, ticket, engine, before):
    """R12 (Lang B, ALAN 25-11 12:47, PROVISIONAL; ALAN 14:31 item 7 lifted only the read-before-fresh-scan point [corrected 26-11, Lang 08:11]): a row that older code stored says nothing of a scan given before its map: at a merge it is read from the log, as a rebuild reads it. -> the row with the marks."""
    st = view(before)
    if not con.execute("SELECT 1 FROM events s JOIN events m ON m.ticket = s.ticket AND m.seq > s.seq WHERE s.ticket = ? AND json_extract(s.event, '$.kind') = 'CI_SCAN_GREEN' AND json_extract(m.event, '$.kind') = 'MAP_DRAFTED' LIMIT 1", (ticket,)).fetchone():
        return before
    res, _, place = _refold(con, ticket, engine, last_seq(con, ticket))
    if place:
        raise eng.Rejected(f"merge refused: a scan came before a point map and the log of the row no longer folds (seq {place[0]}: {place[1]}): whether the scan is of this map cannot be told")
    log = view(res[0])
    marked = {k: dict(st[k], before_map=True) for k in ("ci_scan", "read") if st.get(k) and (log.get(k) or {}).get("before_map")}
    return dict(before, context=dict(st, **marked)) if marked else before


def _as_older_code(event, seq, quiet, keep):
    """An event of an old log as older code took it: the REOPEN with a revert told while the row was closed not landed (ruling b, M20417), the MAP_DRAFTED that keeps the scan given before it (R12). It says so to the machine, the log stays as it is."""
    return dict(event, **{_LANDS: "none"}) if seq in quiet else dict(event, **{_KEPT: "ledger"}) if seq in keep else event


def _apply(engine, state, e, event):
    if not isinstance(event, dict):
        raise eng.Rejected("the event is no object")
    return engine.decide(state, e["signed_by"], event, e["ts"], fold=True)      # a door check added after it was accepted does not stop it


def _fold(con, ticket, engine, upto, quiet, keep):
    """The ticket folded up to event `upto`, the reopenings in `quiet` without landing a late revert, the maps in `keep` with the scan before them: (the state, [(event row, state after it)], the late reverts that did not land, the reopenings that landed one, the maps that found none on the row (a scan before one does not count),
    the place (seq, reason) that ended it or None)."""
    st, steps, pending, missed, landed, maps = None, [], [], [], [], []
    for e in con.execute("SELECT seq, ticket, event, signed_by, ts, to_state FROM events WHERE ticket = ? AND seq <= ? ORDER BY seq", (ticket, upto)):
        ev, shut = json.loads(e["event"]), st is not None and bool(view(st).get("closed"))
        try:
            was, st = st, _apply(engine, st, e, _as_older_code(ev, e["seq"], quiet, keep))
        except eng.Rejected as r:
            return st, steps, missed, landed, maps, (e["seq"], r.reason)
        if ev.get("kind") == "MAP_DRAFTED" and not view(was)["map"] and e["seq"] not in keep:
            maps.append(e["seq"])
        if ev.get("kind") == "PR_REVERTED" and shut:
            pending.append(e["seq"])
        steps.append((e, st))
        if shut and not view(st).get("closed") and ev.get("kind") == "REOPEN":
            if e["seq"] in quiet:
                missed += pending
            elif pending and _LANDS not in ev:
                landed.append(e["seq"])
            pending = []
    return st, steps, missed, landed, maps, None


def _relax(con, ticket, engine, upto, quiet, keep):
    """What has to be taken as older code took it for the events up to `upto` to fold: the late reverts alone (ruling b), else the scans before their map (R12), and the late reverts where that is not enough. -> (quiet, keep), or None."""
    for maps in (False, True):
        q, k = set(quiet), set(keep)
        while True:
            res = _fold(con, ticket, engine, upto, q, k)
            if res[5] is None:
                return q, k
            if maps and res[4]:
                k.add(res[4][-1])                                   # the latest first: what did not fold rests on that one
            elif res[3]:
                q.add(res[3][0])                                    # the earliest first: the code that landed none is the older one (what later code did land stays landed)
            else:
                break
    return None


def _refold(con, ticket, engine, upto):
    """The ticket folded up to event `upto`, on today's rules as far as it folds so: (_fold's result, (quiet, keep), None), or (None, None, the place (seq, reason)) when it does not fold with _relax either."""
    quiet = keep = ()
    while True:
        res = _fold(con, ticket, engine, upto, quiet, keep)
        if res[5] is None:
            return res, (quiet, keep), None
        more = _relax(con, ticket, engine, res[5][0], quiet, keep)
        if more is None:
            return None, None, res[5]
        quiet, keep = more


def fold_ticket(con, ticket, engine):
    """One ticket folded again from its own events. Raises engine Rejected with the place when its log no longer folds."""
    res, _, place = _refold(con, ticket, engine, last_seq(con, ticket))
    if place:
        raise eng.Rejected(_frozen(*place))
    return res[0]


def _frozen(seq, reason):
    return f"the row is frozen and its log no longer folds (seq {seq}): {reason}"


def _stopped(row, ticket, since, seq, reason, engine):
    """R2 (ALAN 25-11 12:47, FINAL): the row of a ticket whose log does not fold: the stored one, no column but the snapshot changed, frozen with its place. With none stored (READING): a row with no evidence, which is listed and takes nothing."""
    stored, mark = json.loads(row["snapshot"]) if row else None, {"what": "frozen", "seq": seq, "reason": reason, "text": _frozen(seq, reason)}
    if not (isinstance(stored, dict) and stored):
        ctx = dict(engine.blank, stage_since=since, blocked_by=mark["text"], rule_changed=[mark])
        return row_for(ticket, {"status": "error", "error": {"message": mark["text"]}, "context": ctx})
    ctx = view(stored)
    ctx = dict(ctx, rule_changed=[x for x in ctx.get("rule_changed") or [] if x.get("what") != "frozen"] + [mark])
    return dict(row, snapshot=db.canon(dict({} if view(stored) is stored else stored, status="error", error={"message": mark["text"]}, context=ctx)))


def rule_changed_list(old, new, stage):
    """X4 (b), the Head 25-11 03:53: what today's rules gave differently in a replay, for the row to show as 'rule changed since'. `stage`: the last event whose recorded stage differs (from the log itself);
    the owner of an open escalation is compared with the row as it was before (`old`), and what that row already listed is kept."""
    out = [x for x in (old or {}).get("rule_changed") or [] if x.get("what") != "stage"]
    if stage:
        out.insert(0, stage)
    for k, lp in ((old or {}).get("loops") or {}).items():
        a, b = (lp.get("escalated") or {}).get("to"), (((new.get("loops") or {}).get(k) or {}).get("escalated") or {}).get("to")
        if a and b and a != b:
            out = [x for x in out if x["what"] != f"escalation at stage {k}"] + [{"what": f"escalation at stage {k}", "was": a, "now": b, "text": f"rule changed since: the escalation at stage {k} was for {a}, today's rules say {b}"}]
    return out


def rebuild(con, engine=None):
    """Drop `tickets`, make it again from its own saved definition, replay every accepted event in seq order through the engine. All in one transaction. -> (the rows before, the rows after), in ticket order.
    A ticket whose log does not fold is stopped alone (R2, ALAN 25-11 12:47, FINAL): its stored row is kept, frozen with its place (common.frozen_at says it of a row)."""
    engine = engine or default_engine()
    con.execute("BEGIN IMMEDIATE")
    try:
        ddl = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='tickets'").fetchone()[0]
        extra = [r[0] for r in con.execute("SELECT sql FROM sqlite_master WHERE tbl_name='tickets' AND type IN ('trigger','index') AND sql IS NOT NULL ORDER BY rowid")]
        live = [dict(r) for r in con.execute("SELECT * FROM tickets ORDER BY ticket")]
        was = {r["ticket"]: s for r in live for s in [json.loads(r["snapshot"])] if isinstance(s, dict)}
        states, moved, unread, late, stopped, since = {}, {}, {}, {}, {}, {}

        def note(e, state):
            now = view(state)["stage"]
            if e["to_state"] and e["to_state"] != f"S{now}" and e["to_state"][:1] == "S" and e["to_state"][1:].isdigit():
                moved[e["ticket"]] = {"what": "stage", "seq": e["seq"], "was": int(e["to_state"][1:]), "now": now, "text": f"rule changed since: event {e['seq']} left the row at stage {e['to_state'][1:]}, today's rules at {now}"}
            n = view(state)["flags"].get("unread", 0)
            if n > len(unread.setdefault(e["ticket"], [])):
                unread[e["ticket"]].append({"what": "event", "seq": e["seq"], "text": f"rule changed since: event {e['seq']} ({json.loads(e['event']).get('kind')}) could not be read, or not whole; " + ("its PR is in no form that can be read: with no open PR it has no effect, a clean one is no proof for a merge of today" if json.loads(e["event"]).get("kind") == "MERGE_STATE" and json.loads(e["event"]).get("pr") is not None else "what could not be read has no effect") + ", and the events after it count"})
        for e in con.execute("SELECT seq, ticket, event, signed_by, ts, to_state FROM events ORDER BY seq").fetchall():
            t, ev = e["ticket"], json.loads(e["event"])
            if t in stopped:
                continue
            since.setdefault(t, e["ts"])
            try:
                states[t] = _apply(engine, states.get(t), e, ev)
            except eng.Rejected:
                res, taken, place = _refold(con, t, engine, e["seq"])
                if place:                                           # an accepted event that no longer folds: this ticket stops here, never hidden
                    stopped[t] = place
                    states.pop(t, None)
                    continue
                states[t], steps, missed, _, _, _ = res
                late[t] = (missed, taken[1])
                moved.pop(t, None)
                unread.pop(t, None)
                for x, state in steps:
                    note(x, state)
                continue
            note(e, states[t])
        con.execute("DROP TABLE tickets")
        con.execute(ddl)
        kept = {r["ticket"]: r for r in live}
        for t, place in stopped.items():                            # (before the triggers: a kept row holds what it held)
            row = _stopped(kept.get(t), t, since[t], *place, engine)
            con.execute(f"INSERT INTO tickets ({', '.join(row)}) VALUES ({', '.join(':' + c for c in row)})", row)
        for sql in extra:
            con.execute(sql)
        for t, st in states.items():
            listed = rule_changed_list(view(was.get(t)), view(st), moved.get(t))
            listed = [x for x in listed if x["what"] not in ("event", "late", "frozen", "scan")] + unread.get(t, [])
            listed += [{"what": "late", "seq": n, "text": f"rule changed since: event {n} (PR_REVERTED, told while the row was closed) did not land when older code opened the row, and what came after it stands only without it: the Head decides"} for n in late.get(t, ((), ()))[0]]
            listed += [{"what": "scan", "seq": n, "text": f"rule changed since: event {n} (MAP_DRAFTED) came after the scan of its head: today's rules ask for a scan after the map; what came on the older scan stands as its log made it, a merge needs a scan after the map and then a new read"} for n in sorted(late.get(t, ((), ()))[1])]
            if listed:
                view(st)["rule_changed"] = listed
            con.execute(_UPSERT, row_for(t, st))
        again = [dict(r) for r in con.execute("SELECT * FROM tickets ORDER BY ticket")]
        con.execute("COMMIT")
        return live, again
    except BaseException:      # an interrupt too: never a transaction left open
        if con.in_transaction:      # (an interrupt just after the COMMIT: what is written is written, and the interrupt is what is said)
            con.execute("ROLLBACK")
        raise
