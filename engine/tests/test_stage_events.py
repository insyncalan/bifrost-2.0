"""Row 1879 AP4 to AP10, the engine side (bifrost/stage_events.py): the writer, the feed's moves from the log, the one-time import, the compare, the NOT CHECKED text and the flag. The store is a fake with JetStream's msg-id dedup; nothing is live (the tower patches are a later piece)."""
import datetime
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from bifrost import stage_events as se  # noqa: E402

T0 = 1_800_000_000


class Store:
    def __init__(self, fail_append=False, fail_read=False, junk=None):
        self.msgs, self.ids, self.fail_append, self.fail_read, self.junk = [], set(), fail_append, fail_read, junk

    def append(self, subject, payload, msg_id):
        if self.fail_append:
            raise ConnectionError("down")
        if msg_id in self.ids:
            return False
        self.ids.add(msg_id)
        self.msgs.append((subject, payload))
        return True

    def read_all(self):
        if self.fail_read:
            raise ConnectionError("down")
        return list(self.msgs) + ([("x", self.junk)] if self.junk is not None else [])


def ev(ticket="1233", frm=2, to=3, rev=5, ts=T0, **kw):
    return dict(dict(ticket=ticket, **{"from": frm}, to=to, ts=ts, actor="writer-x", role="role-x", basis="ledger write rev %d" % rev, pr=7, source_rev=rev), **kw)


class TheWriter(unittest.TestCase):
    def test_one_move_one_event(self):
        e = se.event_of("1233", {"stage": 2}, {"stage": 3, "pr": 7}, 5, "writer-x", "role-x", T0)
        self.assertEqual(e, ev(rev=5))
        s = Store()
        self.assertEqual((se.record(s, e), se.record(s, e)), ("written", "duplicate"))      # the same revision twice: one event
        self.assertEqual(len(s.msgs), 1)
        self.assertEqual(s.msgs[0][0], "ENGINE_EVENTS.stage.1233")
        self.assertEqual(se.record(s, ev(rev=6, frm=3, to=4)), "written")                   # another revision is another event

    def test_a_write_that_keeps_the_stage_is_no_event_and_a_new_row_has_from_none(self):
        self.assertIsNone(se.event_of("1", {"stage": 3}, {"stage": 3, "owner": "x"}, 9, "a", "r", T0))
        self.assertIsNone(se.event_of("1", {"stage": 3}, {"stage": 3}, 9, "a", "r", T0))
        self.assertIsNone(se.event_of("1", {"stage": 0}, {"stage": 0}, 9, "a", "r", T0))
        self.assertEqual(se.event_of("1", None, {"stage": 0}, 1, "a", "r", T0)["from"], None)

    def test_a_write_that_cannot_give_an_event_is_refused_not_guessed(self):
        for args in (("1", {"stage": 1}, {"stage": "x"}, 5, "a", "r", T0), ("1", {"stage": 1}, {"stage": 2}, 0, "a", "r", T0), ("1", {"stage": 1}, {"stage": 2}, True, "a", "r", T0),
                     ("1", {"stage": 1}, {"stage": 2}, 5, " ", "r", T0), ("1", {"stage": 1}, None, 5, "a", "r", T0)):
            with self.assertRaises(ValueError):
                se.event_of(*args)

    def test_a_failed_publish_is_flagged_and_never_raises(self):
        r = se.record(Store(fail_append=True), ev())
        self.assertTrue(r.startswith("FLAGGED: ConnectionError"), r)
        self.assertTrue(se.record(Store(), ev(rev=0)).startswith("FLAGGED"))
        self.assertTrue(se.record(Store(), dict(ev(), ticket="")).startswith("FLAGGED"))


