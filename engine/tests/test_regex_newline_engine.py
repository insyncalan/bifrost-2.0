"""Row 2071 part C2: a trailing newline is refused at the engine sites (\\Z), valid values unchanged."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from bifrost import kv_intake, poller, review_stamp  # noqa: E402

PLAN = "insyncalan/plan"
URL = "https://github.com/insyncalan/plan/issues/42"


def _ev(url):
    return {"ticket": "42", "evidence": url, "actor": "a", "time": "2026-12-03T10:00:00"}


class Sites(unittest.TestCase):
    def test_poller_key_ok_refuses_trailing_newline(self):
        self.assertIsNone(poller.KEY_OK.match("req:abc\n"))
        self.assertIsNone(poller.KEY_OK.match("a\n"))

    def test_poller_key_ok_still_accepts_the_valid_value(self):
        self.assertIsNotNone(poller.KEY_OK.match("req:0123456789abcdef"))
        self.assertIsNotNone(poller.KEY_OK.match("a.b-c_d:9"))
        self.assertEqual(poller.dume_key("req", "x")[:4], "req:")

    def test_review_stamp_ascii_name_refuses_trailing_newline(self):
        self.assertIsNone(review_stamp.ASCII_NAME.match("alice\n"))
        self.assertEqual(review_stamp.name_kind("alice\n"), "bad")

    def test_review_stamp_ascii_name_still_accepts_the_valid_value(self):
        self.assertIsNotNone(review_stamp.ASCII_NAME.match("alice_b-2"))
        self.assertEqual(review_stamp.name_kind("alice"), "human")

    def test_kv_intake_refuses_trailing_newline(self):
        res = kv_intake.check_event(_ev(URL + "\n"), PLAN)
        self.assertEqual(res[0], None)
        self.assertEqual(res[1], "the evidence is not the plan issue 42 of insyncalan/plan")

    def test_kv_intake_still_accepts_the_valid_value(self):
        res = kv_intake.check_event(_ev(URL), PLAN)
        self.assertEqual(res[1] if res[0] is None else None, None)
        self.assertIsNotNone(res[0])


if __name__ == "__main__":
    unittest.main()
