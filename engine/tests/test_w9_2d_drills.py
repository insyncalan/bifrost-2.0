"""W9-2d: the release_cut and revert shadow drills as fixtures: the stream goes through the real ledger, the engine side matches a Keeper side, the day is clean, the drill is marked staged, and a wrong Keeper side is caught."""
import unittest

from bifrost import drill_fixtures as d, shadow


class Drills(unittest.TestCase):
    def test_release_cut_ends_released_with_its_tag_and_the_day_is_clean(self):
        eng, got = d.run("release_cut")
        self.assertEqual(eng["tickets"]["DR1"], {"stage": "6 Released", "release": "9.9.0"})
        self.assertEqual(len(eng["events"]), len(got))
        day, rec = d.drill_day("release_cut", "d1")
        self.assertEqual((day["status"], day["diffs"], rec), ("clean", [], {"name": "release_cut", "staged": True, "day": "d1"}))

    def test_revert_returns_the_merged_ticket_to_build_with_no_release_and_the_day_is_clean(self):
        eng, _ = d.run("revert")
        self.assertEqual(eng["tickets"]["DR2"], {"stage": "2 Build", "release": None})
        day, rec = d.drill_day("revert", "d2")
        self.assertEqual((day["status"], rec["name"]), ("clean", "revert"))

    def test_a_keeper_that_kept_the_reverted_ticket_merged_is_an_unexplained_difference(self):
        eng, _ = d.run("revert")
        keeper = d.keeper_side(eng)
        keeper["tickets"]["DR2"] = {"stage": "5 Merged", "release": None}
        r = shadow.compare_day("d2", eng, keeper)
        self.assertEqual(r["status"], "unexplained")
        self.assertIn(("stage", "DR2"), [(x["kind"], x["key"]) for x in r["diffs"]])

    def test_a_keeper_with_another_release_tag_is_caught(self):
        eng, _ = d.run("release_cut")
        keeper = d.keeper_side(eng)
        keeper["tickets"]["DR1"] = {"stage": "6 Released", "release": "9.9.1"}
        self.assertEqual(shadow.compare_day("d1", eng, keeper)["status"], "unexplained")

    def test_the_two_staged_drills_count_in_the_status_and_the_other_two_stay_missing(self):
        days, recs = [], []
        for i, n in enumerate(("release_cut", "revert"), 1):
            day, rec = d.drill_day(n, "d%d" % i)
            days.append(day)
            recs.append(rec)
        days += [shadow.compare_day("d%d" % i, *(d.run("revert")[0],) * 2) for i in range(3, 8)]
        s = shadow.status(days, recs)
        self.assertEqual((s["streak"], s["drills_missing"], s["staged"], s["done"]), (7, ["force_push", "hand_merge"], ["release_cut", "revert"], False))


if __name__ == "__main__":
    unittest.main()