class TheFeed(unittest.TestCase):
    def feed(self, **kw):
        s = Store()
        for e in (ev("1233", 2, 3, 5, T0 + 60), ev("1100", 0, 1, 2, T0)):
            se.record(s, e)
        return se.feed_moves(s, titles={"1233": "T" * 120}, releases={"1233": "1.3"}, **kw)

    def test_feed_with_no_state_files_is_the_same(self):
        a, why = self.feed()
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as d:          # an empty folder: no movements.jsonl, no prev.json, no snapshots/
            os.chdir(d)
            try:
                b, _ = self.feed()
                self.assertEqual(os.listdir(d), [])      # and the feed made none
            finally:
                os.chdir(cwd)
        self.assertEqual((a, why), (b, None))
        self.assertEqual([m["row"] for m in a], [1100, 1233])      # oldest first

    def test_out_copy_keeps_its_shape(self):
        moves, _ = self.feed(dt_full=lambda t: "DT", hm=lambda t: "HM")
        self.assertEqual(sorted(moves[1]), sorted(se.MOVE_KEYS))
        self.assertEqual(len(moves[1]["title"]), 90)
        self.assertEqual((moves[1]["release"], moves[1]["from"], moves[1]["to"], moves[1]["pr"], moves[1]["dt"], moves[1]["hm"]), ("1.3", 2, 3, 7, "DT", "HM"))
        many = [dict(moves[0], t=i) for i in range(se.OUT_LAST + 5)]
        lines = se.out_text(many).splitlines()
        self.assertEqual((len(lines), json.loads(lines[0])["t"], json.loads(lines[-1])["t"]), (se.OUT_LAST, 5, se.OUT_LAST + 4))

    def test_unreadable_log_is_not_checked_not_empty(self):
        for s in (Store(fail_read=True), Store(junk=b"not json"), Store(junk=b'{"ticket": "1"}')):
            self.assertEqual(se.feed_moves(s), (None, "stage moves not checked"))
        self.assertEqual(se.feed_moves(Store()), ([], None))          # an empty, readable log is empty, not NOT CHECKED


class TheImport(unittest.TestCase):
    LINES = [{"t": T0 + i, "row": 1000 + i, "from": i, "to": i + 1, "title": "x", "pr": 5} for i in range(4)]

    def test_import_once_and_never_twice(self):
        s = Store()
        r1, r2 = se.import_lines(s, self.LINES), se.import_lines(s, self.LINES)
        self.assertEqual((r1["in"], r1["written"], r2["written"], r2["duplicate"]), (4, 4, 0, 4))
        self.assertEqual(len(s.msgs), 4)
        evs, _ = se.read_events(s)
        self.assertEqual({(e["ticket"], e["from"], e["to"], e["ts"], e["basis"]) for e in evs}, {(str(l["row"]), l["from"], l["to"], l["t"], "imported movements.jsonl") for l in self.LINES})

    def test_a_bad_line_is_counted_and_a_first_seen_line_with_from_none_is_kept(self):
        r = se.import_lines(Store(), [{"t": 1}, "x", None, {"t": T0, "row": 5, "from": None, "to": 2}, {"t": "9", "row": 1, "from": 0, "to": 1}])
        self.assertEqual((r["in"], r["written"], r["bad"]), (5, 1, 4))

    def test_the_same_row_moving_twice_in_one_second_is_two_events_only_when_the_lines_differ(self):
        s = Store()
        r = se.import_lines(s, [{"t": T0, "row": 1, "from": 0, "to": 1}, {"t": T0, "row": 1, "from": 1, "to": 2}])
        self.assertEqual(r["written"], 2)


