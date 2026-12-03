"""G11 (row 2065): a failed QA gate orders the PR back to draft and a ticket comment (two outbox rows, one key each); BUILD_STOPPED plans a bundle path under the state folder.
Orders only: nothing is sent to GitHub and no process is started. The Dum-E op that carries out PR_SET_DRAFT is not built here (AP7 is the tooling owner's)."""
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from bifrost import db, gate_fail_orders as gfo

HEAD = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
FAILED = {"type": "QA_FAILED", "ticket": "2065", "head_sha": HEAD}


def rows(con):
    return [dict(r) for r in con.execute("SELECT ticket, kind, payload, idem_key FROM outbox ORDER BY id")]


class Orders(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def test_a_failed_gate_writes_one_set_draft_row(self):
        gfo.order_failed_gate(self.con, FAILED, 77, ["ci", "server"], now=5)
        got = [r for r in rows(self.con) if r["kind"] == "PR_SET_DRAFT"]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["idem_key"], "PR_SET_DRAFT:2065:a1b2c3d4")
        self.assertEqual(got[0]["ticket"], "2065")
        self.assertEqual(json.loads(got[0]["payload"])["pr"], 77)

    def test_a_failed_gate_writes_one_ticket_comment_row(self):
        gfo.order_failed_gate(self.con, FAILED, 77, ["ci", "server"], now=5)
        got = [r for r in rows(self.con) if r["kind"] == "TICKET_COMMENT"]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["idem_key"], "TICKET_COMMENT:2065:a1b2c3d4:QA_FAILED")
        body = json.loads(got[0]["payload"])["body"]
        self.assertEqual(body, "Gate failed on a1b2c3d4: ci, server. PR set back to draft.")
        self.assertLessEqual(len(body), 600)
        long = gfo.order_failed_gate(db.migrate(db.connect()), FAILED, 77, ["x" * 50] * 30, now=5)
        self.assertLessEqual(len(long[1]["body"]), 600)

    def test_the_same_event_twice_adds_no_row(self):
        gfo.order_failed_gate(self.con, FAILED, 77, ["ci"], now=5)
        self.assertEqual(len(rows(self.con)), 2)
        gfo.order_failed_gate(self.con, FAILED, 77, ["ci"], now=9)
        self.assertEqual(len(rows(self.con)), 2)

    def test_a_passing_gate_orders_nothing(self):
        self.assertEqual(gfo.order_failed_gate(self.con, {**FAILED, "type": "QA_PASSED"}, 77, [], now=5), [])
        self.assertEqual(gfo.order_failed_gate(self.con, None, 77, [], now=5), [])
        self.assertEqual(rows(self.con), [])


class Bundle(unittest.TestCase):
    def test_build_stopped_plans_a_bundle_path_under_the_state_folder(self):
        ev = {"type": "BUILD_STOPPED", "ticket": "2065"}
        with mock.patch("subprocess.Popen") as p, mock.patch("subprocess.run") as r, mock.patch("os.system") as s:
            plan = gfo.plan_bundle(ev, "/state", "team-cap-2065", 1234)
        self.assertEqual(plan["path"], "/state/build-stop-2065-1234.bundle")
        self.assertEqual(plan["argv"], ["git", "bundle", "create", "/state/build-stop-2065-1234.bundle", "team-cap-2065"])
        self.assertEqual(len(plan["argv"]), 5)
        self.assertEqual(p.call_count + r.call_count + s.call_count, 0)
        self.assertIsNone(gfo.plan_bundle({"type": "QA_FAILED", "ticket": "2065"}, "/state", "b", 1))


class Junk(unittest.TestCase):
    def test_a_bad_ticket_head_or_pr_writes_nothing(self):
        con = db.migrate(db.connect())
        for t in ("", "a/b", "1..2"):
            with self.assertRaises(ValueError):
                gfo.order_failed_gate(con, {**FAILED, "ticket": t}, 77, ["ci"], now=5)
            with self.assertRaises(ValueError):
                gfo.plan_bundle({"type": "BUILD_STOPPED", "ticket": t}, "/state", "b", 1)
        for h in ("abc1234", "zzzzzzzz1", ""):
            with self.assertRaises(ValueError):
                gfo.order_failed_gate(con, {**FAILED, "head_sha": h}, 77, ["ci"], now=5)
        for pr in (0, -1, True, "7"):
            with self.assertRaises(ValueError):
                gfo.order_failed_gate(con, FAILED, pr, ["ci"], now=5)
        self.assertEqual(rows(con), [])


class Absent(unittest.TestCase):
    """Absent data (key missing or None) is not an order: no raise, nothing written."""

    def test_a_missing_or_none_ticket_is_not_an_order(self):
        con = db.migrate(db.connect())
        no_key = {"type": "QA_FAILED", "head_sha": HEAD}
        for ev in (no_key, {**no_key, "ticket": None}):
            self.assertEqual(gfo.order_failed_gate(con, ev, 77, ["ci"], now=5), [])
        for ev in ({"type": "BUILD_STOPPED"}, {"type": "BUILD_STOPPED", "ticket": None}):
            self.assertIsNone(gfo.plan_bundle(ev, "/state", "b", 1))
        self.assertEqual(rows(con), [])

    def test_a_failed_gate_with_missing_or_none_head_is_not_an_order(self):
        con = db.migrate(db.connect())
        for ev in ({"type": "QA_FAILED", "ticket": "2065"}, {**FAILED, "head_sha": None}):
            self.assertEqual(gfo.order_failed_gate(con, ev, 77, ["ci"], now=5), [])
        self.assertEqual(rows(con), [])


class Transaction(unittest.TestCase):
    def test_a_failing_second_write_rolls_back_the_first(self):
        con = db.migrate(db.connect())
        real, calls = gfo.ledger.outbox_put, []

        def flaky(*a, **k):
            calls.append(a[2])
            if len(calls) == 2:
                raise RuntimeError("disk")
            return real(*a, **k)
        with mock.patch.object(gfo.ledger, "outbox_put", flaky):
            with self.assertRaises(RuntimeError):
                gfo.order_failed_gate(con, FAILED, 77, ["ci"], now=5)
        self.assertEqual(calls, ["PR_SET_DRAFT", "TICKET_COMMENT"])
        self.assertFalse(con.in_transaction)
        self.assertEqual(rows(con), [])
        self.assertEqual(len(gfo.order_failed_gate(con, FAILED, 77, ["ci"], now=6)), 2)
        self.assertEqual(len(rows(con)), 2)

    def test_a_second_writer_holding_the_lock_is_refused_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "l.db")
            con = db.migrate(db.connect(path))
            con.execute("PRAGMA busy_timeout = 50")
            other = db.connect(path)
            other.execute("BEGIN IMMEDIATE")
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    gfo.order_failed_gate(con, FAILED, 77, ["ci"], now=5)
            finally:
                other.execute("ROLLBACK")
                other.close()
            self.assertFalse(con.in_transaction)
            self.assertEqual(rows(con), [])
            self.assertEqual(len(gfo.order_failed_gate(con, FAILED, 77, ["ci"], now=6)), 2)
            self.assertEqual(len(rows(con)), 2)
            con.close()


if __name__ == "__main__":
    unittest.main()
