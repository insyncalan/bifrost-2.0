"""Row 2202: the stale '3 clean dry runs' wording is gone from the pickup wrapper, the pickup docs and the pickup help.
Real rule on main (tools/pickup_tick_run.py docstring, docs/pickup-tick-install.md step 3, row 2132): there is no dry-run count; the stop file, the lock and the --quote refusal stay.
Text only: no code change. The other ticks (exit, ready, qa, plan, ...) really enforce a 3-dry-run gate in code and are out of this row."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OLD = re.compile(r"(?i)3 clean dry|3 dry|three clean dry|three dry")
# wider spellings of the same wording: any spacing, hyphen, newline, "3x", "three (3)"
WIDE = re.compile(r"(?i)\b(?:3|three(?:\s*\(3\))?)x?[\s-]+(?:clean[\s-]+)?dry")
PICKUP_FILES = sorted([p for p in (ROOT / "tools").glob("pickup_*") if p.is_file()] + [p for p in (ROOT / "docs").glob("pickup-*") if p.is_file()])


def read(p):
    return Path(p).read_text()


class Row2202(unittest.TestCase):
    def test_no_three_dry_run_wording_is_left(self):
        self.assertTrue(PICKUP_FILES)
        hits = ["%s" % p.relative_to(ROOT) for p in PICKUP_FILES if WIDE.search(read(p))]
        self.assertEqual(hits, [])

    def test_the_docs_state_the_no_dry_run_count_rule_once(self):
        # the rule as the code states it: no dry-run count; a live run may be the first; stop file, lock and --quote refusal stay
        doc = read(ROOT / "docs" / "pickup-tick-install.md")
        self.assertEqual(len(re.findall(r"There is no dry-run count any more", doc)), 1)
        code = read(ROOT / "tools" / "pickup_tick_run.py")
        self.assertIn("There is no dry-run count any more", code)
        self.assertIn("REFUSED: --apply needs --quote", code)
        # the wrapper and the queue switch say the same, in one short phrase each
        self.assertIn("no dry-run count", read(ROOT / "tools" / "pickup_cron.sh"))
        self.assertIn("no dry-run count", doc.split("pickup_queue_run.py` is the scheduled caller")[1])

    def test_only_strings_and_comments_changed(self):
        # the wrapper change is text only: the old wording is gone from its comments, the new wording is there, and bash accepts it
        wrapper = read(ROOT / "tools" / "pickup_cron.sh")
        self.assertIsNone(WIDE.search(wrapper))
        self.assertIn("no dry-run count, row 2132", wrapper)
        r = subprocess.run(["bash", "-n", str(ROOT / "tools" / "pickup_cron.sh")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_wide_pattern_sees_the_variant_spellings(self):
        for text in ("3  clean dry", "3 clean\ndry", "three (3) dry", "3x dry", "3-clean-dry", "3 clean-dry", "3 clean dry", "Three Dry"):
            self.assertTrue(WIDE.search(text), text)
        for text in ("no dry-run count", "13 dry", "a dry run", "three clean builds"):
            self.assertIsNone(WIDE.search(text), text)

    def test_pinned_strings_change_only_to_the_new_wording(self):
        # no test pins the old wording (git grep over engine/tests found none for the pickup files); the new wording is pinned in the other tests of this file
        for p in sorted((ROOT / "engine" / "tests").glob("test_*pickup*.py")):
            self.assertIsNone(OLD.search(read(p)), p.name)

    def test_help_has_no_old_wording_and_keeps_the_quote_refusal(self):
        for tool in ("pickup_tick_run.py", "pickup_queue_run.py", "pickup_path.py"):
            r = subprocess.run([sys.executable, str(ROOT / "tools" / tool), "--help"], capture_output=True, text=True, timeout=60)
            self.assertIsNone(WIDE.search(r.stdout + r.stderr), tool)
        h = subprocess.run([sys.executable, str(ROOT / "tools" / "pickup_tick_run.py"), "--help"], capture_output=True, text=True, timeout=60).stdout
        self.assertIn("refused without a quote", h)


if __name__ == "__main__":
    unittest.main()
