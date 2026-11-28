"""P1 (Bifrost 2.0, design "The ledger"): the gateway of Dum-E, the ONE writer of the event ledger. Standard library only.
The engine decides, Dum-E writes: `Gateway.append` is compare-and-append on the ticket's own sequence number, idempotent by event id (source + source id).
In an outage, engine orders wait in the outbox and raw GitHub events in the inbox; `replay` takes them in, in order, each one whole or not at all.
After every write the event goes to a backup file with a chained checksum; `self_check` computes the state again from the events and compares (run hourly);
`watch` gives one alert line for the head of delivery when a queue waits more than 15 minutes.
Until P2 brings the state engine (decide.mjs), `fold` below is the state: the stage an event names, and the work-state beside it."""
import datetime
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import sys
import time

from . import db
from .roles import is_ledger_role

WRITER = "Dum-E"
FUTURE_LIMIT = 600            # seconds: an event dated further ahead than this is refused (IR-8; the design says 10 minutes)
QUEUE_ALERT_AGE = 900         # seconds: a queue item waiting longer alerts the head of delivery
RESULTS = ("pass", "fail", "not checked")
STAGES = range(0, 8)          # 0 Backlog to 6 Released, 7 Reverted after release
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
FIELDS = ("ticket", "seq", "source", "source_id", "event", "stage", "head", "actor", "role", "ts", "result", "evidence", "outside_pipeline", "run_id", "finished_ts")
COLUMNS = ("ticket", "seq", "event_id", "source", "source_id", "kind", "body", "stage", "head", "actor", "role", "ts", "time_dubai", "result", "evidence",
           "outside_pipeline", "run_id", "finished_ts", "content_sha", "writer")
_SOURCE, _SHA, MAX_INT = re.compile(r"[a-z][a-z0-9_-]{0,39}"), re.compile(r"[0-9a-f]{40}"), 2 ** 53 - 1


class Refused(Exception):
    """The decider's no to an engine-made move: the event is listed in `rejected`, nothing else is written."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)      # NaN and Infinity are not JSON: the tables would refuse them


def _text(v):
    return isinstance(v, str) and bool(v.strip()) and "\x00" not in v


def _whole(v, low=1):
    return isinstance(v, int) and not isinstance(v, bool) and low <= v <= MAX_INT


def problems(env, numbered=True):
    """-> the readable problems of an envelope (empty = it can be written). `numbered`: it must carry the ticket's next sequence number (a queued fact need not)."""
    if not isinstance(env, dict):
        return ["the envelope is not an object"]
    out = [f"unknown field {str(k)[:40]!r}" for k in env if k not in FIELDS]
    if not _text(env.get("ticket")):
        out.append("ticket is missing")
    if not (isinstance(env.get("source"), str) and _SOURCE.fullmatch(env["source"])):
        out.append("source is missing (the event id is source + source id)")
    if not _text(env.get("source_id")):
        out.append("source_id is missing (the event id is source + source id)")
    ev = env.get("event")
    if not (isinstance(ev, dict) and _text(ev.get("kind"))):
        out.append("event must be an object with a kind")
    if "seq" in env or numbered:
        if not _whole(env.get("seq")):
            out.append("seq must be the ticket's next sequence number, a whole number from 1")
    if env.get("stage") is not None and not (_whole(env["stage"], 0) and env["stage"] in STAGES):
        out.append("stage must be a whole number 0 to 7")
    if env.get("head") is not None and not (isinstance(env["head"], str) and _SHA.fullmatch(env["head"])):
        out.append("head must be a full sha (40 hex)")
    if not _text(env.get("actor")):
        out.append("actor is missing (the login)")
    if not is_ledger_role(env.get("role")):
        out.append(f"role {str(env.get('role'))[:40]!r} is not a role")
    if not _whole(env.get("ts")):
        out.append("ts is missing or not whole seconds above 0")
    if env.get("result") is not None and env["result"] not in RESULTS:
        out.append("result must be pass, fail or not checked")
    for k in ("evidence", "run_id"):
        if env.get(k) is not None and not _text(env[k]):
            out.append(f"{k} must be text")
    if env.get("finished_ts") is not None and not _whole(env["finished_ts"]):
        out.append("finished_ts must be whole seconds above 0")
    if env.get("outside_pipeline") is not None and not isinstance(env["outside_pipeline"], bool):
        out.append("outside_pipeline must be true or false")
    if not out:
        try:
            canon(env).encode("utf-8")
        except (TypeError, ValueError, RecursionError) as e:
            out.append(f"the envelope cannot be stored ({type(e).__name__})")
    return out


def event_id(env):
    return f"{env['source']}:{env['source_id']}"


