"""Shared helpers of the P0 board-writer tests: a ledger in memory, a stream to a stage, a fake Dum-E client, a fake notifier. Nothing here touches a live board."""
import json

from bifrost import db, ledger

OPTS = {"status": {"0 Backlog": "o0", "1 Ready for Build": "o1", "2 Build": "o2", "3 QA": "o3", "4 Ready to Merge": "o4", "4 Rework": "o4r", "5 Merged": "o5", "6 Released": "o6"},
        "team": {"Stark": "tm_stark", "Banner": "tm_banner"}}
FIELDS = {"status": 11, "team": 13, "release": 12}
ITEMS = {"T1": "PVTI_1", "T2": "PVTI_2"}
STEPS = [("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {"body_hash": "h"}), ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"}),
         ("QA_PASSED", {}), ("MERGED", {}), ("RELEASE_CHECK_PASSED", {})]


def mem():
    return db.migrate(db.connect())


def env(t, n, typ, **extra):
    return {"ticket": t, "source": "gh", "source_id": "%s-%d" % (t, n), "event": {"type": typ, **extra}, "actor": "x", "role": "Builder", "ts": 1000 + n}


def move(con, t, n):
    """Submit step n (0-based) of STEPS for ticket t."""
    typ, extra = STEPS[n]
    return ledger.submit(con, env(t, n, typ, **extra), writer="Builder")


def orders(con, kind="BOARD_SET"):
    return [(r["ticket"], json.loads(r["payload"]), r["idem_key"]) for r in con.execute("SELECT ticket, payload, idem_key FROM outbox WHERE kind = ? ORDER BY id", (kind,))]


class Fake:
    """Dum-E client: records every call and keeps the board it would hold: {item_id: {field_id: option_id}}."""
    def __init__(self):
        self.calls, self.board = [], {}

    def __call__(self, op, pl, key):
        self.calls.append((op, pl, key))
        self.board.setdefault(pl["item_id"], {})[pl["field_id"]] = pl["value"]
        return {"status": "done"}


class Notifier:
    def __init__(self):
        self.msgs = []

    def __call__(self, ticket, reason):
        self.msgs.append((ticket, reason))
