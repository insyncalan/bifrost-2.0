"""Row 2153: the sweep's build_progress reader judges an entry only when it belongs to the current window and head, and the qa result words are exact.
Synthetic fixtures only (no live KV, no network, HOME is a temp dir). The clock is the one the sweep already uses: the hour the rung is judged at and the latest stage 2 clock event (since).
AP1 a stale entry (hour or since not the clock's) is NOT CHECKED, never fail. AP2 the hour 5 stop path is pinned: fresh fails, the same entry stale and a head mismatch are NOT CHECKED.
AP3 a qa result that is empty or not exactly a producer word is NOT CHECKED. AP4 a fresh matching entry reads as before. AP5 the sweep rules the fix relies on are unchanged."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_results  # noqa: E402
from bifrost import build_progress, qa, sweep_readers, sweep_runner  # noqa: E402
from tests.test_sweep_readers_live import BODY, H8, PR, Base, HEAD, NAMED, SINCE, junit  # noqa: E402

STOPPED = "sweep 10 stage 2 hour 5 rung build_progress fail"
UNREAD = "NOT CHECKED: ticket 10: gather build_progress was not read: reason not known"


def entry(count, hour=5, since=SINCE, history=(1, 1), **kw):
    """a results-file entry as build_results writes it (head included, ruling 07-12), with `count` of the 3 named tests passing"""
    res = {n: ("pass" if i < count else "fail") for i, n in enumerate(NAMED)}
    return dict({"named": list(NAMED), "results": res, "hour": hour, "since": since, "head": HEAD, "history": list(history)}, **kw)


class Sweep(Base):
    def at_hour_5(self, ent):
        self.write("build-results.json", json.dumps({"10": ent}))
        self.sweep({"10": self.ticket_row()}, "10", "BUILD_ENTRY_CHECKED", 5)
        return list(self.lines)


class Defect2153(Sweep):
    def test_a_stale_entry_is_not_checked_not_fail(self):
        # the audit input: hour 9, since 1, history [1, 1], read at clock hour 5
        lines = self.at_hour_5(entry(1, hour=9, since=1))
        self.assertIn(UNREAD, lines)
        self.assertIn("sweep 10 stage 2 hour 5 rung build_progress not checked", lines)
        self.assertFalse(any(l.endswith(" fail") for l in lines if l.startswith("sweep 10 ")), lines)
        # an entry of an earlier hour of this window, and one of an earlier window, are stale too
        for ent in (entry(1, hour=4), entry(1, since=SINCE - 1)):
            lines = self.at_hour_5(ent)
            self.assertIn(UNREAD, lines)
            self.assertFalse(any(l.endswith(" fail") for l in lines if l.startswith("sweep 10 ")), lines)

    def test_the_hour_5_stop_path_is_pinned(self):
        fresh = self.at_hour_5(entry(1))
        self.assertIn(STOPPED, fresh)
        self.assertNotIn(UNREAD, fresh)
        stale = self.at_hour_5(entry(1, hour=9, since=1))
        self.assertIn(UNREAD, stale)
        self.assertNotIn(STOPPED, stale)
        other = self.at_hour_5(entry(1, head="b" * 40))
        self.assertIn(UNREAD, other)
        self.assertNotIn(STOPPED, other)
        self.assertIn("sweep 10 stage 2 hour 5 rung build_progress not checked", other)

    def test_a_qa_result_must_be_a_producer_verdict_word(self):
        def row(result):
            lines = [{"check": c, "ticket": "1", "head": HEAD, "result": result if c == "scope" else "pass", "run_id": 1, "finished_at": "2026-11-30T01:00:00+00:00"} for c in qa.ALWAYS]
            return {"row": 1, "stage": 3, "sub_state": "qa", "stage_numbering": 2, "entered": 1, "title": "t", "gh_state": {"head_sha": HEAD}, "qa": {HEAD[:8]: lines}}
        for bad in ("", "PASS"):
            self.assertIsNone(sweep_readers.checks_data(row(bad)), repr(bad))
            self.sweep({"1": row(bad)}, "1", "BUILD_EXIT_CHECKED", 2)
            self.assertIn("NOT CHECKED: ticket 1: gather checks was not read: reason not known", self.lines, repr(bad))
            self.assertFalse(any(l.startswith("sweep 1 stage 3") and (l.endswith(" pass") or l.endswith(" fail")) for l in self.lines), (bad, self.lines))
        # the producer words are read as before
        for word in ("pass", "fail", "not checked"):
            self.assertEqual(sweep_readers.checks_data(row(word))["results"]["scope"], word)

    def test_a_fresh_matching_entry_reads_as_today(self):
        self.assertIn(STOPPED, self.at_hour_5(entry(1, head=HEAD)))                       # fresh, stopped, head matches
        self.assertIn(STOPPED, self.at_hour_5(entry(1)))                                  # fresh, stopped, head as build_results writes it
        moving = self.at_hour_5(entry(2))
        self.assertIn("sweep 10 stage 2 hour 5 rung build_progress pass", moving)
        self.assertNotIn(UNREAD, moving)
        # the pure reader without a clock judges the entry as before
        self.assertEqual(sweep_readers.build_data(entry(1, hour=9, since=1))["action"], "stop")

    def test_an_entry_with_no_head_key_is_not_checked(self):
        ent = entry(1)
        del ent["head"]
        lines = self.at_hour_5(ent)
        self.assertIn(UNREAD, lines)
        self.assertNotIn(STOPPED, lines)
        self.assertIsNone(sweep_readers.build_data(ent, (5, SINCE), HEAD))

    def test_a_row_with_no_head_sha_is_not_checked(self):
        row = self.ticket_row()
        del row["gh_state"]["head_sha"]
        self.write("build-results.json", json.dumps({"10": entry(1)}))
        self.sweep({"10": row}, "10", "BUILD_ENTRY_CHECKED", 5)
        self.assertIn(UNREAD, self.lines)
        self.assertNotIn(STOPPED, self.lines)
        self.assertIsNone(sweep_readers.build_data(entry(1), (5, SINCE), None))

    def test_build_results_writes_the_head_of_each_entry(self):
        self.write("junit.xml", junit(bad=("test_three",)), os.path.join(self.runs, "%s-%s" % (PR, H8)))
        self.write("sweep-events.json", json.dumps([{"ticket": "10", "event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE}]))
        self.write("bodies.json", json.dumps({"10": BODY}))
        out = []
        rc = build_results.main(["--events", os.path.join(self.sd, "sweep-events.json"), "--bodies", os.path.join(self.sd, "bodies.json"), "--runs", self.runs,
                                 "--history", os.path.join(self.sd, "build-history.json"), "--out", os.path.join(self.sd, "build-results.json"), "--write"],
                                reader=lambda: ({"10": self.ticket_row()}, []), clock=lambda: SINCE + 5 * 3600 + 10, out=out.append)
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.sd, "build-results.json")) as f:
            self.assertEqual(json.load(f)["10"]["head"], HEAD)

    def test_sweep_json_is_unchanged_by_the_fix(self):
        sweep = sweep_runner.load()
        self.assertEqual(build_progress.stop_hour(), 5)
        rung = [r for r in sweep["rungs"] if r["stage"] == 2 and r["hour"] == 5]
        self.assertEqual(len(rung), 1)
        self.assertEqual((rung[0]["gather"], rung[0]["verify"], rung[0]["action"]["fail"]["event"]), ("build_progress", "movement", "BUILD_STOPPED"))
        self.assertEqual(sweep["clocks"]["2"], ["BUILD_ENTRY_CHECKED", "QA_FAILED"])


if __name__ == "__main__":
    unittest.main()
