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
