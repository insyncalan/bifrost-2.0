"""Row 1893 AP2 + AP3 + AP4: fixtures only, no GitHub, no live KV."""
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

HERE_T = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE_T, "..", "..", "tools"))
import merge_tick_run  # noqa: E402


class Labels(unittest.TestCase):
    def test_a_7_or_40_hex_or_bold_changes_still_labels_the_pr(self):
        lines = ["READ 7 %s CHANGES (reader2, fix it)" % H[:7], "READ 7 %s CHANGES (reader2, fix it)" % H, "READ 7 **%s** CHANGES (reader2, fix it)" % H[:8]]
        got = [_ra([(b, "2026-12-01T08:30:00Z", "reader2")]) for b in lines]
        self.assertEqual(got, ["CHANGES"] * 3)
        got = [_ra([("READ 7 %s APPROVE (reader1)" % H[:8], "2026-12-01T08:00:00Z", "reader1"), (b, "2026-12-01T08:30:00Z", "reader2")]) for b in lines]
        self.assertEqual(got, ["CHANGES"] * 3)      # beats an APPROVE on the head
        self.assertEqual(_ra([("READ 7 %s CHANGES (reader2)" % ("c" * 7), "2026-12-01T08:30:00Z", "reader2")]), gh_facts.NC)      # another head: no label


    def test_a_bold_changes_verb_labels_the_pr_with_or_without_a_bold_head(self):
        from bifrost import read_record
        for body in ("READ 7 abcdef12 **CHANGES** (x)", "READ 7 **abcdef12** **CHANGES** (reader2, fix it)", "READ 7 **CHANGES** (reader2)"):
            with self.subTest(body):
                self.assertIsNotNone(read_record.tolerant_changes(body))
        self.assertEqual(read_record.tolerant_changes("READ 7 abcdef12 **CHANGES** (x)"), ("7", "abcdef12", "x"))
        self.assertEqual(_ra([("READ 7 %s **CHANGES** (reader2, fix it)" % H[:8], "2026-12-01T08:30:00Z", "reader2")]), "CHANGES")
        self.assertIsNone(read_record.tolerant_changes("READ 7 abcdef12 ***CHANGES*** (x)"))      # three stars are not bold: still refused


class Retract(unittest.TestCase):
    A = ("READ 7 %s APPROVE (reader1)" % H[:8], "2026-12-01T08:00:00Z", "reader1")
    R = ("READ 7 %s RETRACTED (reader1, mistake)" % H[:8], "2026-12-01T08:10:00Z", "reader1")

    def test_read_approve_head_is_not_approve_after_a_retraction(self):
        self.assertEqual(_ra([self.A]), "APPROVE")
        self.assertNotEqual(_ra([self.A, self.R]), "APPROVE")
        self.assertEqual(_ra([self.A, self.R, ("READ 7 %s APPROVE (reader1)" % H[:8], "2026-12-01T08:20:00Z", "reader1")]), "APPROVE")
        self.assertEqual(_ra([self.A, ("READ 7 %s RETRACTED (reader1)" % ("d" * 8), "2026-12-01T08:10:00Z", "reader1")]), "APPROVE")      # another head: ignored


class Cap(unittest.TestCase):
    def test_a_refused_merged_event_survives_the_500_cap(self):
        merged = {"event_id": "m0", "name": "MERGED", "source": "github", "ticket": "7"}
        pending = [merged]
        for i in range(merge_tick_run.KEEP + 1):      # 501 events, the refused MERGED one is the oldest
            ev = {"event_id": "e%d" % i, "name": "X"}
            if i == 0:
                self.assertFalse(merge_tick_run.add_event(pending, merged))      # already there: a repeat is not new
            self.assertTrue(merge_tick_run.add_event(pending, ev))
        ids = [e["event_id"] for e in pending]
        self.assertIn("m0", ids)      # the refused MERGED event is kept apart from the cap
        others = [e for e in ids if e != "m0"]
        self.assertEqual((len(others), others[0], others[-1]), (merge_tick_run.KEEP, "e1", "e%d" % merge_tick_run.KEEP))      # the 500 newest of the rest
        self.assertEqual(len(pending), merge_tick_run.KEEP + 1)

    def test_events_that_are_not_merged_still_stop_at_500(self):
        pending = []
        for i in range(merge_tick_run.KEEP + 5):
            merge_tick_run.add_event(pending, {"event_id": "e%d" % i, "name": "CI_RESULT", "source": "github"})
        self.assertEqual((len(pending), pending[0]["event_id"]), (merge_tick_run.KEEP, "e5"))


if __name__ == "__main__":
    unittest.main()
