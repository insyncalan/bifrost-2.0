"""W9-2: the daily Keeper shadow compare. A clean day; an unexplained difference restarts the count; a not-checked day restarts it; an explained difference does not; done = 7 clean days with the 4 drills."""
import unittest

from bifrost import db, ledger, shadow

SIDE = {"tickets": {"T1": {"stage": "1 Ready for Build", "release": None}}, "events": ["github:1", "github:2"], "writes": [{"ticket": "T1", "field": "status", "value": "1 Ready for Build"}]}


def copy(side, **over):
    return {**{k: (dict(v) if isinstance(v, dict) else list(v)) for k, v in side.items()}, **over}


class Shadow(unittest.TestCase):
    def day(self, d, keeper=None, explained=None, engine=None):
        return shadow.compare_day(d, engine or SIDE, keeper if keeper is not None else copy(SIDE), explained)

    def test_a_clean_day_has_no_difference(self):
        r = self.day("d1")
        self.assertEqual((r["status"], r["diffs"]), ("clean", []))

    def test_every_kind_of_difference_is_found_and_an_unexplained_one_restarts_the_count(self):
        k = copy(SIDE, tickets={"T1": {"stage": "2 Build", "release": "v1"}, "T2": {"stage": "0 Backlog", "release": None}}, events=["github:1"], writes=[])
        r = self.day("d3", k)
        self.assertEqual(sorted({d["kind"] for d in r["diffs"]}), ["event_count", "release", "stage", "write"])
        self.assertEqual(r["status"], "unexplained")
        self.assertEqual(shadow.streak([self.day("d1"), self.day("d2"), r, self.day("d4")]), 1)

    def test_events_are_compared_by_count_per_day_not_by_id(self):
        k = copy(SIDE, events=["github:100", "github:200"])      # other ids, the same number: Keeper's ids are its own, the engine's are made from the fact (ruled 28-11, count compare)
        self.assertEqual((self.day("d1", k)["status"], self.day("d1", k)["diffs"]), ("clean", []))
        r = self.day("d1", copy(SIDE, events=["github:1"]))
        self.assertEqual(r["status"], "unexplained")
        self.assertEqual(r["diffs"], [{"kind": "event_count", "key": "github", "engine": 2, "keeper": 1, "explained": None}])
        r = self.day("d1", copy(SIDE, events=[]))      # a recorded day with no events at all is a count of 0, not a missing side
        self.assertEqual([(d["engine"], d["keeper"]) for d in r["diffs"]], [(2, 0)])

    def test_only_github_events_are_counted_so_an_import_or_other_source_never_makes_a_difference(self):
        e = copy(SIDE, events=["github:1", "github:2", "cutover:T1", "gh:x"])
        k = copy(SIDE, events=["github:7", "github:8"])
        self.assertEqual(shadow.compare_day("d1", e, k)["status"], "clean")

    def test_a_count_difference_can_be_explained_by_its_one_key(self):
        r = self.day("d1", copy(SIDE, events=[]), {("event_count", "github"): "the engine maps only the facts, Keeper counts every GitHub event (ruled 28-11)"})
        self.assertEqual((r["status"], len(r["diffs"])), ("clean", 1))

    def test_a_side_with_no_events_recorded_is_still_not_checked(self):
        self.assertEqual(shadow.compare_day("d1", SIDE, copy(SIDE, events=None))["status"], "not_checked")

    def test_an_explained_difference_keeps_the_count_but_is_listed(self):
        k = copy(SIDE, events=["github:1", "github:2", "github:9"])
        r = self.day("d1", k, {("event_count", "github"): "Keeper wrote a comment event the engine does not model (ruled 28-11)"})
        self.assertEqual((r["status"], len(r["diffs"])), ("clean", 1))
        self.assertEqual(shadow.streak([r, self.day("d2")]), 2)

    def two(self, er, kr, explained=None):
        e = copy(SIDE, tickets={"T1": {"stage": "6 Released", "release": er}})
        k = copy(SIDE, tickets={"T1": {"stage": "6 Released", "release": kr}})
        return shadow.compare_day("d1", e, k, explained)

    def test_release_a_matching_release_is_clean_and_a_wrong_board_release_is_unexplained(self):
        self.assertEqual(self.two("1.2", "1.2")["status"], "clean")
        r = self.two("1.2", "1.3")
        self.assertEqual((r["status"], [(d["kind"], d["engine"], d["keeper"]) for d in r["diffs"]]), ("unexplained", [("release", "1.2", "1.3")]))
        self.assertEqual(self.two("1.2", "1.3", {("release", "T1"): "board lagged one day (ruled)"})["status"], "clean")

    def test_release_a_leading_v_is_dropped_on_both_sides(self):
        self.assertEqual(self.two("v1.2", "1.2")["status"], "clean")
        self.assertEqual(self.two("1.2", "V1.2")["status"], "clean")

    def test_release_that_cannot_be_read_is_not_checked_never_clean_and_never_raises(self):
        for bad in (5, ["1"], {"unread": "x"}):
            self.assertEqual(self.two(bad, "1.2")["status"], "not_checked")
            self.assertEqual(self.two("1.2", bad)["status"], "not_checked")
        e = copy(SIDE, tickets={"T1": {"stage": "1 Ready for Build"}})      # no release key at all
        self.assertEqual(shadow.compare_day("d1", e, SIDE)["status"], "not_checked")

    def test_the_engine_side_reads_the_release_from_the_ledger_and_an_unreadable_one_is_not_checked(self):
        con = db.migrate(db.connect())
        ledger.submit(con, {"ticket": "T1", "source": "gh", "source_id": "1", "event": {"type": "TICKET_CREATED"}, "actor": "login", "role": "Builder", "ts": 1}, writer="Builder")
        con.execute("UPDATE ticket_state SET stage = 6 WHERE ticket = 'T1'")
        side = shadow.engine_side(con, {})
        self.assertEqual(shadow.compare_day("d1", side, SIDE)["status"], "not_checked")      # Released, but no release tag in its events
        con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, outside_pipeline, content_sha, writer) VALUES ('T1', 2, 'gh:r', 'gh', 'r', 'RELEASE_CHECK_PASSED', ?, 6, 'a', 'Builder', 2, 'x', 0, 'x', 'Dum-E')", ('{"type":"RELEASE_CHECK_PASSED","evidence":"v1.2"}',))
        self.assertEqual(shadow.engine_side(con, {})["tickets"]["T1"]["release"], "1.2")

    def test_a_blank_or_non_text_reason_is_not_an_explanation(self):
        k = copy(SIDE, events=["github:1", "github:2", "github:9"])
        for why in ("", "  ", None, 5):
            self.assertEqual(self.day("d1", k, {("event_count", "github"): why})["status"], "unexplained")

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
        ledger.submit(con, {"ticket": "T1", "source": "gh", "source_id": "1", "event": {"type": "TICKET_CREATED"}, "actor": "login", "role": "Builder", "ts": 1}, writer="Builder")
        before = con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]      # the move itself queued its own board order (P0); the shadow read adds none
        side = shadow.engine_side(con, {"T1": {"status": "2 Build"}})
        self.assertEqual((side["tickets"]["T1"]["stage"], side["events"], side["writes"]), ("0 Backlog", ["gh:1"], [{"ticket": "T1", "field": "status", "value": "0 Backlog"}]))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], before)      # shadow: nothing is written

    def test_a_day_keeps_only_the_event_ids_of_that_dubai_day(self):
        con = db.migrate(db.connect())
        t0 = 1795809600      # 2026-11-28 00:00 Dubai (UTC+4) = 2026-11-27 20:00 UTC
        for sid, ts in (("before", t0 - 1), ("first", t0), ("last", t0 + 86399), ("next", t0 + 86400)):
            ledger.submit(con, {"ticket": "T" + sid, "source": "gh", "source_id": sid, "event": {"type": "TICKET_CREATED"}, "actor": "login", "role": "Builder", "ts": ts}, writer="Builder")
        board = {}
        self.assertEqual(shadow.engine_side(con, board, "2026-11-28")["events"], ["gh:first", "gh:last"])
        self.assertEqual(shadow.engine_side(con, board, "2026-11-27")["events"], ["gh:before"])
        self.assertEqual(sorted(shadow.engine_side(con, board)["events"]), ["gh:before", "gh:first", "gh:last", "gh:next"])      # no day: the whole log, as before
        self.assertEqual(shadow.engine_side(con, board, "2026-11-28")["tickets"], shadow.engine_side(con, board)["tickets"])      # tickets and writes are not day-filtered

    def test_a_day_that_is_not_a_date_gives_no_engine_side(self):
        con = db.migrate(db.connect())
        for bad in ("28-11-2026", "", "2026-13-01", 5):
            self.assertIsNone(shadow.engine_side(con, {}, bad), bad)


if __name__ == "__main__":
    unittest.main()
