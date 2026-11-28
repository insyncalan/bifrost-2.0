"""P9b A1: bifrost/feed.py makes the shadow ledger follow the Keeper's rows (the ledger.py list --json rows) through the P9a path (take_in, replay). Fixtures only: temp ledger, no network.
Run: cd engine && python3 -m unittest tests.test_p9b_feed"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import drift, drift_job, dume, feed, hourly, seed  # noqa: E402

T0 = 1_795_000_000
HOUR = T0 // 3600


def row(n, stage=2, release="1.3", **kw):
    return dict({"row": n, "stage": stage, "release": release, "owner": "cap", "hold": "", "pr": None, "title": "t%s" % n, "ts": 1}, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.db = os.path.join(self.d.name, "ledger.db")
        self.log = os.path.join(self.d.name, "drift.jsonl")
        self.now = T0
        self.decide = None
        self.open()

    def open(self):
        self.gw = dume.Gateway(self.db, now=lambda: self.now, decide=self.decide, backup=False)
        self.addCleanup(self.gw.close)

    def feed(self, rows, at=None):
        if at is not None:
            self.now = at
        return feed.run(self.gw, rows, self.log, self.now)

    def stages(self):
        return {t: r["stage"] for t, r in drift_job.ledger_rows(self.gw).items()}

    def count(self, table="event_log"):
        return self.gw.con.execute("SELECT count(*) FROM %s" % table).fetchone()[0]

    def lines(self):
        return [json.loads(x) for x in open(self.log)] if os.path.exists(self.log) else []

    def compare(self, rows, known=None):
        keeper = {str(r["row"]): str(seed.new_stage(r)) for r in rows}
        n = drift.shadow_compare(self.stages(), keeper, known)
        return n


class Feed(Base):
    def test_01_a_new_ticket_is_taken_into_the_shadow_at_the_keepers_stage(self):
        self.feed([row(1001, 2)])
        self.assertEqual(self.stages(), {"1001": "2"})

    def test_35_a_row_time_ahead_of_now_is_dated_now_and_one_at_now_is_kept(self):
        self.feed([row(1, 2, ts=T0 + 1), row(2, 2, ts=T0), row(3, 2, ts=T0 - 5)], at=T0)
        got = dict(self.gw.con.execute("SELECT ticket, ts FROM event_log"))
        self.assertEqual(got, {"1": T0, "2": T0, "3": T0 - 5})

    def test_02_a_stage_change_in_the_keeper_moves_the_shadow(self):
        self.feed([row(1001, 2)])
        self.feed([row(1001, 4)], at=T0 + 3600)
        self.assertEqual(self.stages(), {"1001": "4"})

    def test_03_old_stage_numbers_go_through_the_seed_map(self):
        self.feed([row(1001, 7), row(1002, 5)])
        self.assertEqual(self.stages(), {"1001": "5", "1002": "4"})

    def test_04_a_release_change_is_one_event_and_lands_in_the_state(self):
        self.feed([row(1001, 2, "1.3")])
        n = self.count()
        self.feed([row(1001, 2, "1.4")], at=T0 + 3600)
        self.assertEqual(self.count(), n + 1)
        self.assertEqual(self.gw.state("1001")["release"], "1.4")

    def test_05_a_row_that_matches_the_shadow_adds_no_event(self):
        self.feed([row(1001, 2)])
        n, i = self.count(), self.count("inbox")
        res = self.feed([row(1001, 2)], at=T0 + 3600)
        self.assertEqual((self.count(), self.count("inbox")), (n, i))
        self.assertEqual(res["queued"], 0)

    def test_06_the_same_feed_twice_in_one_hour_adds_nothing(self):
        rows = [row(1001, 2), row(1002, 4, hold="waiting")]
        self.feed(rows)
        n, i = self.count(), self.count("inbox")
        self.feed(rows)
        self.assertEqual((self.count(), self.count("inbox")), (n, i))

    def test_07_a_row_that_goes_back_to_an_earlier_value_is_a_new_event(self):
        self.feed([row(1001, 2)])
        self.feed([row(1001, 4)], at=T0 + 3600)
        self.feed([row(1001, 2)], at=T0 + 7200)
        self.assertEqual(self.stages(), {"1001": "2"})

    def test_08_event_ids_are_stable_for_the_same_row_and_shadow_state(self):
        self.feed([row(1001, 2)])
        ids = [r[0] for r in self.gw.con.execute("SELECT event_id FROM inbox ORDER BY id")]
        self.assertTrue(all(i.startswith("oldledger:1001-") for i in ids))
        other = Base()
        other.setUp()
        other.feed([row(1001, 2)])
        self.assertEqual(ids, [r[0] for r in other.gw.con.execute("SELECT event_id FROM inbox ORDER BY id")])

    def test_09_a_failed_keeper_read_is_not_checked_and_queues_nothing(self):
        res = self.feed(None)
        self.assertFalse(res["checked"])
        self.assertEqual((self.count(), self.count("inbox")), (0, 0))
        self.assertTrue(any(l.get("line", "").startswith("NOT CHECKED: Keeper rows") for l in self.lines()))

    def test_10_a_failed_read_after_a_good_one_leaves_the_shadow_as_it_was(self):
        self.feed([row(1001, 2)])
        before = self.stages()
        self.feed(None, at=T0 + 3600)
        self.assertEqual(self.stages(), before)

    def test_11_a_failed_read_twice_in_one_hour_logs_one_line(self):
        self.feed(None)
        self.feed(None)
        self.assertEqual(len(self.lines()), 1)

    def test_12_a_closed_row_still_in_the_keeper_list_is_fed_like_any_other(self):
        self.feed([row(1001, 8, gh={"issue_state": "closed"})])
        self.assertEqual(self.stages(), {"1001": "6"})

    def test_13_bad_rows_are_skipped_and_the_good_ones_are_fed(self):
        res = self.feed([{"row": "x", "stage": 2, "release": "1.3"}, {"row": 1002}, "junk", row(1003, 3)])
        self.assertEqual(self.stages(), {"1003": "3"})
        self.assertEqual(res["skipped"], 3)

    def test_14_a_backlog_row_with_no_release_is_skipped_as_the_seed_does(self):
        res = self.feed([row(1001, 0, ""), row(1002, 2, "none"), row(1003, 1, "none")])
        self.assertEqual(self.stages(), {"1002": "2"})
        self.assertEqual(res["skipped"], 2)

    def test_15_after_the_feed_the_shadow_compare_has_no_diff_for_fed_tickets(self):
        rows = [row(1001, 2), row(1002, 4), row(1003, 7, hold="x")]
        self.feed(rows)
        self.assertEqual(self.compare(rows), [])

    def test_16_a_ticket_the_feed_skipped_stays_an_unexplained_diff(self):
        rows = [row(1001, 2), row(1002, 0, "")]
        self.feed(rows)
        d = self.compare(rows)
        self.assertEqual([(x["ticket"], x["explained"]) for x in d], [("1002", False)])

    def test_17_a_hold_is_set_and_released_as_the_seed_does(self):
        self.feed([row(1001, 2, hold="blocked")])
        self.assertEqual(self.gw.state("1001")["work_state"], "hold")
        self.feed([row(1001, 2, hold="")], at=T0 + 3600)
        self.assertEqual(self.gw.state("1001")["work_state"], "active")

    def test_18_a_seed_run_after_the_feed_adds_nothing(self):
        rows = [row(1001, 2, hold="h"), row(1002, 4)]
        self.feed(rows)
        have = feed.held(self.gw)
        todo, same, _ = seed.plan(rows, have)
        self.assertEqual((todo, sorted(same)), ([], ["1001", "1002"]))

    def test_19_the_feed_goes_through_the_inbox_and_writes_no_ticket_row_itself(self):
        self.feed([row(1001, 2)])
        self.assertEqual(self.count("inbox"), 1)
        self.assertEqual({r[0] for r in self.gw.con.execute("SELECT source FROM event_log")}, {"oldledger"})
        self.assertEqual(self.gw.con.execute("SELECT status FROM inbox").fetchone()[0], "done")

    def test_20_the_feed_never_writes_the_keeper_rows_file(self):
        p = os.path.join(self.d.name, "k.json")
        json.dump({"rows": [row(1001, 2)]}, open(p, "w"))
        before = open(p).read()
        self.feed(seed.read_rows(p))
        self.assertEqual(open(p).read(), before)


class Refused(Base):
    def setUp(self):
        def decide(state, env):
            if env["event"]["kind"] == "SEEDED_FROM_OLD_LEDGER" and state and env["stage"] > state["stage"] + 1:
                raise dume.Refused("no rule for a jump from stage %s to %s" % (state["stage"], env["stage"]))
            return dume.fold(state, env)
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.db, self.log, self.now, self.decide = os.path.join(self.d.name, "ledger.db"), os.path.join(self.d.name, "drift.jsonl"), T0, decide
        self.open()

    def test_21_a_refused_jump_is_not_forced_into_the_shadow(self):
        self.feed([row(1001, 2)])
        res = self.feed([row(1001, 4)], at=T0 + 3600)
        self.assertEqual(self.stages(), {"1001": "2"})
        self.assertEqual(len(res["refused"]), 1)

    def test_22_the_refused_line_is_unexplained_and_names_ticket_from_and_to(self):
        self.feed([row(1001, 2)])
        self.feed([row(1001, 4)], at=T0 + 3600)
        l = [x for x in self.lines() if x.get("kind") == "feed"]
        self.assertEqual(len(l), 1)
        self.assertEqual((l[0]["ticket"], l[0]["shadow"], l[0]["keeper"], l[0]["explained"]), ("1001", "2", "4", False))
        self.assertIn("no rule for a jump", l[0]["reason"])

    def test_23_the_refused_change_stays_in_the_shadow_compare_as_unexplained(self):
        rows = [row(1001, 4)]
        self.feed([row(1001, 2)])
        self.feed(rows, at=T0 + 3600)
        self.assertEqual([(x["ticket"], x["shadow"], x["keeper"], x["explained"]) for x in self.compare(rows)], [("1001", "2", "4", False)])

    def test_24_the_next_hour_does_not_retry_or_force_it(self):
        self.feed([row(1001, 2)])
        self.feed([row(1001, 4)], at=T0 + 3600)
        n = self.count()
        self.feed([row(1001, 4)], at=T0 + 7200)
        self.assertEqual((self.stages(), self.count()), ({"1001": "2"}, n))
        self.assertEqual(self.gw.con.execute("SELECT count(*) FROM inbox WHERE status = 'rejected'").fetchone()[0], 1)

    def test_25_the_refused_line_is_logged_again_each_hour_it_stays_open(self):
        self.feed([row(1001, 2)])
        self.feed([row(1001, 4)], at=T0 + 3600)
        self.feed([row(1001, 4)], at=T0 + 7200)
        self.assertEqual(len([x for x in self.lines() if x.get("kind") == "feed"]), 2)

    def test_26_a_new_ticket_that_is_refused_has_from_none(self):
        def no(state, env):
            raise dume.Refused("never")
        self.gw.close()
        self.decide = no
        self.open()
        self.feed([row(1001, 2)])
        l = [x for x in self.lines() if x.get("kind") == "feed"]
        self.assertEqual((l[0]["shadow"], l[0]["keeper"], self.stages()), ("none", "2", {}))

    def test_27_a_refused_ticket_does_not_stop_the_others(self):
        self.feed([row(1001, 2), row(1002, 2)])
        self.feed([row(1001, 4), row(1002, 3)], at=T0 + 3600)
        self.assertEqual(self.stages(), {"1001": "2", "1002": "3"})

    def test_28_a_refused_hold_event_is_not_made_by_forcing_a_stage(self):
        self.feed([row(1001, 2)])
        self.feed([row(1001, 4, hold="x")], at=T0 + 3600)
        self.assertEqual(self.gw.state("1001")["work_state"], "active")

    def test_31_a_row_with_no_ts_refused_at_hour_1_and_2_stays_one_event_id(self):
        r1 = row(1001, 2)
        r4 = {k: v for k, v in row(1001, 4).items() if k != "ts"}
        self.feed([r1])
        self.feed([r4], at=T0 + 3600)
        ids, n = [x[0] for x in self.gw.con.execute("SELECT event_id FROM inbox ORDER BY id")], self.count("inbox")
        self.feed([r4], at=T0 + 7200)
        self.assertEqual(self.count("inbox"), n)
        self.assertEqual([x[0] for x in self.gw.con.execute("SELECT event_id FROM inbox ORDER BY id")], ids)

    def test_32_a_change_to_a_different_stage_after_a_refusal_is_queued_not_a_duplicate(self):
        self.feed([row(1001, 2)])
        self.feed([row(1001, 4)], at=T0 + 3600)
        seq, n = self.gw.last_seq("1001"), self.count("inbox")
        res = self.feed([row(1001, 3)], at=T0 + 7200)
        self.assertEqual(self.gw.last_seq("1001") - seq, 1)
        self.assertEqual((self.stages(), self.count("inbox"), res["queued"]), ({"1001": "3"}, n + 1, 1))

    def test_33_the_queued_count_is_zero_on_a_second_run_after_a_refusal(self):
        self.feed([row(1001, 2)])
        first = self.feed([row(1001, 4)], at=T0 + 3600)
        second = self.feed([row(1001, 4)], at=T0 + 7200)
        self.assertEqual((first["queued"], second["queued"]), (1, 0))
        self.assertEqual(len(second["refused"]), 1)

    def test_34_the_shadow_and_the_last_seq_are_read_once_a_run_not_once_a_ticket(self):
        calls = {"held": 0, "last": 0}
        real_held, real_last = feed.held, self.gw.last_seq

        def held(gw):
            calls["held"] += 1
            return real_held(gw)

        def last(t):
            calls["last"] += sys._getframe(1).f_globals["__name__"].endswith("feed")      # only the calls feed.py makes
            return real_last(t)
        feed.held, self.gw.last_seq = held, last
        self.addCleanup(setattr, feed, "held", real_held)
        self.feed([row(2000 + i, 2) for i in range(8)])
        self.assertLessEqual(calls["held"], 2)
        self.assertEqual(calls["last"], 0)
        self.assertEqual(len(self.stages()), 8)


class Wired(Base):
    def test_29_hourly_main_feeds_only_with_the_flag(self):
        from tests.test_p9b_hourly import Http  # noqa: F401
        for flag, want in ((False, {}), (True, {"1712": "3"})):
            d = tempfile.mkdtemp()
            kf = os.path.join(d, "k.json")
            json.dump({"rows": [row(1712, 3)]}, open(kf, "w"))
            os.utime(kf, (T0 - 60, T0 - 60))
            argv = ["--ledger", os.path.join(d, "l.db"), "--drift-log", os.path.join(d, "d.jsonl"), "--shadow", os.path.join(d, "s.jsonl"), "--state", os.path.join(d, "st.json"), "--keeper-rows", kf]
            hourly.main(argv + (["--feed"] if flag else []), http=Http(), env={"BIFROST_GH_TOKEN": "t"}, now=lambda: T0)
            gw = dume.Gateway(os.path.join(d, "l.db"), now=lambda: T0, backup=False)
            try:
                got = {t: r["stage"] for t, r in drift_job.ledger_rows(gw).items()}
            finally:
                gw.close()
            self.assertEqual({k: v for k, v in got.items() if k == "1712"}, want)
            shadow = [json.loads(x) for x in open(os.path.join(d, "d.jsonl")) if '"shadow"' in x and '"kind"' in x]
            self.assertEqual(len(shadow), 0 if flag else 1)

    def test_30_hourly_main_with_the_flag_and_no_fresh_keeper_file_is_not_checked(self):
        d = tempfile.mkdtemp()
        argv = ["--ledger", os.path.join(d, "l.db"), "--drift-log", os.path.join(d, "d.jsonl"), "--shadow", os.path.join(d, "s.jsonl"), "--state", os.path.join(d, "st.json"), "--feed"]
        hourly.main(argv, http=Http(), env={"BIFROST_GH_TOKEN": "t"}, now=lambda: T0)
        text = open(os.path.join(d, "d.jsonl")).read()
        self.assertIn("NOT CHECKED: Keeper rows", text)


from tests.test_p9b_hourly import Http  # noqa: E402

if __name__ == "__main__":
    unittest.main()
