"""W3-1 and W3-3: the ledger. An event stream in gives the expected states; the same stream twice changes nothing; the bad cases are refused and logged, never half written."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bifrost import db, decide, ledger

ROOT = Path(__file__).resolve().parents[2]


def env(t, sid, typ, ts=1000, **extra):
    if typ == "READY_CHECK_PASSED":
        extra.setdefault("body_hash", "h0")      # the writer refuses a ready event with no hash
    ev = {"type": typ, **extra}
    return {"ticket": t, "source": "gh", "source_id": sid, "event": ev, "actor": "builder-login", "role": "Builder", "ts": ts}


STREAM = [env("T1", "1", "TICKET_CREATED"), env("T1", "2", "READY_CHECK_PASSED", 1100), env("T1", "3", "BUILD_ENTRY_CHECKED", 1200, result="pass"),
          env("T1", "4", "BUILD_EXIT_CHECKED", 1300, result="pass")]


class Ledger(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def feed(self, stream=STREAM):
        return [ledger.submit(self.con, e) for e in stream]

    def count(self, table="event_log"):
        return self.con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_a_stream_gives_the_expected_state(self):
        self.assertEqual([o["status"] for o in self.feed()], ["accepted"] * 4)
        r = self.con.execute("SELECT seq, stage, work_state FROM ticket_state WHERE ticket='T1'").fetchone()
        self.assertEqual(tuple(r), (4, 3, "active"))

    def test_the_same_stream_twice_changes_nothing(self):
        self.feed()
        before = [tuple(r) for r in self.con.execute("SELECT * FROM ticket_state")], self.count()
        self.assertEqual([o["status"] for o in self.feed()], ["duplicate"] * 4)
        self.assertEqual(([tuple(r) for r in self.con.execute("SELECT * FROM ticket_state")], self.count()), before)

    def test_an_id_reused_with_other_content_is_refused_and_logged(self):
        self.feed()
        out = ledger.submit(self.con, env("T1", "2", "HOLD_SET", 1100))
        self.assertEqual(out["status"], "rejected")
        self.assertEqual((self.count(), self.count("rejected")), (4, 1))

    def test_a_move_the_engine_refuses_is_logged_and_not_applied(self):
        self.feed(STREAM[:1])
        out = ledger.submit(self.con, env("T1", "9", "MERGED", 1500))
        self.assertEqual(out["status"], "rejected")
        self.assertEqual((self.count(), self.count("rejected"), ledger.load_state(self.con, "T1")["state"]), (1, 1, "0"))

    def test_compare_and_append_refuses_a_stale_write(self):
        self.feed(STREAM[:2])
        with self.assertRaises(ledger.Conflict):
            ledger.submit(self.con, dict(env("T1", "5", "BODY_CHANGED", 1300), expect_seq=1))
        self.assertEqual(self.count(), 2)
        self.assertEqual(ledger.submit(self.con, dict(env("T1", "5", "BODY_CHANGED", 1300), expect_seq=2))["status"], "accepted")

    def test_a_github_fact_outside_the_pipeline_is_recorded_flagged(self):
        self.feed(STREAM[:3])
        out = ledger.submit(self.con, env("T1", "7", "MERGED", 1500))
        self.assertEqual(out["status"], "accepted")
        self.assertEqual(self.con.execute("SELECT outside_pipeline FROM event_log WHERE seq = 4").fetchone()[0], 1)
        self.assertEqual(ledger.load_state(self.con, "T1")["state"], "5")

    def test_a_malformed_envelope_inside_an_open_transaction_is_refused_and_logged_not_none(self):
        self.con.execute("BEGIN")
        out = ledger.submit(self.con, {"ticket": "T1"})
        self.con.execute("COMMIT")
        self.assertEqual(out["status"], "rejected")
        self.assertEqual((self.count(), self.count("rejected")), (0, 1))

    def test_a_role_that_is_not_listed_is_refused_and_logged(self):
        out = ledger.submit(self.con, dict(STREAM[0], role="Someone"))
        self.assertEqual((out["status"], self.count(), self.count("rejected")), ("rejected", 0, 1))

    def test_the_database_refuses_to_change_or_remove_an_event(self):
        self.feed(STREAM[:1])
        for sql in ("UPDATE event_log SET kind = 'X'", "DELETE FROM event_log"):
            with self.assertRaises(Exception):
                self.con.execute(sql)
        self.assertEqual(self.count(), 1)

    def test_a_failed_engine_writes_nothing(self):
        with mock.patch.object(ledger, "decide", side_effect=decide.EngineError("down")):
            with self.assertRaises(decide.EngineError):
                ledger.submit(self.con, STREAM[0])
        self.assertEqual((self.count(), self.con.in_transaction), (0, False))

    def test_the_inbox_replays_in_order_once_and_the_alert_fires_after_15_minutes(self):
        for e in STREAM:
            ledger.inbox_put(self.con, f"gh:{e['source_id']}", e, 5000)
        ledger.inbox_put(self.con, "gh:1", STREAM[0], 5000)
        self.assertEqual(ledger.queue_alerts(self.con, 5000 + 899), [])
        self.assertEqual(ledger.queue_alerts(self.con, 5000 + 901), ["inbox"])
        self.assertEqual(ledger.queue_alerts(self.con, 5000 + 1200), [])
        self.assertEqual(ledger.drain_inbox(self.con, 6000), 4)
        self.assertEqual((ledger.drain_inbox(self.con, 6001), self.count()), (0, 4))
        self.con.execute("DELETE FROM outbox WHERE idem_key LIKE '%:seq%'")      # the drained moves left their board orders pending in the outbox (P0): clear them so the inbox alert is tested alone
        self.assertEqual(ledger.queue_alerts(self.con, 7000), [])

    def test_a_malformed_envelope_in_the_inbox_is_listed_and_the_drain_goes_on(self):
        ledger.inbox_put(self.con, "gh:bad", {"ticket": "T1"}, 5000)
        ledger.inbox_put(self.con, "gh:1", STREAM[0], 5000)
        self.assertEqual(ledger.drain_inbox(self.con, 6000), 2)
        rows = [tuple(r) for r in self.con.execute("SELECT event_id, status FROM inbox ORDER BY id")]
        self.assertEqual(rows, [("gh:bad", "rejected"), ("gh:1", "done")])
        self.assertEqual((self.count(), self.count("rejected")), (1, 1))

    def test_the_daily_recompute_equals_the_live_table_and_finds_a_change(self):
        self.feed()
        self.assertEqual(ledger.recompute(self.con), [])
        bad = json.dumps({"state": "2", "work": "active", "done_check_failed": False})
        self.con.execute("UPDATE ticket_state SET state = ? WHERE ticket = 'T1'", (bad,))
        self.assertEqual(len(ledger.recompute(self.con)), 1)
        self.con.execute("UPDATE ticket_state SET state = ? WHERE ticket = 'T1'", (json.dumps(ledger.load_state(self.con, "T1") | {"state": "3"}),))
        self.assertEqual(ledger.recompute(self.con), [])
        self.con.execute("UPDATE ticket_state SET work_state = 'hold', seq = 9 WHERE ticket = 'T1'")      # a column that no longer matches the log is a difference too
        self.assertEqual(len(ledger.recompute(self.con)), 1)

    def test_a_ticket_whose_events_are_all_refused_on_replay_is_reported_not_a_crash(self):
        self.feed()
        # a ticket in the log whose only event the engine refuses (READY_CHECK_PASSED with no TICKET_CREATED before it): the replay has no state
        self.con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, content_sha, writer) "
                         "SELECT 'T2', 1, 'gh:r2', source, 'r2', kind, body, stage, actor, role, ts, time_dubai, 'r2sha', writer FROM event_log WHERE event_id = 'gh:2'")
        out = ledger.recompute(self.con)
        self.assertEqual(len(out), 1)
        self.assertIn("T2: event 1 is refused on replay", out[0])

    def test_a_wrong_node_version_is_an_engine_error(self):
        with tempfile.TemporaryDirectory() as d:
            x = Path(d, "engine", "xstate")
            x.mkdir(parents=True)
            for f in ("decide.mjs", "transitions.mjs"):
                shutil.copy(ROOT / "engine" / "xstate" / f, x / f)
            os.symlink(ROOT / "engine" / "xstate" / "node_modules", x / "node_modules")
            Path(d, "rules").mkdir()
            shutil.copy(ROOT / "rules" / "transitions.json", Path(d, "rules"))
            Path(d, ".nvmrc").write_text("99.0.0\n")
            with mock.patch.object(decide, "XDIR", x):
                with self.assertRaises(decide.EngineError) as c:
                    decide.decide(None, {"type": "TICKET_CREATED"})
        self.assertIn("not the pinned v99.0.0", str(c.exception))


if __name__ == "__main__":
    unittest.main()
