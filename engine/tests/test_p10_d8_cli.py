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

    def test_build_without_db_or_out_prints_usage_and_exits_2(self):
        p = self.run_script(BUILD, "--db", self.db)
        self.assertEqual(p.returncode, 2)
        self.assertTrue(p.stdout.startswith("usage: views_build.py"), p.stdout)
        self.assertFalse(os.path.exists(self.out))

    def test_build_on_an_unreadable_ledger_prints_not_checked_and_exits_2(self):
        missing = os.path.join(self.tmp.name, "no_such_dir", "x.db")
        p = self.run_script(BUILD, "--db", missing, "--out", self.out)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertTrue(p.stdout.startswith("NOT CHECKED: ledger unreadable"), p.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.out, "release.json")))

    def test_check_exits_1_and_prints_fail_older_than_600_s_for_a_stale_view(self):
        self.build()
        path = os.path.join(self.out, "release.json")
        with open(path) as f:
            doc = json.load(f)
        doc["at"] = doc["at"] - 3600
        with open(path, "w") as f:
            json.dump(doc, f)
        p = self.check()
        self.assertEqual(p.returncode, 1, p.stdout)
        first = p.stdout.splitlines()[0]
        self.assertEqual(first.split()[:2], ["release", "FAIL"], p.stdout)
        self.assertIn("older than 600 s", first)
        self.assertEqual(p.stdout.splitlines()[1].split()[:2], ["panel", "OK"])

    def side(self, *extra):
        self.build()
        old = os.path.join(self.tmp.name, "old_release.json")
        with open(os.path.join(self.out, "release.json")) as f:
            doc = f.read()
        with open(old, "w") as f:
            f.write(doc)
        return self.run_script(BUILD, "--db", self.db, "--out", self.out, "--side-by-side", old, *extra)

    def test_build_required_option_lands_in_panel_json(self):
        p = self.run_script(BUILD, "--db", self.db, "--out", self.out, "--required", "nocards,Tests passed")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with open(os.path.join(self.out, "panel.json")) as f:
            self.assertEqual(json.load(f)["required"], ["nocards", "Tests passed"])

    def test_build_without_required_leaves_panel_required_empty(self):
        self.build()
        with open(os.path.join(self.out, "panel.json")) as f:
            self.assertEqual(json.load(f)["required"], [])

    def test_build_side_by_side_prints_one_same_line_per_row_and_the_by_design_header(self):
        p = self.side()
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        lines = p.stdout.splitlines()
        self.assertEqual(lines[0], "views_build: %d rows written to %s" % (self.rows(), self.out))
        rows = [l for l in lines[1:] if l.split()[1:2] == ["same"]]
        self.assertGreater(len(rows), 0)
        self.assertEqual([l.split()[0] for l in rows], sorted((l.split()[0] for l in rows), key=int))
        self.assertTrue(lines[-1].endswith(":"), p.stdout)
        self.assertEqual(len(lines), 1 + len(rows) + 1)

    def test_build_without_side_by_side_prints_only_the_rows_written_line(self):
        p = self.build()
        self.assertEqual(len(p.stdout.splitlines()), 1)

    def test_build_side_by_side_default_rows_prints_all_six_ledger_tickets(self):
        p = self.side()
        self.assertEqual(len([l for l in p.stdout.splitlines() if " same" in l]), 6, p.stdout)

    def test_build_side_by_side_rows_option_limits_the_lines(self):
        p = self.side("--rows", "2")
        self.assertEqual(len([l for l in p.stdout.splitlines() if " same" in l]), 2, p.stdout)

    def test_check_without_db_or_views_prints_usage_and_exits_1(self):
        p = self.run_script(CHECK, "--db", self.db)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertEqual(p.stdout, "usage: views_check.py --db LEDGER.db --views DIR\n")

    def test_check_exits_1_and_prints_fail_missing_for_an_absent_view_file(self):
        self.build()
        os.remove(os.path.join(self.out, "panel.json"))
        p = self.check()
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        line = next(l for l in p.stdout.splitlines() if l.startswith("panel "))
        self.assertEqual(line.split()[:2], ["panel", "FAIL"])
        self.assertIn("missing or unreadable", line)
        self.assertEqual(p.stdout.splitlines()[0].split()[:2], ["release", "OK"])

    def test_check_against_an_empty_ledger_prints_not_checked_and_exits_1(self):
        self.build()
        empty = os.path.join(self.tmp.name, "empty.db")
        make_ledger(empty, 0)
        p = self.run_script(CHECK, "--db", empty, "--views", self.out)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        line = next(l for l in p.stdout.splitlines() if l.startswith("ledger_tickets"))
        self.assertEqual(line.split()[1], "NOT_CHECKED")
        self.assertIn("the ledger holds no ticket", line)


    def side_with_old(self, edit):
        """build, write release.json to an old file after `edit(doc)`, then run side-by-side against it."""
        self.build()
        with open(os.path.join(self.out, "release.json")) as f:
            doc = json.load(f)
        edit(doc)
        old = os.path.join(self.tmp.name, "old_edited.json")
        with open(old, "w") as f:
            json.dump(doc, f)
        return self.run_script(BUILD, "--db", self.db, "--out", self.out, "--side-by-side", old)

    def test_build_side_by_side_without_rows_prints_exactly_20_rows_and_not_the_21st_ticket(self):
        db = os.path.join(self.tmp.name, "big.db")
        make_ledger(db, 24)
        out = os.path.join(self.tmp.name, "bigviews")
        self.assertEqual(self.run_script(BUILD, "--db", db, "--out", out).returncode, 0)
        old = os.path.join(self.tmp.name, "big_old.json")
        with open(os.path.join(out, "release.json")) as f:
            doc = f.read()
        with open(old, "w") as f:
            f.write(doc)
        p = self.run_script(BUILD, "--db", db, "--out", out, "--side-by-side", old)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        lines = p.stdout.splitlines()
        self.assertEqual(lines[0], "views_build: 24 rows written to %s" % out)
        self.assertEqual(lines[1:21], ["%-8d %-5s %s" % (3000 + i, "same", "") for i in range(20)])
        self.assertTrue(lines[21].endswith(":"), p.stdout)
        self.assertEqual(len(lines), 22, p.stdout)
        self.assertFalse([l for l in lines if l.startswith("3020")], "the 21st ticket 3020 must not be printed: " + p.stdout)

    def test_build_side_by_side_prints_diff_for_a_changed_row_and_same_for_a_control_row(self):
        def edit(doc):
            for v in doc["rels"].values():
                for r in v:
                    if r["id"] == 3001:
                        r["title"] = "Changed title"
        p = self.side_with_old(edit)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        lines = p.stdout.splitlines()
        self.assertIn("3001     DIFF  title", lines)
        self.assertIn("3000     same  ", lines)
        self.assertNotIn("3001     same  ", lines)

    def test_build_side_by_side_lists_a_ticket_missing_from_the_new_view_as_diff_in_id(self):
        def edit(doc):
            line = next(iter(doc["rels"]))
            ghost = dict(doc["rels"][line][0])
            ghost["id"] = 9999
            doc["rels"][line].append(ghost)
        p = self.side_with_old(edit)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        lines = p.stdout.splitlines()
        self.assertEqual(lines[0], "views_build: %d rows written to %s" % (self.rows(), self.out))
        self.assertEqual(lines[1:8], ["%-8d %-5s %s" % (3000 + i, "same", "") for i in range(6)] + ["9999     DIFF  id"])
        self.assertTrue(lines[8].endswith(":"), p.stdout)
        self.assertEqual(len(lines), 9, p.stdout)


if __name__ == "__main__":
    unittest.main()
