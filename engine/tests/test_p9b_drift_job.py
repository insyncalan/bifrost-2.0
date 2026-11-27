"""P9b slice 2: the hourly drift job. It reads the board and GitHub through a transport (fixtures here), compares with the ledger (bifrost.drift), orders the board fixes,
takes missing GitHub events into the inbox, writes the drift log and the daily count. One test per item. Fixtures only: no real board, no GitHub.
Run: cd engine && python3 -m unittest tests.test_p9b_drift_job"""
import json
import os
import tempfile
import unittest

from bifrost import dume, drift_job

T0 = 1_795_000_000      # 2026-11-18 15:06 Dubai
HOUR = 3600


def env(ticket, seq, kind, stage, sid=None, source="engine"):
    return {"ticket": ticket, "seq": seq, "source": source, "source_id": sid or f"{ticket}-{seq}", "event": {"kind": kind}, "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": T0}


class Transport:
    """A fixture transport: board() and github_facts(since) return what the test set, or None (the read failed)."""
    def __init__(self, board, facts):
        self.b, self.f, self.since = board, facts, []

    def board(self):
        return self.b

    def github_facts(self, since):
        self.since.append(since)
        return self.f


class Job(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p9b-")
        self.addCleanup(self.dir.cleanup)
        self.alerts = []
        self.gw = dume.Gateway(os.path.join(self.dir.name, "l.db"), now=lambda: T0, alert=self.alerts.append)
        self.addCleanup(self.gw.close)
        self.gw.append(env("1712", 1, "TICKET_CREATED", 0))
        self.gw.append(env("1712", 2, "BRANCH_CREATED", 2))
        self.log = os.path.join(self.dir.name, "drift-log.jsonl")
        self.out = []      # the orders and alerts the job handed on

    def run_hour(self, transport, hour=0, **kw):
        return drift_job.run_hour(transport, self.gw, self.log, T0 + hour * HOUR, self.out.append, **kw)

    def lines(self):
        return [json.loads(x) for x in open(self.log, encoding="utf-8")] if os.path.exists(self.log) else []

    def test_1_a_board_that_differs_is_ordered_fixed_once_and_logged_once(self):
        t = Transport({"1712": {"status": "1 Ready for Build", "release": None}}, [])
        got = self.run_hour(t)
        self.assertEqual([(o["kind"], o["ticket"], o["value"]) for o in self.out if o["kind"] == "BOARD_SET"], [("BOARD_SET", "1712", "2 Build")])
        self.assertEqual([(l["ticket"], l["action"]) for l in self.lines()], [("1712", "board fixed")])
        self.assertTrue(got["checked"])
        n_out, n_log = len(self.out), len(self.lines())
        self.run_hour(t)      # the same hour again (a retry): nothing is ordered or logged twice
        self.assertEqual((len(self.out), len(self.lines())), (n_out, n_log))

    def test_1b_a_board_card_with_no_ledger_row_is_alerted_once_not_every_hour(self):
        t = Transport({"1712": {"status": "2 Build", "release": None}, "9999": {"status": "2 Build", "release": "1.4"}}, [])
        for hour in (0, 1, 2):
            self.run_hour(t, hour=hour)
        self.assertEqual([a["ticket"] for a in self.out if a.get("kind") == "ALERT"], ["9999"])

    def test_2_a_failed_board_read_is_one_not_checked_line_and_no_order(self):
        got = self.run_hour(Transport(None, []))
        self.assertEqual((got["checked"], [o for o in self.out if o["kind"] == "BOARD_SET"]), (False, []))
        self.assertTrue(self.lines()[0]["line"].startswith("NOT CHECKED"))

    def test_3_a_github_fact_the_ledger_never_took_in_goes_to_the_inbox_and_is_alerted_once(self):
        fact = env("1712", 3, "PR_MERGED", None, sid="pr-merged:101", source="github")
        t = Transport({"1712": {"status": "2 Build", "release": None}}, [fact])
        self.run_hour(t)
        self.assertEqual(self.gw.con.execute("SELECT COUNT(*) FROM inbox WHERE event_id = 'github:pr-merged:101'").fetchone()[0], 1)
        self.assertEqual([a["event_id"] for a in self.out if "event_id" in a], ["github:pr-merged:101"])
        self.run_hour(t, hour=1)      # next hour: the fact is still not replayed, taken in already: no second inbox row, no second alert
        self.assertEqual(self.gw.con.execute("SELECT COUNT(*) FROM inbox").fetchone()[0], 1)
        self.assertEqual(len([a for a in self.out if "event_id" in a]), 1)

    def test_4_the_daily_count_and_the_unexplained_diffs_come_from_the_log(self):
        self.run_hour(Transport({"1712": {"status": "1 Ready for Build", "release": None}}, []))
        self.run_hour(Transport(None, []), hour=1)
        got = drift_job.daily_count(self.lines(), "2026-11-18")
        self.assertEqual((got["diffs"], got["unexplained"], got["not_checked"]), (1, 1, 1))

    def test_5_after_an_outage_the_audit_reads_everything_once(self):
        t = Transport({"1712": {"status": "2 Build", "release": None}}, [])
        self.run_hour(t)
        self.run_hour(t, hour=1, after_outage=True)
        self.run_hour(t, hour=2)
        self.assertEqual(t.since, [T0 - HOUR, 0, T0 + 2 * HOUR - HOUR])      # normal: since the last hour; after an outage: since the beginning, once


class ShadowCompareHour(unittest.TestCase):
    """The hourly shadow compare (plan P9b, shadow step 2): the engine's stage per ticket vs the stage Keeper left; one log line per diff in the drift log."""
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="p9b-sc-")
        self.addCleanup(d.cleanup)
        self.log = os.path.join(d.name, "drift.jsonl")

    def lines(self):
        return [json.loads(l) for l in open(self.log)] if os.path.exists(self.log) else []

    def test_1_a_difference_is_one_log_line_with_reason_and_no_diff_is_no_line(self):
        n = drift_job.compare_hour({"1": "2", "2": "3", "3": "4"}, {"1": "2", "2": "4", "3": "5"}, self.log, T0, known={"3": "duty 9"})
        self.assertEqual(n, 2)
        got = {l["ticket"]: l for l in self.lines()}
        self.assertEqual((got["2"]["explained"], got["2"]["reason"], got["2"]["shadow"], got["2"]["keeper"]), (False, "unexplained", "3", "4"))
        self.assertEqual((got["3"]["explained"], got["3"]["reason"]), (True, "duty 9"))
        self.assertEqual(got["2"]["hour"], T0 // HOUR)

    def test_2_the_same_hour_run_twice_logs_nothing_twice_and_the_next_hour_logs_again(self):
        args = ({"2": "3"}, {"2": "4"}, self.log)
        self.assertEqual(drift_job.compare_hour(*args, T0), 1)
        self.assertEqual(drift_job.compare_hour(*args, T0 + 5), 0)
        self.assertEqual(drift_job.compare_hour(*args, T0 + HOUR), 1)
        self.assertEqual(len(self.lines()), 2)

    def test_3_the_lines_are_diffs_in_the_daily_count(self):
        drift_job.compare_hour({"2": "3", "3": "4"}, {"2": "4", "3": "5"}, self.log, T0, known={"3": "duty 9"})
        got = drift_job.daily_count(self.lines(), "2026-11-18")
        self.assertEqual((got["diffs"], got["unexplained"], got["not_checked"]), (2, 1, 0))

    def test_4_a_read_that_failed_is_a_not_checked_line_never_a_clean_hour(self):
        self.assertEqual(drift_job.compare_hour(None, {"2": "4"}, self.log, T0), 1)
        self.assertEqual(drift_job.compare_hour({"2": "4"}, None, self.log, T0), 0)      # same hour: not logged twice
        got = self.lines()
        self.assertEqual(len(got), 1)      # the same hour and the same cause: one line
        self.assertTrue(got[0]["line"].startswith("NOT CHECKED"))
        self.assertEqual(drift_job.daily_count(got, "2026-11-18")["not_checked"], 1)


if __name__ == "__main__":
    unittest.main()
