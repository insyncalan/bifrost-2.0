"""Row 1958 (G11, follow-up of 1795): the writer of the two machine events BUILD_ROUND_LIMIT_HIT (a counter) and QA_TIMEOUT (a clock), bifrost/event_writers.py. Real in-memory ledger, no clock, no network."""
import unittest

from bifrost import db, event_writers, feed, ledger

T = "1958"
H = 3600


def env(sid, typ, ts, **extra):
    return {"ticket": T, "source": "gh", "source_id": sid, "event": {"type": typ, **extra}, "actor": "builder-login", "role": "Builder", "ts": ts}


def kinds(con):
    return [r["kind"] for r in con.execute("SELECT kind FROM event_log WHERE ticket = ? ORDER BY seq", (T,))]


class Base(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        self.put(env("1", "TICKET_CREATED", 1000))
        self.put(env("2", "READY_CHECK_PASSED", 1100, body_hash="h0"))
        self.put(env("3", "BUILD_ENTRY_CHECKED", 1200, result="pass"))

    def put(self, e):
        out = ledger.submit(self.con, e, writer="Builder")
        self.assertEqual(out["status"], "accepted", out)
        return out

    def stage(self):
        r = self.con.execute("SELECT stage, sub_state FROM ticket_state WHERE ticket = ?", (T,)).fetchone()
        return str(r["stage"])

    def fail_round(self, n, ts):
        self.put(env("x%d" % n, "BUILD_EXIT_CHECKED", ts, result="fail"))


class Writers(Base):
    def test_round_limit_event_written_once(self):
        for n, ts in enumerate((2000, 3000, 4000), 1):
            self.fail_round(n, ts)
        self.assertEqual(self.stage(), "2")
        rep = event_writers.tick(self.con, now=9000, live=True)
        self.assertEqual(rep["round_limit"], [T])
        self.assertEqual(kinds(self.con).count("BUILD_ROUND_LIMIT_HIT"), 1)
        row = self.con.execute("SELECT body FROM event_log WHERE kind = 'BUILD_ROUND_LIMIT_HIT'").fetchone()
        import json
        body = json.loads(row["body"])
        self.assertEqual(body["limit"], 3)
        self.assertNotIn("rounds", body)                              # a count that changes would change the content of the one event
        for later in (9500, 20000):                  # a second and a third tick, at other times
            again = event_writers.tick(self.con, now=later, live=True)
            self.assertEqual(again["round_limit"], [], later)
        self.assertEqual(kinds(self.con).count("BUILD_ROUND_LIMIT_HIT"), 1)

    def test_qa_timeout_event_written_once(self):
        self.put(env("e1", "BUILD_EXIT_CHECKED", 2000, result="pass"))
        self.assertEqual(self.stage(), "3")
        rep = event_writers.tick(self.con, now=2000 + 3 * H, live=True)
        self.assertEqual(rep["qa_timeout"], [T])
        self.assertEqual(kinds(self.con).count("QA_TIMEOUT"), 1)
        import json
        body = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind = 'QA_TIMEOUT'").fetchone()["body"])
        self.assertEqual(body["wait_s"], 3 * H)
        self.assertEqual(self.stage(), "1")                       # the transition table's T40: back to the queue
        self.assertEqual(event_writers.tick(self.con, now=2000 + 9 * H, live=True)["qa_timeout"], [])
        self.assertEqual(kinds(self.con).count("QA_TIMEOUT"), 1)

    def test_nothing_written_below_the_limits(self):
        self.fail_round(1, 2000)
        self.fail_round(2, 3000)                                   # 2 rounds of 3
        rep = event_writers.tick(self.con, now=9000, live=True)
        self.assertEqual((rep["round_limit"], rep["qa_timeout"]), ([], []))
        self.assertNotIn("BUILD_ROUND_LIMIT_HIT", kinds(self.con))
        self.put(env("e1", "BUILD_EXIT_CHECKED", 4000, result="pass"))     # QA starts at 4000
        rep = event_writers.tick(self.con, now=4000 + 3 * H - 1, live=True)     # one second inside the timeout
        self.assertEqual((rep["round_limit"], rep["qa_timeout"]), ([], []))
        self.assertNotIn("QA_TIMEOUT", kinds(self.con))

    def test_nothing_is_written_at_the_wrong_stage(self):
        for n, ts in enumerate((2000, 3000, 4000), 1):
            self.fail_round(n, ts)
        self.put(env("e1", "BUILD_EXIT_CHECKED", 5000, result="pass"))     # the ticket is at QA now, 3 failed rounds behind it
        self.assertEqual(self.stage(), "3")
        rep = event_writers.tick(self.con, now=5000 + H, live=True)
        self.assertEqual((rep["round_limit"], rep["qa_timeout"]), ([], []))
        self.put(env("e2", "QA_FAILED", 6000))                               # back at Build with an old BUILD_EXIT_CHECKED behind it
        self.assertEqual(self.stage(), "2")
        rep = event_writers.tick(self.con, now=5000 + 9 * H, live=True)
        self.assertEqual(rep["qa_timeout"], [])
        self.assertNotIn("QA_TIMEOUT", kinds(self.con))

    def rejected(self):
        return self.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0]

    def test_a_fourth_failed_round_writes_no_rejected_row_each_tick(self):
        for n, ts in enumerate((2000, 3000, 4000), 1):
            self.fail_round(n, ts)
        event_writers.tick(self.con, now=9000, live=True)
        self.fail_round(4, 5000)                                     # still at stage 2, one more failed round
        before = (self.rejected(), len(kinds(self.con)))
        for later in (9500, 10000, 10500):
            self.assertEqual(event_writers.tick(self.con, now=later, live=True)["round_limit"], [])
        self.assertEqual((self.rejected(), len(kinds(self.con))), before)

    def test_a_bad_sweep_file_is_not_checked_never_a_write(self):
        good = {"rungs": [{"stage": 3, "hour": 3, "action": {"fail": {"event": "QA_TIMEOUT"}}}]}
        self.assertEqual(event_writers.qa_timeout_hours(good), 3)
        bad = [{}, {"rungs": None}, {"rungs": "x"}, {"rungs": [None]}, {"rungs": [{"hour": 3}]}, {"rungs": [{"stage": 3}]},
               {"rungs": [{"stage": 3, "hour": 3, "action": {"fail": "QA_TIMEOUT"}}]}, {"rungs": [{"stage": 3, "hour": 3, "action": None}]},
               {"rungs": [{"stage": 3, "hour": 0, "action": {"fail": {"event": "QA_TIMEOUT"}}}]}, {"rungs": [{"stage": 3, "hour": True, "action": {"fail": {"event": "QA_TIMEOUT"}}}]},
               {"rungs": [{"stage": 3, "hour": -2, "action": {"fail": {"event": "QA_TIMEOUT"}}}]}, {"rungs": [{"stage": 3, "hour": "3", "action": {"fail": {"event": "QA_TIMEOUT"}}}]}]
        for sw in bad:
            self.assertIsNone(event_writers.qa_timeout_hours(sw), sw)
        self.put(env("e1", "BUILD_EXIT_CHECKED", 2000, result="pass"))
        for hours in (0, True, -1, "3", 2.5):
            before = len(kinds(self.con))
            self.assertIsNone(event_writers.qa_timeout(self.con, T, 2000 + 9 * H, live=True, hours=hours), hours)
            self.assertEqual(len(kinds(self.con)), before)

    def test_the_round_count_restarts_with_each_build_cycle(self):
        # PM rule 02-12 15:48: a cycle starts at each entry to Build and BUILD_STOPPED ends it; the event id holds the cycle
        self.fail_round(1, 2000)
        self.fail_round(2, 3000)
        self.assertEqual(event_writers.failed_rounds(self.con, T), (2, 3000))
        self.put(env("s1", "BUILD_STOPPED", 3500, result="fail"))                     # stage 1, the cycle ended
        self.assertEqual(event_writers.failed_rounds(self.con, T), (2, 3000))         # not yet a new one: the old rounds still belong to the ended cycle
        self.put(env("b2", "BUILD_ENTRY_CHECKED", 4000, result="pass"))              # a new entry to Build
        self.assertEqual(event_writers.failed_rounds(self.con, T), (0, None))
        self.fail_round(3, 5000)                                                      # 2 old + 1 new is NOT the limit
        self.assertEqual(event_writers.tick(self.con, now=9000, live=True)["round_limit"], [])
        self.fail_round(4, 6000)
        self.fail_round(5, 7000)                                                      # 3 in the new cycle
        self.assertEqual(event_writers.tick(self.con, now=9000, live=True)["round_limit"], [T])
        self.put(env("s2", "BUILD_STOPPED", 7500, result="fail"))
        self.put(env("b3", "BUILD_ENTRY_CHECKED", 8000, result="pass"))              # a third cycle can hit the limit again, with its own event
        for n, ts in enumerate((8100, 8200, 8300), 6):
            self.fail_round(n, ts)
        self.assertEqual(event_writers.tick(self.con, now=9000, live=True)["round_limit"], [T])
        self.assertEqual(kinds(self.con).count("BUILD_ROUND_LIMIT_HIT"), 2)

    def test_a_qa_failed_is_a_round_of_the_same_cycle(self):
        self.fail_round(1, 2000)
        self.put(env("q", "BUILD_EXIT_CHECKED", 2500, result="pass"))
        self.put(env("qf", "QA_FAILED", 3000))                                        # 3 -> 2: a failed round, no new cycle
        self.assertEqual(event_writers.failed_rounds(self.con, T)[0], 2)
        self.fail_round(2, 4000)
        self.assertEqual(event_writers.tick(self.con, now=9000, live=True)["round_limit"], [T])

    def test_a_raising_ledger_for_one_ticket_does_not_stop_the_others(self):
        for n, ts in enumerate((2000, 3000, 4000), 1):
            self.fail_round(n, ts)
        other = "2000"                                              # a second ticket, also due
        for i, (typ, extra) in enumerate((("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {"body_hash": "h0"}), ("BUILD_ENTRY_CHECKED", {"result": "pass"}))):
            self.put({"ticket": other, "source": "gh", "source_id": "o%d" % i, "event": {"type": typ, **extra}, "actor": "a", "role": "Builder", "ts": 1000 + i})
        for n in range(3):
            self.put({"ticket": other, "source": "gh", "source_id": "of%d" % n, "event": {"type": "BUILD_EXIT_CHECKED", "result": "fail"}, "actor": "a", "role": "Builder", "ts": 2000 + n})
        real = event_writers.ledger.submit

        def flaky(con, e, now=None):
            if e["ticket"] == T:
                raise RuntimeError("ledger down")
            return real(con, e, now)
        event_writers.ledger.submit = flaky
        try:
            rep = event_writers.tick(self.con, now=9000, live=True)
        finally:
            event_writers.ledger.submit = real
        self.assertEqual(rep["round_limit"], [other])                 # the later ticket was still written
        self.assertEqual([x["ticket"] for x in rep["not_written"]], [T])
        self.assertTrue(rep["not_written"][0]["why"].startswith("NOT CHECKED"))
        self.assertNotIn("BUILD_ROUND_LIMIT_HIT", kinds(self.con))    # nothing was written for the ticket whose submit raised

    def test_dry_run_writes_nothing_and_lists_what_it_would(self):
        for n, ts in enumerate((2000, 3000, 4000), 1):
            self.fail_round(n, ts)
        before = kinds(self.con)
        rep = event_writers.tick(self.con, now=9000)
        self.assertEqual((rep["round_limit"], rep["live"]), ([T], False))
        self.assertEqual(kinds(self.con), before)

    def test_every_engine_event_type_has_a_writer_or_is_human(self):
        engine = sorted(n for n, w in feed.WRITER.items() if w == "engine")
        self.assertEqual(sorted(feed.ENGINE_WRITERS), engine)       # no engine type without a named writer file
        self.assertEqual(getattr(feed, "WRITER_ROW", {}), {})       # and no type waiting for a writer row any more
        for etype in ("BUILD_ROUND_LIMIT_HIT", "QA_TIMEOUT"):
            self.assertEqual(feed.ENGINE_WRITERS[etype], "engine/bifrost/event_writers.py")


if __name__ == "__main__":
    unittest.main()