def content(env):
    """The envelope as it is compared: without its number (a fact queued twice is the same fact), nothing for a field that is not given."""
    return {k: env[k] for k in FIELDS if k != "seq" and env.get(k) is not None and env[k] is not False}      # `is`: 0 (stage Backlog) is a value, only None and false are "not given"


def content_sha(env):
    return hashlib.sha256(canon(content(env)).encode("utf-8")).hexdigest()


def dubai(ts):
    return datetime.datetime.fromtimestamp(ts, DUBAI).strftime("%Y-%m-%d %H:%M:%S +04:00")


BOARD_FIELDS = ("status", "release")      # the board fields the mirror writes (drift.py BOARD_SET orders name the same two)


def _board_result(state, env):
    """BOARD_MIRRORED (P10 D7): the record of a board write by Dum-E's mirror: body field, value (text), written_ts (whole seconds). Refused: an unknown field, no value or time, a ticket
    the ledger does not have. Kept in state.board[field] = {value, written_ts, source}; a result written earlier than the one kept is recorded in the log and not in the state; at the same second the one recorded later is kept."""
    ev = env["event"]
    if not state:
        raise Refused("BOARD_MIRRORED: the ticket does not exist in the ledger")
    if ev.get("field") not in BOARD_FIELDS:
        raise Refused(f"BOARD_MIRRORED: field {str(ev.get('field'))[:40]!r} is not one of {', '.join(BOARD_FIELDS)}")
    if not _text(ev.get("value")):
        raise Refused("BOARD_MIRRORED: value must be text")
    if not _whole(ev.get("written_ts")):
        raise Refused("BOARD_MIRRORED: written_ts must be whole seconds above 0")
    st = dict(state)
    board = dict(st.get("board") or {})
    kept = board.get(ev["field"])
    if not kept or ev["written_ts"] >= kept["written_ts"]:
        board[ev["field"]] = {"value": ev["value"], "written_ts": ev["written_ts"], "source": env["source"]}
    st["board"] = board
    return st


_EPIC_TITLE = re.compile(r"Epic - ([1-9][0-9]*) Features (\S(?:.*\S)?)")


def epic_split_ok(env):
    """EPIC_SPLIT (the Dum-E op ledger.epic_split): the same checks as that op. title 'Epic - N Features <description>' (one line, max 256), parts = N distinct sub-ticket numbers
    (positive whole numbers, at least 2), the epic row itself (the ticket) not one of them. True when the event is whole; fold writes the key only then."""
    ev = env["event"]
    title, parts = ev.get("title"), ev.get("parts")
    if not isinstance(title, str) or len(title) > 256 or re.search(r"[\x00-\x1f]", title):
        return False
    m = _EPIC_TITLE.fullmatch(title)
    if not m or not isinstance(parts, list) or len(parts) < 2:
        return False
    if not all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in parts) or len(set(parts)) != len(parts):
        return False
    t = str(env.get("ticket"))
    own = int(t) if t.isascii() and t.isdigit() else t          # '007' and '7' are the same epic row; a text ticket stays text
    return int(m.group(1)) == len(parts) and own not in {str(x) if isinstance(own, str) else x for x in parts}


def fold(state, env):
    """The state after one event (P1's stand-in for the engine of P2): the stage the event names, the head it names, and the work-state beside the stage."""
    if env["event"].get("kind") == "BOARD_MIRRORED":
        return _board_result(state, env)
    st = dict(state) if state else {"stage": 0, "sub_state": None, "work_state": "active", "head": None, "since": env["ts"], "hold": None, "escalated_to": None}
    if env.get("stage") is not None and (env["stage"] != st["stage"] or not state):
        st["stage"], st["since"] = env["stage"], env["ts"]
    if env.get("head"):
        st["head"] = env["head"]
    ev = env["event"]
    if ev["kind"] == "HOLD_SET":
        st["work_state"], st["hold"] = "hold", {"actor": ev.get("actor"), "reason": ev.get("reason"), "since": env["ts"]}
    elif ev["kind"] == "HOLD_RELEASED":
        st["work_state"], st["hold"], st["escalated_to"] = "active", None, None
    elif ev["kind"] == "ESCALATED" and st["work_state"] != "hold":
        st["work_state"], st["escalated_to"] = "escalated", ev.get("to")
    if "release" in ev:
        st["release"] = ev["release"]                           # null too: a row in work that lost its release keeps no old one
    if ev["kind"] == "SEEDED_FROM_OLD_LEDGER":
        st["seed"] = {"title": ev.get("title") or "", "owner": ev.get("owner") or "", **({"pr": ev["pr"]} if "pr" in ev else {})}      # pr only when the event names it (null too): a ledger seeded before the pr was copied has no pr key
    if ev["kind"] == "EPIC_SPLIT" and epic_split_ok(env):
        st["epic_split"] = {"title": ev["title"], "parts": list(ev["parts"]), **({"by": ev["by"]} if "by" in ev else {})}      # the last whole split of a row is its list (P8-17: the last whole split; a malformed later event is ignored by the fold and refused by the gate (cut_ready.epics_from_ledger)); a malformed one changes nothing
    if "seed" in st or "engine" in st:                          # a seeded ticket: the shape of the state engine's own state (engine_gate refuses a state without it), computed again at every event
        st["engine"] = {"state": str(st["stage"]), "work": "hold" if st["work_state"] == "hold" else "active", "done_check_failed": False}
    return st


