"""The ledger: one append-only event list (event_log), the state of each ticket computed from it (ticket_state). Dum-E is the one writer; the engine (decide.py) decides every move.
Compare-and-append per ticket (a write succeeds only if the sequence is still the one it read), event id = source + ':' + source id (seen twice changes nothing, the same id with other content is refused),
an inbox of raw events and an outbox of orders that wait for an outage to end (replayed in order, idempotent by id), an alert when a queue is older than 15 minutes, and a daily recompute-and-compare.
Nothing here reads a clock: every time is given by the caller. Standard library only."""
import datetime
import hashlib
import json
import re

from . import db
from .decide import EngineError, decide, decide_batch
from .roles import LEDGER_ROLES, WRITER_ROLES

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
ALERT_AFTER = 15 * 60
RESULTS = (None, "pass", "fail", "not checked")
QA_CHECKS = ("test_honesty", "scope", "ci", "read", "by_eye")
DEFAULT_WRITER = "Dum-E"      # row 2041: every in-repo caller runs inside the Dum-E writer process; a caller that holds another login passes the name it proved
QA_RESULT_ROLES = ("Dum-E",)      # the one writer: qa_submit runs as Dum-E, so a QA result cannot be typed in by a builder or a reader
_SHA = re.compile(r"[0-9a-f]{40}\Z")


class Conflict(Exception):
    """Another event of this ticket came in after the one the writer read."""


def stage_of(state):
    """The engine state '4R' is stage 4 in sub-state Rework; 'none' is no stage."""
    s = state["state"]
    return (None, None) if s == "none" else (4, "Rework") if s == "4R" else (int(s), None)


def _with_role(env, writer):
    """Row 2041 (BIF-02): -> (envelope with the role the WRITER allows, None) or (env, why). A one-role writer fills a missing role and refuses a typed role that differs; Dum-E must name one of its source roles."""
    roles = WRITER_ROLES.get(writer) if isinstance(writer, str) else None
    if roles is None:
        return env, f"writer {writer!r} is not a known writer"
    if not isinstance(env, dict):
        return env, None
    if len(roles) == 1:
        if env.get("role") is not None and env["role"] != roles[0]:
            return env, f"role {env['role']!r} is not allowed for writer {writer}"      # a typed role that disagrees with the writer is a forgery
        return dict(env, role=roles[0]), None      # a missing role is the writer's own
    if env.get("role") not in roles:
        return env, f"role {env.get('role')!r} is not a role the writer {writer} may carry"
    return env, None


def _problem(env):
    if not isinstance(env, dict):
        return "the envelope is not an object"
    for k in ("ticket", "source", "source_id", "actor"):
        if not isinstance(env.get(k), str) or not env[k].strip():
            return f"{k} is missing"
    ev = env.get("event")
    if not isinstance(ev, dict) or not isinstance(ev.get("type"), str) or not ev["type"].strip():
        return "event must be an object with a type"
    if env.get("role") not in LEDGER_ROLES:
        return f"role {env.get('role')!r} is not a ledger role"
    ts = env.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, int) or ts <= 0:
        return "ts is missing or not whole seconds above 0"
    if ev.get("result") not in RESULTS:
        return f"result {ev.get('result')!r} is not pass, fail or not checked"
    if ev["type"] == "QA_CHECK_RESULT":
        return _qa_problem(env, ev)
    if ev["type"] == "READY_CHECK_PASSED":
        h = ev.get("body_hash")
        if not isinstance(h, str) or not h.strip():
            return "READY_CHECK_PASSED needs a body_hash (the five-item hash of the stored body): not checked, no body, no hash"      # the one writer door: seed, back-move, forward-move, the inbox all pass here
    return None


def _qa_problem(env, ev):
    """A QA result line must say which check, on which full-sha head, with a decided or not-checked result, which run and when it finished: otherwise it cannot be told from another run."""
    if env["role"] not in QA_RESULT_ROLES:
        return f"QA_CHECK_RESULT comes from {QA_RESULT_ROLES[0]} only, not {env['role']!r}"
    if ev.get("check") not in QA_CHECKS:
        return f"check {ev.get('check')!r} is not one of {', '.join(QA_CHECKS)}"
    if not isinstance(ev.get("head"), str) or not _SHA.match(ev["head"]):
        return "head is missing or not a full sha"
    if ev.get("result") is None:
        return "result is missing"
    run = ev.get("run_id")
    if isinstance(run, bool) or not isinstance(run, (str, int)) or not str(run).strip():
        return "run_id is missing"
    at = ev.get("finished_at")
    if isinstance(at, bool) or not isinstance(at, int) or at <= 0:
        return "finished_at is missing or not whole seconds above 0"
    return None


