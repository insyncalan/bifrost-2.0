"""P9b pins 2: exact-value tests for four mutants of pre-existing lines in drift.py, collector.py and seed.py that the P9b tests left alive. No source change.
Run: cd engine && python3 -m unittest tests.test_p9b_pins2"""
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout

from bifrost import drift, drift_job, dume, seed
from bifrost.collector import Collector

T0 = 1_795_000_000


class Pins2(unittest.TestCase):
    def test_1_a_closed_reason_other_than_the_two_known_ones_is_quoted_whole_in_the_reason(self):
        got = drift.board_vs_ledger({}, {"5": {"stage": "2", "release": None, "seq": 3}}, T0, issue_states={"5": "closed duplicate"})
        self.assertEqual(len(got["log"]), 1)
        self.assertEqual(got["log"][0]["reason"], "not on board: issue closed (duplicate)")
        self.assertTrue(got["log"][0]["explained"])

    def test_2_a_published_release_with_no_tag_name_is_dropped_not_recorded(self):
        out = []
        c = Collector(out.append)
        for rid, tag in ((910, None), (911, "")):
            payload = {"action": "published", "sender": {"login": "alan"}, "release": {"id": rid, "tag_name": tag, "draft": False, "prerelease": False, "target_commitish": "a" * 40,
                                                                                      "published_at": "2026-11-27T08:00:00Z", "assets": []}}
            c.ingest({"event": "release", "delivery": "r-%s" % rid, "payload": payload})
        self.assertEqual(out, [])

    def test_3_a_card_with_a_blank_board_release_is_none_in_the_diff_and_in_the_log(self):
        got = drift.board_vs_ledger({"7": {"status": "2 Build", "release": ""}}, {"7": {"stage": "2", "release": "1.4", "seq": 2}}, T0)
        self.assertEqual(got["diffs"], [{"ticket": "7", "field": "release", "board": None, "ledger": "1.4"}])
        self.assertIsNone(got["log"][0]["board"])
        self.assertEqual(got["fixes"][0]["value"], "v1.4")

    def test_4_only_digits_then_dotted_digits_is_a_real_release_when_seeding(self):
        rows = [{"row": r, "stage": 2, "release": rel, "owner": "cap", "hold": "", "pr": None, "title": "t%s" % r, "src": "x", "ts": 1}
                for r, rel in ((2001, "12.3"), (2002, ".3"), (2003, ""), (2004, "v1"), (2005, "1.3"), (2006, "1."))]
        with tempfile.TemporaryDirectory() as d:
            src, db = os.path.join(d, "list.json"), os.path.join(d, "ledger.db")
            with open(src, "w") as f:
                json.dump({"at": 1, "names": ["Not started"], "stage0_name": "Ticket review", "rows": rows}, f)
            out = io.StringIO()
            with redirect_stdout(out):
                code = seed.main([src, "--ledger", db, "--apply"])
            self.assertEqual(code, 0, out.getvalue())
            gw = dume.Gateway(db, now=lambda: 1, backup=False)
            try:
                got = {t: r["release"] for t, r in drift_job.ledger_rows(gw).items()}
            finally:
                gw.close()
        self.assertEqual(got, {"2001": "12.3", "2005": "1.3"})
        for t in ("2002", "2003", "2004", "2006"):
            self.assertIn("SKIPPED row %s" % t, out.getvalue())

    def _seed_releases(self, pairs):
        rows = [{"row": r, "stage": 2, "release": rel, "owner": "cap", "hold": "", "pr": None, "title": "t%s" % r, "src": "x", "ts": 1} for r, rel in pairs]
        with tempfile.TemporaryDirectory() as d:
            src, db = os.path.join(d, "list.json"), os.path.join(d, "ledger.db")
            with open(src, "w") as f:
                json.dump({"at": 1, "names": ["Not started"], "stage0_name": "Ticket review", "rows": rows}, f)
            out = io.StringIO()
            with redirect_stdout(out):
                code = seed.main([src, "--ledger", db, "--apply"])
            self.assertEqual(code, 0, out.getvalue())
            gw = dume.Gateway(db, now=lambda: 1, backup=False)
            try:
                got = {t: r["release"] for t, r in drift_job.ledger_rows(gw).items()}
            finally:
                gw.close()
        return got, out.getvalue()

    def test_5_a_draft_release_with_a_tag_name_makes_no_event_a_published_one_makes_one(self):
        out = []
        c = Collector(out.append)
        for rid, draft in ((920, True), (921, False)):
            payload = {"action": "published", "sender": {"login": "alan"}, "release": {"id": rid, "tag_name": "v1.4", "draft": draft, "prerelease": False, "target_commitish": "a" * 40,
                                                                                      "published_at": "2026-11-27T08:00:00Z", "assets": []}}
            c.ingest({"event": "release", "delivery": "r-%s" % rid, "payload": payload})
        self.assertEqual([e["event_id"] for e in out], ["github:release:v1.4:921"])

    def test_6_a_bare_number_with_no_dot_is_not_a_real_release_when_seeding(self):
        got, text = self._seed_releases(((2101, "12"), (2102, "1.3")))
        self.assertEqual(got, {"2102": "1.3"})
        self.assertIn("SKIPPED row 2101", text)

    def test_7_text_after_the_dotted_digits_is_not_a_real_release_when_seeding(self):
        got, text = self._seed_releases(((2201, "1.3x"), (2202, "1.3-rc"), (2203, "1.3 beta"), (2204, "1.3")))
        self.assertEqual(got, {"2204": "1.3"})
        for t in ("2201", "2202", "2203"):
            self.assertIn("SKIPPED row %s" % t, text)


if __name__ == "__main__":
    unittest.main()
