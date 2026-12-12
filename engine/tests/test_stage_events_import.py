"""Row 1879 AP7: bifrost/stage_events_import.py, the awaited import runner, against a FAKE JetStream (dedup by msg id, async append). The real stream is NOT CHECKED."""
import asyncio
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import stage_events as se, stage_events_import as im  # noqa: E402

T0 = 1_800_000_000
SWAP = T0 + 10_000


class Stream:
    """An async store with Nats-Msg-Id dedup; read_all() is sync like the live Reader."""
    def __init__(self, fail_at=None, lose=False):
        self.msgs, self.ids, self.fail_at, self.lose, self.n = [], set(), fail_at, lose, 0

    async def append(self, subject, payload, msg_id):
        self.n += 1
        if self.fail_at is not None and self.n == self.fail_at:
            raise ConnectionError("down")
        if msg_id in self.ids:
            return False
        self.ids.add(msg_id)
        if not self.lose:
            self.msgs.append((subject, payload))
        return True

    def read_all(self):
        return list(self.msgs)


class SyncStore:
    def __init__(self):
        self.msgs = []

    def append(self, subject, payload, msg_id):
        self.msgs.append(msg_id)
        return True

    def read_all(self):
        return []


def line(row, frm, to, t, **k):
    return dict({"t": t, "row": row, "from": frm, "to": to, "title": "x"}, **k)


def go(store, lines, swap=SWAP, apply=True, reader=None):
    return asyncio.run(im.run(store, reader or store, lines, swap, apply=apply))


