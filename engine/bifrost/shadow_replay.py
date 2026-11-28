"""P9b-08: the shadow stage map, replayed. stages(ledger_path) -> {ticket: stage} for drift_job.compare_hour, computed by the state engine: the shadow ledger's event_log is folded, in order
(per ticket by seq), through engine_gate.decide into a SCRATCH ledger in a temp dir; the stage is read from the scratch ticket_state (the same text as drift_job.ledger_rows). The shadow ledger
is only copied and is never written; TIMES: the ORDER is ticket, seq only (ts is not an order key), but each event's own ts is still passed to the engine (decide reads it as the ticket's "since"), and the scratch clock is max(ts of all rows)+1 so no source ts counts as ahead of the clock; SEQ: the scratch renumbers seq per ticket (last accepted + 1), so a gap or a refused record in the source leaves no gap in the scratch; the scratch is removed after the run (its path is kept in SCRATCH_PATHS for the tests).
A ticket with no engine state after the replay is seed only when its log holds SEEDED_FROM_OLD_LEDGER (the engine refuses that record for a ticket it does not hold, and a stage that only an
envelope names is never a move): it is left out of the map, never filled with the seeded stage (the delegate's ruling 28-11), and log_lines() gives one explained line for it and a count line.
An event the transition list refuses is listed in the result ("refused"), the ticket keeps its last accepted stage. No Node at the pinned version, a missing, empty or unreadable ledger: None = NOT CHECKED,
never an empty map: replay() is None too when events gave no ticket a state. An engine fault mid-fold (engine_gate raises Unavailable, ValueError/KeyError/TypeError of its answer included) is None, never a partial map. LIMITS: two Node calls a move, slow for a long log; the stage text of a ticket in a board-named sub state is the ledger_rows text."""
import os
import shutil
import sqlite3
import tempfile

from . import drift_job, dume, engine_gate

NOTE = "replay of the shadow events through the engine"
SEED_ONLY = "seed only, no engine history"
SEED_KIND = "SEEDED_FROM_OLD_LEDGER"
LAST_FAULT = None       # why the last fold() was None after an engine or file fault: "Class: message", one escaped line (None after a clean run or when the file held no event); read by hourly for the NOT CHECKED line
SCRATCH_PATHS = []      # the scratch ledgers made by this process (test seam: they are gone after each run)


def _events(path, scratch):
    """All event rows of the shadow ledger, per ticket by seq, read from a COPY of the file (and its -wal) in the scratch dir: the original is never opened, so no -shm or -wal appears beside it.
    None when the file is missing, not a database or holds no event."""
    if not os.path.isfile(path):
        return None
    try:
        copy = os.path.join(scratch, "copy.db")
        for suffix in ("", "-wal"):
            if os.path.exists(path + suffix):
                shutil.copyfile(path + suffix, copy + suffix)
        con = sqlite3.connect(copy)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute("SELECT * FROM event_log ORDER BY ticket, seq").fetchall()
        finally:
            con.close()
    except (sqlite3.Error, OSError):
        return None
    return rows or None


def replay(path):
    """The result of fold() or None (NOT CHECKED) when the map is empty: events that gave no ticket a state (a seed-only ledger, every event refused) are not a clean map."""
    res = fold(path)
    return res if res and res["stages"] else None


def _fault(e):
    return f"{type(e).__name__}: {str(e)[:300]}".encode("unicode_escape").decode("ascii")


def fold(path):
    """The full result, an empty "stages" included (hourly keeps the count line of a seed-only ledger). -> {"stages": {ticket: stage}, "seed_only": [ticket], "refused": [(ticket, kind, reason)]} or None (NOT CHECKED)."""
    global LAST_FAULT
    LAST_FAULT = None
    scratch = tempfile.mkdtemp(prefix="shadow-replay-")
    SCRATCH_PATHS.append(os.path.join(scratch, "scratch.db"))
    try:
        rows = _events(path, scratch)
        if rows is None:
            return None
        gw = dume.Gateway(SCRATCH_PATHS[-1], now=lambda: max(r["ts"] for r in rows) + 1, decide=engine_gate.decide, backup=False, catch_up=False, durable=False)
        try:
            refused = []
            for r in rows:
                if r["kind"] == SEED_KIND:      # no row of the transition list: the engine would refuse it, and a refusal line for it would eat the 20-line cap
                    continue
                env = dume._envelope(r)
                env["seq"] = gw.last_seq(env["ticket"]) + 1      # a refused record leaves no number behind
                got = gw.append(env)
                if got["status"] == "rejected":
                    refused.append((env["ticket"], env["event"]["kind"], got["reason"]))
            stages = {t: v["stage"] for t, v in drift_job.ledger_rows(gw).items()}
        finally:
            gw.close()
    except (dume.Unavailable, sqlite3.Error, OSError) as e:      # decider.WrongNode arrives as Unavailable
        LAST_FAULT = _fault(e)
        return None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    seeded = sorted({r["ticket"] for r in rows if r["kind"] == SEED_KIND} - set(stages))
    return {"stages": stages, "seed_only": seeded, "refused": [x for x in refused if x[0] not in seeded]}


def stages(path):
    """{ticket: stage} replayed by the engine, or None (NOT CHECKED)."""
    res = replay(path)
    return None if res is None else res["stages"]


def note(res):
    return f"{NOTE}; {len(res['seed_only'])} tickets left out as seed only"


def log_lines(res, hour):
    """Drift-log lines of one replay (diff shaped, no "line" key, so daily_count does not take them for a NOT CHECKED read): a count line, one explained line per seed-only ticket, one line for the refused events."""
    def line(key, reason, ticket=None, kind="shadow_replay"):
        return {"key": f"shadow-replay:{key}:{hour}", "ticket": ticket, "field": "stage", "reason": reason, "action": "none", "kind": kind, "explained": True, "hour": hour}
    out = [line("count", f"history {len(res['stages'])}, seed-only {len(res['seed_only'])}")]
    out += [line("seed-only:" + t, SEED_ONLY, t) for t in res["seed_only"]]
    if res["refused"]:
        out.append(dict(line("refused", f"{len(res['refused'])} events refused by the transition list: " + "; ".join(f"{t} {k}" for t, k, _ in res["refused"][:20]), kind="shadow_replay_refused"), explained=False))
    return out