class TheCompare(unittest.TestCase):
    def mv(self, row, to, t): return {"row": row, "to": to, "t": t}

    def test_a_move_in_one_only_is_listed(self):
        a = [self.mv(1, 2, T0), self.mv(2, 3, T0)]
        b = [self.mv(1, 2, T0 - 30), self.mv(3, 4, T0)]
        c = se.compare(a, b)
        self.assertEqual((c["only_old"], c["only_log"], c["matched"]), ([("2", 3, T0)], [("3", 4, T0)], 1))
        self.assertEqual(se.compare(a, a)["only_old"] + se.compare(a, a)["only_log"], [])

    def test_the_feed_time_may_be_one_minute_before_to_twenty_minutes_after_the_log_ts_and_no_more(self):
        lm = self.mv(1, 2, T0)
        for dt, paired in ((-60, True), (0, True), (1200, True), (-61, False), (1201, False)):
            c = se.compare([self.mv(1, 2, T0 + dt)], [lm])
            self.assertEqual(c["matched"], 1 if paired else 0, dt)
            self.assertEqual(len(c["only_old"]) + len(c["only_log"]), 0 if paired else 2, dt)

    def test_the_minute_edge_is_no_difference_any_more(self):
        t = T0 // 60 * 60 + 59            # last second of a minute: the old minute bucket split a 20 s gap across the edge
        c = se.compare([self.mv(1, 2, t + 20)], [self.mv(1, 2, t)])
        self.assertEqual((c["matched"], c["only_old"], c["only_log"]), (1, [], []))

    def test_row_and_to_must_both_be_equal_and_a_move_is_in_one_pair_only(self):
        c = se.compare([self.mv("1", 3, T0)], [self.mv(1, 2, T0)])
        self.assertEqual((len(c["only_old"]), len(c["only_log"])), (1, 1))
        m = self.mv(1, 2, T0)
        c = se.compare([m, m], [m])
        self.assertEqual((c["matched"], len(c["only_old"])), (1, 1))          # two feed moves, one log move: one is left over
        c = se.compare([m], [m, m])
        self.assertEqual((c["matched"], len(c["only_log"])), (1, 1))
        self.assertEqual(se.compare([self.mv("12", 2, T0)], [self.mv(12, 2, T0)])["matched"], 1)      # row as text on both sides

    def test_a_log_move_younger_than_20_minutes_is_pending_not_a_difference(self):
        lm = self.mv(1, 2, T0)
        c = se.compare([], [lm], now=T0 + 1199)
        self.assertEqual((c["pending"], c["only_log"]), ([("1", 2, T0)], []))
        c = se.compare([], [lm], now=T0 + 1200)
        self.assertEqual((c["pending"], c["only_log"]), ([], [("1", 2, T0)]))
        self.assertEqual(se.compare([], [lm])["only_log"], [("1", 2, T0)])         # no clock given: nothing is pending

    def test_a_move_overtaken_within_20_minutes_is_collapsed_listed_and_no_difference(self):
        first, second = self.mv(1, 2, T0), self.mv(1, 3, T0 + 600)
        c = se.compare([self.mv(1, 3, T0 + 700)], [first, second], now=T0 + 5000)
        self.assertEqual((c["collapsed"], c["only_log"], c["only_old"], c["matched"]), ([("1", 2, T0)], [], [], 1))
        c = se.compare([self.mv(1, 3, T0 + 700)], [first, self.mv(1, 3, T0 + 1201)], now=T0 + 5000)      # the next move came after 20 minutes: not collapsed
        self.assertEqual(c["collapsed"], [])
        self.assertEqual(c["only_log"], [("1", 2, T0), ("1", 3, T0 + 1201)])
        c = se.compare([], [first, self.mv(2, 3, T0 + 10)], now=T0 + 5000)                          # another row does not collapse it
        self.assertEqual((c["collapsed"], len(c["only_log"])), ([], 2))

    def test_an_older_move_is_collapsed_only_by_a_later_one_that_is_matched_or_collapsed(self):
        a, b = self.mv(1, 2, T0), self.mv(1, 3, T0 + 600)
        c = se.compare([], [a, b], now=T0 + 5000)                       # B has no feed move: B only_log, so A is not collapsed
        self.assertEqual((c["only_log"], c["collapsed"]), ([("1", 2, T0), ("1", 3, T0 + 600)], []))
        c2 = self.mv(1, 4, T0 + 1100)                                   # chain: A, B, C; the feed saw C only: B collapsed by C, A by B
        c = se.compare([self.mv(1, 4, T0 + 1200)], [a, b, c2], now=T0 + 5000)
        self.assertEqual((c["collapsed"], c["only_log"], c["matched"]), ([("1", 2, T0), ("1", 3, T0 + 600)], [], 1))
        d = self.mv(1, 5, T0 + 2400)                                    # D is more than 20 minutes after A: A not collapsed
        c = se.compare([self.mv(1, 5, T0 + 2400)], [a, d], now=T0 + 5000)
        self.assertEqual((c["collapsed"], c["only_log"]), ([], [("1", 2, T0)]))

    def test_only_moves_from_the_dual_start_on_are_compared_on_both_sides(self):
        c = se.compare([self.mv(1, 2, T0 - 10)], [self.mv(2, 3, T0 - 5), self.mv(4, 5, T0)], now=T0 + 5000, start=T0)
        self.assertEqual((c["only_old"], c["only_log"]), ([], [("4", 5, T0)]))
        self.assertEqual(len(se.compare([self.mv(1, 2, T0 - 10)], [], now=T0 + 5000)["only_old"]), 1)       # no start: all moves count

    def test_the_cut_needs_three_days_of_zero_not_two_not_a_day_unchecked(self):
        self.assertTrue(se.cut_ready([5, 0, 0, 0]))
        for bad in ([0, 0], [0, None, 0], [0, 0, 1], [0, 0, True], None, []):
            self.assertFalse(se.cut_ready(bad), bad)


