"""Seed a tick fixture's ledger through the real engine: the tick takes in with engine_gate.decide, so a ledger the default fold wrote has no engine state and a forced stage is
not a move. `gateway` is the real-decide Gateway; `to_stage_2` (and TO_STAGE_3, the (kind, body) moves to QA, for a fixture that appends its own) make the ticket reach Build with the legal moves (T01, T03, T07), the way a real ticket does."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bifrost import dume, engine_gate  # noqa: E402

_TO_STAGE_2 = (("READY_CHECK_PASSED", {}), ("BUILD_ENTRY_CHECKED", {"result": "pass"}))
TO_STAGE_3 = _TO_STAGE_2 + (("BUILD_EXIT_CHECKED", {"result": "pass"}),)


def gateway(path, now):
    return dume.Gateway(path, now=now, decide=engine_gate.decide)


def to_stage_2(gw, ticket, ts, source="engine"):
    """Append the moves after TICKET_CREATED that reach stage 2; ts is the first timestamp, one second apart. -> the last ts used."""
    return _moves(gw, ticket, ts, source, _TO_STAGE_2)


def _moves(gw, ticket, ts, source, moves):
    for n, (kind, body) in enumerate(moves, 1):
        got = gw.append({"ticket": ticket, "seq": gw.last_seq(ticket) + 1, "source": source, "source_id": "%s-move-%d" % (ticket, n), "event": dict(body, kind=kind),
                         "actor": "dume-bot", "role": "Engine", "ts": ts + n})
        assert got["status"] == "accepted", got
    return ts + len(moves)