def _row(ticket, seq, st):
    return {"ticket": ticket, "seq": seq, "stage": st["stage"], "sub_state": st.get("sub_state"), "work_state": st["work_state"], "state": canon(st), "since": st["since"]}


_STATE_COLS = ("ticket", "seq", "stage", "sub_state", "work_state", "state", "since")
_PUT_STATE = (f"INSERT INTO ticket_state ({', '.join(_STATE_COLS)}) VALUES ({', '.join(':' + c for c in _STATE_COLS)}) ON CONFLICT(ticket) DO UPDATE SET "
              + ", ".join(f"{c}=:{c}" for c in _STATE_COLS if c != "ticket"))
_PUT_EVENT = f"INSERT INTO event_log ({', '.join(COLUMNS)}) VALUES ({', '.join(':' + c for c in COLUMNS)})"


def _event_row(env, seq):
    return {"ticket": env["ticket"], "seq": seq, "event_id": event_id(env), "source": env["source"], "source_id": env["source_id"], "kind": env["event"]["kind"], "body": canon(env["event"]),
            "stage": env.get("stage"), "head": env.get("head"), "actor": env["actor"], "role": env["role"], "ts": env["ts"], "time_dubai": dubai(env["ts"]), "result": env.get("result"),
            "evidence": env.get("evidence"), "outside_pipeline": 1 if env.get("outside_pipeline") else 0, "run_id": env.get("run_id"), "finished_ts": env.get("finished_ts"),
            "content_sha": content_sha(env), "writer": WRITER}


def _envelope(r):
    """The envelope an event row was written from."""
    env = {"ticket": r["ticket"], "seq": r["seq"], "source": r["source"], "source_id": r["source_id"], "event": json.loads(r["body"]), "actor": r["actor"], "role": r["role"], "ts": r["ts"]}
    env.update({k: r[k] for k in ("stage", "head", "result", "evidence", "run_id", "finished_ts") if r[k] is not None})
    if r["outside_pipeline"]:
        env["outside_pipeline"] = True
    return env


def _open(path, durable=True):
    con = db.migrate(db.connect(path))
    if path != ":memory:":
        con.execute("PRAGMA journal_mode = WAL")
    con.execute(f"PRAGMA synchronous = {'FULL' if durable else 'OFF'}")
    return con


def _chain(prev, row):
    return hashlib.sha256((prev + canon(row)).encode("utf-8")).hexdigest()


