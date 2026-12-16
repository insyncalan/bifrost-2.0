"""P6 (row 1825): tools/make_rows.py builds the cutover rows.json from a board/ledger rows list and a merged-PRs list (no gh, no network).
old_merged = a merged PR on main names the ticket by a 'Row <ticket>' title prefix or 'Row <ticket>' in the first body line (exact id)."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import make_rows as m  # noqa: E402
from bifrost import cutover  # noqa: E402
from bifrost import db  # noqa: E402

PRS = [
    {"number": 10, "title": "Row 1534: view() clicks again", "mergedAt": "2026-11-01T00:00:00Z", "body": "text"},
    {"number": 11, "title": "Fix thing", "mergedAt": "2026-11-02T00:00:00Z", "body": "Row 1600: bundle\nmore Row 9999"},
    {"number": 12, "title": "Row 1534: second PR", "mergedAt": "2026-11-03T00:00:00Z", "body": ""},
    {"number": 13, "title": "Row 15: other", "mergedAt": "2026-11-03T00:00:00Z", "body": None},
]
ROWS = [{"ticket": "1534", "title": "A"}, {"ticket": "1600", "title": "B"}, {"ticket": "15x", "title": "C"}, {"ticket": "1700", "title": "D"}, {"ticket": "9999", "title": "E"}]


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def w(self, name, obj, raw=False):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write(obj if raw else json.dumps(obj))
        return p

    def run_main(self, *a):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = m.main(list(a))
        return rc, o.getvalue(), e.getvalue()

    def test_list_shape_and_matching(self):
        rows = m.load_rows(self.w("r.json", ROWS))
        res = m.build(rows, PRS)
        by = {r["ticket"]: r for r in res["rows"]}
        self.assertTrue(by["1534"]["old_merged"])
        self.assertTrue(by["1600"]["old_merged"])  # body first line
        self.assertFalse(by["9999"]["old_merged"])  # only on a later body line
        self.assertFalse(by["1700"]["old_merged"])
        self.assertEqual(res["merged"], {"1534": [10, 12], "1600": [11]})

    def test_ledger_shape(self):
        rows = m.load_rows(self.w("r.json", {"rows": [{"row": 1534, "title": "A", "x": 1}, {"row": "1700", "title": "D"}]}))
        self.assertEqual(rows, [{"ticket": "1534", "title": "A"}, {"ticket": "1700", "title": "D"}])

    def test_exact_id_no_prefix(self):
        res = m.build([{"ticket": "15", "title": "x"}, {"ticket": "1534", "title": "y"}], [PRS[0]])
        by = {r["ticket"]: r["old_merged"] for r in res["rows"]}
        self.assertEqual(by, {"15": False, "1534": True})
        res = m.build([{"ticket": "153", "title": "x"}], [PRS[0]])
        self.assertFalse(res["rows"][0]["old_merged"])

    def test_two_prs(self):
        self.assertEqual(m.build([{"ticket": "1534", "title": "A"}], PRS)["merged"], {"1534": [10, 12]})

    def test_main_writes_and_summary(self):
        out = os.path.join(self.d, "rows.json")
        rc, o, _ = self.run_main("--rows-in", self.w("r.json", ROWS), "--merged-in", self.w("m.json", PRS), "--out", out)
        self.assertEqual(rc, 0)
        self.assertEqual(o.strip(), "rows=5 old_merged=2")
        got = json.load(open(out))
        self.assertEqual([r["ticket"] for r in got], ["1534", "1600", "15x", "1700", "9999"])
        self.assertEqual(set(got[0]), {"ticket", "title", "old_merged"})
        side = open(out + ".merged.txt").read()
        self.assertIn("1534 -> 10 12", side)
        self.assertIn("1600 -> 11", side)
        self.assertEqual(cutover.check(got, expect=len(got)), [])      # row 2336 slice 6: check is the pure list check now (no ledger argument)

    def test_duplicate_refused(self):
        out = os.path.join(self.d, "o.json")
        rc, _, e = self.run_main("--rows-in", self.w("r.json", ROWS + [{"ticket": "1534", "title": "dup"}]), "--merged-in", self.w("m.json", PRS), "--out", out)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", e)
        self.assertFalse(os.path.exists(out))

    def test_empty_ticket_refused(self):
        out = os.path.join(self.d, "o.json")
        rc, _, _ = self.run_main("--rows-in", self.w("r.json", [{"ticket": " ", "title": "x"}]), "--merged-in", self.w("m.json", PRS), "--out", out)
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(out))

    def test_existing_out_refused(self):
        out = self.w("o.json", "keep", raw=True)
        rc, _, _ = self.run_main("--rows-in", self.w("r.json", ROWS), "--merged-in", self.w("m.json", PRS), "--out", out)
        self.assertEqual(rc, 2)
        self.assertEqual(open(out).read(), "keep")

    def test_unreadable_input(self):
        out = os.path.join(self.d, "o.json")
        for rows_in, merged_in in [(os.path.join(self.d, "nope"), self.w("m.json", PRS)), (self.w("r.json", ROWS), self.w("bad.json", "{x", raw=True))]:
            rc, _, e = self.run_main("--rows-in", rows_in, "--merged-in", merged_in, "--out", out)
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED", e)
        self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
