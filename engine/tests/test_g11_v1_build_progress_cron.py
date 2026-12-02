"""G11 V1 gap: tools/build_progress_tick.py, the caller of engine/bifrost/build_progress.py, and docs/build-progress-install.md.
The ledger reader is an injected fake KV and the results come from a temp file: no live KV, no GitHub, no Dum-E, no crontab, no real clock. No test is skipped."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_progress_tick  # noqa: E402

DOC = os.path.join(ROOT, "docs", "build-progress-install.md")
NAMED = ["tests/t.py::A", "tests/t.py::B", "tests/t.py::C"]
ROWS = {"10": {"stage": 2}, "20": {"stage": 2}, "30": {"stage": 1}, "40": {"stage": 2}}      # 3 at stage 2, 1 not


def read_text(path):
    with open(path) as f:
        return f.read()


def entry(passing, hour=2, history=(1,)):
    return {"named": NAMED, "results": {t: "pass" for t in NAMED[:passing]}, "hour": hour, "history": list(history)}


class Caller(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.lines = []

    def results(self, obj):
        p = os.path.join(self.dir, "results.json")
        with open(p, "w") as f:
            json.dump(obj, f)
        return p

    def run_main(self, argv, rows=ROWS):
        return build_progress_tick.main(argv, reader=lambda: (rows, []), out=self.lines.append)

    def test_one_line_per_stage_2_ticket(self):
        p = self.results({"10": entry(2), "20": entry(1), "40": entry(3), "30": entry(3)})
        rc = self.run_main(["--results", p])
        ticket_lines = [l for l in self.lines if re.match(r"ticket \d+ ", l)]
        self.assertEqual([l.split()[1] for l in ticket_lines], ["10", "20", "40"])
        self.assertIn("movement", ticket_lines[0])
        self.assertNotIn("no movement", ticket_lines[0])
        self.assertIn("no movement", ticket_lines[1])
        self.assertEqual(rc, 0)

    def test_an_unread_result_map_is_not_checked_not_no_movement(self):
        for argv in (["--results", os.path.join(self.dir, "missing.json")], ["--results", self.results({"10": entry(2)})]):
            self.lines.clear()
            rc = self.run_main(argv)
            self.assertEqual(rc, 2)
            self.assertFalse([l for l in self.lines if "no movement" in l], self.lines)
            self.assertTrue([l for l in self.lines if l.startswith("ticket 20 ") and "NOT CHECKED" in l], self.lines)

    def test_dry_default_and_apply_refused_without_a_writer(self):
        p = self.results({"10": entry(2), "20": entry(1), "40": entry(3)})
        before = sorted(os.listdir(self.dir)), read_text(p)
        rc = self.run_main(["--results", p, "--apply"])
        self.assertEqual(rc, 2)
        self.assertTrue([l for l in self.lines if l.startswith("REFUSED")], self.lines)
        self.assertEqual((sorted(os.listdir(self.dir)), read_text(p)), before)
        self.assertEqual(build_progress_tick.WRITER, None)
        self.lines.clear()
        self.assertEqual(self.run_main(["--results", p]), 0)
        self.assertFalse([l for l in self.lines if l.startswith("REFUSED")])

    def test_honesty_check_passes_on_the_branch(self):
        """The real gate: tools/honesty_check.py against the base (origin/main, else main, else the parent commit): no test deleted, no skip or expected failure added."""
        def ok(ref):
            return subprocess.run(["git", "rev-parse", "--verify", "-q", ref + "^{commit}"], cwd=ROOT, capture_output=True).returncode == 0
        base = next((r for r in ("origin/main", "main", "HEAD^") if ok(r)), None)
        if base is None:      # a one-commit checkout: nothing to compare with, so read this file's own text
            self.assertNotRegex(read_text(os.path.join(HERE, "test_g11_v1_build_progress_cron.py")), r"@unittest\.(skip|expectedFailure)|\.skipTest\(")
            return
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "honesty_check.py"), "--base", base, "--head", "HEAD", "--repo", ROOT], capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


class Doc(unittest.TestCase):
    def test_the_install_doc_has_one_cron_line_every_5_minutes(self):
        text = read_text(DOC)
        cron = [l.strip() for l in text.splitlines() if re.match(r"\s*[\d*/,-]+\s+\*\s+\*\s+\*\s+\*\s", l)]
        self.assertEqual(len(cron), 1, cron)
        self.assertTrue(cron[0].startswith("*/5 * * * * "), cron[0])
        self.assertIn("flock -n", cron[0])
        self.assertIn("timeout -k", cron[0])
        self.assertIn("build_progress_tick.py", cron[0])
        self.assertNotIn("--apply", cron[0])


if __name__ == "__main__":
    unittest.main()
