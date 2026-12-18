"""Row 2391 (Bifrost Defect): a stage-2 row whose PR is merged never moves on. Choice: FLAG, not move (a merged PR never moves a row before S3 QA and S4, row 2373 stays):
tools/merged_to_5.py --flag-stuck SEEN sends one line per PR to the row owner and to jarvis. The feed, the rows and the sender are handed in; no network, KV, tower or clock is real."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests.test_defect_2198 import HEAD, feed_of, rec  # noqa: E402
import merged_to_5 as m5  # noqa: E402


def row(stage=2, pr=7, owner="dev-a", **k):
    return dict(dict(row=1, stage=stage, pr=pr, title="t", owner=owner, stage_numbering=2), **k)


class Sent:
    def __init__(self):
        self.calls = []

    def __call__(self, to, text, key):
        self.calls.append((to, text, key))
        return True


class Stage2Merged(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.seen = os.path.join(self._t.name, "stuck-seen.json")
        self.sender, self.lines = Sent(), []

    def flag(self, rows, merged=("7",), apply=True):
        prs, _wf = m5.feed_to_prs(feed_of({n: rec(pr=int(n), title="Row 1") for n in merged}))
        return m5.flag_stuck(rows, prs, self.seen, self.sender, apply, self.lines.append)

    def test_stage2_merged_pr_moved_or_flagged_once(self):
        self.assertEqual(self.flag({"1": row()}), [])
        self.assertEqual(sorted(c[0] for c in self.sender.calls), ["dev-a", "jarvis"])
        self.assertTrue(all("row 1" in c[1] and "PR 7" in c[1] and "merged" in c[1] for c in self.sender.calls), self.sender.calls)

    def test_stage2_open_pr_unchanged(self):
        self.assertEqual(self.flag({"1": row(pr=8)}), [])      # PR 8 is not in the merged feed: open
        self.assertEqual((self.sender.calls, self.lines), ([], []))
        self.assertFalse(os.path.exists(self.seen))

    def test_stage2_no_pr_logged_not_checked(self):
        bad = self.flag({"1": row(pr=None)})
        self.assertEqual(len(bad), 1, bad)
        self.assertTrue(bad[0].startswith("NOT CHECKED: ticket 1") and "no PR" in bad[0], bad)
        self.assertEqual(self.sender.calls, [])

    def test_flag_once_per_pr_over_two_ticks(self):
        self.flag({"1": row()})
        self.flag({"1": row()})
        self.assertEqual(len(self.sender.calls), 2, "two ticks, one PR: one line to the owner and one to jarvis")

    def test_stage3_row_untouched(self):
        for st in (1, 3, 4, 5):
            self.flag({"1": row(stage=st)})
        self.assertEqual(self.sender.calls, [])

    def test_dry_run_sends_nothing_and_remembers_nothing(self):
        self.flag({"1": row()}, apply=False)
        self.assertEqual(self.sender.calls, [])
        self.assertTrue(any(x.startswith("WOULD FLAG to dev-a: ") for x in self.lines), self.lines)
        self.assertFalse(os.path.exists(self.seen))

    def test_a_failed_send_is_not_remembered(self):
        def boom(to, text, key):
            raise RuntimeError("no tower")
        self.sender = boom
        bad = self.flag({"1": row()})
        self.assertTrue(bad and bad[0].startswith("NOT CHECKED"), bad)
        self.sender = Sent()
        self.assertEqual(self.flag({"1": row()}), [])
        self.assertEqual(len(self.sender.calls), 2, "tried again")


if __name__ == "__main__":
    unittest.main()
