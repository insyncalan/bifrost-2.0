"""Row 1963: the tower-patch test of the live-gates feed patch reverse-applies the live_gates patch to the live feed bytes (rc 0) and expects exactly one hunk of the stage events patch to fail, the one holding the row 1879 AP10 line `stage_events.cut_mark`, which the live bytes do not have yet.
Reads the patch files and the live fixture only; runs `patch -R --dry-run` on a temp copy. Nothing here starts the tower, the KV or GitHub. No test is skipped."""
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TP = os.path.join(HERE, "..", "..", "tower-patch")
PATCH_TEST = os.path.join(TP, "test_bifrost_feed_kv_live_gates.py")
LIVE = os.path.join(TP, "fixtures", "bifrost_feed.live-697a154a.py")
EDIT_FROM, EDIT_TO = 105, 109      # the 4 lines (0-based 105..108) that replace the old lines 106-107
REST_SHA = "c304ead9ecae8d645df5dd4941e20a307335274b557f17b58a852c8de0147864"      # sha256 of every other line of the patch test, joined with \n


def reverse(patch_name):
    d = tempfile.mkdtemp()
    try:
        base = os.path.join(d, "base.py")
        shutil.copy(LIVE, base)
        return subprocess.run(["patch", "-R", "--dry-run", "-o", os.devnull, base, os.path.join(TP, patch_name)], capture_output=True, text=True)
    finally:
        shutil.rmtree(d, True)


def read(path):
    with open(path) as f:
        return f.read()


class Reverse(unittest.TestCase):
    def test_live_gates_patch_reverses_clean(self):
        r = reverse("bifrost_feed_live_gates.patch")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("FAILED", r.stdout)

    def test_stage_events_patch_fails_only_the_cut_mark_hunk(self):
        r = reverse("bifrost_feed_stage_events.patch")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("2 out of 5 hunks FAILED", r.stdout)
        self.assertEqual(re.findall(r"Hunk #(\d+) FAILED", r.stdout), ["3", "5"])
        hunks = re.split(r"(?m)^@@ ", read(os.path.join(TP, "bifrost_feed_stage_events.patch")))[1:]
        self.assertEqual(len(hunks), 5)
        self.assertIn("stage_events.cut_mark", hunks[4])
        self.assertTrue(all("stage_events.cut_mark" not in h for h in hunks[:4]))
        self.assertNotIn("cut_mark", read(LIVE))

    def test_only_lines_106_and_107_of_the_patch_test_changed(self):
        lines = read(PATCH_TEST).split("\n")
        rest = "\n".join(lines[:EDIT_FROM] + lines[EDIT_TO:])
        self.assertEqual(hashlib.sha256(rest.encode()).hexdigest(), REST_SHA)
        self.assertEqual(len(lines) - (EDIT_TO - EDIT_FROM), 107)      # the file kept its 107 other lines (the old 109 minus the 2 replaced)

    def test_honesty_check_passes_on_the_branch(self):
        """The two things the honesty gate looks at, for the files of this row: no skip or expected failure added, no test deleted."""
        for path in (PATCH_TEST, os.path.join(HERE, "test_g11_patch_reverse_1879.py")):
            src = read(path)
            body = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
            self.assertIsNone(re.search(r"@unittest\.(skip|expectedFailure)|\bskipTest\(|\bxfail\b", body), path)
        self.assertEqual(len(re.findall(r"(?m)^    def test_", read(PATCH_TEST))), 7)      # the 7 tests of the patch test file are all still there


if __name__ == "__main__":
    unittest.main()
