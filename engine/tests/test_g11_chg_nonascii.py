"""Row 2084: a CHANGES review line whose PR number is written in non-ASCII digits (full-width) must BLOCK when it names a head, in the one rule (read_record.blocking_changes) the queue tick and gh_facts share. An APPROVE never comes from here. A headless non-ASCII CHANGES line is not blocking but is reported 'NOT CHECKED: not a READ line' by the read tick. Fakes only."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import queue_tick as qt  # noqa: E402,F401
from bifrost import gh_facts, read_record, read_tick  # noqa: E402
from tests import test_g11_queue_tick as base  # noqa: E402
from tests import test_gh_facts as ghf  # noqa: E402

FW7 = "７"      # full-width digit seven
H8 = ghf.H[:8]


class Parse(unittest.TestCase):
    def test_full_width_changes_is_read_with_an_ascii_pr(self):
        self.assertEqual(read_record.blocking_changes("READ %s %s CHANGES (reader-b, x)" % (FW7, H8)), ("7", H8, "reader-b"))
        self.assertEqual(read_record.tolerant_changes("READ %s %s CHANGES (reader-b, x)" % (FW7, H8)), ("7", H8, "reader-b"))
        self.assertEqual(read_record.blocking_changes("READ ００７ %s CHANGES: x" % H8), ("7", H8, None))      # leading zeros stripped
        self.assertEqual(read_record.blocking_changes("READ +%s %s CHANGES" % (FW7, H8)), ("7", H8, None))
        self.assertEqual(read_record.blocking_changes("READ ٧ %s CHANGES" % H8), ("7", H8, None))      # an Arabic-Indic digit seven
        self.assertIsNone(read_record.blocking_changes("READ %sx %s CHANGES" % (FW7, H8)))      # not all digits
        self.assertIsNone(read_record.blocking_changes("READ %s %s CHANGES" % ("²", H8)))      # a superscript is not a decimal digit of an ASCII value
        self.assertIsNone(read_record.blocking_changes("READ %s CHANGES (reader-b)" % FW7))      # no head: not blocking here
        self.assertIsNone(read_record.blocking_changes("READ %s %s APPROVE (reader-b)" % (FW7, H8)))      # never an APPROVE
        self.assertIsNone(read_record.parse_read_line("READ %s %s APPROVE (reader-b)" % (FW7, H8)))
        self.assertIsNone(read_record.parse_read_line("READ %s %s CHANGES (reader-b)" % (FW7, H8)))      # the strict parse is untouched

    def test_tolerant_changes_and_ascii_are_unchanged(self):
        for body, want in (("READ 7 %s CHANGES (reader-b, x)" % H8, ("7", H8, "reader-b")),
                           ("READ 7 %s CHANGES: (reader-b, x)" % H8, ("7", H8, None)),
                           ("READ 007 %s CHANGES (r)" % H8.upper(), ("007", H8, "r")),
                           ("READ 7 CHANGES (r)", ("7", None, "r")),
                           ("READ 7 %s APPROVE (r)" % H8, None), ("hello", None), (None, None), (5, None)):
            self.assertEqual(read_record.tolerant_changes(body), want, repr(body))
            self.assertEqual(read_record.blocking_changes(body), want, repr(body))
        self.assertIsNone(read_record._ascii_number("12a"))
        self.assertEqual(read_record._ascii_number("１２"), "12")
        huge = "１" * 100000
        self.assertEqual(len(read_record._ascii_number(huge)), 100000)      # no int(): a huge token does not blow up
        self.assertIsNone(read_record.blocking_changes("READ %s %s CHANGES" % ("１" * 5000 + "x", H8)))


class Queue(unittest.TestCase):
    def labels(self, body, headless=False):
        c = dict(base.cm("x", at=base.AT + 10), body=body, id=5)
        fake = base.Fake(comments={7: [c]})
        qt.run({"1": base.row(owner="owner-o")}, fake, check_name="engine", live=True)
        return len(fake.labels())

    def test_full_width_changes_is_a_newer_changes(self):
        self.assertEqual(self.labels("READ %s %s CHANGES (reader-b, x)" % (FW7, base.HEAD[:8])), 0)
        self.assertEqual(self.labels("READ %s %s CHANGES (reader-b, x)" % (FW7, "f" * 8)), 1)      # another head
        self.assertEqual(self.labels("READ %s CHANGES (reader-b, x)" % FW7), 1)      # headless non-ASCII: not blocking

    def test_a_full_width_approve_never_counts_in_the_queue(self):
        c = dict(base.cm("reader-c", at=base.AT + 10), body="READ %s %s APPROVE (reader-c, x)" % (FW7, base.HEAD[:8]), id=5)
        fake = base.Fake(comments={7: [c]})
        r = base.row(owner="owner-o")
        del r["read_record"]
        qt.run({"1": r}, fake, check_name="engine", live=True)
        self.assertEqual(len(fake.labels()), 0)


class Facts(unittest.TestCase):
    def facts(self, body):
        cm = copy.deepcopy(ghf.COMMENTS)
        cm["detail"]["last"].append({"body": body, "created_at": "2026-12-01T08:40:00Z"})
        cm["detail"]["count"] = len(cm["detail"]["last"])
        return gh_facts.facts_of(ghf.PR, ghf.CHECKS, cm, ghf.AT)

    def test_full_width_changes_blocks_the_head(self):
        self.assertEqual(self.facts("READ %s %s CHANGES (reader2)" % (FW7, H8))["approvals"]["read_approve_head"], "CHANGES")
        self.assertEqual(self.facts("READ %s %s CHANGES (reader2)" % (FW7, "f" * 8))["approvals"]["read_approve_head"], "APPROVE")      # another head
        self.assertEqual(self.facts("READ %s CHANGES (reader2)" % FW7)["approvals"]["read_approve_head"], "APPROVE")      # headless: not blocking

    def test_full_width_approve_is_still_refused(self):
        cm = copy.deepcopy(ghf.COMMENTS)
        cm["detail"]["last"] = [{"body": "READ %s %s APPROVE (reader1, ok)" % (FW7, H8), "created_at": "2026-12-01T08:30:00Z"}]
        cm["detail"]["count"] = 1
        f = gh_facts.facts_of(ghf.PR, ghf.CHECKS, cm, ghf.AT)
        self.assertEqual(f["reads"], [])
        self.assertEqual(f["approvals"]["read_approve_head"], gh_facts.NC)


class Tick(unittest.TestCase):
    def test_a_headless_full_width_changes_is_reported_not_checked(self):
        c = {"id": 3, "user": {"login": "reader-b"}, "body": "READ %s CHANGES (reader-b, x)" % FW7, "created_at": "2020-01-01T00:00:00Z"}
        f = {"ticket": "7", "pr": 7, "head_sha": "a" * 40, "head8": "a" * 8, "read_at": "2020-01-01T00:10:00Z", "pr_author": "Builder", "reads": [c], "not_checked": [], "not_checked_why": {}}
        entries, notes = read_tick.entries_of("7", f)
        self.assertEqual(entries, [])
        self.assertIn("7: NOT CHECKED: not a READ line", notes)
        f["reads"] = [dict(c, body="hello")]
        self.assertEqual(read_tick.entries_of("7", f)[1], [])      # an ordinary comment says nothing
