"""Stage-1 re-derive: a ticket that is at stage 1 through a READY_CHECK_PASSED with no body_hash (seed_stage wrote 39 of them) gets a TRUTHFUL second ready event that carries the real hash of its stored body.
The event is READY_CHECK_PASSED (row T39 of rules/transitions.json: from 1, to "=", the state does not move), source "rederive", evidence {rederive: <source_id>, replaces: <event id of the hashless ready event>}; never BODY_CHANGED
(that would send the ticket back to 0). The body comes from --bodies (the seed_stage bodies file, {ticket: issue body}) and must pass bifrost.ready.ready_lint and have a five-item section, else refused (exit 1, nothing written).
A ticket whose last ready event already has a hash: nothing to do. A ticket not at stage 1: refused. Dry run on a COPY by default; --apply replays on the copy first and writes only if the copy ends at stage 1 with the hash.
  python3 -m bifrost.rederive --kv --ticket ID[,ID] [--apply]      (from engine/)
  Row 2336 slice 6: the SQLite --db path (run, the copy replay, --ts, --bodies) is retired: --db is REFUSED (one line on stderr, exit 2, nothing opened); the text above is history.
  --kv (with --ticket only): the KV row holds no events, so it prints NOT CHECKED per ticket, exit 2, reads and writes nothing.
Exit: 0 done or nothing to do, 1 refused, 2 bad input or not checked. Never run it on a ledger by hand-editing; it only appends through ledger.submit."""
import argparse
import sys

from . import kv_ledger

SOURCE, ACTOR, ROLE = "rederive", "rederive", "Dum-E"
DB_RETIRED = "REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing opened, nothing written"


KV_LINE = "NOT CHECKED: the KV ledger holds no events (no READY_CHECK_PASSED body / QA_CHECK_RESULT per head): nothing to re-derive"


def run_kv(kvl, tickets, apply=False):
    """--kv: the one ledger is the KV and its row has no event log, so there is nothing to re-derive. Reads nothing, writes nothing (apply changes nothing). -> (2, one line per ticket)."""
    return 2, ["%s: %s" % (t, KV_LINE) for t in tickets]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db")
    ap.add_argument("--ts", help="unused since the SQLite path went (row 2336); still accepted so an old command line parses")
    ap.add_argument("--ticket", required=True)
    ap.add_argument("--bodies", help="unused since the SQLite path went (row 2336); still accepted so an old command line parses")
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
    if a.db:
        print(DB_RETIRED, file=sys.stderr)
        return 2
    print("NOT CHECKED: --kv is required (the SQLite --db path is retired, row 2336), nothing opened, nothing written", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
