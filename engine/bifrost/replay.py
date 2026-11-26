"""The fold that derives a ticket row from its events, and the rebuild check (item 1.5).

SCAFFOLD: the event vocabulary here is the minimum a rebuild test needs (`set` merges fields into the snapshot, `flag`
sets a flag, a to_state of S0 to S4 moves the stage; S5 to S7 never do: 6.8, only the engine derives 5 from the evidence). The real state engine (item 1.8) replaces `apply_to_row`; the rebuild test
does not change because it only needs: the same events, folded in seq order, give the same rows.
No clock is read anywhere in this file: every time comes from the event (`ts`), so replay is independent of when it runs.
"""
import json

from .common import frozen_at
from .db import canon
from .xengine import view

# Stage number of a state name (stages 0 to 7 of the design since the renumber of 24-11); a state not listed here keeps the stage it had.
STAGE_OF = {"S0": 0, "S1": 1, "S2": 2, "S3": 3, "S4": 4, "S5": 5, "S6": 6, "S7": 7}
HELD_FROM = 5      # 6.8: stage 5 (Ready to merge) and above are never set from a to_state
TO_STATE_NO_PROOF = ("held below 5: to_state %s is no proof of stage %d; stage 5 needs a read APPROVE by a non-author reader on the exact head, "
                     "Tests passed success on that head and the gate 0-4 evidence, which only the engine derives (6.8)")


def apply_to_row(row, ticket, event, ts, to_state):
    """-> the new tickets row (a dict of the table's columns) after one event."""
    snap = json.loads(row["snapshot"]) if row else {}
    flags = json.loads(row["flags"]) if row else {}
    stage = row["stage"] if row else 0
    since = row["state_since"] if row else ts
    version = (row["version"] if row else 0) + 1
    blocked = row.get("blocked_by") if row else None
    for k, v in (event.get("set") or {}).items():
        snap[k] = v
    for k, v in (event.get("flag") or {}).items():
        flags[k] = v
    if to_state is not None and to_state in STAGE_OF and STAGE_OF[to_state] >= HELD_FROM:      # 6.8 (Wanda 12:02): a to_state is no proof; the row stays below 5 and says what is missing
        blocked = TO_STATE_NO_PROOF % (to_state, STAGE_OF[to_state])
    elif to_state is not None and to_state in STAGE_OF:
        blocked = None
        if STAGE_OF[to_state] != stage:
            stage = STAGE_OF[to_state]
            since = ts
    return {"ticket": ticket, "snapshot": canon(snap), "stage": stage, "flags": canon(flags), "state_since": since, "version": version, "blocked_by": blocked}


def table_rows(con):
    return [dict(r) for r in con.execute("SELECT ticket, snapshot, stage, flags, state_since, version FROM tickets ORDER BY ticket")]


def rebuild(con):
    """Drop `tickets`, make it again from its own saved definition, and replay every event in seq order."""
    ddl = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='tickets'").fetchone()[0]
    con.execute("BEGIN IMMEDIATE")
    try:
        con.execute("DROP TABLE tickets")
        con.execute(ddl)
        rows = {}
        for e in con.execute("SELECT ticket, event, ts, to_state FROM events ORDER BY seq"):
            rows[e["ticket"]] = apply_to_row(rows.get(e["ticket"]), e["ticket"], json.loads(e["event"]), e["ts"], e["to_state"])
        for r in rows.values():
            con.execute("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version, blocked_by) VALUES (:ticket,:snapshot,:stage,:flags,:state_since,:version,:blocked_by)", r)
        con.execute("COMMIT")
    except BaseException:      # an interrupt too: never a transaction left open
        con.execute("ROLLBACK")
        raise


def mismatches(before, after):
    """Every difference between two lists of ticket rows, as readable strings (empty = identical). A row that ledger.rebuild could not make from its log (R2) is one, whatever was stored before."""
    out = []
    b = {r["ticket"]: r for r in before}
    a = {r["ticket"]: r for r in after}
    for t in sorted(set(b) | set(a)):
        if t not in a:
            out.append(f"{t}: missing after the rebuild")
        elif t not in b:
            out.append(f"{t}: only after the rebuild")
        else:
            stopped = frozen_at(view(json.loads(a[t]["snapshot"])) or {})
            out += [f"{t}: {stopped}"] if stopped else []
            for col in b[t]:
                if b[t][col] != a[t][col]:
                    out.append(f"{t}.{col}: live {b[t][col]!r} != rebuilt {a[t][col]!r}")
    return out
