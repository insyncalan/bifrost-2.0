"""Row 2110, hostile shapes for the record-row rule of the merge tick board sweeper. A row at engine 5 with no PR and NO merge sha at all (key missing or None) is a record row (exit 0). Anything else without a usable sha
(pr of any other shape, gh_state.pr set, a sha that is present but not a string of 8+ characters) stays NOT CHECKED, exit 2, one line, no crash."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import krow  # noqa: E402
import merge_tick  # noqa: E402

REPO = "insyncalan/clark-plan"
BIG = "x" * 100000


def item(n, status):
    return {"id": "PVTI_%d" % n, "type": "Issue", "status": status, "content": {"repository": REPO, "number": n}}


class Hostile(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name

    def put(self, name, data):
        p = os.path.join(self.sd, name)
        Path(p).write_text(json.dumps(data))
        return p

    def run_tick(self, rows, status="4 In Review"):
        k = fk.kvl(rows)

        def opener(by):
            n = fk.kv_ledger.KVLedger(k.bucket, k.guard, by="t")
            n.bucket = k.bucket
            return n
        argv = ["--kv", "--events", self.put("e.json", []), "--board-json", self.put("b.json", [item(1, status)])]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = merge_tick.main(argv, opener=opener, client=lambda *a: {"status": "done"})
        return rc, out.getvalue()

    def nc(self, **k):
        rc, out = self.run_tick({"1": krow(stage=5, sub=None, **k)})
        self.assertEqual(rc, 2, out)
        self.assertEqual(out.count("NOT CHECKED: ticket 1: no merge sha on the row (no order)"), 1, out)

    def test_pr_wrong_shapes_with_no_sha_stay_not_checked(self):
        for pr in (7, "7", -1, 0, "", True, False, [], [7], {}, 10 ** 30, 1.5, BIG, "7\x00\x1b[31m"):
            with self.subTest(pr=repr(pr)[:30]):
                self.nc(pr=pr)

    def test_sha_wrong_shapes_with_no_pr_stay_not_checked(self):
        for sha in (12345678, [], ["abcdef12"], True, False, "", "abc", " " * 8, {}, BIG[:7], "\x00" * 3, 1.5):
            with self.subTest(sha=repr(sha)[:30]):
                self.nc(pr=None, gh_state={"pr": None, "merge_sha": sha})

    def test_gh_state_pr_set_without_row_pr_stays_not_checked(self):
        for gp in (7, "7", 0, -1, True, "", []):
            with self.subTest(gp=repr(gp)):
                self.nc(pr=None, gh_state={"pr": gp})

    def test_gh_state_not_a_dict_with_no_pr(self):
        for g in ("x", 5, [], True):
            with self.subTest(g=repr(g)):
                rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=None, gh_state=g)})
                self.assertIn(rc, (0, 2), out)
                self.assertNotIn("Traceback", out)

    def test_record_row_shapes_exit_0(self):
        for g in (None, {}, {"pr": None}, {"pr": None, "merge_sha": None}):
            with self.subTest(g=repr(g)):
                kw = {} if g is None else {"gh_state": g}
                rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=None, **kw)})
                self.assertEqual(rc, 0, out)
                self.assertNotIn("NOT CHECKED", out)

    def test_odd_status_and_huge_title_no_crash(self):
        for st in (None, "", "\x00\x1b", BIG, 5, ["a"]):
            with self.subTest(st=repr(st)[:20]):
                rc, out = self.run_tick({"1": krow(stage=5, sub=None, pr=7, title=BIG)}, status=st)
                self.assertEqual(rc, 2, out[:300])
                self.assertIn("NOT CHECKED", out)
                self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
