"""P8 B6 shape follow-up: tower/ledger_export.py must write the SAME key set as the live old ledger.json, which is the output of `~/wo/ledger.py list --json`
(ledger.py line 175): top level at (int, epoch seconds of the listing), names (the 8 stage names, NAMES[stage-1]), stage0_name ("Ticket review"), rows; each row exactly
row, stage, release, owner, hold, pr, title, src, ts. The live shape was read from the 717-row file of 27-11 (top level at, names, stage0_name, rows; every row the 9 keys).
The live shape has NO per-row gate0 and NO per-row gh: they live on the stored ledger row (ledger_guard.py:232 gate0, facts_build.py:28 gh_state) and `list --json` does not print them,
and the new ledger holds no source for them, so they are NOT written (a test below pins that). The ledger is built by the real bifrost.seed. Temp files only; no network.
Run: cd engine && python3 -m unittest tests.test_p8_ledger_export_shape"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
EXPORT = ENGINE / "tower" / "ledger_export.py"
NOW = 1795772000
LIVE_TOP = ["at", "names", "rows", "stage0_name"]
LIVE_ROW = ["gate0", "gh", "hold", "owner", "pr", "release", "row", "src", "stage", "title", "ts"]   # 11 keys, Jarvis 27-11 18:15, ledger.py:169
LIVE_NAMES = ["Not started", "Building", "PR open", "In reads", "Reads passed", "Merge ready", "Merged", "Released"]


def old_row(n, stage, release="1.4.0", title=None):
    return {"row": n, "stage": stage, "release": release, "owner": "", "hold": "", "pr": None, "title": title or "title %d" % n, "src": "x", "ts": NOW - 5000}


class Shape(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(prefix="p8s-")
        self.addCleanup(self.d.cleanup)
        self.db, self.out = os.path.join(self.d.name, "ledger.db"), os.path.join(self.d.name, "out.json")

    def seed(self, rows):
        src = os.path.join(self.d.name, "old.json")
        with open(src, "w", encoding="utf8") as f:
            json.dump({"rows": rows}, f)
        p = subprocess.run([sys.executable, "-m", "bifrost.seed", src, "--ledger", self.db, "--apply"], capture_output=True, text=True, cwd=str(ENGINE))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def export(self, *extra):
        return subprocess.run([sys.executable, str(EXPORT), "--db", self.db, "--out", self.out, *extra], capture_output=True, text=True, cwd=str(ENGINE))

    def doc(self):
        with open(self.out, encoding="utf8") as f:
            return json.load(f)

    def test_s1_seeded_through_the_real_seed_the_key_sets_equal_the_live_shape(self):
        self.seed([old_row(n, st) for n, st in ((10, 0), (11, 1), (12, 2), (13, 3), (16, 6), (17, 7), (18, 8))])
        p = self.export()
        self.assertEqual(p.returncode, 0, p.stderr)
        doc = self.doc()
        self.assertEqual(sorted(doc), LIVE_TOP)
        self.assertEqual(len(doc["rows"]), 7)
        for r in doc["rows"]:
            self.assertEqual(sorted(r), LIVE_ROW)

    def test_s2_at_is_the_export_time_as_an_int_epoch(self):
        self.seed([old_row(1, 2)])
        self.assertEqual(self.export("--now", str(NOW)).returncode, 0)
        self.assertEqual(self.doc()["at"], NOW)
        t0 = int(time.time())
        self.assertEqual(self.export().returncode, 0)
        at = self.doc()["at"]
        self.assertIs(type(at), int)
        self.assertTrue(t0 <= at <= int(time.time()) + 1, at)

    def test_s3_names_are_the_eight_old_stage_names_in_order(self):
        self.seed([old_row(1, 2)])
        self.assertEqual(self.export().returncode, 0)
        self.assertEqual(self.doc()["names"], LIVE_NAMES)

    def test_s4_stage0_name_is_ticket_review(self):
        self.seed([old_row(1, 2)])
        self.assertEqual(self.export().returncode, 0)
        self.assertEqual(self.doc()["stage0_name"], "Ticket review")

    def test_s5_names_index_by_the_exported_stage_like_the_old_readers_do(self):
        self.seed([old_row(13, 3), old_row(17, 7)])
        self.assertEqual(self.export().returncode, 0)
        doc = self.doc()
        self.assertEqual([doc["names"][r["stage"] - 1] for r in doc["rows"]], ["PR open", "Merged"])

    def test_s6_gate0_and_gh_are_in_every_row_as_not_read_nulls_the_new_ledger_holds_no_github_state(self):
        """live: gate0 = the row's gate0 field, gh = {issue_state, pr_state, tag} from the row's gh_state (ledger.py:169). The new ledger holds neither: the keys are written with null values (never a guessed 'open'/'merged')."""
        self.seed([old_row(1, 2), old_row(2, 8)])
        self.assertEqual(self.export().returncode, 0)
        rows = self.doc()["rows"]
        self.assertEqual(len(rows), 2)
        for r in rows:
            self.assertIsNone(r["gate0"])
            self.assertEqual(r["gh"], {"issue_state": None, "pr_state": None, "tag": None})
            self.assertEqual(list(r["gh"]), ["issue_state", "pr_state", "tag"])

    def test_s7_a_bad_now_is_exit_2_and_writes_nothing(self):
        self.seed([old_row(1, 2)])
        for bad in ("abc", "0", "-5", "1.5"):
            p = self.export("--now", bad)
            self.assertEqual(p.returncode, 2, (bad, p.stdout, p.stderr))
            self.assertIn("NOT CHECKED:", p.stdout)
            self.assertFalse(os.path.exists(self.out))

    def test_s7b_a_far_future_or_huge_now_is_refused_and_an_existing_out_file_is_kept(self):
        self.seed([old_row(1, 2)])
        with open(self.out, "w") as f:
            f.write("KEEP")
        for bad in ("99999999999999999999999", "9" * 5000, "4102444800"):
            p = self.export("--now", bad)
            self.assertEqual(p.returncode, 2, (bad[:20], p.stdout[:80], p.stderr[-200:]))
            self.assertIn("NOT CHECKED:", p.stdout)
            with open(self.out) as f:
                self.assertEqual(f.read(), "KEEP")

    def test_s8_a_row_the_seed_skips_is_not_exported_a_known_gap_of_the_row_count(self):
        """the seed does not take an old row outside work (stage 0, 1, 7, 8) whose release is the word none: such a row is not in the new ledger, so the export has fewer rows than the old file."""
        self.seed([old_row(1, 0, "none"), old_row(2, 1, "none"), old_row(3, 2, "none"), old_row(4, 2, "1.4.0")])
        self.assertEqual(self.export().returncode, 0)
        self.assertEqual([r["row"] for r in self.doc()["rows"]], [3, 4])

    def test_s9_same_ledger_and_same_now_give_byte_identical_files_and_the_mode_is_0644(self):
        self.seed([old_row(1, 2), old_row(2, 3)])
        second = os.path.join(self.d.name, "second.json")
        self.assertEqual(self.export("--now", str(NOW)).returncode, 0)
        first = Path(self.out).read_bytes()
        self.assertEqual(os.stat(self.out).st_mode & 0o777, 0o644)
        self.out = second
        self.assertEqual(self.export("--now", str(NOW)).returncode, 0)
        self.assertEqual(Path(second).read_bytes(), first)


if __name__ == "__main__":
    unittest.main()
