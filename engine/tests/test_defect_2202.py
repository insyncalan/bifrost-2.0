"""Row 2202: the stale '3 clean dry runs' wording is gone from the pickup wrapper, the pickup docs and the pickup help.
Real rule on main (tools/pickup_tick_run.py docstring, docs/pickup-tick-install.md step 3, row 2132): there is no dry-run count; the stop file, the lock and the --quote refusal stay.
Text only: no code change. The other ticks (exit, ready, qa, plan, ...) really enforce a 3-dry-run gate in code and are out of this row."""
import hashlib
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
OLD = re.compile(r"(?i)3 clean dry|3 dry|three clean dry|three dry")
PICKUP_FILES = sorted([p for p in (ROOT / "tools").glob("pickup_*") if p.is_file()] + [p for p in (ROOT / "docs").glob("pickup-*") if p.is_file()])
# sha256 of tools/pickup_cron.sh on main with every whole-line comment removed (the code of the wrapper)
CRON_CODE_SHA = "f04b59a9d942e51dc82fed2dd57b61cebd10ca0de6e835094f1859bf0963f980"


def read(p):
    return Path(p).read_text()


class Row2202(unittest.TestCase):
    def test_no_three_dry_run_wording_is_left(self):
        self.assertTrue(PICKUP_FILES)
        hits = ["%s:%d" % (p.relative_to(ROOT), n) for p in PICKUP_FILES for n, line in enumerate(read(p).splitlines(), 1) if OLD.search(line)]
        self.assertEqual(hits, [])

    def test_the_docs_state_the_live_hold_rule_once(self):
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
        # the wrapper is the only touched file with code: its code (comment lines removed) equals main's
        code = re.sub(r"(?m)^\s*#.*\n", "", read(ROOT / "tools" / "pickup_cron.sh"))
        self.assertEqual(hashlib.sha256(code.encode()).hexdigest(), CRON_CODE_SHA)
        r = subprocess.run(["bash", "-n", str(ROOT / "tools" / "pickup_cron.sh")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_pinned_strings_change_only_to_the_new_wording(self):
        # no test pins the old wording (git grep over engine/tests found none for the pickup files); the new wording is pinned in the other tests of this file
        for p in sorted((ROOT / "engine" / "tests").glob("test_*pickup*.py")):
            self.assertIsNone(OLD.search(read(p)), p.name)

    def test_help_names_the_live_hold_rule(self):
        for tool in ("pickup_tick_run.py", "pickup_queue_run.py", "pickup_path.py"):
            r = subprocess.run([sys.executable, str(ROOT / "tools" / tool), "--help"], capture_output=True, text=True, timeout=60)
            self.assertIsNone(OLD.search(r.stdout + r.stderr), tool)
        h = subprocess.run([sys.executable, str(ROOT / "tools" / "pickup_tick_run.py"), "--help"], capture_output=True, text=True, timeout=60).stdout
        self.assertIn("refused without a quote", h)


if __name__ == "__main__":
    unittest.main()
