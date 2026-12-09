"""Row 2236: pickup compares the row head with the entry_head of the same row before it resumes a ticket (stage 2). A mismatch, or a missing or hostile value on either
side, is NOT CHECKED for that row only: no branch order, no KV move, the run line names the ticket and both heads. Plain dict rows, recording client: no live KV, no GitHub."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
import pickup_path  # noqa: E402
from bifrost import kv_pickup_plan  # noqa: E402
from tests.test_defect_2154 import run, only, NC  # noqa: E402

A, B = "a" * 40, "b" * 40
HOSTILE = ("A" * 40, "a" * 39, "a" * 41, "abc1234", True, ["a" * 40], "a" * 40 + "\n")


def row2(head, entry):
    return {"stage": 2, "stage_numbering": 2, "head": head, "entry_head": entry}


class Defect2236(unittest.TestCase):
    def test_matching_heads_are_planned_as_before(self):
        rows = {"1": row2(A, A), "2": row2(B, B)}
        out, orders = run(rows, ["1", "2"], True)
        for t in ("1", "2"):
            r = only(out, t)
            self.assertEqual(r["action"], "resume")
            self.assertNotIn("skipped", r)
        self.assertEqual(sorted(orders), ["refs/heads/row-1", "refs/heads/row-2"])
        self.assertEqual(kv_pickup_plan.plan_row("1", rows["1"], None)["action"], "resume")

    def test_a_head_mismatch_is_not_checked_and_named(self):
        rows = {"7": row2(A, B), "8": row2(B, A)}
        out, orders = run(rows, ["7", "8"], True)
        self.assertEqual(orders, [])
        for t, (h, e) in (("7", (A, B)), ("8", (B, A))):
            r = only(out, t)
            self.assertEqual(r["action"], "skip")
            self.assertIn(NC, r["skipped"])
            for s in (t, h, e):
                self.assertIn(s, r["skipped"])
            self.assertIn("field head %s differs from the field entry_head %s" % (h, e), r["skipped"])      # both sides named as separate fields, in this order
        self.assertEqual(len([ln for ln in out["skipped"] if "NOT CHECKED" in ln]), 2)

    def test_a_missing_head_is_not_checked_on_either_side(self):
        cases = ((None, A, "head"), ("", A, "head"), (5, A, "head"), (A, None, "entry_head"))
        seen = 0
        for h, e, side in cases:
            row = row2(h, e)
            if e is None:
                del row["entry_head"]
            p = kv_pickup_plan.plan_row("3", row, None)
            self.assertEqual(p["action"], "skip", (h, e))
            self.assertIn(NC, p["reason"])
            self.assertIn("field head " if side == "head" else "entry_head", p["reason"])      # the side is named exactly
            if side == "head":
                self.assertNotIn("field entry_head", p["reason"])
            else:
                self.assertNotIn("field head", p["reason"])
            self.assertNotIn("head", {k for k in p if k == "head"})      # nothing guessed from the other side
            seen += 1
        self.assertEqual(seen, 4)

    def test_an_absent_head_key_resumes_unchecked_today(self):
        # Pins today's behaviour. The ticket's AP3 wording asks for NOT CHECKED here; the existing resume tests use rows without a head key, so this needs a ruling.
        row = {"stage": 2, "stage_numbering": 2, "entry_head": A}
        self.assertNotIn("head", row)
        before = dict(row)
        p = kv_pickup_plan.plan_row("6", row, None)
        self.assertEqual(p, {"ticket": "6", "stage": 2, "provisional": False, "action": "resume", "head": A,
                             "reason": "branch order only: the pickup and the entry check are already recorded"})
        self.assertNotIn("not_checked", p)
        self.assertEqual(row, before)      # the plan does not touch the row
        pl = kv_pickup_plan.plan({"6": row}, ["6"], {})
        self.assertEqual((pl["resumed"], pl["picked"], pl["skipped"], pl["exit"]), (["6"], [], [], 0))
        out, orders = run({"6": row}, ["6"], True)
        self.assertEqual(only(out, "6")["action"], "resume")
        self.assertEqual(orders, ["refs/heads/row-6"])

    def test_hostile_head_values_are_not_checked(self):
        self.assertEqual(len(HOSTILE), 7)
        for bad in HOSTILE:
            for rows in ({"4": row2(bad, A)}, {"4": row2(A, bad)}, {"4": row2(bad, bad)}):
                out, orders = run(rows, ["4"], True)
                r = only(out, "4")
                self.assertEqual(r["action"], "skip", bad)
                self.assertIn(NC, r["skipped"])
                self.assertEqual(orders, [])

    def test_a_mismatched_row_does_not_block_the_queue(self):
        rows = {"1": row2(A, A), "2": row2(A, B), "3": row2(B, B)}
        out, orders = run(rows, ["1", "2", "3"], True)
        self.assertEqual((only(out, "1")["action"], only(out, "2")["action"], only(out, "3")["action"]), ("resume", "skip", "resume"))
        self.assertEqual(sorted(orders), ["refs/heads/row-1", "refs/heads/row-3"])
        self.assertTrue(any("2" in ln and "skipped" in ln for ln in out["skipped"]))
        pl = kv_pickup_plan.plan(rows, ["1", "2", "3"], {})
        self.assertEqual((pl["resumed"], [s["ticket"] for s in pl["skipped"]], pl["exit"]), (["1", "3"], ["2"], 0))
        self.assertEqual(kv_pickup_plan.plan({"2": rows["2"]}, ["2"], {})["exit"], 2)      # all rows NOT CHECKED: as for any other NOT CHECKED row

    def test_a_mismatch_writes_nothing_and_a_failed_write_keeps_the_old_row(self):
        rows = {"5": row2(A, B)}
        before = {t: dict(r) for t, r in rows.items()}
        dry, dry_orders = run(rows, ["5"], False)
        app, app_orders = run(rows, ["5"], True)
        self.assertEqual((dry_orders, app_orders), ([], []))
        self.assertEqual((only(dry, "5")["action"], only(app, "5")["action"]), ("skip", "skip"))
        self.assertNotIn("moved", only(app, "5"))
        self.assertEqual(rows, before)
        self.assertEqual(only(dry, "5")["skipped"], only(app, "5")["skipped"])      # dry run and apply agree

    def test_the_existing_pickup_tests_pass_unedited(self):
        have = subprocess.run(["git", "-C", HERE, "rev-parse", "--verify", "--quiet", "origin/main"], capture_output=True, text=True)
        if have.returncode == 0:      # a CI checkout has no origin/main ref: the three files are then run, not diffed
            base = subprocess.run(["git", "-C", HERE, "diff", "--name-only", "origin/main", "--", "test_kv_pickup_plan.py", "test_kv_pickup_path.py", "test_defect_2154.py"],
                                  capture_output=True, text=True)
            self.assertEqual(base.returncode, 0, base.stderr)
            self.assertEqual(base.stdout.strip(), "")
        r = subprocess.run([sys.executable, "-m", "unittest", "tests.test_kv_pickup_plan", "tests.test_kv_pickup_path", "tests.test_defect_2154"],
                           cwd=os.path.join(HERE, ".."), env=dict(os.environ, PYTHONPATH=".:tests"), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