class TheRunner(unittest.TestCase):
    OLD = [line(1, 0, 1, T0), line(2, 1, 2, T0 + 5), line(3, 2, 3, SWAP - 1)]

    def test_apply_writes_reads_back_and_the_second_run_is_all_duplicate(self):
        s = Stream()
        code, rep = go(s, self.OLD)
        self.assertEqual((code, rep["written"], rep["read_back_missing"], rep["second_written"], rep["second_duplicate"], rep["why"]), (0, 3, 0, 0, 3, "done"))
        self.assertEqual(len(s.msgs), 3)                                   # really stored: the read-back saw them
        evs, _ = se.read_events(s)
        self.assertEqual({e["ticket"] for e in evs}, {"1", "2", "3"})
        code, rep = go(s, self.OLD)                                        # a third run: nothing new
        self.assertEqual((code, rep["written"], rep["duplicate"]), (0, 0, 3))

    def test_dry_writes_nothing_and_counts(self):
        s = Stream()
        code, rep = go(s, self.OLD + [line(4, 0, 1, SWAP + 5000)], apply=False)
        self.assertEqual((code, s.msgs, rep["before"], rep["later"], rep["chosen"]), (0, [], 3, 1, 3))

    def test_a_sync_appender_is_refused_and_nothing_is_stored(self):
        s = SyncStore()
        code, rep = go(s, self.OLD)
        self.assertEqual(code, 1)
        self.assertIn("not a coroutine", rep["why"])
        self.assertEqual(s.msgs, [])

    def test_a_store_that_says_written_and_keeps_nothing_fails_the_read_back(self):
        code, rep = go(Stream(lose=True), self.OLD)
        self.assertEqual((code, rep["read_back_missing"]), (1, 3))
        self.assertIn("not in the log when read back", rep["why"])

    def test_a_bad_line_stops_before_any_write(self):
        s = Stream()
        code, rep = go(s, self.OLD + [None, {"t": 1}])
        self.assertEqual((code, rep["bad"], s.msgs), (1, 2, []))

    def test_a_failed_publish_is_exit_1_with_the_reason(self):
        code, rep = go(Stream(fail_at=2), self.OLD)
        self.assertEqual(code, 1)
        self.assertIn("flagged", rep["why"])
        self.assertIn("ConnectionError", rep["why"])

    def test_an_unreadable_log_is_not_checked_exit_2_and_nothing_is_written(self):
        class Down(Stream):
            def read_all(self):
                raise ConnectionError("down")
        s = Down()
        code, rep = go(s, self.OLD)
        self.assertEqual((code, s.msgs), (2, []))
        self.assertTrue(rep["why"].startswith("NOT CHECKED"))

    def test_lines_after_the_swap_go_in_only_when_unpaired_within_20_minutes(self):
        s = Stream()
        run(s, se.event_of("7", {"stage": 1}, {"stage": 2}, 5, "w", None, SWAP + 100))      # the guard's own event: row 7 to 2 at SWAP+100
        lines = [line(7, 1, 2, SWAP + 130),           # paired (feed 30 s after the guard)
                 line(8, 1, 2, SWAP + 130),           # unpaired, inside 20 minutes: imported
                 line(9, 1, 2, SWAP + 1201),          # after 20 minutes: not imported
                 line(7, 2, 3, SWAP + 140),           # same row, another to: unpaired
                 line(5, 0, 1, SWAP - 1)]             # before: imported
        code, rep = go(s, lines)
        self.assertEqual((code, rep["before"], rep["paired"], rep["unpaired"], rep["later"], rep["chosen"]), (0, 1, 1, 2, 1, 3))
        evs, _ = se.read_events(s)
        self.assertEqual(sorted((e["ticket"], e["to"]) for e in evs if e["basis"] == se.IMPORT_BASIS), [("5", 1), ("7", 3), ("8", 2)])

    def test_a_line_before_the_swap_already_in_the_log_under_a_revision_key_is_not_chosen(self):
        s = Stream()
        run(s, se.event_of("7", {"stage": 1}, {"stage": 2}, 5, "w", None, SWAP - 500))      # the log holds row 7 to 2 under revision 5 (not an imp: key)
        lines = [line(7, 1, 2, SWAP - 470),           # same row, same to, feed 30 s after: the same move, NOT chosen
                 line(7, 1, 2, SWAP - 530),           # 30 s before the log ts: inside the 60 s lead, the same move, NOT chosen
                 line(7, 2, 3, SWAP - 470),           # another to: chosen
                 line(8, 1, 2, SWAP - 470),           # another row: chosen
                 line(7, 1, 2, SWAP - 5000)]          # same move shape but far outside the window: chosen
        code, rep = go(s, lines, apply=False)
        self.assertEqual((code, rep["before"], rep["paired"], rep["chosen"]), (0, 3, 2, 3))
        code, rep = go(s, lines)
        self.assertEqual((code, rep["written"], rep["second_written"]), (0, 3, 0))
        evs, _ = se.read_events(s)
        self.assertEqual(sorted((e["ticket"], e["to"]) for e in evs if e["basis"] == se.IMPORT_BASIS), [("7", 2), ("7", 3), ("8", 2)])

    def test_a_first_seen_line_pairs_with_an_own_event_of_the_same_row_and_to_with_no_time_window(self):
        own = [se.event_of("7", {"stage": 1}, {"stage": 2}, 5, "w", None, SWAP + 5000)]       # the log: row 7 to 2 at SWAP+5000
        W = 100_000
        lines = [line(7, None, 2, SWAP + 90_000),     # from None, same row and to, 85000 s later: paired (no window), not chosen
                 line(7, None, 2, SWAP - 90_000),     # from None before the swap, same row and to: paired
                 line(8, None, 2, SWAP + 90_000),     # from None, no own event of row 8: chosen
                 line(7, None, 3, SWAP + 90_000),     # from None, another to: chosen
                 line(7, 1, 2, SWAP + 90_000)]        # a line WITH a from keeps the window: far outside it, chosen
        chosen, c = im.select(lines, SWAP, own, W)
        self.assertEqual([(m["row"], m["to"], m["from"]) for m in chosen], [(8, 2, None), (7, 3, None), (7, 2, 1)])
        self.assertEqual((c["paired"], c["unpaired"], c["before"], c["later"]), (2, 3, 0, 0))

    def test_an_imported_event_is_never_a_pair_for_a_later_run(self):
        s = Stream()
        l = [line(8, 1, 2, SWAP + 130)]
        go(s, l)
        code, rep = go(s, l)                          # the first run imported it: the second must not count it as the guard's pair and skip it silently
        self.assertEqual((code, rep["unpaired"], rep["paired"], rep["written"], rep["duplicate"]), (0, 1, 0, 0, 1))

    def test_a_bad_swap_time_is_refused(self):
        for sw in (None, True, 0, "x", float("nan"), float("inf"), float("-inf"), 1e-9, 10**30):
            s = Stream()
            self.assertEqual(go(s, self.OLD, swap=sw)[0], 1, sw)
            self.assertEqual(s.msgs, [], sw)


