"""Row 2330 (AP1-AP5): tools/junit_producer_cron.py run_row returns SKIPPED, not 2, for a row whose head is not in the mirror (the fetch failed, or it worked and the head is still absent),
so the loop takes the next row in the same tick. The line `NOT CHECKED: head not in the mirror (ticket T)` is still printed once per such row; all rows skipped still ends 2.
No network, no store, no gh: the dume, git and gate calls are the fakes of test_g11_qa_junit_producer."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g11_qa_junit_producer import BODY, H1, H2, Args, Fake, row, writes_junit, q  # noqa: E402

NIM = "NOT CHECKED: head not in the mirror"


class PerHead(Fake):
    """Fake whose dume fetch fails for the heads in `bad_fetch`, and whose mirror lacks the heads in `absent`."""
    def __init__(self, runs, gate=None, bad_fetch=(), absent=()):
        super().__init__(runs, gate=gate)
        self.bad_fetch, self.absent = set(bad_fetch), set(absent)

    def __call__(self, argv, timeout, env=None):
        if argv[0] == "dume" and argv[argv.index("--sha") + 1] in self.bad_fetch:
            self.calls.append((list(argv), timeout, env))
            return 1, ""
        if "cat-file" in argv and any(argv[-1].startswith(h) for h in self.absent):
            self.calls.append((list(argv), timeout, env))
            return 1, ""
        return super().__call__(argv, timeout, env)


class SkipNotInMirror(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.runs = os.path.join(t.name, "qa-runs")
        self.mirror = os.path.join(t.name, "mirror")
        self.out = []

    def tick(self, fake, rows=None):
        rows = rows or {"1": row(5, H1), "2": row(7, H2)}
        os.makedirs(os.path.join(self.mirror, q.MIRROR_REPO), exist_ok=True)
        return q.tick(Args(self.runs, self.mirror, True, {k: BODY for k in rows}), rows, self.out.append, fake)

    def junit_of(self, ref, head):
        return os.path.isfile(os.path.join(self.runs, "facts", "%s-%s" % (ref, head[:8]), "junit.xml"))

    def test_a_failed_fetch_row_is_skipped_and_the_next_row_runs(self):
        fake = PerHead(self.runs, gate=writes_junit(self.runs, "7", H2), bad_fetch=[H1])
        self.assertEqual(self.tick(fake), 0, self.out)
        self.assertTrue(self.junit_of("7", H2), self.out)
        self.assertFalse(self.junit_of("5", H1))

    def test_a_head_absent_after_fetch_is_skipped_and_the_next_row_runs(self):
        fake = PerHead(self.runs, gate=writes_junit(self.runs, "7", H2), absent=[H1])
        self.assertEqual(self.tick(fake), 0, self.out)
        self.assertTrue(self.junit_of("7", H2), self.out)

    def test_each_skipped_row_says_not_in_mirror_once(self):
        fake = PerHead(self.runs, gate=writes_junit(self.runs, "7", H2), bad_fetch=[H1], absent=[H2])
        self.tick(fake)
        self.assertEqual(sorted(x for x in self.out if x.startswith(NIM)), [NIM + " (ticket 1)", NIM + " (ticket 2)"], self.out)

    def test_every_row_not_in_mirror_still_returns_2(self):
        fake = PerHead(self.runs, bad_fetch=[H1, H2])
        self.assertEqual(self.tick(fake), 2, self.out)
        self.assertFalse(any(c[0][0] == "bash" for c in fake.calls))      # nothing run
        self.assertFalse(self.junit_of("5", H1) or self.junit_of("7", H2))

    def test_a_skipped_row_leaves_no_work_folder(self):
        fake = PerHead(self.runs, gate=writes_junit(self.runs, "7", H2), bad_fetch=[H1])
        self.tick(fake)
        work = os.path.join(self.runs, "work")
        self.assertEqual(os.listdir(work) if os.path.isdir(work) else [], [])
        self.assertFalse(any(c[0][:2] == ["git", "-C"] and "5-" in c[0][2] for c in fake.calls))      # no clone step for the skipped row


if __name__ == "__main__":
    unittest.main()
