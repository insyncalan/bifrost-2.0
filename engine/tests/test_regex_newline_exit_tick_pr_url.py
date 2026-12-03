"""Row 2075: exit_tick PR_URL refuses a trailing newline (\\Z), valid values unchanged."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))

import exit_tick  # noqa: E402

NO_PR = "the READY_FOR_QA event names no PR (evidence is not a PR url), the exit check was not run"
HEAD = "a" * 40


def _event(url):
    return {"head_sha": HEAD, "event_id": "github:pr:12:ready:" + HEAD, "evidence": url,
            "actor": "a", "time": "2026-12-03T10:00:00"}


class Sites(unittest.TestCase):
    def test_pr_url_refuses_trailing_newline(self):
        self.assertIsNone(exit_tick.PR_URL.search("https://github.com/o/r/pull/12\n"))
        self.assertIsNone(exit_tick.PR_URL.search("https://github.com/o/r/pull/12/\n"))
        self.assertEqual(exit_tick._signal_of(_event("https://github.com/o/r/pull/12\n"), "t"), (None, NO_PR))
        self.assertEqual(exit_tick._signal_of(_event("https://github.com/o/r/pull/12/\n"), "t"), (None, NO_PR))

    def test_pr_url_still_accepts_the_valid_value(self):
        self.assertEqual(exit_tick.PR_URL.search("https://github.com/o/r/pull/12").group(1), "12")
        self.assertEqual(exit_tick.PR_URL.search("https://github.com/o/r/pull/12/").group(1), "12")
        for url in ("https://github.com/o/r/pull/12", "https://github.com/o/r/pull/12/"):
            sig, why = exit_tick._signal_of(_event(url), "t")
            self.assertIsNone(why)
            self.assertEqual(sig, {"head": HEAD, "pr": 12, "ticket": "t", "actor": "a", "time": "2026-12-03T10:00:00"})


if __name__ == "__main__":
    unittest.main()
