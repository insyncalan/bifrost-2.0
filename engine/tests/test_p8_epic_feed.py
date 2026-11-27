"""P8 epic feed: the hourly feed (bifrost/feed.py) folds the live row's epic_split {title, parts[, by]} into a shadow EPIC_SPLIT event on the epic row's ticket,
so the P8 reader (release/cut_ready.py epics_from_ledger) sees every real split. Fixtures only: temp ledgers, no network.
Run: cd engine && python3 -m unittest tests.test_p8_epic_feed"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from bifrost import feed  # noqa: E402
from test_p9b_feed import Base, row, T0, HOUR  # noqa: E402

try:
    from release import cut_ready  # noqa: E402
except ImportError:
    cut_ready = None


def read_epics(db, merged_rows):
    """The P8 reader (release/cut_ready.epics_from_ledger) when this base has it (PR 212); otherwise the same read of the ledger, so the two reader tests run on every base:
    the last EPIC_SPLIT event of each epic ticket is its whole list of parts."""
    if cut_ready is not None:
        return cut_ready.epics_from_ledger(db, merged_rows)
    import sqlite3
    con = sqlite3.connect(db)
    try:
        rows = con.execute("SELECT ticket, body FROM event_log WHERE kind = 'EPIC_SPLIT' ORDER BY rowid").fetchall()
    finally:
        con.close()
    last = {str(t): json.loads(b) for t, b in rows}
    merged = {str(r) for r in merged_rows}
    return [{"epic": k, "title": b.get("title"), "parts": [{"row": str(r), "merged": str(r) in merged} for r in b.get("parts")]} for k, b in last.items()]

TITLE = "Epic - 3 Features split a big ticket"
PARTS = [1727, 1728, 1729]


def epic(n=1726, title=TITLE, parts=None, **kw):
    sp = {"title": title, "parts": list(PARTS) if parts is None else parts}
    sp.update(kw)
    return row(n, 2, epic_split=sp)


class Epic(Base):
    def events(self, ticket=None):
        q = "SELECT ticket, kind, body, stage FROM event_log WHERE kind = 'EPIC_SPLIT'" + (" AND ticket = '%s'" % ticket if ticket else "") + " ORDER BY seq, rowid"
        return [(t, k, json.loads(b), s) for t, k, b, s in self.gw.con.execute(q)]

    def test_a_split_row_gives_one_epic_split_event_on_the_epic_ticket(self):
        self.feed([epic()])
        ev = self.events()
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0][:2], ("1726", "EPIC_SPLIT"))
        self.assertEqual((ev[0][2]["epic"], ev[0][2]["title"], ev[0][2]["parts"]), ("1726", TITLE, PARTS))
        self.assertEqual(ev[0][2]["kind"], "EPIC_SPLIT")

    def test_the_event_changes_no_stage(self):
        self.feed([row(1726, 2)])
        before = self.stages()
        self.feed([epic()], at=T0 + 3600)
        self.assertEqual(self.stages(), before)
        self.assertIsNone(self.events()[0][3])

    def test_by_is_kept_when_the_row_has_it(self):
        self.feed([epic(by="lead-a")])
        self.assertEqual(self.events()[0][2]["by"], "lead-a")

    def test_no_by_key_when_the_row_has_none(self):
        self.feed([epic()])
        self.assertNotIn("by", self.events()[0][2])

    def test_the_shadow_state_holds_the_split(self):
        self.feed([epic()])
        self.assertEqual(self.gw.state("1726")["epic_split"], {"title": TITLE, "parts": PARTS})

    def test_two_epics_are_two_keys(self):
        self.feed([epic(1726), epic(1800, "Epic - 2 Features other", [1801, 1802])])
        self.assertEqual({e[0]: e[2]["parts"] for e in self.events()}, {"1726": PARTS, "1800": [1801, 1802]})

    def test_a_second_hour_with_the_same_split_queues_nothing(self):
        self.feed([epic()])
        n, i = self.count(), self.count("inbox")
        res = self.feed([epic()], at=T0 + 3600)
        self.assertEqual((self.count(), self.count("inbox"), res["queued"]), (n, i, 0))

    def test_a_third_hour_also_queues_nothing(self):
        self.feed([epic()])
        self.feed([epic()], at=T0 + 3600)
        n = self.count("inbox")
        self.feed([epic()], at=T0 + 7200)
        self.assertEqual(self.count("inbox"), n)

    def test_a_changed_split_is_a_new_event(self):
        self.feed([epic()])
        self.feed([epic(title="Epic - 2 Features split smaller", parts=[1727, 1728])], at=T0 + 3600)
        ev = self.events()
        self.assertEqual([e[2]["parts"] for e in ev], [PARTS, [1727, 1728]])

    def test_a_changed_split_keeps_the_first_in_the_state_the_fold_takes_the_first_only(self):
        self.feed([epic()])
        self.feed([epic(title="Epic - 2 Features split smaller", parts=[1727, 1728])], at=T0 + 3600)
        self.assertEqual(self.gw.state("1726")["epic_split"]["parts"], PARTS)

    def test_a_split_that_goes_back_to_an_earlier_value_is_a_new_event(self):
        self.feed([epic()])
        self.feed([epic(title="Epic - 2 Features split smaller", parts=[1727, 1728])], at=T0 + 3600)
        self.feed([epic()], at=T0 + 7200)
        self.assertEqual([e[2]["parts"] for e in self.events()], [PARTS, [1727, 1728], PARTS])

    def test_a_row_the_stage_plan_skips_still_gets_its_split(self):
        self.feed([row(1726, 1, release="none", epic_split={"title": TITLE, "parts": list(PARTS)})])
        self.assertEqual(len(self.events("1726")), 1)

    def test_a_refused_row_does_not_block_the_split_of_another(self):
        self.decide = lambda *a, **k: {"ok": False, "reason": "no"}
        res = self.feed([row(1001, 5), epic()])
        self.assertEqual(len(self.events("1726")), 1)

    def test_a_skipped_row_does_not_block_the_split_of_another(self):
        self.feed([{"row": "x"}, epic()])
        self.assertEqual(len(self.events("1726")), 1)

    def test_replay_then_the_p8_reader_sees_the_split(self):
        self.feed([epic(), epic(1800, "Epic - 2 Features other", [1801, 1802])])
        got = {e["epic"]: e for e in read_epics(self.db, ["1727"])}
        self.assertEqual(set(got), {"1726", "1800"})
        self.assertEqual(got["1726"]["title"], TITLE)
        self.assertEqual([(p["row"], p["merged"]) for p in got["1726"]["parts"]], [("1727", True), ("1728", False), ("1729", False)])

    def test_the_reader_tests_do_not_skip_on_a_base_without_the_reader(self):
        self.assertTrue(callable(read_epics))
        self.feed([epic()])
        self.assertEqual([e["epic"] for e in read_epics(self.db, [])], ["1726"])

    def test_the_reader_sees_the_last_event_of_a_changed_split(self):
        self.feed([epic()])
        self.feed([epic(title="Epic - 2 Features split smaller", parts=[1727, 1728])], at=T0 + 3600)
        got = read_epics(self.db, [])
        self.assertEqual([p["row"] for p in got[0]["parts"]], ["1727", "1728"])

    def bad(self, **sp):
        n = self.count("inbox")
        res = self.feed([row(1726, 2, epic_split=sp)])
        self.assertEqual(self.events(), [])
        lines = [x for x in self.lines() if "epic" in x.get("key", "")]
        self.assertEqual(len(lines), 1)
        self.assertIn("NOT CHECKED", lines[0]["line"])
        self.assertIn("1726", lines[0]["line"])
        self.assertTrue(res["checked"])

    def test_malformed_parts_not_a_list_gives_no_event_and_a_line(self):
        self.bad(title=TITLE, parts="1727,1728,1729")

    def test_malformed_title_wrong_shape_gives_no_event_and_a_line(self):
        self.bad(title="split a big ticket", parts=list(PARTS))

    def test_malformed_title_not_text_gives_no_event_and_a_line(self):
        self.bad(title=5, parts=list(PARTS))

    def test_malformed_one_part_gives_no_event_and_a_line(self):
        self.bad(title="Epic - 1 Features x", parts=[1727])

    def test_malformed_count_not_the_title_number_gives_no_event(self):
        self.bad(title="Epic - 2 Features x", parts=list(PARTS))

    def test_malformed_part_is_the_epic_itself_gives_no_event(self):
        self.bad(title="Epic - 2 Features x", parts=[1726, 1727])

    def test_malformed_duplicate_parts_gives_no_event(self):
        self.bad(title="Epic - 2 Features x", parts=[1727, 1727])

    def test_malformed_split_not_a_dict_gives_no_event_and_a_line(self):
        self.feed([row(1726, 2, epic_split="Epic - 3 Features x")])
        self.assertEqual(self.events(), [])
        self.assertEqual(len([x for x in self.lines() if "epic" in x.get("key", "")]), 1)

    def test_malformed_by_not_text_gives_no_event(self):
        self.bad(title=TITLE, parts=list(PARTS), by=7)

    def test_one_line_a_run_for_several_bad_rows_and_the_good_one_is_still_fed(self):
        bad = {"title": "x", "parts": []}
        self.feed([row(1, 2, epic_split=bad), row(2, 2, epic_split=bad), epic()])
        lines = [x for x in self.lines() if "epic" in x.get("key", "")]
        self.assertEqual(len(lines), 1)
        self.assertTrue("1" in lines[0]["line"] and "2" in lines[0]["line"])
        self.assertEqual(len(self.events("1726")), 1)

    def test_a_malformed_row_is_no_crash_when_the_ticket_is_not_a_number(self):
        res = self.feed([{"row": "abc", "stage": 2, "release": "1.3", "epic_split": {"title": TITLE, "parts": list(PARTS)}}])
        self.assertTrue(res["checked"])
        self.assertEqual(self.events(), [])

    def test_a_title_only_change_is_a_new_event(self):
        self.feed([epic()])
        self.feed([epic(title="Epic - 3 Features another description")], at=T0 + 3600)
        self.assertEqual([e[2]["title"] for e in self.events()], [TITLE, "Epic - 3 Features another description"])

    def test_a_parts_only_change_is_a_new_event(self):
        self.feed([epic()])
        self.feed([epic(parts=[1727, 1728, 1730])], at=T0 + 3600)
        self.assertEqual([e[2]["parts"] for e in self.events()], [PARTS, [1727, 1728, 1730]])

    def test_empty_but_not_none_splits_are_malformed_with_a_line(self):
        for i, sp in enumerate(({}, "", 0, [], False)):
            self.feed([row(1726, 2, epic_split=sp)], at=T0 + 3600 * (i + 1))
        self.assertEqual(self.events(), [])
        self.assertEqual(len([x for x in self.lines() if "epic" in x.get("key", "")]), 5)

    def test_the_line_names_the_bad_rows_exactly(self):
        bad = {"title": "x", "parts": []}
        self.feed([row(31, 2, epic_split=bad), row(7, 2, epic_split=bad)])
        self.assertIn("row(s) 31, 7 is", [x for x in self.lines() if "epic" in x.get("key", "")][0]["line"])

    def test_a_row_with_no_usable_number_gives_the_line(self):
        self.feed([{"row": "abc", "stage": 2, "release": "1.3", "epic_split": {"title": TITLE, "parts": list(PARTS)}}])
        self.assertEqual(len([x for x in self.lines() if "epic" in x.get("key", "")]), 1)

    def test_two_changes_queued_before_a_replay_are_two_events(self):
        self.feed([row(1726, 2)])
        a, _ = feed.epic_events(self.gw, [epic()], HOUR, T0)
        b, _ = feed.epic_events(self.gw, [epic(title="Epic - 2 Features x", parts=[1727, 1728])], HOUR, T0)
        self.assertEqual([self.gw.take_in(e) for e in a + b], ["queued", "queued"])
        self.assertNotEqual(a[0]["source_id"], b[0]["source_id"])

    def test_two_splits_with_one_title_and_other_parts_before_a_replay_are_two_events(self):
        self.feed([row(1726, 2)])
        a, _ = feed.epic_events(self.gw, [epic()], HOUR, T0)
        b, _ = feed.epic_events(self.gw, [epic(parts=[1727, 1728, 1730])], HOUR, T0)
        self.assertNotEqual(a[0]["source_id"], b[0]["source_id"])

    def test_the_event_is_dated_at_the_hour_it_was_fed(self):
        self.feed([epic()], at=T0 + 77)
        self.assertEqual(self.gw.con.execute("SELECT ts FROM event_log WHERE kind = 'EPIC_SPLIT'").fetchone()[0], T0 + 77)

    def test_a_row_without_epic_split_adds_nothing(self):
        self.feed([row(1726, 2)])
        self.assertEqual(self.events(), [])
        self.assertFalse([x for x in self.lines() if "epic" in x.get("key", "")])

    def test_epic_split_none_is_no_split_and_no_line(self):
        self.feed([row(1726, 2, epic_split=None)])
        self.assertEqual(self.events(), [])
        self.assertFalse([x for x in self.lines() if "epic" in x.get("key", "")])

    def test_rows_none_keeps_its_one_not_checked_line_and_no_event(self):
        res = self.feed(None)
        self.assertEqual((res["checked"], res["queued"]), (False, 0))
        self.assertEqual(self.events(), [])
        self.assertEqual(len(self.lines()), 1)

    def test_the_split_counts_in_queued_and_applied(self):
        res = self.feed([epic()])
        self.assertEqual((res["queued"], res["applied"]), (2, 2))

    def test_the_event_comes_from_the_feed_source_and_actor(self):
        self.feed([epic()])
        src, actor = self.gw.con.execute("SELECT source, actor FROM event_log WHERE kind = 'EPIC_SPLIT'").fetchone()
        self.assertEqual((src, actor), (feed.seed.SOURCE, feed.seed.ACTOR))

    def test_ticket_keeps_a_plain_number_as_its_text(self):
        self.assertEqual(feed._ticket({"row": 1726}), "1726")
        self.assertEqual(feed._ticket({"row": " 1726 "}), "1726")

    def test_ticket_of_a_leading_zero_key_is_the_key_seed_plan_gives(self):
        self.assertEqual(feed._ticket({"row": "007"}), "007")
        self.assertEqual(feed._ticket({"row": "0042"}), "0042")

    def test_ticket_of_zero_is_none(self):
        self.assertIsNone(feed._ticket({"row": "0"}))
        self.assertIsNone(feed._ticket({"row": 0}))
        self.assertIsNone(feed._ticket({"row": "000"}))

    def test_ticket_of_a_non_ascii_digit_is_none_not_a_crash(self):
        self.assertIsNone(feed._ticket({"row": "\u00b2"}))
        self.assertIsNone(feed._ticket({"row": "\u0663"}))

    def test_a_leading_zero_epic_row_is_the_epic_ticket_as_the_stage_plan_keys_it(self):
        self.feed([{**row(7, 2, epic_split={"title": "Epic - 2 Features x", "parts": [8, 9]}), "row": "007"}])
        self.assertEqual([e[0] for e in self.events()], ["007"])

    def test_a_leading_zero_epic_row_is_one_shadow_ticket_with_its_stage_and_the_split(self):
        self.feed([{**row(7, 2, epic_split={"title": "Epic - 2 Features x", "parts": [8, 9]}), "row": "007"}])
        self.assertEqual(self.stages(), {"007": "2"})
        self.assertEqual(self.gw.con.execute("SELECT count(*) FROM ticket_state").fetchone()[0], 1)
        self.assertIn("epic_split", json.loads(self.gw.con.execute("SELECT state FROM ticket_state WHERE ticket = '007'").fetchone()[0]))

    def test_a_repeated_row_number_is_taken_once_the_first_split_wins(self):
        a = epic()
        b = {**epic(parts=[1, 2, 3]), "title": "other"}
        self.feed([a, b])
        ev = self.events()
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0][2]["parts"], PARTS)
        self.assertEqual([x for x in self.lines() if "epic" in x.get("key", "")], [])

    def test_a_repeated_row_number_whose_first_taken_row_has_no_split_gives_no_event(self):
        self.feed([row(1726, 2), epic()])
        self.assertEqual(self.events(), [])

    def test_a_later_event_on_the_epic_ticket_does_not_queue_the_same_split_again(self):
        self.feed([epic()])
        self.feed([{**epic(), "hold": "waiting"}], at=T0 + 3600)
        self.assertEqual(self.gw.con.execute("SELECT count(*) FROM event_log WHERE ticket = '1726' AND kind = 'HOLD_SET'").fetchone()[0], 1)
        self.feed([{**epic(), "hold": "waiting"}], at=T0 + 7200)
        self.assertEqual(len(self.events()), 1)

    def test_a_blank_by_is_refused_with_the_line(self):
        self.feed([epic(by=" ")])
        self.assertEqual(self.events(), [])
        self.assertEqual(len([x for x in self.lines() if "epic" in x.get("key", "")]), 1)

    def test_the_same_bad_row_twice_is_named_once(self):
        bad = {"title": "x", "parts": []}
        self.feed([{**row(0, 2, epic_split=bad), "row": "0"}, {**row(0, 2, epic_split=bad), "row": "0"}])
        self.assertIn("row(s) 0 is", [x for x in self.lines() if "epic" in x.get("key", "")][0]["line"])

    def test_the_bad_rows_are_named_in_sorted_order(self):
        bad = {"title": "x", "parts": []}
        self.feed([row(7, 2, epic_split=bad), row(31, 2, epic_split=bad)])
        self.assertIn("row(s) 31, 7 is", [x for x in self.lines() if "epic" in x.get("key", "")][0]["line"])

    def test_row_one_is_a_usable_epic_row_and_gets_its_event(self):
        self.feed([epic(1, title="Epic - 2 Features first rows", parts=[2, 3])])
        ev = self.events("1")
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0][0], ev[0][1], ev[0][2]["epic"]), ("1", "EPIC_SPLIT", "1"))
        self.assertEqual([x for x in self.lines() if "epic" in x.get("key", "")], [])

    def test_two_different_unusable_rows_are_both_named(self):
        sp = {"title": TITLE, "parts": list(PARTS)}
        self.feed([{"row": "0", "stage": 2, "release": "1.3", "epic_split": sp}, {"row": "x", "stage": 2, "release": "1.3", "epic_split": sp}])
        line = [x for x in self.lines() if "epic" in x.get("key", "")][0]["line"]
        self.assertIn("row(s) 0, x is", line)

    def test_the_last_split_is_the_one_with_the_later_rowid_when_two_share_a_seq(self):
        # the real ledger refuses two events with one (ticket, seq); this pins the SQL tiebreak on a plain table that allows it
        import sqlite3

        class Stub:
            con = sqlite3.connect(":memory:")

            def last_seq(self, t):
                return 2
        gw = Stub()
        gw.con.execute("CREATE TABLE event_log (ticket TEXT, seq INTEGER, kind TEXT, body TEXT)")
        other = {"title": "Epic - 3 Features other", "parts": [5, 6, 7]}
        same = {"title": TITLE, "parts": list(PARTS)}
        for body in (other, same):
            gw.con.execute("INSERT INTO event_log VALUES ('1726', 2, 'EPIC_SPLIT', ?)", (json.dumps(body),))
        out, lines = feed.epic_events(gw, [epic()], HOUR, T0)
        self.assertEqual(out, [])
        self.assertEqual(lines, [])

    def test_eight_bad_rows_are_named_in_text_sorted_order_whatever_the_hash_seed(self):
        # eight names: a set of strings iterates in sorted order in 1 of 40320 runs, so an unsorted set cannot pass by luck
        bad = {"title": "x", "parts": []}
        self.feed([row(n, 2, epic_split=bad) for n in (9, 10, 100, 2, 33, 4, 81, 15)])
        self.assertIn("row(s) 10, 100, 15, 2, 33, 4, 81, 9 is", [x for x in self.lines() if "epic" in x.get("key", "")][0]["line"])

    def test_a_first_row_the_stage_plan_does_not_take_does_not_use_up_the_row_number(self):
        # the feed follows seed.plan: a backlog row (release none, stage 0) is not taken, so the second row of that number is the first taken one
        self.feed([row(1726, 0, release="none"), epic()])
        ev = self.events("1726")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0][2]["parts"], PARTS)

    def test_the_fold_keeps_a_by_key_the_event_names_even_when_empty(self):
        from bifrost import dume
        env = {"ticket": "5", "ts": 1, "event": {"kind": "EPIC_SPLIT", "epic": "5", "title": "Epic - 2 Features x", "parts": [8, 9], "by": ""}}
        self.assertEqual(dume.fold(None, env)["epic_split"].get("by"), "")

    def test_a_leading_zero_epic_row_cannot_be_one_of_its_own_parts(self):
        self.feed([{**row(7, 2, epic_split={"title": "Epic - 2 Features x", "parts": [7, 8]}), "row": "007"}])
        self.assertEqual(self.events(), [])

    def test_a_zero_epic_row_gives_no_event_and_the_line(self):
        self.feed([{**epic(), "row": "0"}])
        self.assertEqual(self.events(), [])
        self.assertEqual(len([x for x in self.lines() if "epic" in x.get("key", "")]), 1)

    def test_a_skipped_epic_row_has_a_shadow_ticket_with_stage_none(self):
        self.feed([row(1726, 1, release="none", epic_split={"title": TITLE, "parts": list(PARTS)})])
        ev = self.events("1726")
        self.assertEqual(len(ev), 1)
        self.assertIsNone(ev[0][3])
        self.assertEqual(self.stages()["1726"], "0")
        self.assertEqual(self.gw.con.execute("SELECT count(*) FROM event_log WHERE ticket = '1726' AND stage IS NOT NULL").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
