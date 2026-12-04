"""Row 1879 follow-up: the AP8 comment in tower-patch/bifrost_feed_stage_events.patch names the cut rule of #916 (row 2100): 0 differences 2 days running, not 3.
Reads the patch file only. Nothing here starts the tower, the KV or GitHub. No test is skipped."""
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PATCH = os.path.join(HERE, "..", "..", "tower-patch", "bifrost_feed_stage_events.patch")


def read():
    with open(PATCH) as f:
        return f.read()


class PatchText(unittest.TestCase):
    def test_comment_says_two_days_running(self):
        self.assertIn("one result a day for the cut rule (0 differences 2 days running)", read())

    def test_comment_does_not_say_three_days_running(self):
        self.assertNotIn("3 days running", read())


if __name__ == "__main__":
    unittest.main()
