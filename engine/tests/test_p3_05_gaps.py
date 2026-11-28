"""P3-05 gap tests: the retro feed (bifrost/sweep.py retro_feed, feed_cut; bifrost/tick.py feed) at its window edges.
Real temp sqlite ledgers, no sleep. LIMIT: the ledger is filled by the Dum-E gateway in the test; the sweep rules that make an ESCALATED are pinned elsewhere (test_p3_sweep)."""
import datetime
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

DAY = 86400
CUT = int(datetime.datetime(2026, 11, 28, 0, 0, 0, tzinfo=datetime.timezone.utc).timestamp())      # 2026-11-28 04:00 Dubai


class P305RetroFeedGaps(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, sweep, tick
        self.dume, self.sweep, self.tick = dume, sweep, tick
        self.dir = tempfile.TemporaryDirectory(prefix="p305-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.out = os.path.join(self.dir.name, "feed.jsonl")
        self.gw = dume.Gateway(self.path, now=lambda: CUT + 10 * DAY)
        self.addCleanup(self.gw.close)
        self.n = 0

    def put(self, ts, kind="ESCALATED", ticket="1712", sid=None, **body):
        self.n += 1
        got = self.gw.append({"ticket": ticket, "seq": self.n, "source": "sweep", "source_id": sid or f"{ticket}:{self.n}", "event": {"kind": kind, **body},
                              "stage": 2, "actor": "sweep", "role": "Sweep", "ts": ts})
        self.assertEqual(got["status"], "accepted", got)
        return sid or f"{ticket}:{self.n}"

    def feed(self, cut):
        n = self.sweep.retro_feed(self.path, cut, self.out)
        return n, [json.loads(x) for x in Path(self.out).read_text(encoding="utf-8").splitlines()]

    def test_retro_feed_window_edges_gaps(self):
        self.put(CUT - DAY - 1, to=["Wanda"], why="day before, 03:59:59")
        self.put(CUT - DAY, to=["Wanda"], why="exactly 04:00 the day before")
        self.put(CUT - 1, to=["Wanda"], why="03:59:59")
        self.put(CUT, to=["Wanda"], why="exactly 04:00")
        n, lines = self.feed(CUT)
        self.assertEqual((n, [x["why"] for x in lines]), (2, ["exactly 04:00 the day before", "03:59:59"]))
        n2, lines2 = self.feed(CUT + DAY)                                                       # the next day: the 04:00 one, and not the 03:59:59 one
        self.assertEqual((n2, [x["why"] for x in lines2]), (1, ["exactly 04:00"]))
        n0, lines0 = self.feed(CUT - DAY)                                                       # the day before: the 03:59:59 one is its own, the 04:00 one is not
        self.assertEqual((n0, [x["why"] for x in lines0]), (1, ["day before, 03:59:59"]))

    def test_retro_feed_only_escalated_lines_gaps(self):
        t = CUT - 3600
        self.put(t, to=["Wanda"], why="the one")
        self.put(t, kind="READY_ESCALATED", to=["Wanda"], why="other kind", hours=4)
        self.put(t, kind="HOLD_SET", reason="waiting")
        self.put(t, kind="TICKET_CREATED")
        n, lines = self.feed(CUT)
        self.assertEqual((n, [x["why"] for x in lines]), (1, ["the one"]))

    def test_retro_feed_order_is_ledger_order_not_time_order_gaps(self):
        self.put(CUT - 100, to=["Wanda"], why="first written, later time")
        self.put(CUT - 5000, to=["Wanda"], why="second written, earlier time")
        self.put(CUT - 50, to=["Wanda"], why="third written")
        _, lines = self.feed(CUT)
        self.assertEqual([x["why"] for x in lines], ["first written, later time", "second written, earlier time", "third written"])

    def test_retro_feed_empty_day_writes_an_empty_file_over_an_old_one_gaps(self):
        self.put(CUT + 5, to=["Wanda"], why="other day")
        Path(self.out).write_text("old\n", encoding="utf-8")
        self.assertEqual(self.feed(CUT), (0, []))
        self.assertEqual(Path(self.out).read_text(encoding="utf-8"), "")
        n, _ = self.feed(CUT - 30 * DAY)                                                        # a day far before the ledger: empty too
        self.assertEqual(n, 0)

    def test_retro_feed_two_days_are_disjoint_and_cover_every_line_gaps(self):
        for k in range(6):
            self.put(CUT - DAY + k * 14400, to=["Wanda"], why=f"w{k}")                          # every four hours from 04:00 of day one
        _, a = self.feed(CUT)
        _, b = self.feed(CUT + DAY)
        _, c = self.feed(CUT - DAY)
        self.assertEqual([x["why"] for x in a], [f"w{k}" for k in range(6)])
        self.assertEqual((b, c), ([], []))
        self.put(CUT + 3600, to=["Wanda"], why="d2")
        _, b = self.feed(CUT + DAY)
        self.assertEqual([x["why"] for x in b], ["d2"])
        _, a = self.feed(CUT)
        self.assertEqual(len(a), 6)

    def test_retro_feed_repeated_escalations_each_counted_once_per_event_gaps(self):
        self.put(CUT - 7200, ticket="1800", sid="1800:h4:ESCALATED", to=["Wanda"], why="same ticket, hour 4")
        self.put(CUT - 3600, ticket="1800", sid="1800:h8:ESCALATED", to=["Wanda"], why="same ticket, hour 8")
        self.gw.append({"ticket": "1800", "seq": 1, "source": "sweep", "source_id": "1800:h4:ESCALATED", "event": {"kind": "ESCALATED", "to": ["Wanda"], "why": "same ticket, hour 4"},
                        "stage": 2, "actor": "sweep", "role": "Sweep", "ts": CUT - 7200})       # the same id sent again: the ledger holds it once
        n, lines = self.feed(CUT)
        self.assertEqual((n, [x["why"] for x in lines]), (2, ["same ticket, hour 4", "same ticket, hour 8"]))
        self.assertEqual(len({x["event_id"] for x in lines}), 2)

    def test_retro_feed_line_defaults_when_the_body_lacks_keys_gaps(self):
        self.put(CUT - 60, to=["Jarvis", "Wanda"], live=["Jarvis"], hour=8, why="full")
        self.put(CUT - 30)
        _, lines = self.feed(CUT)
        full, bare = lines
        self.assertEqual((full["to"], full["live"], full["hour"], full["why"]), (["Jarvis", "Wanda"], ["Jarvis"], 8, "full"))
        self.assertEqual((bare["to"], bare["live"], bare["hour"], bare["why"]), (None, [], None, None))
        self.assertEqual((full["ticket"], full["stage"], full["ts"]), ("1712", 2, CUT - 60))
        self.assertEqual(bare["time_dubai"], self.dume.dubai(CUT - 30))

    def test_feed_cut_is_the_next_0400_dubai_not_utc_gaps(self):
        self.assertEqual(self.sweep.feed_cut(CUT - 1), CUT)                                      # 03:59:59 Dubai is 23:59:59 UTC the day before
        self.assertEqual(self.sweep.feed_cut(CUT), CUT + DAY)                                    # exactly 04:00 closes the next day, not this one
        self.assertEqual(self.sweep.feed_cut(CUT + 1), CUT + DAY)
        self.assertEqual(self.sweep.feed_cut(CUT - DAY), CUT)                                    # the day before at exactly 04:00 closes at CUT
        self.assertEqual(self.sweep.feed_cut(CUT - DAY + 1), CUT)

    def test_tick_feed_at_exactly_0400_writes_the_day_that_just_closed_gaps(self):
        feeds = os.path.join(self.dir.name, "feeds")
        self.put(CUT - 1, to=["Wanda"], why="03:59:59")
        self.put(CUT, to=["Wanda"], why="04:00:00")
        got = self.tick.feed(self.path, CUT, feeds)
        self.assertEqual((got["written"], got["lines"]), (True, 1))
        self.assertEqual(os.path.basename(got["file"]), "retro-2026-11-28.jsonl")
        self.assertIn("03:59:59", Path(got["file"]).read_text(encoding="utf-8"))
        self.assertNotIn("04:00:00", Path(got["file"]).read_text(encoding="utf-8"))
        before = self.tick.feed(self.path, CUT - 1, feeds)                                       # one second earlier: the day before, a different file
        self.assertEqual(os.path.basename(before["file"]), "retro-2026-11-27.jsonl")
        self.assertEqual(before["lines"], 0)

    def test_retro_feed_lines_are_written_with_sorted_keys_gaps(self):
        self.put(CUT - 60, to=["Jarvis", "Wanda"], live=["Jarvis"], hour=8, why="full")
        self.put(CUT - 30)
        self.assertEqual(self.feed(CUT)[0], 2)
        raw = Path(self.out).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(raw), 2)
        for line in raw:
            self.assertEqual(line, json.dumps(json.loads(line), sort_keys=True, ensure_ascii=False))
            self.assertEqual(list(json.loads(line)), sorted(json.loads(line)))

    def test_tick_feed_second_call_for_the_same_day_writes_nothing_again_gaps(self):
        feeds = os.path.join(self.dir.name, "feeds")
        self.put(CUT - 1, to=["Wanda"], why="03:59:59")
        first = self.tick.feed(self.path, CUT, feeds)
        self.assertEqual((first["written"], first["lines"]), (True, 1))
        before = hashlib.md5(Path(first["file"]).read_bytes()).hexdigest()
        self.put(CUT - 2, to=["Wanda"], why="late arrival for the closed day")
        again = self.tick.feed(self.path, CUT + 3600, feeds)
        self.assertEqual(again, {"exit": 0, "file": first["file"], "written": False})
        self.assertEqual(hashlib.md5(Path(first["file"]).read_bytes()).hexdigest(), before)
        self.assertEqual(sorted(os.listdir(feeds)), ["retro-2026-11-28.jsonl"])


if __name__ == "__main__":
    unittest.main()
