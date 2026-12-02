"""Row 1893 AP3 + AP4: fixtures only, no GitHub, no live KV."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bifrost import gh_facts  # noqa: E402
from test_gh_facts import PR, CHECKS, H, AT  # noqa: E402


def _facts(lines):
    items = [{"body": b, "created_at": t, "user": {"login": u}} for b, t, u in lines]
    comments = {"status": "done", "detail": {"issue": 7, "count": len(items), "pages": 1, "complete": True, "store": "comments.clark.7", "last": items}}
    return gh_facts.facts_of(copy.deepcopy(PR), CHECKS, comments, "2026-12-01T12:00:00Z")


def _ra(lines):
    return _facts(lines)["approvals"]["read_approve_head"]


class Labels(unittest.TestCase):
    def test_a_7_or_40_hex_or_bold_changes_still_labels_the_pr(self):
        lines = ["READ 7 %s CHANGES (reader2, fix it)" % H[:7], "READ 7 %s CHANGES (reader2, fix it)" % H, "READ 7 **%s** CHANGES (reader2, fix it)" % H[:8]]
        got = [_ra([(b, "2026-12-01T08:30:00Z", "reader2")]) for b in lines]
        self.assertEqual(got, ["CHANGES"] * 3)
        got = [_ra([("READ 7 %s APPROVE (reader1)" % H[:8], "2026-12-01T08:00:00Z", "reader1"), (b, "2026-12-01T08:30:00Z", "reader2")]) for b in lines]
        self.assertEqual(got, ["CHANGES"] * 3)      # beats an APPROVE on the head
        self.assertEqual(_ra([("READ 7 %s CHANGES (reader2)" % ("c" * 7), "2026-12-01T08:30:00Z", "reader2")]), gh_facts.NC)      # another head: no label


class Retract(unittest.TestCase):
    A = ("READ 7 %s APPROVE (reader1)" % H[:8], "2026-12-01T08:00:00Z", "reader1")
    R = ("READ 7 %s RETRACTED (reader1, mistake)" % H[:8], "2026-12-01T08:10:00Z", "reader1")

    def test_read_approve_head_is_not_approve_after_a_retraction(self):
        self.assertEqual(_ra([self.A]), "APPROVE")
        self.assertNotEqual(_ra([self.A, self.R]), "APPROVE")
        self.assertEqual(_ra([self.A, self.R, ("READ 7 %s APPROVE (reader1)" % H[:8], "2026-12-01T08:20:00Z", "reader1")]), "APPROVE")
        self.assertEqual(_ra([self.A, ("READ 7 %s RETRACTED (reader1)" % ("d" * 8), "2026-12-01T08:10:00Z", "reader1")]), "APPROVE")      # another head: ignored


if __name__ == "__main__":
    unittest.main()
