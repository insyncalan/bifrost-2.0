"""25-11 09:17, ruling d (M20417, PROVISIONAL; it adds to rule (6) of 07:17 and to ruling 11's STAGE_RETURN part); released by ALAN 10:28: a BUILD_LOG with commits, or an ACTIVITY that is a push, is a push of the builder; one told after the builder was replaced
belongs to the builder who pushed (the log's branch_ts, the ACTIVITY's actor). Who pushed to the change never reads it, nor a later PR of it that did not merge.
OUR READING: an ACTIVITY is a push when its text has the word push, pushes, pushed or pushing; with no branch_ts or actor it is the builder of that moment (the last one, when there is none)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_builder_rule_25_11 import builder, merge, opened, up  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, XT  # noqa: E402

LOG = {"kind": "BUILD_LOG", "commits_since_last": 2, "lines_added": 0, "lines_removed": 0, "tests_run": 0, "branch_exists": True, "pr_number": None}
H3 = "c" * 40


def log(t, back=0, **over):
    ts = over.pop("branch_ts", t.ts - back)
    assert t.refused("CI", {**LOG, "branch_ts": ts, **over}) is None, over


def push(t, what="a push", by="FDE", **over):
    assert t.refused(by, {"kind": "ACTIVITY", "what": what, **over}) is None


def reads(t, pr, head, who):
    assert opened(t, pr, head) is None
    return up(t, head, who) is None


class Told(unittest.TestCase):
    def test_before_the_first_pr_a_push_of_the_builder_replaced(self):
        for told in (lambda t: log(t), lambda t: push(t), lambda t: push(t, "pushed 3 commits"), lambda t: push(t, "Pushes", by="CI"), lambda t: log(t, branch_exists=True, branch_ts=None)):
            for who, ok in (("fde-9", False), ("FDE-9 ", False), ("r9", True)):
                t = XT(2)                                                                              # fde-9 builds
                told(t)
                builder(t, "fde-7")
                self.assertEqual(reads(t, 2100, H1, who), ok, who)
                if not ok:
                    self.assertIsNotNone(merge(t, H1))

    def test_no_push(self):
        for told in (lambda t: log(t, commits_since_last=0), lambda t: log(t, commits_since_last=0, lines_added=9), lambda t: push(t, "a note on the row"), lambda t: push(t, "the pushbutton"), lambda t: self.assertIn("what must be text", t.refused("FDE", {"kind": "ACTIVITY", "what": ["a push"]}) or "ACCEPTED"),
                     lambda t: t.do("CI", {"kind": "BUILD_LOG", "taken": False, "reason": "no push seen"}), lambda t: None):
            t = XT(2)
            told(t)
            builder(t, "fde-7")
            self.assertTrue(reads(t, 2100, H1, "fde-9"))

    def test_told_after_the_replacement_it_is_the_one_who_pushed(self):
        for told, fde9, fde7 in ((lambda t: log(t, 120), False, True), (lambda t: log(t, branch_ts=t.ts), True, False), (lambda t: push(t, actor="fde-9"), False, True), (lambda t: push(t, actor="fde-7"), True, False)):
            for who, ok in (("fde-9", fde9), ("fde-7", fde7), ("fde-5", False)):
                t = XT(2)
                t.ts += 600
                builder(t, "fde-7")
                told(t)
                builder(t, "fde-5")
                self.assertEqual(reads(t, 2100, H1, who), ok, who)

    def test_three_builders_by_the_time_of_the_push(self):
        for at, barred in ((-1200, "fde-9"), (-400, "fde-7"), (0, "fde-6")):
            for who in ("fde-9", "fde-7", "fde-6"):
                t = XT(2)
                t.ts += 2000
                builder(t, "fde-7")
                t.ts += 600
                builder(t, "fde-6")
                log(t, branch_ts=t.ts + at)
                builder(t, "fde-5")
                self.assertEqual(reads(t, 2100, H1, who), who != barred, (at, who))

    def test_of_somebody_who_is_no_builder(self):
        t = XT(2)
        push(t, actor="helper-1")
        self.assertFalse(reads(t, 2100, H1, "helper-1"))
        t = XT(2)
        push(t, actor=None)                                                                            # no name: the builder's (one that is no text is refused at the door, as before)
        builder(t, "fde-7")
        self.assertFalse(reads(t, 2100, H1, "fde-9"))

    def test_told_when_there_is_no_builder(self):
        t = XT(2)
        self.assertIsNone(t.refused("Head", {"kind": "BUILDER_RELEASED"}))
        push(t)
        builder(t, "fde-7")
        self.assertFalse(reads(t, 2100, H1, "fde-9"))

    def test_while_the_pr_is_open(self):
        t = XT(5)                                                                                      # read by somebody
        reader = t.s["read"]["actor"]
        self.assertTrue(t.stage == 5)
        push(t, actor=reader)
        self.assertIsNotNone(merge(t, H1))
        t = XT(4)
        push(t, actor="r2")
        self.assertIsNotNone(up(t, H1, "r2"))
        self.assertIsNone(up(t, H1, "r9"))
        t = XT(4)                                                                                      # and the next PR, as that one did not merge
        push(t, actor="r2")
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        builder(t, "fde-5")
        self.assertFalse(reads(t, 2300, H3, "r2"))

    def test_between_two_prs(self):
        for how in ("closed", "part"):
            for who, ok in (("r2", False), ("r9", True)):
                t = XT(4) if how == "closed" else XT(7, parts=(1, 2))
                if how == "closed":
                    t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
                push(t, actor="r2")
                self.assertEqual(reads(t, 2300, H3, who), ok, (how, who))

    def test_of_a_part_that_stays_merged_they_read_the_next(self):
        t = XT(2)
        self.assertIsNone(t.refused("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}))
        push(t, actor="r2")
        self.assertIsNone(opened(t, 2100, H1))
        self.assertIsNone(up(t, H1, "r9"))
        self.assertIsNone(merge(t, H1))
        builder(t, "fde-7")
        self.assertTrue(reads(t, 2200, H2, "r2"))

    def test_live_and_rebuilt(self):
        u = L(2)
        self.assertIsNone(u.do("FDE", {"kind": "ACTIVITY", "what": "a push"}))
        self.assertIsNone(u.do("CI", {**LOG, "branch_ts": u.ts}))
        self.assertTrue(u.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
