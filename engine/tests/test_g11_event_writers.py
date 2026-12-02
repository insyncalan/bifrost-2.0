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
        out = ledger.submit(self.con, e)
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
        self.assertEqual((body["rounds"], body["limit"]), (3, 3))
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
