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


class Strict(unittest.TestCase):
    """Pin traps: each case fails if its validator is loosened. Present but malformed is ValueError and writes nothing."""

    def _bad_order(self, con, **kw):
        ev = {**FAILED, **{k: v for k, v in kw.items() if k in ("ticket", "head_sha")}}
        with self.assertRaises(ValueError, msg=repr(kw)):
            gfo.order_failed_gate(con, ev, kw.get("pr", 77), kw.get("checks", ["ci"]), now=5)

    def test_head_must_be_exactly_40_lowercase_ascii_hex(self):
        con = db.migrate(db.connect())
        for h in (HEAD + "\n", HEAD[:39], HEAD + "a", HEAD[:8], HEAD.upper(), "\uff11" * 40, 12, b"a" * 40, " " + HEAD[1:]):
            self._bad_order(con, head_sha=h)
        self.assertEqual(rows(con), [])
        self.assertEqual(len(gfo.order_failed_gate(con, FAILED, 77, ["ci"], now=5)), 2)

    def test_ticket_is_ascii_digits_with_a_length_cap(self):
        con = db.migrate(db.connect())
        for t in ("2065\n", "\uff12\uff10\uff16\uff15", "\u0662\u0660", "1" * 10, "-1", "20 65", "a", 2065, True, " "):
            self._bad_order(con, ticket=t)
            with self.assertRaises(ValueError, msg=repr(t)):
                gfo.plan_bundle({"type": "BUILD_STOPPED", "ticket": t}, "/state", "b", 1)
        self.assertEqual(rows(con), [])
        self.assertEqual(len(gfo.order_failed_gate(con, {**FAILED, "ticket": "1" * 9}, 77, ["ci"], now=5)), 2)

    def test_pr_is_a_bounded_positive_int(self):
        con = db.migrate(db.connect())
        for pr in (True, False, 0, 10 ** 9, 10 ** 30, 1.0, None):
            self._bad_order(con, pr=pr)
        self.assertEqual(rows(con), [])

    def test_checks_are_a_bounded_list_of_short_printable_strings(self):
        con = db.migrate(db.connect())
        for c in ("ci", 5, {"a": 1}, [1], [None], [b"x"], ["a\nb"], [""], ["x" * 101], ["c"] * 51, [["ci"]]):
            self._bad_order(con, checks=c)
        self.assertEqual(rows(con), [])
        for ok in (None, [], ("ci", "server"), ["x" * 100] * 50):
            self.assertEqual(len(gfo.order_failed_gate(db.migrate(db.connect()), FAILED, 77, ok, now=5)), 2)

    def test_branch_and_stopped_ts_are_validated(self):
        ev = {"type": "BUILD_STOPPED", "ticket": "2065"}
        for b in ("", None, 7, "-x", "a b", "a\nb", "a..b", "a" * 201, "b\u00e9", "x.lock", "b\n", "--upload-pack=x"):
            with self.assertRaises(ValueError, msg=repr(b)):
                gfo.plan_bundle(ev, "/state", b, 1)
        for ts in (True, -1, 10 ** 12, 1.5, "1", None):
            with self.assertRaises(ValueError, msg=repr(ts)):
                gfo.plan_bundle(ev, "/state", "team-cap-2065", ts)
        for sd in ("", None, 5, "a\x00b"):
            with self.assertRaises(ValueError, msg=repr(sd)):
                gfo.plan_bundle(ev, sd, "team-cap-2065", 1)
        self.assertEqual(gfo.plan_bundle(ev, "/state", "team-cap-2065/x_1.y", 0)["argv"][-1], "team-cap-2065/x_1.y")

    def test_absent_stays_not_an_order_even_with_junk_elsewhere(self):
        con = db.migrate(db.connect())
        self.assertEqual(gfo.order_failed_gate(con, {"type": "QA_FAILED", "ticket": "2065"}, 77, ["ci"], now=5), [])
        self.assertEqual(gfo.order_failed_gate(con, {**FAILED, "ticket": None}, 77, ["ci"], now=5), [])
        self.assertIsNone(gfo.plan_bundle({"type": "BUILD_STOPPED", "ticket": None}, "/state", "b", 1))
        self.assertEqual(rows(con), [])

    def test_now_is_a_bounded_non_negative_int(self):
        con = db.migrate(db.connect())
        for now in ("x", None, True, False, 1.0, -1, 10 ** 12, 10 ** 30):
            with self.assertRaises(ValueError, msg=repr(now)):
                gfo.order_failed_gate(con, FAILED, 77, ["ci"], now=now)
        self.assertFalse(con.in_transaction)
        self.assertEqual(rows(con), [])
        self.assertEqual(len(gfo.order_failed_gate(con, FAILED, 77, ["ci"], now=0)), 2)


class Transaction(unittest.TestCase):
    def test_a_caller_transaction_already_open_is_refused_and_left_alone(self):
        con = db.migrate(db.connect())
        con.execute("BEGIN")
        con.execute("INSERT INTO outbox (ticket, kind, payload, idem_key, created_ts, updated_ts) VALUES ('1', 'X', '{}', 'k', 1, 1)")
        with self.assertRaises(sqlite3.OperationalError):
            gfo.order_failed_gate(con, FAILED, 77, ["ci"], now=5)
        self.assertTrue(con.in_transaction)
        self.assertEqual([r[0] for r in con.execute("SELECT idem_key FROM outbox")], ["k"])
        con.execute("ROLLBACK")
        self.assertEqual(rows(con), [])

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
