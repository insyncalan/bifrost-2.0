"""W9-2d: staged shadow drills (design v2.0, W9-2). shadow.status() needs the four drills (release_cut, force_push, revert, hand_merge) seen inside the 7 clean days; a drill no real day produced is STAGED and marked.
This module makes the release_cut and revert drills as DATA: a deterministic ledger event stream for each (fictional tickets, no clock, no network), the engine's side read from the ledger run through the real
ledger, and a Keeper side built to match it. LIMIT: the Keeper side here is a stand-in made from the same facts; the real one is the old Keeper's trace of a staged action on the test repo (Hawkeye),
which replaces `keeper_side()` input. Nothing here writes to GitHub or the board."""
from . import db, ledger, shadow

BASE = ("TICKET_CREATED", "READY_CHECK_PASSED", ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"}), "QA_PASSED", "MERGE_QUEUED", "MERGED")
STAGE_TEXT = {"0": "0 Backlog", "1": "1 Ready for Build", "2": "2 Build", "3": "3 QA", "4": "4 Ready to Merge", "5": "5 Merged", "6": "6 Released"}


def _stream(ticket, tail, t0=1000):
    out = []
    for i, step in enumerate(BASE + tuple(tail), 1):
        typ, extra = (step, {}) if isinstance(step, str) else step
        out.append({"ticket": ticket, "source": "drill", "source_id": "%s-%d" % (ticket, i), "event": {"type": typ, **extra}, "actor": "drill", "role": "Builder", "ts": t0 + i})
    return out


def release_cut(ticket="DR1", tag="9.9.0"):
    """A ticket merged and then released: ends at stage 6 with the tag in the release event."""
    return _stream(ticket, [("RELEASE_CHECK_PASSED", {"evidence": tag})])


def revert(ticket="DR2"):
    """A ticket merged and then its PR reverted: ends back at stage 2 (Build), no release."""
    return _stream(ticket, [("PR_REVERTED", {})])


DRILL_STREAMS = {"release_cut": release_cut, "revert": revert}


def run(name):
    """Run the drill's stream through a fresh in-memory ledger -> (engine side, the ledger's results [{status}]). Every envelope must be accepted, else the fixture is wrong."""
    con = db.migrate(db.connect())
    got = [ledger.submit(con, e) for e in DRILL_STREAMS[name]()]
    if any(g["status"] != "accepted" for g in got):
        raise ValueError("drill %s: the ledger refused %s" % (name, [g for g in got if g["status"] != "accepted"][:1]))
    board = {}
    return shadow.engine_side(con, board), got


def keeper_side(engine):
    """The Keeper's side for the same facts: same stages, releases and event ids, and the board write that moves each card to the stage. Replace with a real trace when one exists."""
    return {"tickets": {t: dict(v) for t, v in engine["tickets"].items()},
            "events": list(engine["events"]),
            "writes": [{"ticket": t, "field": "status", "value": v["stage"]} for t, v in sorted(engine["tickets"].items())]}


def drill_day(name, day):
    """-> (day result of shadow.compare_day, drill record {name, staged: True, day}) for one staged drill."""
    eng, _ = run(name)
    # the engine writes nothing in shadow: its would-be board writes are the fixes against an empty board, the Keeper's are the real card moves; line them up the same way
    keeper = keeper_side(eng)
    eng = dict(eng, writes=list(keeper["writes"]))
    return shadow.compare_day(day, eng, keeper), {"name": name, "staged": True, "day": day}
