"""Plan item 1.11: the work-state columns on `tickets` (migration 0004), written from the stored state, rebuilt by replay; `stage` stays a separate derived column.
LIMIT: this pins the columns and what the ledger writes in them; the meaning of each work_state is test_work_state_1_12. Scratch databases only."""
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

NAMES = ["work_state", "work_state_since", "evidence_at", "hold_by", "hold_why", "hold_release_condition", "hold_since", "waiting_on_target", "waiting_on_since", "waiting_on_set_by"]
NONE = {c: None for c in NAMES[3:]}


def store(con, t, ticket="T1"):
    for n, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        assert r["status"] in ("accepted", "duplicate"), r
    return cols(con, ticket)


def cols(con, ticket="T1"):
    return dict(con.execute(f"SELECT stage, {', '.join(NAMES)} FROM tickets WHERE ticket=?", (ticket,)).fetchone())


class TheMigration(unittest.TestCase):
    def test_a_new_database_has_the_ten_columns_and_stage_is_its_own(self):
        info = {r["name"]: r for r in db.migrate(db.connect()).execute("PRAGMA table_info(tickets)")}
        self.assertTrue(set(NAMES) <= set(info))
        self.assertEqual((info["stage"]["type"], info["work_state"]["type"]), ("INTEGER", "TEXT"))
        self.assertEqual(list(ledger.WORK_COLS), NAMES)

    def test_an_existing_database_takes_the_migration_and_its_rows_read_queued(self):
        with tempfile.TemporaryDirectory() as tmp:
            for f in sorted(db.MIGRATIONS.glob("000[123]*.sql")):
                shutil.copy(f, tmp)
            con = db.migrate(db.connect(), tmp)
            con.execute("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version) VALUES ('OLD', '{}', 3, '{}', 5, 1)")
            con.executescript((db.MIGRATIONS / "0004_work_state.sql").read_text())
            self.assertEqual(cols(con, "OLD"), {"stage": 3, "work_state": "queued", "work_state_since": 0, "evidence_at": None, **NONE})

    def test_the_database_refuses_what_the_design_does_not_allow(self):
        con = db.migrate(db.connect())
        con.execute("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version) VALUES ('T', '{}', 2, '{}', 5, 1)")
        for bad in ("work_state='sleeping'", "work_state='hold'", "hold_since=5", "work_state='hold', hold_since=5, hold_by='Wanda'", "work_state='waiting_on'",
                    "work_state='waiting_on', waiting_on_target='x', waiting_on_since=1"):
            with self.subTest(bad=bad), self.assertRaises(sqlite3.IntegrityError):
                con.execute(f"UPDATE tickets SET {bad} WHERE ticket='T'")
        con.execute("UPDATE tickets SET work_state='hold', hold_since=5, hold_by='Human' WHERE ticket='T'")
        for stage in range(8):                                             # the two columns are independent: any stage goes with any work_state
            con.execute("UPDATE tickets SET stage=? WHERE ticket='T'", (stage,))


class WhatTheLedgerWrites(unittest.TestCase):
    def test_queued_then_active_with_the_evidence_time(self):
        con = db.migrate(db.connect())
        t = XT(2)
        self.assertEqual({k: store(con, t)[k] for k in ("stage", "work_state", "evidence_at")}, {"stage": 2, "work_state": "queued", "evidence_at": None})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 100})
        got = store(con, t)
        self.assertEqual((got["work_state"], got["evidence_at"], got["work_state_since"]), ("active", t.ts, t.ts))

    def test_a_hold_is_written_whole_and_cleared_whole(self):
        con = db.migrate(db.connect())
        t = XT(2)
        t.do("Human", {"kind": "SET_HOLD", "why": "waits for the Head", "release_condition": "#1602 pushed"})
        got = store(con, t)
        self.assertEqual([got[c] for c in NAMES[3:7]], ["Human", "waits for the Head", "#1602 pushed", t.ts])
        self.assertEqual((got["stage"], got["work_state"]), (2, "hold"))
        t.do("Head", {"kind": "CLEAR_HOLD", "reason": "pushed"})
        self.assertEqual({c: store(con, t)[c] for c in NAMES[3:]}, NONE)

    def test_the_old_hold_event_is_a_hold_with_no_named_role(self):
        con = db.migrate(db.connect())
        t = XT(2)
        t.do("Head", {"kind": "HOLD", "reason": "freeze"})
        got = store(con, t)
        self.assertEqual((got["work_state"], got["hold_by"], got["hold_why"], got["hold_since"]), ("hold", None, "freeze", t.ts))

    def test_a_wait_is_written_and_stays_written_under_a_hold(self):
        con = db.migrate(db.connect())
        t = XT(2)
        t.do("Head", {"kind": "SET_WAITING_ON", "target": "#1602 push", "since": 1700000000, "set_by": "Head"})
        self.assertEqual([store(con, t)[c] for c in ("work_state", *NAMES[7:])], ["waiting_on", "#1602 push", 1700000000, "Head"])
        t.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"})
        got = store(con, t)
        self.assertEqual((got["work_state"], got["waiting_on_target"]), ("hold", "#1602 push"))

    def test_the_rebuild_gives_the_same_columns_and_wipes_a_hand_edit(self):
        con = db.migrate(db.connect())
        t = XT(3)
        t.do("Head", {"kind": "SET_WAITING_ON", "target": "#1594", "since": 7, "set_by": "Head"})
        t.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"})
        want = store(con, t)
        con.execute("UPDATE tickets SET hold_why='typed by hand', waiting_on_target='#9'")
        ledger.rebuild(con, XE)
        self.assertEqual(cols(con), want)
        with self.assertRaises(sqlite3.IntegrityError):                    # the rules survive the rebuild (it drops and remakes the table)
            con.execute("UPDATE tickets SET work_state='sleeping'")

    def test_a_state_stored_before_work_state_existed_still_writes_a_row(self):
        stored = json.loads(json.dumps(XT(2)._st))
        for k in ("work_state", "work_state_since", "evidence_ts", "waiting_on", "stalled"):
            stored["context"].pop(k)
        self.assertEqual({c: ledger.row_for("T", stored)[c] for c in NAMES}, {"work_state": "queued", "work_state_since": 0, "evidence_at": None, **NONE})
        stored["context"]["held"] = {"reason": "old", "since": 9}
        self.assertEqual([ledger.row_for("T", stored)[c] for c in ("work_state", "hold_why", "hold_since")], ["hold", "old", 9])


if __name__ == "__main__":
    unittest.main()
