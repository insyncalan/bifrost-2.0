"""25-11 12:47, ALAN (M20967, M20971), R6: a flaky named test as built (the row stays, the merge waits), and a second way out: CI says that it is stable again. The event's name, NAMED_TEST_STABLE {test}, is PROVISIONAL (the Head M21001). It ends the mark of that test and of no other; the row does not move. READING: of a test that bears no
mark it is refused; told while the row is closed it is refused and told again. A line of the reports says how long the mark stands (the Head 13:01, M21050)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import scheduler  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import H1, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}


def flaky(t, test="t::a"):
    return t.refused("CI", {"kind": "NAMED_TEST_FLAKY", "test": test, "point": "AP1"})


def stable(t, test="t::a", by="CI"):
    return t.refused(by, {"kind": "NAMED_TEST_STABLE", "test": test})


class Stable(unittest.TestCase):
    def test_it_ends_the_wait_and_the_row_does_not_move(self):
        t = XT(6)
        flaky(t)
        self.assertIn("flaky", t.refused("Head", dict(MERGE)) or "")
        self.assertIsNone(stable(t))
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["read"]["verdict"]), (5, None, "APPROVE"))
        self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_of_that_test_only(self):
        t = XT(6)
        for x in ("t::a", "t::b"):
            flaky(t, x)
        self.assertIsNone(stable(t, "t::b"))
        self.assertIn("t::a", t.refused("Head", dict(MERGE)) or "")
        self.assertIn("no flaky mark", stable(t, "t::b") or "")
        self.assertIsNone(stable(t))
        self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_flaky_again_after_it(self):
        t = XT(6)
        flaky(t)
        stable(t)
        flaky(t)
        self.assertIn("flaky", t.refused("Head", dict(MERGE)) or "")
        self.assertIsNone(stable(t))

    def test_who_signs_and_what_it_names(self):
        for by in ("FDE", "Head", "Product Manager", "Human", "Scheduler"):
            t = XT(6)
            flaky(t)
            self.assertIn("signed by", stable(t, by=by) or "", by)
        for test in (None, "", " ", 5, ["t::a"], {}):
            t = XT(6)
            flaky(t)
            self.assertIsNotNone(stable(t, test), test)
            self.assertIn("flaky", t.refused("Head", dict(MERGE)) or "", test)
        self.assertIsNotNone(XT(6).refused("CI", {"kind": "NAMED_TEST_STABLE"}))
        self.assertIn("no flaky mark", stable(XT(6)) or "")

    def test_at_every_stage_and_on_a_merged_row(self):
        for step in (3, 4, 6, 7):
            t = XT(step)
            flaky(t)
            stage = t.stage
            self.assertIsNone(stable(t), step)
            self.assertEqual((t.stage, t.s["blocked_points"]), (stage, []), step)

    def test_a_mark_stored_by_older_code_as_no_text(self):
        t = XT(6)
        flaky(t)
        t._st["context"]["blocked_points"] = [{"test": ["t::a"], "point": None, "ts": 5}]
        self.assertIn("must be the name", stable(t, ["t::a"]) or "")
        self.assertIsNotNone(stable(t))                                                                # nobody can say that it is this one: TEST_RENAMED_OR_REMOVED names the same value

    def test_closed_and_rebuilt(self):
        t = L(6)
        t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": "t::a"})
        t.do("Head", dict(CLOSE))
        self.assertIn("closed", t.do("CI", {"kind": "NAMED_TEST_STABLE", "test": "t::a"}) or "")
        t.do("Head", {"kind": "REOPEN"})
        self.assertIn("flaky", t.s["blocked_by"])
        self.assertIsNone(t.do("CI", {"kind": "NAMED_TEST_STABLE", "test": "t::a"}))
        self.assertIsNone(t.s["blocked_by"])
        self.assertTrue(t.rebuilt_equal())


class Line(unittest.TestCase):
    def test_how_long_it_stands(self):
        t = XT(6)
        flaky(t)
        since = t.ts
        flaky(t, "t::b")
        line = scheduler.state_line("T", t.s, since + 7 * 3600 + 30)
        self.assertIn("a named test is flaky (t::a, t::b), the merge waits since 7 h", line)
        stable(t)
        self.assertIn("flaky (t::b), the merge waits since 6 h", scheduler.state_line("T", t.s, since + 7 * 3600))
        stable(t, "t::b")
        self.assertNotIn("flaky", scheduler.state_line("T", t.s, since + 9 * 3600))
        self.assertIn("flaky (t::a), the merge waits", scheduler.state_line("T", dict(t.s, blocked_points=[{"test": "t::a", "ts": since}])))
        self.assertIn("flaky (t::a)", scheduler.state_line("T", dict(t.s, blocked_points=[{"test": "t::a", "ts": None}])))


if __name__ == "__main__":
    unittest.main()