def _reject(con, env, why, now):
    ts = env.get("ts") if isinstance(env, dict) and isinstance(env.get("ts"), int) and env["ts"] > 0 else now
    t = env.get("ticket") if isinstance(env, dict) and isinstance(env.get("ticket"), str) else None
    by = env.get("actor") if isinstance(env, dict) and isinstance(env.get("actor"), str) else None
    rid = con.execute("INSERT INTO rejected (ts, ticket, signed_by, reason, payload) VALUES (?,?,?,?,?)", (ts, t, by, why, json.dumps(env, default=str, sort_keys=True))).lastrowid
    return {"status": "rejected", "rejected_id": rid, "reason": why}


def last_seq(con, ticket):
    return con.execute("SELECT COALESCE(MAX(seq), 0) FROM event_log WHERE ticket = ?", (ticket,)).fetchone()[0]


def load_state(con, ticket):
    r = con.execute("SELECT state FROM ticket_state WHERE ticket = ?", (ticket,)).fetchone()
    return json.loads(r[0]) if r else None


def submit(con, env, now=1, writer=DEFAULT_WRITER):
    """One event in. An omitted writer is DEFAULT_WRITER (Dum-E, the trusted path, full trust; kept for the existing in-repo callers). -> {status: accepted|duplicate|rejected, ...}. `expect_seq` in the envelope = the last number the writer read (compare-and-append). An engine failure writes nothing and raises."""
    typed = env      # the envelope as the caller wrote it: a rejection keeps this, not the role the writer forced
    env, why = _with_role(env, writer)
    why = why or _problem(env)
    if not why and isinstance(env.get("event"), dict) and env["event"].get("type") == "QA_CHECK_RESULT" and writer != "Dum-E":
        why = f"QA_CHECK_RESULT comes from the Dum-E writer only, not {writer!r}"
    if why:
        return _reject(con, typed, why, now)
    ev, t = env["event"], env["ticket"]
    eid = f"{env['source']}:{env['source_id']}"
    sha = hashlib.sha256(db.canon({k: env[k] for k in ("ticket", "event", "actor", "role", "ts")}).encode()).hexdigest()
    con.execute("BEGIN IMMEDIATE")
    try:
        seen = con.execute("SELECT content_sha, seq FROM event_log WHERE event_id = ?", (eid,)).fetchone()
        if seen:
            out = {"status": "duplicate", "seq": seen["seq"]} if seen["content_sha"] == sha else _reject(con, typed, f"event id {eid} was used before with other content", now)
            con.execute("COMMIT")
            return out
        seq = last_seq(con, t)
        if env.get("expect_seq") is not None and env["expect_seq"] != seq:
            raise Conflict(f"ticket {t}: another event came in after event {env['expect_seq']}")
        prev = load_state(con, t)
        got = decide(prev, ev)
        if not got["ok"]:
            out = _reject(con, typed, got["refused"], now)
            con.execute("COMMIT")
            return out
        st, sub = stage_of(got["state"])
        outside = 1 if got.get("outside_pipeline") else 0
        con.execute(
            "INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, stage, head, actor, role, ts, time_dubai, result, evidence, outside_pipeline, run_id, finished_ts, content_sha, writer) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (t, seq + 1, eid, env["source"], env["source_id"], ev["type"], db.canon(ev), st, ev.get("head"), env["actor"], env["role"], env["ts"],
             datetime.datetime.fromtimestamp(env["ts"], DUBAI).strftime("%d-%m-%Y %H:%M"), ev.get("result"), db.canon(ev["evidence"]) if isinstance(ev.get("evidence"), (dict, list)) else ev.get("evidence"), outside, ev.get("run_id"), ev.get("finished_ts", ev.get("finished_at")), sha, writer))
        if st is not None:
            from . import board_queue      # P0: the board order of this move is queued in the same transaction (lazy import: drift imports this module)
            pst, psub = stage_of(prev) if prev is not None else (None, None)
            board_queue.queue_move(con, t, seq + 1, board_queue.status_text(pst, psub) if pst is not None else None, st, sub, now)
            since = env["ts"] if prev is None or stage_of(prev)[0] != st else con.execute("SELECT since FROM ticket_state WHERE ticket = ?", (t,)).fetchone()[0]
            con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES (?,?,?,?,?,?,?) ON CONFLICT(ticket) DO UPDATE SET "
                        "seq=excluded.seq, stage=excluded.stage, sub_state=excluded.sub_state, work_state=excluded.work_state, state=excluded.state, since=excluded.since",
                        (t, seq + 1, st, sub, got["state"]["work"], db.canon(got["state"]), since))
        con.execute("COMMIT")
        return {"status": "accepted", "seq": seq + 1, "stage": st}
    except BaseException:      # an engine failure, a conflict or an interrupt: nothing is half written
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise


# ---- outage: raw GitHub events wait in the inbox, engine orders in the outbox; both replay in order, once each by id.

def inbox_put(con, event_id, payload, now):
    con.execute("INSERT OR IGNORE INTO inbox (event_id, payload, received_ts, updated_ts) VALUES (?,?,?,?)", (event_id, db.canon(payload), now, now))


def outbox_put(con, ticket, kind, payload, idem_key, now):
    con.execute("INSERT OR IGNORE INTO outbox (ticket, kind, payload, idem_key, created_ts, updated_ts) VALUES (?,?,?,?,?,?)", (ticket, kind, db.canon(payload), idem_key, now, now))


def drain_inbox(con, now):
    """Replay the pending inbox in the order it came in. An engine failure stops the drain and leaves that event pending. -> how many were taken in."""
    n = 0
    for r in con.execute("SELECT id, payload FROM inbox WHERE status = 'pending' ORDER BY id").fetchall():
        try:
            out = submit(con, json.loads(r["payload"]), now)
        except EngineError:
            break
        con.execute("UPDATE inbox SET status = ?, note = ?, updated_ts = ? WHERE id = ?", ("rejected" if out["status"] == "rejected" else "done", out.get("reason"), now, r["id"]))
        n += 1
    return n


def queue_alerts(con, now):
    """The queues whose oldest pending item is older than 15 minutes and that were not told yet (the alert is told once; an empty queue clears it). -> list of queue names."""
    told, out = {r[0] for r in con.execute("SELECT queue FROM watch_state")}, []
    for q, col in (("inbox", "received_ts"), ("outbox", "created_ts")):
        # 1792: the sent-marker row and the no-lead row (kept pending for the digest) are records, not work waiting; a pending NOTIFY row whose key+":SENT" marker exists was sent (only its status update failed)
        skip = (" AND kind NOT IN ('NOTIFY_SENT_MARK', 'NOTIFY_NOLEAD') AND NOT (kind LIKE 'NOTIFY%' AND EXISTS (SELECT 1 FROM outbox m WHERE m.idem_key = outbox.idem_key || ':SENT'))") if q == "outbox" else ""
        old = con.execute(f"SELECT MIN({col}) FROM {q} WHERE status = 'pending'{skip}").fetchone()[0]
        if old is None:
            con.execute("DELETE FROM watch_state WHERE queue = ?", (q,))
        elif now - old > ALERT_AFTER and q not in told:
            con.execute("INSERT INTO watch_state (queue, told_ts) VALUES (?,?)", (q, now))
            out.append(q)
    return out


def recompute(con):
    """The daily check: replay every ticket's events through the engine and compare with ticket_state. -> readable differences (empty = the same)."""
    out = []
    for (t,) in con.execute("SELECT DISTINCT ticket FROM event_log ORDER BY ticket").fetchall():
        events = [json.loads(r[0]) for r in con.execute("SELECT body FROM event_log WHERE ticket = ? ORDER BY seq", (t,))]
        results, final = decide_batch(None, events)
        if final is None:       # every event was refused: the replay has no state (the refusals are listed below); it is the empty state, never a crash
            final = results[-1]["state"] if results and isinstance(results[-1].get("state"), dict) else {"state": "none", "work": "active", "done_check_failed": False}
        out += [f"{t}: event {i + 1} is refused on replay: {r['refused']}" for i, r in enumerate(results) if not r["ok"]]
        live = load_state(con, t)
        if live != final and not (live is None and final["state"] == "none"):
            out.append(f"{t}: live {live!r} != recomputed {final!r}")
        row = con.execute("SELECT seq, stage, sub_state, work_state FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
        st, sub = stage_of(final)
        want = (len(events), st, sub, final["work"])
        if st is not None and (row is None or tuple(row) != want):
            out.append(f"{t}: columns {tuple(row) if row else None} != recomputed {want} (seq, stage, sub_state, work_state)")
    return out
