"""P10 D6: owner, release and pr of a SEEDED row reach its release.json row. The seed wrote owner and release into the event body but never the old row's pr, so no view row had a pr.
Temp files only; no network. Run: cd engine && python3 -m unittest tests.test_p10_d6_seed_fields"""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / "tower"))
from bifrost import seed  # noqa: E402
import views_build  # noqa: E402

NOW = 1_795_772_000


def row(n, stage=2, **more):
    return dict({"row": n, "stage": stage, "release": "1.4", "owner": "lead-a", "hold": "", "pr": None, "title": "title %s" % n, "src": "x", "ts": NOW - 90000}, **more)


class SeedFieldsReachViews(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.src, self.db = os.path.join(self.d.name, "list.json"), os.path.join(self.d.name, "ledger.db")

    def seed(self, rows):
        with open(self.src, "w") as f:
            json.dump({"rows": rows}, f)
        out = io.StringIO()
        with redirect_stdout(out):
            seed.main([self.src, "--ledger", self.db, "--apply"], now=lambda: NOW)
        return out.getvalue()

    def view(self):
        return {str(r["id"]): r for rows in views_build.build_release(self.db, now=NOW)["rels"].values() for r in rows}

    def test_owner_and_release_reach_the_view_row(self):
        self.seed([row(1)])
        r = self.view()["1"]
        self.assertEqual((r["owner"], r["release"]), ("lead-a", "1.4"))

    def test_row_pr_reaches_the_view_row(self):
        self.seed([row(2, pr=2100)])
        r = self.view()["2"]
        self.assertEqual((r["pr"], r["prs"]), (2100, [2100]))

    def test_pr_as_digit_text_and_last_of_prs(self):
        self.seed([row(3, pr="2101"), row(4, pr=None, prs=[2102, 2103]), row(5, pr=0, prs=[])])
        v = self.view()
        self.assertEqual(v["3"]["pr"], 2101)
        self.assertEqual(v["4"]["pr"], 2103)
        self.assertEqual((v["5"]["pr"], v["5"]["prs"]), ("", []))

    def test_pr_that_is_no_number_is_no_pr(self):
        self.seed([row(6, pr="abc"), row(7, pr=True), row(8, pr=-5)])
        self.assertEqual([self.view()[k]["pr"] for k in "678"], ["", "", ""])

    def test_a_pr_that_appears_later_is_one_new_event(self):
        self.seed([row(9)])
        self.assertEqual(self.view()["9"]["pr"], "")
        out = self.seed([row(9, pr=2104)])
        self.assertIn("1 written", out)
        self.assertEqual(self.view()["9"]["pr"], 2104)
        self.assertIn("0 written", self.seed([row(9, pr=2104)]))

    def test_a_state_whose_seed_is_null_does_not_raise_and_writes_the_pr_once(self):
        self.seed([row(10)])
        con = sqlite3.connect(self.db)
        st = json.loads(con.execute("SELECT state FROM ticket_state WHERE ticket='10'").fetchone()[0])
        st["seed"] = None
        con.execute("UPDATE ticket_state SET state=? WHERE ticket='10'", (json.dumps(st),))
        con.commit()
        con.close()
        out = self.seed([row(10, pr=2105)])
        self.assertIn("1 written", out)
        self.assertEqual(self.view()["10"]["pr"], 2105)
        self.assertIn("0 written", self.seed([row(10, pr=2105)]))


if __name__ == "__main__":
    unittest.main()
