"""Row 2049: in live_gates._read a read_record APPROVE with no 'head' key is an old-shape record and does not count; a head-less CHANGES still blocks."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import live_gates as lg  # noqa: E402

HEAD = "a" * 40
NOW = 2100000000


def gate(verdict, **kw):
    rec = dict(dict(sha8=HEAD[:8], verdict=verdict, by="Reader", commenter="dume", at=100), **kw)
    row = dict(row=1, stage=4, pr=12, owner="Owner-x", read_record=rec)
    facts = dict(pr=12, head_sha=HEAD, merge_state="CLEAN", pr_author="Builder", reads=[],
                 checks=dict(runs=[["Tests passed", "success", 5]], statuses=[]))
    return lg.open_gates(row, facts, NOW)["gates"]["read"]


class HeadlessApprove(unittest.TestCase):
    def test_a_headless_approve_is_not_an_approval_and_a_headless_changes_still_blocks(self):
        self.assertNotEqual(gate("APPROVE"), "pass")
        self.assertEqual(gate("APPROVE", head=HEAD), "pass")
        self.assertEqual(gate("CHANGES"), "fail")


if __name__ == "__main__":
    unittest.main()
