"""Row 2102 (2060 part 4): derived_pins.watched_names_count follows the heartbeat JOBS table instead of a literal 29."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import derived_pins as dp  # noqa: E402

HB = os.path.join(dp.ROOT, "engine", "bifrost", "heartbeat.py")
UNWATCHED = {"shadow_daily", "drift_daily", "ledger_recompute_daily", "board_apply"}


CODE = "import sys; sys.path.insert(0, %r); import derived_pins as dp\ntry:\n    dp.watched_names_count(sys.argv[1])\nexcept dp.PinSourceError:\n    print('PinSourceError')\n" % os.path.dirname(os.path.abspath(__file__))


class Watched(unittest.TestCase):
    def test_equals_the_count_the_heartbeat_test_computes(self):
        code = "import sys; sys.path.insert(0, %r); from bifrost import heartbeat as h; print(len(set(h.JOBS) - set(%r) | set(h.UNSCHEDULED)))" % (os.path.join(dp.ROOT, "engine"), sorted(UNWATCHED))
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, cwd=dp.ROOT)
        self.assertEqual(out.returncode, 0, out.stderr[-300:])
        self.assertEqual(dp.watched_names_count(), int(out.stdout.strip()))
        with open(HB, encoding="utf-8") as fh:      # a second way: a line scan of the JOBS block, no ast
            lines = fh.read().split("\n")
        start = lines.index("JOBS = {")
        keys = set()
        for ln in lines[start + 1:]:
            if ln.startswith("}"):
                break
            m = re.match(r'    "([a-z0-9_]+)":', ln)
            if m:
                keys.add(m.group(1))
        self.assertEqual(dp.watched_names_count(), len(keys - UNWATCHED))

    def test_follows_a_key_add_and_a_key_remove_in_a_copy(self):
        with open(HB, encoding="utf-8") as fh:
            text = fh.read()
        base = dp.watched_names_count()
        added = text.replace("JOBS = {\n", 'JOBS = {\n    "zz_fake_job": dict(interval=60, at=None, tz="UTC", schedule="x"),\n', 1)
        self.assertNotEqual(added, text)
        first = next(k for k in sorted(dp.jobs_keys()) if k not in UNWATCHED)
        removed = re.sub(r'^    "%s":.*\n' % first, "", text, count=1, flags=re.M)
        self.assertNotEqual(removed, text)
        unwatched_removed = re.sub(r'^    "board_apply":.*\n', "", text, count=1, flags=re.M)
        self.assertNotEqual(unwatched_removed, text)
        with tempfile.TemporaryDirectory() as d:
            for name, body, want in (("add.py", added, base + 1), ("rm.py", removed, base - 1), ("unw.py", unwatched_removed, base)):
                p = os.path.join(d, name)
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(body)
                self.assertEqual(dp.watched_names_count(p), want, name)
                self.assertEqual(dp.watched_names_count(body), want, name)
        self.assertEqual(dp.watched_names_count(), base)

    def test_hostile_input_gives_the_existing_one_clear_error(self):
        with tempfile.TemporaryDirectory() as d:
            big = os.path.join(d, "big.py")
            with open(big, "wb") as fh:
                fh.truncate(dp.MAX_SOURCE + 1)
            for bad in (big, os.path.join(d, "nope.py")):
                try:
                    out = subprocess.run([sys.executable, "-c", CODE, bad], capture_output=True, text=True, timeout=5, cwd=dp.ROOT)
                except subprocess.TimeoutExpired:
                    self.fail("watched_names_count hung on %s" % bad)
                self.assertEqual((out.returncode, out.stdout.strip()), (0, "PinSourceError"), bad + out.stderr[-200:])
        for bad in ("X = 1\n", "JOBS = {\n", "JOBS = {'a': 1}\n"):
            with self.assertRaises(dp.PinSourceError, msg=bad):
                dp.watched_names_count(bad)


if __name__ == "__main__":
    unittest.main()