class TheCut(unittest.TestCase):
    def test_flag_back_reads_the_old_file(self):
        self.assertEqual((se.source("file"), se.source(None), se.source("log"), se.source("anything")), ("file", "log", "log", "log"))
        self.assertEqual(se.source("file", log_ok=False), "file")           # the way back works with the log down
        self.assertEqual(se.source(None, log_ok=False), "not checked")

    def test_the_old_files_stay_14_days_after_the_cut(self):
        d = 86400
        self.assertFalse(se.old_files_deletable(T0, T0 + 14 * d - 1))
        self.assertTrue(se.old_files_deletable(T0, T0 + 14 * d))
        for bad in ((None, T0), (T0, None), (0, T0), (True, T0)):
            self.assertFalse(se.old_files_deletable(*bad), bad)


class TheMode(unittest.TestCase):
    def test_only_file_and_log_change_the_mode_everything_else_is_dual(self):
        self.assertEqual([se.mode_of(x) for x in ("file", " file\n", "log", "log\n", "", None, "FILE", "dual", "logs", 7)], ["file", "file", "log", "log", "dual", "dual", "dual", "dual", "dual", "dual"])

    def test_prev_is_the_newest_event_of_each_ticket(self):
        evs = [se.event_of("1", None, {"stage": 0}, 1, "a", None, T0), se.event_of("1", {"stage": 0}, {"stage": 1}, 2, "a", None, T0 + 60), se.event_of("2", None, {"stage": 3}, 1, "a", None, T0 + 5)]
        p = se.prev_of(evs)
        self.assertEqual((p["1"]["stage"], p["1"]["since"], p["2"]["stage"]), (1, T0 + 60, 3))
        self.assertTrue(p["1"]["since_src"].endswith("(event log)"))
        self.assertEqual(se.prev_of([]), {})

    def test_the_daily_report_counts_both_sides_keeps_prior_days_and_the_last_run_of_a_day_wins(self):
        a, b = [{"row": 1, "to": 2, "t": T0}], [{"row": 2, "to": 3, "t": T0}]
        r1 = se.compare_report(a, b, "15-01-2027", {"start": T0 - 5, "daily": {"30-11": 0}}, now=T0 + 5000)      # T0 is 15-01-2027 in Dubai: a difference counts on the day of its own move
        self.assertEqual((r1["diffs"], r1["daily"], r1["start"]), (2, {"30-11": 0, "15-01-2027": 2}, T0 - 5))
        r2 = se.compare_report(a, a, "15-01-2027", r1, now=T0 + 5000)
        self.assertEqual((r2["diffs"], r2["daily"]["15-01-2027"], r2["daily"]["30-11"], r2["matched"]), (0, 0, 0, 1))
        self.assertEqual(se.compare_report(a, a, "d", "junk", now=T0)["daily"], {"d": 0})

    def test_the_first_run_opens_the_window_and_pending_and_collapsed_are_never_counted(self):
        old = [{"row": 9, "to": 1, "t": T0 - 100}]              # before the first dual run: left out
        r = se.compare_report(old, [{"row": 1, "to": 2, "t": T0 + 10}], "d", None, now=T0 + 20)
        self.assertEqual((r["start"], r["diffs"], r["pending"], r["only_old"]), (T0 + 20, 0, [], []))     # the log move is also before the start: left out
        r = se.compare_report([], [{"row": 1, "to": 2, "t": T0 + 30}], "d", {"start": T0}, now=T0 + 40)
        self.assertEqual((r["diffs"], r["pending"]), (0, [("1", 2, T0 + 30)]))


