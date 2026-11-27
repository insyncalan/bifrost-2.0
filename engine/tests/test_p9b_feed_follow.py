"""P9b A1 follow: the feed follows any ticket the shadow already holds, whatever its release or stage (owner ruling 28-11); rows the shadow never held with release none and not in work are not fed.
Run: cd engine && python3 -m unittest tests.test_p9b_feed_follow"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import drift, dume, feed, seed  # noqa: E402
from tests.test_p9b_feed import Base, T0, row  # noqa: E402


def refuse_jumps(state, env):
    if env.get("source") == seed.SOURCE and env.get("stage") is not None and env["event"]["kind"] == "SEEDED_FROM_OLD_LEDGER" and env["stage"] != 2:
        return {"status": "refused", "reason": "no jump"}
    return dume.fold(state, env)


class Follow(Base):
    def held_at(self, n, stage, release="1.3"):
        self.feed([row(n, stage, release)])
        self.assertEqual(self.stages()[str(n)], str(seed.new_stage(row(n, stage))))

    def refusing(self):
        self.decide = refuse_jumps
        self.gw.close()
        self.open()

    def test_01_held_0_vs_keeper_1_release_none_is_fed(self):
        self.held_at(1001, 0)
        self.feed([row(1001, 1, "none")], at=T0 + 3600)
        self.assertEqual(self.stages()["1001"], "1")

    def test_02_held_3_vs_keeper_old_7_release_none_reaches_5(self):
        self.held_at(1627, 3)
        self.feed([row(1627, 7, "none")], at=T0 + 3600)
        self.assertEqual(self.stages()["1627"], "5")

    def test_03_not_held_release_none_not_in_work_is_not_fed(self):
        res = self.feed([row(1002, 1, "none")])
        self.assertEqual((self.stages(), res["queued"], res["skipped"]), ({}, 0, 1))

    def test_04_not_held_release_none_in_work_is_fed_as_before(self):
        self.feed([row(1003, 3, "none")])
        self.assertEqual(self.stages(), {"1003": "3"})

    def test_05_held_with_real_release_as_before(self):
        self.held_at(1004, 2)
        self.feed([row(1004, 4, "1.4")], at=T0 + 3600)
        self.assertEqual((self.stages()["1004"], self.gw.state("1004")["release"]), ("4", "1.4"))

    def test_06_refused_jump_stays_unexplained_not_forced(self):
        self.refusing()
        self.held_at(1005, 2)
        res = self.feed([row(1005, 1, "none")], at=T0 + 3600)
        self.assertEqual(self.stages()["1005"], "2")
        self.assertEqual(len(res["refused"]), 1)
        ln = [x for x in self.lines() if x.get("kind") == "feed"]
        self.assertEqual((len(ln), ln[0]["explained"], ln[0]["ticket"], ln[0]["shadow"], ln[0]["keeper"]), (1, False, "1005", "2", "1"))

    def test_07_second_run_adds_nothing(self):
        self.held_at(1006, 0)
        self.feed([row(1006, 1, "none")], at=T0 + 3600)
        n, i = self.count(), self.count("inbox")
        res = self.feed([row(1006, 1, "none")], at=T0 + 7200)
        self.assertEqual((self.count(), self.count("inbox"), res["queued"]), (n, i, 0))

    def test_08_same_hour_retry_queues_nothing_twice(self):
        self.held_at(1007, 0)
        self.feed([row(1007, 1, "none")], at=T0 + 3600)
        i = self.count("inbox")
        self.feed([row(1007, 1, "none")], at=T0 + 3600)
        self.assertEqual(self.count("inbox"), i)

    def test_09_event_id_is_stable_and_has_the_last_seq(self):
        self.held_at(1008, 0)
        last = self.gw.last_seq("1008")
        have = feed.held(self.gw)
        todo, _, _ = seed.plan([row(1008, 1, "none")], have, follow=have)
        t = todo[0]
        ev = {"kind": "SEEDED_FROM_OLD_LEDGER"}
        a = feed.envelope("1008", ev, t[1], last, [t[1], t[2]], 5)
        b = feed.envelope("1008", ev, t[1], last, [t[1], t[2]], 9)
        c = feed.envelope("1008", ev, t[1], last + 1, [t[1], t[2]], 5)
        self.assertEqual(a["source_id"], b["source_id"])
        self.assertNotEqual(a["source_id"], c["source_id"])

    def test_10_read_failure_is_not_checked(self):
        self.held_at(1009, 0)
        res = self.feed(None, at=T0 + 3600)
        self.assertFalse(res["checked"])
        self.assertTrue(any("NOT CHECKED" in x.get("line", "") for x in self.lines()))
        self.assertEqual(self.stages()["1009"], "0")

    def test_11_int_and_text_row_keys(self):
        self.held_at(1010, 0)
        self.held_at(1011, 0)
        self.feed([row(1010, 1, "none"), row("1011", 1, "none")], at=T0 + 3600)
        self.assertEqual((self.stages()["1010"], self.stages()["1011"]), ("1", "1"))

    def test_12_equal_stage_release_none_second_time_adds_no_event(self):
        self.held_at(1012, 1)
        self.feed([row(1012, 1, "none")], at=T0 + 3600)
        n = self.count()
        self.feed([row(1012, 1, "none")], at=T0 + 7200)
        self.assertEqual(self.count(), n)

    def test_13_compare_after_feed_zero_for_fed_backlog_keeps_known_reason(self):
        self.held_at(1013, 0)
        self.held_at(1014, 3)
        rows = [row(1013, 1, "none"), row(1014, 7, "none"), row(1015, 1, "none")]
        self.feed(rows, at=T0 + 3600)
        self.assertEqual(self.stages(), {"1013": "1", "1014": "5"})
        keeper = {str(r["row"]): str(seed.new_stage(r)) for r in rows}
        d = drift.shadow_compare(self.stages(), keeper, {"1015": "backlog"})
        self.assertEqual([(x["ticket"], x["explained"]) for x in d], [("1015", True)])
        self.assertEqual([x["ticket"] for x in drift.shadow_compare(self.stages(), keeper, None) if not x["explained"]], ["1015"])

    def test_14_hold_set_after_stage_landed_for_followed_row(self):
        self.held_at(1016, 0)
        self.feed([row(1016, 1, "none", hold="wait")], at=T0 + 3600)
        self.assertEqual(self.stages()["1016"], "1")
        self.assertEqual(self.gw.state("1016")["hold"]["reason"], "wait")

    def test_15_refused_followed_row_gets_no_hold(self):
        self.refusing()
        self.held_at(1017, 2)
        self.feed([row(1017, 1, "none", hold="wait")], at=T0 + 3600)
        self.assertFalse((self.gw.state("1017").get("hold") or {}).get("reason"))

    def test_16_row_without_stage_or_repeated_number_still_skipped(self):
        self.held_at(1018, 0)
        res = self.feed([row(1018, None, "none"), row(1018, 1, "none"), row(1018, 4, "none")], at=T0 + 3600)
        self.assertEqual(self.stages()["1018"], "1")
        self.assertEqual(res["skipped"], 2)


if __name__ == "__main__":
    unittest.main()
