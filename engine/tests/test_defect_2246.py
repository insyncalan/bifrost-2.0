"""Row 2246 (test only): the 8 MiB refusal of tools/sweep_comments.py (:197-198) was reached by no test since row 2160 made cap() omit entries first.
Here sweep_comments.cap is replaced by a pass-through (returns the entries and no lines) INSIDE each test only, so the refusal is reached; big bodies live in a temp dir.
AP1 9 MiB refused, old file kept; AP2 just under is written; AP3 the bypass is restored and no existing file is edited (the PR body lists the files, no git-diff test); AP4 the boundary 8388608 written, 8388609 refused; AP5 two 5 MiB entries refused as a whole.
LIMIT: with cap() really in place this refusal still cannot be reached by the tool's own inputs (the per-ticket cap runs first); that is the reason for the pass-through."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_defect_2144 import Dume, doc, row, run, slurp, texts, tool  # noqa: E402

MAX_BYTES = 8 * 1024 * 1024
LINE = "NOT CHECKED: the file would be over 8388608 bytes, nothing written"
OLD = '{"99": ["old"]}\n'


def passthrough(got):
    return got, []


def size_of(entries):
    """the bytes of the file the tool writes for {ticket: [bodies]} (its own json.dumps call)"""
    full = {t: [{"author": "insyncalan", "created_at": "2026-12-06T10:00:00Z", "body": b} for b in bs] for t, bs in entries.items()}      # row 2157: format 2
    return len(json.dumps({"version": 2, "comments": full, "written": 1796700000}, indent=1, sort_keys=True, allow_nan=False).encode() + b"\n")


class Defect2246(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = os.path.join(self.tmp.name, "issue-comments.json")
        with open(self.out, "w") as f:
            f.write(OLD)
        self.mod = tool()
        self.real_cap = self.mod.cap
        p = mock.patch.object(self.mod, "cap", passthrough)
        p.start()
        self.addCleanup(p.stop)

    def go(self, bodies):
        tickets = sorted(bodies)
        return run({t: row(5) for t in tickets}, Dume({t: doc(bodies[t]) for t in tickets}), self.out, "--write")

    def test_the_refusal_is_reached_when_cap_passes_everything_through(self):      # AP1
        rc, lines = self.go({"11": "x" * (9 * 1024 * 1024)})
        self.assertEqual(rc, 2, lines[-3:])
        self.assertEqual(lines.count(LINE), 1, lines)
        self.assertEqual(slurp(self.out), OLD)
        self.assertEqual(os.listdir(self.tmp.name), ["issue-comments.json"])
        self.assertIn("sweep_comments tickets=1 entries=1 not_checked=1 written=-", lines[-1])

    def test_just_under_the_cap_is_written_with_cap_bypassed(self):      # AP2
        n = MAX_BYTES - 1024 - size_of({"11": [""]})
        rc, lines = self.go({"11": "x" * n})
        self.assertEqual(rc, 0, lines[-3:])
        self.assertLessEqual(os.lstat(self.out).st_size, MAX_BYTES)
        self.assertEqual(texts(self.out), {"11": ["x" * n]})
        self.assertEqual(os.listdir(self.tmp.name), ["issue-comments.json"])

    def test_the_bypass_is_restored_and_no_existing_file_is_edited(self):      # AP3
        self.assertIsNot(self.mod.cap, self.real_cap)      # patched now (setUp) ...
        self.assertTrue(callable(self.real_cap) and self.real_cap.__name__ == "cap")
        self.assertEqual(self.real_cap({"11": ["x" * (1024 * 1024 + 1)]})[0], {})      # the real cap still omits an entry over 1 MiB
        self.doCleanups()      # ... and the patch is undone: the module attribute is the original object
        self.assertIs(self.mod.cap, self.real_cap)
        self.tmp = tempfile.TemporaryDirectory()      # (setUp's cleanup already ran; a fresh dir keeps tearDown quiet)
        self.addCleanup(self.tmp.cleanup)
        # the row 2160 per-ticket cap test of test_defect_2144, unedited, still passes with the real cap
        with open(os.devnull, "w") as devnull:
            res = unittest.TextTestRunner(stream=devnull).run(unittest.defaultTestLoader.loadTestsFromName("test_defect_2144.Defect2144.test_file_over_8_mib_is_not_written"))
        self.assertTrue(res.wasSuccessful(), (res.failures, res.errors))

    def test_the_boundary_8388608_is_written_and_one_more_byte_is_refused(self):      # AP4
        n = MAX_BYTES - size_of({"11": [""]})
        self.assertEqual(size_of({"11": ["x" * n]}), 8388608)
        rc, lines = self.go({"11": "x" * n})
        self.assertEqual(rc, 0, lines[-3:])
        self.assertEqual(os.lstat(self.out).st_size, 8388608)
        self.assertEqual(texts(self.out), {"11": ["x" * n]})
        with open(self.out, "w") as f:
            f.write(OLD)
        rc, lines = self.go({"11": "x" * (n + 1)})
        self.assertEqual(rc, 2, lines[-3:])
        self.assertEqual(lines.count(LINE), 1, lines)
        self.assertEqual(slurp(self.out), OLD)
        self.assertEqual(os.listdir(self.tmp.name), ["issue-comments.json"])

    def test_two_entries_that_sum_over_8_mib_are_refused_as_a_whole(self):      # AP5
        five = "x" * (5 * 1024 * 1024)
        rc, lines = self.go({"11": five, "12": five})
        self.assertEqual(rc, 2, lines[-3:])
        self.assertEqual(lines.count(LINE), 1, lines)
        self.assertEqual(slurp(self.out), OLD)
        self.assertEqual(os.listdir(self.tmp.name), ["issue-comments.json"])      # no temp file left
        self.assertIn("entries=2", lines[-1])


if __name__ == "__main__":
    unittest.main()