class TheCutRule(unittest.TestCase):
    """Row 1879 follow-up 3: at least 7 days of dual write, no gap day, the last 3 whole days and today at 0, each difference on the day of its own move, the answer in the compare file, and 'log' mode refused until it holds."""
    START = int(datetime.datetime(2026, 12, 1, 21, 0, tzinfo=se.DUBAI).timestamp())

    def full(self, upto, **over):
        d = {}
        day = datetime.date(2026, 12, 2)
        while day <= upto:
            d[day.strftime("%d-%m-%Y")] = 0
            day += datetime.timedelta(days=1)
        d.update(over)
        return d

    def test_seven_days_with_the_last_three_at_zero_is_ready_on_the_8th_and_not_before(self):
        self.assertEqual(se.cut_ready_report(self.full(datetime.date(2026, 12, 8)), "08-12-2026", self.START), (True, "7 days of dual write, the last 3 at 0 differences"))
        ok, why = se.cut_ready_report(self.full(datetime.date(2026, 12, 5)), "05-12-2026", self.START)      # three clean days after the start were enough before
        self.assertFalse(ok)
        self.assertIn("7 days are needed, 4 passed", why)
        self.assertFalse(se.cut_ready_report(self.full(datetime.date(2026, 12, 7)), "07-12-2026", self.START)[0])

    def test_a_gap_day_blocks_the_cut_even_with_three_clean_days(self):
        d = self.full(datetime.date(2026, 12, 11))
        for gone in ("02-12-2026", "04-12-2026", "06-12-2026"):                      # 01, 05, 09 to 12 recorded only: the days between have no result
            del d[gone]
        ok, why = se.cut_ready_report(d, "11-12-2026", self.START)
        self.assertEqual((ok, why), (False, "no result for 02-12-2026: not checked"))
        d = self.full(datetime.date(2026, 12, 11))
        del d["10-12-2026"]
        self.assertFalse(se.cut_ready_report(d, "11-12-2026", self.START)[0])

    def test_a_difference_in_the_last_three_whole_days_or_today_is_not_ready(self):
        for day, n in (("05-12-2026", 0), ("06-12-2026", 1), ("07-12-2026", 1), ("08-12-2026", 3), ("09-12-2026", 1)):
            d = self.full(datetime.date(2026, 12, 9), **{day: n})
            self.assertEqual(se.cut_ready_report(d, "09-12-2026", self.START)[0], n == 0 or day == "05-12-2026", (day, n))
        d = self.full(datetime.date(2026, 12, 9), **{"02-12-2026": 4})
        self.assertTrue(se.cut_ready_report(d, "09-12-2026", self.START)[0])       # an old day with differences, three clean days after it

    def test_bad_input_is_not_checked_never_ready(self):
        good = self.full(datetime.date(2026, 12, 9))
        for args in ((good, "d", self.START), (good, "09-12-2026", None), ("junk", "09-12-2026", self.START), (good, None, self.START), (good, "09-12-2026", True)):
            self.assertFalse(se.cut_ready_report(*args)[0], args)
        self.assertFalse(se.cut_ready_report(dict(good, **{"09-12-2026": True}), "09-12-2026", self.START)[0])      # True is no count

    def test_an_old_difference_counts_on_its_own_day_and_not_on_later_days(self):
        one_old = [{"row": 7, "to": 2, "t": self.START + 3600}]                       # 01-12, the start day, feed only
        r = se.compare_report(one_old, [], "01-12-2026", {"start": self.START}, now=self.START + 7200)
        self.assertEqual(r["daily"]["01-12-2026"], 1)
        r = se.compare_report(one_old, [], "09-12-2026", dict(r, daily=dict(r["daily"], **self.full(datetime.date(2026, 12, 8)))), now=self.START + 8 * 86400)
        self.assertEqual((r["daily"]["09-12-2026"], r["daily"]["01-12-2026"], r["diffs"]), (0, 1, 1))      # today is 0: the old difference stays on the 1st
        self.assertTrue(r["cut_ready"], r["cut_why"])

    def test_the_compare_report_carries_the_answer_and_a_fresh_one_is_not_ready(self):
        a = [{"row": 1, "to": 2, "t": T0}]
        r = se.compare_report(a, a, "d", None, now=T0)
        self.assertEqual((r["cut_ready"], r["cut_why"]), (False, "today is not a dd-mm-YYYY day"))
        r = se.compare_report([], [], "02-12-2026", {"start": self.START}, now=self.START + 86400)
        self.assertFalse(r["cut_ready"])

    def test_log_mode_is_refused_until_the_cut_is_ready_and_other_modes_pass(self):
        self.assertEqual(se.mode_gate("log", {"cut_ready": True}), ("log", None))
        for cmp in (None, {}, {"cut_ready": False, "cut_why": "x"}, {"cut_ready": "yes"}, "junk"):
            m, why = se.mode_gate("log", cmp)
            self.assertEqual(m, "dual", cmp)
            self.assertIn("log mode refused", why)
        self.assertIn("x", se.mode_gate("log", {"cut_ready": False, "cut_why": "x"})[1])
        for mode in ("file", "dual"):
            self.assertEqual(se.mode_gate(mode, {}), (mode, None))


if __name__ == "__main__":
    unittest.main()