def run(store, ev):
    return asyncio.run(se.arecord(store, ev))


class TheCli(unittest.TestCase):
    def files(self, text):
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        p = os.path.join(d, "m.jsonl")
        open(p, "w").write(text)
        return p

    def test_the_cli_runs_dry_and_apply_with_the_stores_it_is_given(self):
        import contextlib
        import io
        p = self.files("".join(json.dumps(l) + "\n" for l in TheRunner.OLD) + "\n")
        s = Stream()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(im.main(["--movements", p, "--swap", str(SWAP), "--dry"], store=s, reader=s), 0)
            self.assertEqual(s.msgs, [])
            self.assertEqual(im.main(["--movements", p, "--swap", str(SWAP), "--apply"], store=s, reader=s), 0)
        self.assertEqual(len(s.msgs), 3)
        self.assertIn('"why": "done"', out.getvalue())

    def test_usage_errors_and_a_missing_file_are_exit_2_and_a_json_error_line_is_bad(self):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(im.main(["--swap", "1", "--dry"]), 2)
            self.assertEqual(im.main(["--movements", "x", "--swap", "1"]), 2)
            self.assertEqual(im.main(["--movements", "/nonexistent/m", "--swap", "1", "--dry"], store=Stream(), reader=Stream()), 2)
            p = self.files("not json\\n")
            s = Stream()
            self.assertEqual(im.main(["--movements", p, "--swap", "5", "--apply"], store=s, reader=s), 1)
        self.assertEqual(s.msgs, [])


class TheTimeAndTheSyncGuard(unittest.TestCase):
    def test_the_feed_float_time_sets_the_start_and_cut_ready_can_be_true(self):
        r = se.compare_report([], [], "01-12-2026", {}, now=1_800_000_000.7)
        self.assertEqual(r["start"], 1_800_000_000)
        for bad in (None, True, "1", float("nan"), float("inf"), 0, -5):
            self.assertIsNone(se.compare_report([], [], "d", {}, now=bad)["start"], bad)
        self.assertEqual(se.compare_report([], [], "d", {"start": 1_800_000_000.5}, now=1_900_000_000.2)["start"], 1_800_000_000)
        self.assertTrue(se.old_files_deletable(1_800_000_000.5, 1_800_000_000.5 + 14 * 86400 + 0.1))
        self.assertFalse(se.old_files_deletable(True, 1_900_000_000))

    def test_a_tiny_float_or_a_huge_number_is_no_clock_time_and_never_raises(self):
        for bad in (1e-9, 0.4, 10**30, 1e12):
            self.assertIsNone(se.compare_report([], [], "d", {}, now=bad)["start"], bad)
            self.assertIsNone(se.compare_report([], [], "d", {"start": bad}, now=None)["start"], bad)
        for bad in (10**30, 1e12, float("nan")):
            ok, why = se.cut_ready_report({}, "09-12-2026", bad)
            self.assertFalse(ok, bad)
        self.assertEqual(se.cut_ready_report({}, "09-12-2026", 10**30)[1], "no start of the dual run or no daily results: not checked")

    def test_the_cli_refuses_nan_and_inf_swap_with_exit_2_and_writes_nothing(self):
        import contextlib
        import io
        p = TheCli.files(self, json.dumps(TheRunner.OLD[0]) + "\n")
        for sw in ("nan", "inf", "-inf", "1e-9"):
            s = Stream()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(im.main(["--movements", p, "--swap", sw, "--apply"], store=s, reader=s), 2, sw)
            self.assertEqual(s.msgs, [], sw)

    def test_record_with_an_async_store_is_flagged_not_written(self):
        s = Stream()
        r = se.record(s, se.event_of("1", {"stage": 1}, {"stage": 2}, 5, "w", None, T0))
        self.assertTrue(r.startswith("FLAGGED"), r)
        self.assertEqual(s.msgs, [])
        rep = se.import_lines(Stream(), [line(1, 0, 1, T0)])
        self.assertEqual((rep["written"], len(rep["flagged"])), (0, 1))


if __name__ == "__main__":
    unittest.main()
