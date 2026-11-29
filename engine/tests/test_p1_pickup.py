"""P1 (row 1804, plan C4): pickup under the standing order fills each lead to 10 in Build; a shortfall shows in the digest. Shadow: plan() only reports what it would enter."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bifrost import panel, pickup  # noqa: E402


def ok(t):
    return {"result": "pass", "reason": None, "failing": []}


def queue(*pairs):
    return [{"ticket": t, "lead": l} for t, l in pairs]


class Fill(unittest.TestCase):
    def test_a_lead_below_10_gets_the_queue_top(self):
        got = pickup.plan({"cap": 9}, queue(("1", "cap"), ("2", "cap")), ok)
        self.assertEqual(got["entries"], [{"lead": "cap", "ticket": "1"}], got)
        self.assertEqual(got["shortfall"], {})
        got = pickup.plan({"cap": 8}, queue(("1", "cap"), ("2", "cap"), ("3", "cap")), ok)      # 1 entry per free slot
        self.assertEqual([e["ticket"] for e in got["entries"]], ["1", "2"], got)

    def test_a_lead_at_10_gets_nothing(self):
        got = pickup.plan({"cap": 10, "stark": 10}, queue(("1", "cap"), ("2", "stark")), ok)
        self.assertEqual(got["entries"], [], got)
        self.assertEqual(got["shortfall"], {})
        self.assertEqual(pickup.plan({"cap": 12}, queue(("1", "cap")), ok)["entries"], [])


class Digest(unittest.TestCase):
    def test_a_shortfall_is_in_the_digest(self):
        got = pickup.plan({"cap": 7, "stark": 10}, queue(("1", "cap")), ok)
        self.assertEqual(got["shortfall"], {"cap": 2}, got)
        lines = panel.pickup_digest(got)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("cap", lines[0])
        self.assertIn("2", lines[0])
        self.assertEqual(panel.pickup_digest(pickup.plan({"cap": 10}, [], ok)), [])

    def test_a_count_that_was_not_read_is_not_checked(self):
        got = pickup.plan({"cap": None}, queue(("1", "cap")), ok)
        self.assertEqual(got["entries"], [])
        self.assertIn("not checked", panel.pickup_digest(got)[0])


class Skip(unittest.TestCase):
    def test_a_failing_ticket_is_skipped(self):
        def check(t):
            return {"result": "fail", "reason": "blocked", "failing": [{"check": "lint", "why": "x"}]} if t == "1" else ok(t)
        got = pickup.plan({"cap": 9}, queue(("1", "cap"), ("2", "cap")), check)
        self.assertEqual(got["entries"], [{"lead": "cap", "ticket": "2"}], got)
        self.assertEqual(got["skipped"], [{"ticket": "1", "lead": "cap", "reason": "blocked"}])
        got = pickup.plan({"cap": 9}, queue(("1", "cap")), lambda t: {"result": "fail", "reason": "blocked", "failing": []})
        self.assertEqual((got["entries"], got["shortfall"]), ([], {"cap": 1}), got)

    def test_a_check_that_raises_is_skipped_not_forced(self):
        def boom(t):
            raise ValueError("x")
        got = pickup.plan({"cap": 9}, queue(("1", "cap")), boom)
        self.assertEqual(got["entries"], [])
        self.assertEqual(got["skipped"][0]["reason"], "not checked")


if __name__ == "__main__":
    unittest.main()
