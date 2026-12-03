"""Stage-1 re-derive: a ticket that is at stage 1 through a READY_CHECK_PASSED with no body_hash (seed_stage wrote 39 of them) gets a TRUTHFUL second ready event that carries the real hash of its stored body.
The event is READY_CHECK_PASSED (row T39 of rules/transitions.json: from 1, to "=", the state does not move), source "rederive", evidence {rederive: <source_id>, replaces: <event id of the hashless ready event>}; never BODY_CHANGED
(that would send the ticket back to 0). The body comes from --bodies (the seed_stage bodies file, {ticket: issue body}) and must pass bifrost.ready.ready_lint and have a five-item section, else refused (exit 1, nothing written).
A ticket whose last ready event already has a hash: nothing to do. A ticket not at stage 1: refused. Dry run on a COPY by default; --apply replays on the copy first and writes only if the copy ends at stage 1 with the hash.
  python3 -m bifrost.rederive --db ledger.sqlite --ts SECONDS --ticket ID[,ID] --bodies FILE [--apply]      (from engine/)
  --kv (with --ticket only): the KV row holds no events, so it prints NOT CHECKED per ticket, exit 2, reads and writes nothing.
Exit: 0 done or nothing to do, 1 refused, 2 bad input or not checked. Never run it on a ledger by hand-editing; it only appends through ledger.submit."""
import argparse
import json
import os
import sqlite3
import sys
import tempfile

from . import regfile, db, kv_ledger, ledger, ready
from .decide import EngineError

SOURCE, ACTOR, ROLE = "rederive", "rederive", "Dum-E"


def _last_ready(con, ticket):
    """-> (event_id, body_hash or None) of the last READY_CHECK_PASSED of the ticket, or None."""
    r = con.execute("SELECT event_id, body FROM event_log WHERE ticket = ? AND kind = 'READY_CHECK_PASSED' ORDER BY seq DESC LIMIT 1", (ticket,)).fetchone()
    if not r:
        return None
    h = json.loads(r["body"]).get("body_hash")
    return r["event_id"], (h if isinstance(h, str) and h.strip() else None)


def _step(con, ticket, ts, body):
    """-> (code, line). Appends the one event to `con` when the ticket qualifies."""
    st = ledger.load_state(con, ticket)
    if st is None:
        return 2, "not checked: ticket %s is not in the ledger" % ticket
    if st["state"] != "1":
        return 1, "refused: %s is at %s, not at stage 1 (nothing written)" % (ticket, st["state"])
    last = _last_ready(con, ticket)
    if last is None:
        return 1, "refused: %s has no READY_CHECK_PASSED event to re-derive (nothing written)" % ticket
    if last[1] is not None:
        return 0, "%s: its ready event already has a body_hash: nothing to do" % ticket
    if not isinstance(body, str):
        return 1, "refused: no stored body for %s in --bodies, so no body_hash: not checked, no body, no hash (nothing written)" % ticket
    ok, _n, codes = ready.ready_lint(body)
    if not ok:
        return 1, "refused: the stored body of %s fails the ready lint (%s) (nothing written)" % (ticket, ", ".join(codes))
    sid = "%s:READY_CHECK_PASSED:rederive:%d" % (ticket, ts)
    ev = ready.ready_passed_event(body, evidence={"rederive": sid, "replaces": last[0]})
    got = ledger.submit(con, {"ticket": ticket, "source": SOURCE, "source_id": sid, "event": ev, "actor": ACTOR, "role": ROLE, "ts": ts}, now=ts)
    if got["status"] == "duplicate":
        return 0, "%s: already re-derived (duplicate, nothing changed)" % ticket
    if got["status"] != "accepted":
        return 1, "refused: %s (nothing written)" % got.get("reason")
    return 0, "%s: READY_CHECK_PASSED re-derived, body_hash %s, still at stage 1 (%s)" % (ticket, ev["body_hash"], got["status"])


def run(path, ts, ticket, bodies, apply=False):
    """-> (exit code, output lines)."""
    if isinstance(ts, bool) or not isinstance(ts, int) or ts <= 0 or not ticket or not os.path.isfile(path) or not isinstance(bodies, dict):
        return 2, ["not checked: needs an existing --db, --ts whole seconds above 0, a ticket and --bodies"]
    try:
        with tempfile.TemporaryDirectory() as d:
            copy = os.path.join(d, "copy.db")
            fd = regfile.open_fd(path)      # opened once, no size cap: a FIFO swapped in after the isfile check is refused; sqlite reads THIS file, not the path again
            con = None
            try:
                src = sqlite3.connect("file:/dev/fd/%d?mode=ro" % fd, uri=True)
                try:
                    con = db.connect(copy)
                    src.backup(con)
                    con = db.migrate(con)
                except BaseException:
                    if con is not None:
                        con.close()      # the copy connection is closed on the error path too
                    raise
                finally:
                    src.close()
            finally:
                os.close(fd)
            try:
                code, line = _step(con, ticket, ts, bodies.get(ticket))
            finally:
                con.close()
        if code or "nothing to do" in line or "already re-derived" in line:
            return code, [line]
        if not apply:
            return 0, [line, "dry run %s: the db was not touched (add --apply)" % ticket]
        con = db.migrate(db.connect(path))
        try:
            code, line = _step(con, ticket, ts, bodies.get(ticket))
        finally:
            con.close()
        return code, [line]
    except (OSError, ValueError, sqlite3.Error, EngineError, ledger.Conflict) as e:
        return 2, ["not checked: %s" % e]


KV_LINE = "NOT CHECKED: the KV ledger holds no events (no READY_CHECK_PASSED body / QA_CHECK_RESULT per head): nothing to re-derive"


def run_kv(kvl, tickets, apply=False):
    """--kv: the one ledger is the KV and its row has no event log, so there is nothing to re-derive. Reads nothing, writes nothing (apply changes nothing). -> (2, one line per ticket)."""
    return 2, ["%s: %s" % (t, KV_LINE) for t in tickets]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db")
    ap.add_argument("--ts")
    ap.add_argument("--ticket", required=True)
    ap.add_argument("--bodies", help="JSON {ticket: issue body}, the seed_stage bodies file")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--kv", action="store_true", help="the ledger is the KV: prints NOT CHECKED per ticket (no events there), exit 2, reads and writes nothing")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if a.kv:
        kvl = kv_ledger.cli_open("rederive")
        if kvl is None:
            return 2
        try:
            code, lines = run_kv(kvl, [x.strip() for x in a.ticket.split(",") if x.strip()], apply=a.apply)
        finally:
            kvl.close()
        for ln in lines:
            print(ln, file=sys.stderr)
        return code
    if not (a.db and a.ts and a.bodies):
        ap.error("--db, --ts and --bodies are required without --kv")
    try:
        ts = int(a.ts)
        bodies = json.loads(regfile.read_regular_text(a.bodies))
        if not isinstance(bodies, dict):
            raise ValueError("the bodies file is not a JSON object {ticket: body}")
    except (OSError, ValueError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    worst = 0
    for t in [x.strip() for x in a.ticket.split(",") if x.strip()]:
        code, lines = run(a.db, ts, t, bodies, apply=a.apply)
        for ln in lines:
            print(ln, file=sys.stderr if code == 2 else sys.stdout)
        worst = max(worst, code)
    return worst


if __name__ == "__main__":
    sys.exit(main())
