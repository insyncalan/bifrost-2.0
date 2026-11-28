"""P10 D8: the command-line SUCCESS path of tower/views_build.py and tower/views_check.py, run as the real scripts (docs/p10-views/d8-runbook.md).
LIMIT: a small ledger in a temp dir, not the tower ledger; the live run on the tower and a page reading the files are NOT CHECKED here."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
from tests.test_p10_views import make_ledger  # noqa: E402

BUILD = str(ENGINE / "tower" / "views_build.py")
CHECK = str(ENGINE / "tower" / "views_check.py")


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class P10D8Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "ledger.db")
        make_ledger(self.db, 6)
        self.out = os.path.join(self.tmp.name, "views")

    def run_script(self, script, *args):
        return subprocess.run([sys.executable, script, *args], capture_output=True, text=True, timeout=120, cwd=str(ENGINE))

    def build(self):
        return self.run_script(BUILD, "--db", self.db, "--out", self.out)

    def check(self):
        return self.run_script(CHECK, "--db", self.db, "--views", self.out)

    def rows(self):
        with open(os.path.join(self.out, "release.json")) as f:
            return sum(len(v) for v in json.load(f)["rels"].values())

    def test_build_exits_0_and_prints_the_exact_rows_written_line(self):
        p = self.build()
        n = self.rows()
        self.assertGreater(n, 0)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(p.stdout, "views_build: %d rows written to %s\n" % (n, self.out))

    def test_build_leaves_exactly_the_two_files(self):
        self.build()
        self.assertEqual(sorted(os.listdir(self.out)), ["panel.json", "release.json"])

    def test_check_exits_0_and_prints_no_fail(self):
        self.build()
        p = self.check()
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertNotIn("FAIL", p.stdout)
        self.assertEqual([l.split()[0] for l in p.stdout.splitlines()], ["release", "panel", "release_vs_ledger", "panel_vs_ledger"])
        self.assertEqual([l.split()[1] for l in p.stdout.splitlines()], ["OK"] * 4)

    def test_build_and_check_do_not_change_the_ledger(self):
        before = sha(self.db)
        self.build()
        self.assertEqual(sha(self.db), before)
        self.check()
        self.assertEqual(sha(self.db), before)

    def test_check_exits_1_when_a_row_of_release_json_is_edited(self):
        self.build()
        path = os.path.join(self.out, "release.json")
        with open(path) as f:
            doc = json.load(f)
        row = next(r for v in doc["rels"].values() for r in v)
        row["title"] = "tampered"
        with open(path, "w") as f:
            json.dump(doc, f)
        p = self.check()
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("FAIL", p.stdout)
        self.assertEqual([l.split()[1] for l in p.stdout.splitlines() if l.startswith("release_vs_ledger")], ["FAIL"])

    def test_check_exits_1_when_a_ticket_of_panel_json_is_edited(self):
        self.build()
        path = os.path.join(self.out, "panel.json")
        with open(path) as f:
            doc = json.load(f)
        next(iter(doc["tickets"].values()))["stage_name"] = "tampered"
        with open(path, "w") as f:
            json.dump(doc, f)
        p = self.check()
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertEqual([l.split()[1] for l in p.stdout.splitlines() if l.startswith("panel_vs_ledger")], ["FAIL"])
        self.assertEqual([l.split()[1] for l in p.stdout.splitlines() if l.startswith("release_vs_ledger")], ["OK"])

    def test_second_build_overwrites_cleanly(self):
        first = self.build()
        n = self.rows()
        second = self.build()
        self.assertEqual((second.returncode, second.stdout), (0, first.stdout))
        self.assertEqual(self.rows(), n)
        self.assertEqual(sorted(os.listdir(self.out)), ["panel.json", "release.json"])
        self.assertEqual(self.check().returncode, 0)


if __name__ == "__main__":
    unittest.main()
