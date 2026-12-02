"""Row 1904 follow-up (Jarvis ruling 02-12 13:36): `tools/qa_tick.py --gh-facts ''` (empty or blank folder) must be REFUSED (exit 1), not silently run
without the feed. Nothing is opened before the refusal: the facts file is never read, the KV is never opened."""
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import qa_tick as cli  # noqa: E402


class EmptyGhFacts(unittest.TestCase):
    def run_cli(self, *gh):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "cli_open", side_effect=AssertionError("the KV must not be opened")) as opened, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["--kv", "--facts", "/nonexistent/facts.json", *gh])
        self.assertEqual(opened.call_count, 0)
        return rc, out.getvalue() + err.getvalue()

    def test_an_empty_or_blank_gh_facts_is_refused_and_nothing_is_opened(self):
        for v in ("", " ", "\t", "  \n"):
            with self.subTest(value=repr(v)):
                rc, text = self.run_cli("--gh-facts", v)
                self.assertEqual(rc, 1)
                self.assertIn("REFUSED: --gh-facts needs a folder", text)

    def test_a_folder_is_not_refused_by_this_check(self):
        rc, text = self.run_cli("--gh-facts", "/some/folder")
        self.assertNotIn("REFUSED: --gh-facts", text)      # it goes on and stops later at the unreadable facts file (exit 2)
        self.assertEqual(rc, 2)

    def test_without_the_flag_nothing_changes(self):
        rc, text = self.run_cli()
        self.assertNotIn("REFUSED: --gh-facts", text)
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
