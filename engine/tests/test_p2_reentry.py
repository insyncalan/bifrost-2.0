"""P2 (row 1812, plan C12): a stopped ticket re-enters Build by the normal pickup path once its own entry check passes. No operator, no back_move.
stopped_tickets(con) reads the ledger; reentry_queue(stopped, queue) puts the stopped tickets first (oldest stop first); pickup_plan then enters or skips each by its own check.
Shadow: nothing here is sent or written by pickup. LIMIT: the entry checks are fakes keyed on the failure names of 29-11 (stale stamp, file on main, no named tests); the real put-back notes were NOT CHECKED."""
import unittest

from bifrost import db, ledger, red_marker
from bifrost.pickup import pickup_plan, reentry_queue

STOP = {"action": "stop", "moved": False, "count": 3, "last": 3}


def env(ticket, sid, typ, ts, **extra):
    return {"ticket": ticket, "source": "gh", "source_id": sid, "event": {"type": typ, **extra}, "actor": "builder-login", "role": "Builder", "ts": ts}


def seed(con, ticket, t0=1000):
    for e in (env(ticket, "c" + ticket, "TICKET_CREATED", t0), env(ticket, "r" + ticket, "READY_CHECK_PASSED", t0 + 100, body_hash="h0"), env(ticket, "e" + ticket, "BUILD_ENTRY_CHECKED", t0 + 200, result="pass")):
        assert ledger.submit(con, e, writer="Builder")["status"] == "accepted"


def stop(con, ticket, ts, hour=5):
    return red_marker.send_back(con, ticket, hour, STOP, ts, now=ts)


def checks(bad):
    def f(ticket, lead):
        if ticket in bad:
            return {"result": "fail", "failing": [{"check": bad[ticket], "why": "x"}]}
        return {"result": "pass", "failing": []}
    return f


class Stopped(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def test_a_stopped_ticket_is_listed_until_it_re_enters(self):
        seed(self.con, "1")
        seed(self.con, "2")
        stop(self.con, "1", 2000)
        stop(self.con, "2", 2100)
        self.assertEqual(red_marker.stopped_tickets(self.con), [("1", 2000), ("2", 2100)])
        red_marker.enter_build(self.con, "2", 3000, now=3000)
        self.assertEqual(red_marker.stopped_tickets(self.con), [("1", 2000)])
        self.assertEqual(red_marker.stopped_tickets(db.migrate(db.connect())), [])       # nothing stopped: an empty list that WAS read

    def test_a_failed_entry_check_leaves_it_stopped(self):
        seed(self.con, "1")
        stop(self.con, "1", 2000)
        red_marker.enter_build(self.con, "1", 3000, now=3000, result="fail")
        self.assertEqual(red_marker.stopped_tickets(self.con), [("1", 2000)])

    def test_an_unread_ledger_is_not_checked_never_empty(self):
        self.assertEqual(red_marker.stopped_tickets(None), "not checked")
        self.con.close()
        self.assertEqual(red_marker.stopped_tickets(self.con), "not checked")


class Reenter(unittest.TestCase):
    def test_a_stopped_ticket_that_now_passes_is_entered(self):
        q = reentry_queue([("S1", 100)], ["R1"])
        got = pickup_plan({"Cap": 9}, ["Cap"], q, 10, checks({}))
        self.assertEqual(got["entries"], [("Cap", "S1")])

    def test_a_stopped_ticket_that_still_fails_is_skipped_with_its_checks(self):
        q = reentry_queue([("S1", 100)], ["R1"])
        got = pickup_plan({"Cap": 9}, ["Cap"], q, 10, checks({"S1": "named_tests"}))
        self.assertEqual(got["entries"], [("Cap", "R1")])                                # never forced: the slot goes on
        self.assertEqual(got["skipped"], [("S1", ["named_tests"])])

    def test_stopped_tickets_go_first_oldest_stop_first_within_the_limit(self):
        q = reentry_queue([("S2", 300), ("S1", 100), ("S3", 200)], ["R1", "S2", "R2"])
        self.assertEqual(q, ["S1", "S3", "S2", "R1", "R2"])                              # oldest stop first; S2 once, not again from the queue
        got = pickup_plan({"Cap": 8}, ["Cap"], q, 10, checks({}))
        self.assertEqual(got["entries"], [("Cap", "S1"), ("Cap", "S3")])                 # the limit of 10 still holds
        self.assertEqual(reentry_queue([], ["R1"]), ["R1"])

    def test_a_re_entry_clears_the_red_marker(self):
        con = db.migrate(db.connect())
        seed(con, "1")
        stop(con, "1", 2000)
        self.assertEqual(red_marker.red_tickets(con), ["1"])
        entered = pickup_plan({"Cap": 9}, ["Cap"], reentry_queue(red_marker.stopped_tickets(con), []), 10, checks({}))["entries"]
        self.assertEqual(entered, [("Cap", "1")])
        red_marker.enter_build(con, "1", 3000, now=3000)                                 # the caller applies the entry
        self.assertEqual((red_marker.red_tickets(con), red_marker.stopped_tickets(con)), ([], []))


class PutBack(unittest.TestCase):
    def test_the_nine_ticket_put_back_runs_with_no_operator(self):
        """29-11 shape: nine stopped tickets, 3 pass; 6 fail on a stale stamp, a file already on main or no named tests."""
        con = db.migrate(db.connect())
        ids = ["1718", "1721", "1722", "1730", "1731", "1740", "1741", "1750", "1751"]
        for i, t in enumerate(ids):
            seed(con, t)
            stop(con, t, 2000 + i)
        bad = {"1721": "stale_stamp", "1722": "stale_stamp", "1730": "file_on_main", "1731": "file_on_main", "1740": "named_tests", "1741": "named_tests"}
        q = reentry_queue(red_marker.stopped_tickets(con), [])
        got = pickup_plan({"Cap": 0}, ["Cap"], q, 10, checks(bad))
        self.assertEqual([t for _, t in got["entries"]], ["1718", "1750", "1751"])
        self.assertEqual(got["skipped"], [(t, [bad[t]]) for t in ("1721", "1722", "1730", "1731", "1740", "1741")])
        self.assertEqual(len(got["entries"]) + len(got["skipped"]), 9)


if __name__ == "__main__":
    unittest.main()