def _reject_row(con, ts, env, reason, once=False):
    """One row in `rejected`: what was refused, whole where it can be stored, and why. once: no second row when the same content was refused for the same reason (a replay pass gives the same lines again)."""
    try:
        payload = json.dumps(env, sort_keys=True, default=str, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        payload = json.dumps({"unreadable": repr(env)[:2000]})
    ticket = env.get("ticket") if isinstance(env, dict) and isinstance(env.get("ticket"), str) else None
    if once:
        there = con.execute("SELECT id FROM rejected WHERE reason = ? AND payload = ? AND ticket IS ? ORDER BY id LIMIT 1", (reason, payload, ticket)).fetchone()
        if there:
            return there[0]
    return con.execute("INSERT INTO rejected (ts, ticket, reason, payload) VALUES (?,?,?,?)", (max(1, int(ts)), ticket, reason, payload)).lastrowid


def _queue(con, table, env, ts):
    """Put one envelope in a queue, once per event id. -> 'queued', 'duplicate' (the same content: nothing changes) or 'rejected' (the id is queued with other content, IR-3: listed)."""
    eid, now, key = event_id(env), int(ts), "event_id" if table == "inbox" else "idem_key"
    con.execute("BEGIN IMMEDIATE")
    try:
        there = con.execute(f"SELECT payload FROM {table} WHERE {key} = ?", (eid,)).fetchone()
        if there is None:
            if table == "inbox":
                con.execute("INSERT INTO inbox (event_id, payload, received_ts, updated_ts) VALUES (?,?,?,?)", (eid, canon(env), now, now))
            else:
                con.execute("INSERT INTO outbox (ticket, kind, payload, idem_key, created_ts, updated_ts) VALUES (?,?,?,?,?,?)", (env["ticket"], "event", canon(env), eid, now, now))
            answer = "queued"
        elif content_sha(json.loads(there[0])) == content_sha(env):
            answer = "duplicate"
        else:
            _reject_row(con, now, env, f"event id {eid[:120]!r} is already in the {table} with other content (IR-3): refused, nothing was queued")
            answer = "rejected"
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return answer


def queue_out(path, env, ts):
    """The engine's side of an outage: an order for Dum-E waits in the outbox of the ledger file. -> 'queued', 'duplicate' or 'rejected' (see _queue). Raises ValueError for an envelope that cannot be written."""
    why = problems(env, numbered=False)
    if why:
        raise ValueError("; ".join(why))
    con = _open(path)
    try:
        return _queue(con, "outbox", env, ts)
    finally:
        con.close()


class Unavailable(Exception):
    """The decider could not answer (its engine is not there, or not the pinned one): not the event's fault. Nothing is written, nothing is listed in
    `rejected`, and a queued item stays pending for the next replay."""


class Gateway:
    """Dum-E's hands on the ledger file. `writer`: who this process is (only Dum-E writes, IR-2). `now`: the clock (seconds). `decide(state, envelope)`: the state after the event,
    or Refused. `backup`: the backup file (default: beside the ledger), False for none. `alert`: called with each alert line. `durable`: False only where speed matters more than a power cut."""

    def __init__(self, path, *, writer=WRITER, now=time.time, decide=None, backup=None, alert=None, durable=True, catch_up=True):
        self.path, self.writer, self._now, self._decide, self._alert, self._durable = str(path), writer, now, decide or fold, alert, durable
        self.con = _open(self.path, durable)
        self.backup = None if backup is False or self.path == ":memory:" else str(backup or self.path + ".backup.jsonl")
        self._backed = None                                            # (size of the backup file, last id in it, last checksum) as this process last saw it
        self.backup_error = self._backup_safely() if catch_up else None

    def close(self):
        if self.con is not None:
            self.con.close()
            self.con = None

    # ---- reading

    def last_seq(self, ticket):
        return self.con.execute("SELECT COALESCE(MAX(seq), 0) FROM event_log WHERE ticket = ?", (ticket,)).fetchone()[0]

    def state(self, ticket):
        r = self.con.execute("SELECT * FROM ticket_state WHERE ticket = ?", (ticket,)).fetchone()
        return dict(json.loads(r["state"]), ticket=r["ticket"], seq=r["seq"], stage=r["stage"], sub_state=r["sub_state"], work_state=r["work_state"], since=r["since"]) if r else None

    def _stored(self, ticket):
        r = self.con.execute("SELECT state FROM ticket_state WHERE ticket = ?", (ticket,)).fetchone()
        return json.loads(r["state"]) if r else None

    # ---- writing

    def _reject(self, env, reason, once=False):
        return _reject_row(self.con, self._now(), env, reason, once)

    def _refusal(self, env, numbered):
        """Why this envelope is not written at all, or None: the writer, the shape, the date."""
        return self._not_dume() or "; ".join(problems(env, numbered)) or self._ahead(env)

    def _not_dume(self):
        return None if self.writer == WRITER else f"only Dum-E writes the ledger (IR-2): the writer {str(self.writer)[:40]!r} is refused"

    def _ahead(self, env):
        ahead = env["ts"] - int(self._now())
        return f"ts is {ahead} s in the future (limit {FUTURE_LIMIT} s, IR-8)" if ahead > FUTURE_LIMIT else None

    def _between(self, env):
        """A test's seam: the event row is inserted, the ticket row and the queue mark are not yet."""

    def _write(self, env):
        """Inside a transaction: one checked envelope -> ('accepted'|'duplicate'|'rejected'|'conflict', details). Writes the event and the ticket row, or a rejection, or nothing."""
        t, eid = env["ticket"], event_id(env)
        held = self.con.execute("SELECT ticket, seq, kind, content_sha FROM event_log WHERE event_id = ?", (eid,)).fetchone()
        if held:
            if held["content_sha"] == content_sha(env) and held["ticket"] == t:
                return "duplicate", {"seq": held["seq"]}
            reason = f"event id {eid[:120]!r} is already used by {held['kind'][:60]} (event {held['seq']} of ticket {held['ticket'][:40]}) with other content (IR-3): refused, nothing was written"
            return "rejected", {"reason": reason, "rejected_id": self._reject(env, reason)}
        last = self.last_seq(t)
        seq = env.get("seq", last + 1)
        if seq != last + 1:
            return "conflict", {"last_seq": last, "reason": f"event {eid[:120]!r} of ticket {t[:40]}: seq {seq} is not the next one, the last event is {last}: nothing was written"}
        self.con.execute("SAVEPOINT one_event")                        # the event and its ticket row, or neither: whatever the decider or a table check says
        try:
            after = self._decide(self._stored(t), dict(env, seq=seq))
            self.con.execute(_PUT_EVENT, _event_row(env, seq))
            self._between(env)
            if after is not None:                                      # None: an outside-pipeline fact for a ticket with no state: the event is the record, no ticket row (P2-07)
                self.con.execute(_PUT_STATE, _row(t, seq, after))
            self.con.execute("RELEASE one_event")
        except Exception as e:                                         # not an interrupt or a kill: those leave the whole transaction undone
            if isinstance(e, Unavailable) or (isinstance(e, sqlite3.Error) and not isinstance(e, sqlite3.IntegrityError)):
                raise                                                  # the database's trouble (disk full, busy), not the event's: all undone, a queued item stays pending
            self.con.execute("ROLLBACK TO one_event")
            self.con.execute("RELEASE one_event")
            reason = e.reason if isinstance(e, Refused) else f"event {eid[:120]!r} could not be written ({type(e).__name__}: {str(e)[:200]}): refused, nothing was written"
            return "rejected", {"reason": reason, "rejected_id": self._reject(env, reason)}
        return "accepted", {"seq": seq, "stage": after["stage"] if after else None}

    def _begin(self):
        self.con.execute("BEGIN IMMEDIATE")

    def _end(self, ok=True):
        if self.con.in_transaction:
            self.con.execute("COMMIT" if ok else "ROLLBACK")

    def append(self, env):
        """Compare-and-append one event. -> {"status": "accepted", "seq", "stage"} | {"status": "duplicate", "seq"} (the same event id with the same content: nothing written)
        | {"status": "rejected", "reason", "rejected_id"} (listed in `rejected`) | {"status": "conflict", "last_seq", "reason"} (the ticket moved on: nothing written at all)."""
        no = self._refusal(env, numbered=True)
        self._begin()
        try:
            if no:
                status, more = "rejected", {"reason": no, "rejected_id": self._reject(env, no)}
            else:
                status, more = self._write(env)
            self._end(status != "conflict")
        except BaseException:
            self._end(False)
            raise
        if status == "accepted":
            err = self._backup_safely()
            if err:
                more["backup_error"] = err                             # the event IS written; only its copy is not
        return {"status": status, **more}

    def take_in(self, env, ts=None):
        """A raw GitHub event into the inbox (when it happened, and again at the hourly catch-up read: the second time changes nothing). -> 'queued', 'duplicate' or 'rejected'."""
        no = self._not_dume() or "; ".join(problems(env, numbered=False)) or None      # its date is looked at when it is replayed
        if no:
            self._begin()
            try:
                self._reject(env, no, once=True)               # the same line refused again at the next pass: listed once
                self._end()
            except BaseException:
                self._end(False)
                raise
            return "rejected"
        return _queue(self.con, "inbox", env, self._now() if ts is None else ts)

    def replay(self):
        """Take in what waits: the inbox first (facts), then the outbox (engine orders), each in the order it came, each item in ONE transaction with its mark.
        -> {"applied", "duplicate", "rejected", "conflict", "waiting"}. A fact with no number takes the ticket's next one. A fact dated ahead waits (a fact is never refused for its date);
        an order dated ahead is refused. An order whose number went stale is kept as failed and listed in `rejected`: the engine decides again. An item that cannot be taken in is listed
        and the queue behind it moves. A writer that is not Dum-E touches nothing (the answer then also holds "refused")."""
        res = {"applied": 0, "duplicate": 0, "rejected": 0, "conflict": 0, "waiting": 0}
        if self._not_dume():
            return dict(res, refused=self._not_dume())
        for table, done, bad in (("inbox", "done", "rejected"), ("outbox", "sent", "failed")):
            after = 0
            while True:
                self._begin()
                try:
                    item = self.con.execute(f"SELECT id, payload FROM {table} WHERE status = 'pending' AND id > ? ORDER BY id LIMIT 1", (after,)).fetchone()
                    if item is None:
                        self._end()
                        break
                    after = item["id"]
                    try:
                        env = json.loads(item["payload"])
                        no = "; ".join(problems(env, numbered=False))
                        ahead = None if no else self._ahead(env)
                    except (ValueError, TypeError, RecursionError) as e:
                        env, no, ahead = item["payload"], f"the queued item cannot be read ({type(e).__name__})", None
                    if ahead and table == "inbox":
                        self._end()
                        res["waiting"] += 1
                        continue
                    no = no or ahead
                    if no:
                        status, more = "rejected", {"reason": no, "rejected_id": self._reject(env, no)}
                    else:
                        status, more = self._write(env)
                        if status == "conflict":
                            self._reject(env, more["reason"])
                    mark = done if status in ("accepted", "duplicate") else bad
                    now = max(1, int(self._now()))
                    if table == "inbox":
                        self.con.execute("UPDATE inbox SET status = ?, note = ?, updated_ts = ? WHERE id = ?", (mark, more.get("reason"), now, item["id"]))
                    else:
                        self.con.execute("UPDATE outbox SET status = ?, attempts = attempts + 1, updated_ts = ? WHERE id = ?", (mark, now, item["id"]))
                    self._end()
                except BaseException:
                    self._end(False)
                    raise
                res["applied" if status == "accepted" else status] += 1
                if status == "accepted":
                    self._backup_safely()
        return res

    # ---- the state again from the events

    def _recomputed(self):
        rows, states = {}, {}
        for r in self.con.execute("SELECT * FROM event_log ORDER BY id"):
            t = r["ticket"]
            states[t] = self._decide(states.get(t), _envelope(r))
            if states[t] is not None:
                rows[t] = _row(t, r["seq"], states[t])
        return [rows[t] for t in sorted(rows)]

    def _live(self):
        return [dict(r) for r in self.con.execute(f"SELECT {', '.join(_STATE_COLS)} FROM ticket_state ORDER BY ticket")]

    def self_check(self):
        """The hourly self-check: compute every ticket's state again from its events and compare with the table. -> the differences, readable (empty = the same). Writes nothing."""
        self.con.execute("BEGIN")                                      # one snapshot for both reads: a write by Dum-E in between is not a difference
        try:
            live, again = {r["ticket"]: r for r in self._live()}, {r["ticket"]: r for r in self._recomputed()}
        finally:
            self._end(False)
        out = []
        for t in sorted(set(live) | set(again)):
            if t not in again:
                out.append(f"ticket {t}: a row with no event in the ledger")
            elif t not in live:
                out.append(f"ticket {t}: {again[t]['seq']} event(s) in the ledger and no row")
            else:
                diff = [f"{c} live {live[t][c]!r} != recomputed {again[t][c]!r}" for c in _STATE_COLS if live[t][c] != again[t][c]]
                if diff:
                    out.append(f"ticket {t}: " + "; ".join(diff))
        return out

    def rebuild(self):
        """Make the state table again from the events, in one transaction. -> (the rows before, the rows after), in ticket order."""
        self._begin()
        try:
            live, again = self._live(), self._recomputed()
            self.con.execute("DELETE FROM ticket_state")
            self.con.executemany(_PUT_STATE, again)
            self._end()
        except BaseException:
            self._end(False)
            raise
        return live, again

    # ---- backup and checksum

    def _rows_after(self, last_id):
        return [dict(r) for r in self.con.execute("SELECT * FROM event_log WHERE id > ? ORDER BY id", (last_id,))]

    def checksum(self):
        """The chained checksum of the whole ledger, event by event (the last line of the backup holds the same)."""
        sha = ""
        for row in self._rows_after(0):
            sha = _chain(sha, row)
        return sha

    def _backup_safely(self):
        """The backup after a write. The event is in the ledger already, so a backup that cannot be written is told (one alert line, the text returned), never raised."""
        try:
            self._to_backup()
            return None
        except (OSError, ValueError) as e:
            err = f"{type(e).__name__}: {e}"
            if self._alert:
                self._alert(f"Dum-E backup alert for the head: the backup {os.path.basename(self.backup)} was not written: {err}")
            return err

    def _to_backup(self):
        """Append to the backup every event it does not hold yet (after a write; and at the start, for a process that died between its commit and this).
        A last line a kill left half written is cut off first and written again from the ledger."""
        if not self.backup:
            return
        with open(self.backup, "ab+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            size = os.fstat(f.fileno()).st_size
            if self._backed is None or self._backed[0] != size:
                f.seek(0)
                lines = f.read().split(b"\n")
                torn, lines = lines[-1], lines[:-1]                    # what follows the last newline is not a line
                last_id, sha, good = 0, "", 0
                for n, line in enumerate(lines, 1):
                    try:
                        if line.strip():
                            x = json.loads(line)
                            last_id, sha = x["event"]["id"], x["sha256"]
                    except (ValueError, KeyError, TypeError):
                        if n < len(lines) or torn:
                            raise ValueError(f"line {n} of the backup cannot be read") from None
                        break
                    good += len(line) + 1
                if good != size:
                    os.ftruncate(f.fileno(), good)
                self._backed = (good, last_id, sha)
            _, last_id, sha = self._backed
            new = self._rows_after(last_id)
            for row in new:
                sha = _chain(sha, row)
                f.write((canon({"event": row, "sha256": sha}) + "\n").encode("utf-8"))
                last_id = row["id"]
            f.flush()
            if new and self._durable:
                os.fsync(f.fileno())
            self._backed = (os.fstat(f.fileno()).st_size, last_id, sha)

    def verify_backup(self):
        """-> what is wrong between the backup and the ledger, readable (empty = every event is there, whole, and the checksums chain)."""
        if not self.backup:
            return ["there is no backup file"]
        lines, sha = [], ""
        with open(self.backup, encoding="utf-8") as f:
            for n, line in enumerate((x for x in f if x.strip()), 1):
                try:
                    x = json.loads(line)
                    row, said = x["event"], x["sha256"]
                except (ValueError, KeyError, TypeError):
                    return [f"line {n} of the backup cannot be read"]
                sha = _chain(sha, row)
                if sha != said:
                    return [f"line {n} of the backup does not chain: its checksum is not the one of its event after line {n - 1}"]
                lines.append(row)
        ledger = self._rows_after(0)
        out = [f"line {n} of the backup is not event {n} of the ledger" for n, (a, b) in enumerate(zip(lines, ledger), 1) if a != b][:1]
        if len(lines) != len(ledger):
            out.append(f"the ledger holds {len(ledger)} event(s), the backup {len(lines)}")
        return out

    # ---- the queues' age

    def watch(self, now=None):
        """-> the alert lines to send now: one per queue with an item waiting more than 15 minutes, told once while it lasts (again after the queue was clear of old items)."""
        now, out = int(self._now() if now is None else now), []
        self._begin()
        try:
            for table, col in (("inbox", "received_ts"), ("outbox", "created_ts")):
                ages = [now - r[0] for r in self.con.execute(f"SELECT {col} FROM {table} WHERE status = 'pending'")]
                old = [a for a in ages if a > QUEUE_ALERT_AGE]
                told = self.con.execute("SELECT 1 FROM watch_state WHERE queue = ?", (table,)).fetchone()
                if old and not told:
                    out.append(f"Dum-E queue alert for the head: {table}: {len(old)} of {len(ages)} waiting more than {QUEUE_ALERT_AGE // 60} min, the oldest {max(old) // 60} min "
                               f"(ledger {os.path.basename(self.path)}, {dubai(now)})")
                    self.con.execute("INSERT INTO watch_state (queue, told_ts) VALUES (?, ?)", (table, now))
                elif told and not old:
                    self.con.execute("DELETE FROM watch_state WHERE queue = ?", (table,))
            for line in out:                                           # sent before "told" is kept: an alert that could not be sent comes again at the next watch
                if self._alert:
                    self._alert(line)
            self._end()
        except BaseException:
            self._end(False)
            raise
        return out


def put_events(con, rows):
    """Write event rows, as they were (ids kept), into the event_log of a ledger connection, in one transaction. The one place besides `Gateway` that inserts into the log (restore and the A4 rebuild use it)."""
    con.execute("BEGIN IMMEDIATE")
    try:
        con.executemany(f"INSERT INTO event_log (id, {', '.join(COLUMNS)}) VALUES (:id, {', '.join(':' + c for c in COLUMNS)})", rows)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def restore(backup, path, decide=None):
    """Make a ledger file again from a backup alone: every line checked against its chained checksum, the events written as they were, the state computed from them. -> the number of events."""
    if os.path.exists(path):
        raise FileExistsError(f"{path} is there already: a restore never writes over a ledger")
    rows, sha = [], ""
    with open(backup, encoding="utf-8") as f:
        lines = [x for x in f if x.strip()]
    for n, line in enumerate(lines, 1):
        try:
            x = json.loads(line)
            row, said = x["event"], x["sha256"]
        except (ValueError, KeyError, TypeError):
            if n == len(lines):                                        # a last line a kill left half written: every whole event before it is restored
                break
            raise ValueError(f"line {n} of the backup cannot be read: nothing was restored") from None
        sha = _chain(sha, row)
        if sha != said:
            raise ValueError(f"line {n} of the backup does not chain: nothing was restored")
        rows.append(row)
    con = _open(path)
    try:
        put_events(con, rows)
    finally:
        con.close()
    gw = Gateway(path, decide=decide, backup=False)
    try:
        gw.rebuild()
    finally:
        gw.close()
    return len(rows)


COMMANDS = ("selfcheck", "verify-backup", "replay", "watch", "rebuild", "checksum")


A4_COMMANDS = ("selfcheck", "verify-backup", "rebuild")


def _a4(path, cmd, opts):
    """P11 A4: selfcheck, verify-backup and rebuild read the ledger file without opening it as a gateway (no migration, no backup written). rebuild --out NEW makes a new file; bare rebuild is dry."""
    from . import ledger_check
    if cmd == "selfcheck" and opts:
        print("selfcheck takes no option", file=sys.stderr)
        return 2
    if cmd == "selfcheck":
        res = ledger_check.selfcheck(path)
    elif cmd == "verify-backup":
        if "--out" in opts:
            print("verify-backup takes no --out", file=sys.stderr)
            return 2
        res = ledger_check.verify_backup(path, opts.get("--backup"))
    else:
        if "--backup" in opts:
            print("rebuild takes no --backup", file=sys.stderr)
            return 2
        res = ledger_check.rebuild(path, opts.get("--out"))
    print("\n".join(res["lines"]), file=sys.stderr if res["code"] == 2 else sys.stdout)
    return res["code"]


def main(argv=None):
    """python3 -m bifrost.dume <ledger file> <command> [--no-catch-up]. Exit 0 = clean, 1 = something to tell (each line printed), 2 = it could not run. Never makes a ledger file."""
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    opts = {}
    for name in ("--out", "--backup"):                             # A4: an option with a value (a path); read apart so the value is not taken for the ledger file
        if name in args:
            i = args.index(name)
            if i + 1 >= len(args):
                print(f"{name} needs a path", file=sys.stderr)
                return 2
            opts[name], args = args[i + 1], args[:i] + args[i + 2:]
    plain = [a for a in args if not a.startswith("--")]
    flags = [a for a in args if a.startswith("--")]
    if len(plain) == 2 and plain[1] in A4_COMMANDS and not flags:
        return _a4(plain[0], plain[1], opts)
    if len(plain) == 2 and plain[1] == "rebuild" and flags and "--write-table" not in flags:
        print("REFUSED: rebuild with flags rewrites ticket_state from the plain fold and loses keys the log carries; "
              "use `dume LEDGER rebuild` (dry) or `dume LEDGER rebuild --out NEW`; a real table rewrite needs --write-table. Nothing was written. not checked", file=sys.stderr)
        return 2
    if opts or len(plain) != 2 or plain[1] not in COMMANDS or any(f not in ("--no-catch-up", "--write-table") for f in flags) or ("--write-table" in flags and plain[1] != "rebuild"):
        print(f"usage: python3 -m bifrost.dume <ledger file> <{'|'.join(COMMANDS)}> [--no-catch-up]\n"
              "       rebuild takes no flag except --out NEW (A4, writes a new file); `rebuild` with any other flag is REFUSED (it rewrites ticket_state from the plain fold and loses keys);\n"
              "       rebuild --write-table is the explicit opt-in for that rewrite", file=sys.stderr)
        return 2
    path, cmd = plain
    if not os.path.isfile(path):
        print(f"the ledger file {path} is not there", file=sys.stderr)
        return 2
    try:
        gw = Gateway(path, catch_up=not flags)   # --write-table counts as a flag here: no catch-up, as before
    except (sqlite3.Error, OSError, ValueError) as e:
        print(f"the ledger file {path} cannot be opened: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    try:
        if cmd == "selfcheck":
            found = gw.self_check()
            tickets, events = (gw.con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("ticket_state", "event_log"))
            print("\n".join(found) if found else f"self-check: {tickets} ticket(s), {events} event(s), no difference")
            return 1 if found else 0
        if cmd == "verify-backup":
            found = gw.verify_backup()
            events = gw.con.execute("SELECT count(*) FROM event_log").fetchone()[0]
            print("\n".join(found) if found else f"backup: {events} event(s), checksum {gw.checksum()}, the same as the ledger")
            return 1 if found else 0
        if cmd == "replay":
            res = gw.replay()
            print("replay: " + ", ".join(f"{k} {res[k]}" for k in ("applied", "duplicate", "rejected", "conflict")))
            return 1 if res["rejected"] or res["conflict"] else 0
        if cmd == "watch":
            lines = gw.watch()
            for line in lines:
                print(line)
            return 1 if lines else 0
        if cmd == "rebuild":
            live, again = gw.rebuild()
            print(f"rebuild: {len(again)} ticket(s), {'the same as before' if live == again else 'the table was different and is put right'}; ticket_state rewritten from the plain fold (--write-table)")
            return 0 if live == again else 1
        print(gw.checksum())
        return 0
    finally:
        gw.close()


if __name__ == "__main__":
    raise SystemExit(main())
