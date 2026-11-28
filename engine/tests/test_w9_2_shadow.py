"""W9-2: the daily Keeper shadow compare. A clean day; an unexplained difference restarts the count; a not-checked day restarts it; an explained difference does not; done = 7 clean days with the 4 drills."""
import unittest

from bifrost import db, ledger, shadow

SIDE = {"tickets": {"T1": {"stage": "1 Ready for Build"}}, "events": ["gh:1", "gh:2"], "writes": [{"ticket": "T1", "field": "status", "value": "1 Ready for Build"}]}


def copy(side, **over):
    return {**{k: (dict(v) if isinstance(v, dict) else list(v)) for k, v in side.items()}, **over}


class Shadow(unittest.TestCase):
    def day(self, d, keeper=None, explained=None, engine=None):
        return shadow.compare_day(d, engine or SIDE, keeper if keeper is not None else copy(SIDE), explained)

    def test_a_clean_day_has_no_difference(self):
        r = self.day("d1")
        self.assertEqual((r["status"], r["diffs"]), ("clean", []))

    def test_every_kind_of_difference_is_found_and_an_unexplained_one_restarts_the_count(self):
        k = copy(SIDE, tickets={"T1": {"stage": "2 Build"}, "T2": {"stage": "0 Backlog"}}, events=["gh:1", "gh:3"], writes=[])
        r = self.day("d3", k)
        self.assertEqual(sorted({d["kind"] for d in r["diffs"]}), ["event", "stage", "write"])
        self.assertEqual(r["status"], "unexplained")
        self.assertEqual(shadow.streak([self.day("d1"), self.day("d2"), r, self.day("d4")]), 1)

    def test_an_explained_difference_keeps_the_count_but_is_listed(self):
        k = copy(SIDE, events=["gh:1", "gh:2", "gh:9"])
        r = self.day("d1", k, {("event", "gh:9"): "Keeper wrote a comment event the engine does not model (ruled 28-11)"})
        self.assertEqual((r["status"], len(r["diffs"])), ("clean", 1))
        self.assertEqual(shadow.streak([r, self.day("d2")]), 2)

    def test_release_is_not_compared_so_v1_and_1_are_the_same_and_a_release_difference_is_no_difference(self):
        e = copy(SIDE, tickets={"T1": {"stage": "1 Ready for Build", "release": "v1"}})
        k = copy(SIDE, tickets={"T1": {"stage": "1 Ready for Build", "release": "1"}})
        self.assertEqual(shadow.compare_day("d1", e, k)["status"], "clean")

    def test_a_blank_or_non_text_reason_is_not_an_explanation(self):
        k = copy(SIDE, events=["gh:1", "gh:2", "gh:9"])
        for why in ("", "  ", None, 5):
            self.assertEqual(self.day("d1", k, {("event", "gh:9"): why})["status"], "unexplained")

    def test_junk_in_a_side_is_not_checked_and_never_raises(self):
        for bad in (copy(SIDE, writes=[["x", None]]), copy(SIDE, events=[[1]]), copy(SIDE, events=[{"a": 1}]), copy(SIDE, tickets={"T1": "text"}),
                    copy(SIDE, tickets={"T1": {"stage": 3}}), copy(SIDE, writes=[{"ticket": "T1", "field": "status", "value": ["x"]}]), copy(SIDE, writes=[None])):
            for sides in ((SIDE, bad), (bad, SIDE)):
                self.assertEqual(shadow.compare_day("d1", *sides)["status"], "not_checked", bad)

    def test_a_board_that_was_not_read_gives_no_engine_side(self):
        con = db.migrate(db.connect())
        self.assertIsNone(shadow.engine_side(con, None))
        self.assertEqual(shadow.compare_day("d1", shadow.engine_side(con, None), SIDE)["status"], "not_checked")

    def test_a_day_that_could_not_be_read_is_not_checked_and_restarts_the_count(self):
        for bad in (None, {"tickets": 3}):
            r = shadow.compare_day("d2", SIDE, bad)
            self.assertEqual(r["status"], "not_checked")
        self.assertEqual(shadow.streak([self.day("d1"), r, self.day("d3")]), 1)

    def test_done_needs_seven_clean_days_and_the_four_drills_staged_ones_marked(self):
        days = [self.day(f"d{i}") for i in range(1, 8)]
        drills = [{"name": n, "staged": n == "revert", "day": "d3"} for n in shadow.DRILLS[:3]]
        s = shadow.status(days, drills)
        self.assertEqual((s["streak"], s["done"], s["drills_missing"]), (7, False, ["hand_merge"]))
        s = shadow.status(days, drills + [{"name": "hand_merge", "staged": False, "day": "d6"}])
        self.assertEqual((s["done"], s["staged"]), (True, ["revert"]))
        self.assertFalse(shadow.status(days[:6], drills)["done"])
        self.assertEqual(shadow.status(days + [shadow.compare_day("d8", SIDE, None)], drills)["streak"], 0)      # a drill from before the restart does not count

    def test_the_engine_side_is_read_from_the_ledger_and_the_would_be_write_is_listed(self):
        con = db.migrate(db.connect())
        ledger.submit(con, {"ticket": "T1", "source": "gh", "source_id": "1", "event": {"type": "TICKET_CREATED"}, "actor": "login", "role": "Builder", "ts": 1})
        side = shadow.engine_side(con, {"T1": {"status": "2 Build"}})
        self.assertEqual((side["tickets"]["T1"]["stage"], side["events"], side["writes"]), ("0 Backlog", ["gh:1"], [{"ticket": "T1", "field": "status", "value": "0 Backlog"}]))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)      # shadow: nothing is written


if __name__ == "__main__":
    unittest.main()
