"""Row 1878 step 6b, second hostile read: (D1) tools/pickup_queue.py --plan-write must say so and exit 2 when it does not write the plan;
(D3) the guard treats every key that Python int() reads as a number ('1_0', '+1', ...) as an ITEMS row. Doubles only: no NATS, no live bucket.
D3 builds the guard with guard_numbering2 (tower-ref + the two tower-patch patches on a temp copy)."""
import asyncio
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_queue  # noqa: E402
import guard_numbering2  # noqa: E402


class PlanSkipped(unittest.TestCase):
    def run_plan(self, rows, notes):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "plan.json")
        with open(p, "w") as f:
            f.write("STALE")
        out = []
        rc = pickup_queue.main(["--plan-write", p], reader=lambda: (rows, notes), out=out.append)
        with open(p) as f:
            return rc, out, f.read()

    def test_old_numbered_row_skips_the_plan_and_says_so_with_exit_2(self):
        rc, out, text = self.run_plan({"1": {"stage": 7}, "3": {"stage": 1, "stage_numbering": 2}}, [])
        self.assertEqual(text, "STALE")
        self.assertEqual(rc, 2, out)
        self.assertTrue([ln for ln in out if ln.startswith("NOT CHECKED: plan not written")], out)

    def test_failed_key_skips_the_plan_and_says_so(self):
        rc, out, text = self.run_plan({"3": {"stage": 1, "stage_numbering": 2}}, ["NOT CHECKED: key 77 could not be read"])
        self.assertEqual((rc, text), (2, "STALE"))
        self.assertTrue([ln for ln in out if ln.startswith("NOT CHECKED: plan not written")], out)

    def test_a_written_plan_has_no_not_written_line(self):
        rc, out, text = self.run_plan({"3": {"stage": 1, "stage_numbering": 2}}, [])
        self.assertEqual(rc, 0)
        self.assertNotEqual(text, "STALE")
        self.assertFalse([ln for ln in out if "plan not written" in ln], out)


class Bucket:
    def __init__(self):
        self.d = {}

    async def put(self, k, data):
        self.d[k] = json.loads(data)
        return 1

    async def create(self, k, data):
        self.d[k] = json.loads(data)
        return 1


def load_patched_guard():
    f = os.path.join(guard_numbering2.patched_ref_dir(), "ledger_guard.py")
    sp = importlib.util.spec_from_file_location("lg_regress2", f)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


class GuardNumberKeys(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.m = load_patched_guard()

    def w(self, key, row):
        b = Bucket()
        asyncio.run(self.m.write(b, key, row, by="t", cmd="t", mode="put"))
        return b.d

    def test_keys_that_int_reads_as_a_number_are_refused(self):
        for key in ("1_0", "+1", "-1", "+1_0", "1__0", " +1", "+ 1", "0_1", "1_", "١_٢"):
            for row in ({"stage": 7}, {"stage": 3, "stage_numbering": 1}, {"title": "x"}):
                with self.subTest(key=key, row=row):
                    with self.assertRaises(self.m.DirectWriteRefused):
                        self.w(key, row)

    def test_non_number_keys_are_still_written(self):
        for key in ("history.12", "wrote.1", "_keeper_prs", "_test/step1", "b1", "b", "a1_0"):
            with self.subTest(key=key):
                self.assertIn(key, self.w(key, {"stage": 7}))

    def test_a_plain_key_with_a_good_row_is_written(self):
        self.assertEqual(self.w("12", {"stage": 3, "stage_numbering": 2})["12"]["stage"], 3)


if __name__ == "__main__":
    unittest.main()
