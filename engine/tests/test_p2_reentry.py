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

if __name__ == "__main__":
    unittest.main()
