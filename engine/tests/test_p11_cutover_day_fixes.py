"""P11 live steps S4, the review's MUST FIX list for engine/tools/cutover_day.py: each test reproduces one finding or kills one mutation survivor."""
import json
import os
import shutil
import sqlite3
import stat
import sys
import unittest
from pathlib import Path

from tests.test_p11_cutover_day import Base, tree


class Fake:
    """a python stand-in: a shell script the tool runs instead of the interpreter"""

    def script(self, name, body):
        p = self.root / name
        p.write_text("#!/bin/sh\n" + body + "\n")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
        return p


class B5Safety(Base, Fake):
    def counts(self, n=3):
        p = self.root / "list.json"
        p.write_text(json.dumps([{"n": i} for i in range(n)]))
        return p

    def test_a_ledger_that_lives_in_work_b5_is_refused_and_the_tree_is_whole(self):
        b5 = self.work / "b5"
        b5.mkdir(parents=True)
        for n in ("ledger.db", "ledger.db.backup.jsonl"):
            shutil.copy2(self.src / n, b5 / n)
        counts = self.counts()
        before = tree(self.root)
        code, out, err = self.run_tool("b5-check", b5 / "ledger.db", "--count-file", counts, "--work", self.work, "--run")
        self.assertEqual((code, tree(self.root)), (2, before), out + err)

    def test_an_existing_b5_folder_is_never_removed(self):
        (self.work / "b5").mkdir(parents=True)
        (self.work / "b5" / "mine.txt").write_text("not made by the script")
        counts = self.counts()
        before = tree(self.root)
        code, out, err = self.run_tool("b5-check", self.ledger, "--count-file", counts, "--work", self.work, "--run")
        self.assertEqual((code, tree(self.root)), (2, before), out + err)

    def test_a_backup_that_is_behind_the_ledger_is_fail_on_verify_backup(self):
        bk = self.src / "ledger.db.backup.jsonl"
        lines = bk.read_text().splitlines(True)
        bk.write_text("".join(lines[:-1]))                                                    # 2 lines against 3 events
        code, out, err = self.run_tool("b5-check", self.ledger, "--count-file", self.counts(), "--work", self.work, "--run")
        self.assertEqual(code, 1, out + err)
        self.assertTrue([l for l in out.splitlines() if l.startswith("FAIL") and "verify-backup" in l], out)
        self.assertFalse([l for l in out.splitlines() if l.startswith("OK") and "verify-backup" in l], out)

    def test_a_python_that_cannot_import_bifrost_is_not_checked_not_fail(self):
        fake = self.script("nomod", "echo 'No module named bifrost' >&2; exit 1")
        code, out, err = self.run_tool("b5-check", self.ledger, "--count-file", self.counts(), "--work", self.work, "--run", "--python", fake)
        self.assertEqual(code, 2, out + err)
        self.assertFalse([l for l in out.splitlines() if l.startswith("FAIL")], out)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("NOT CHECKED")]), 3, out)

    def test_a_traceback_with_exit_1_is_not_checked_not_fail(self):
        fake = self.script("trace", "echo 'Traceback (most recent call last):' >&2; echo boom >&2; exit 1")
        code, out, err = self.run_tool("b5-check", self.ledger, "--count-file", self.counts(), "--work", self.work, "--run", "--python", fake)
        self.assertEqual(code, 2, out + err)
        self.assertFalse([l for l in out.splitlines() if l.startswith("FAIL")], out)

    def test_exit_1_with_stdout_and_a_traceback_is_not_checked(self):
        fake = self.script("outtrace", "echo 'a line on stdout'; echo 'Traceback (most recent call last):' >&2; exit 1")
        code, out, err = self.run_tool("b5-check", self.ledger, "--count-file", self.counts(), "--work", self.work, "--run", "--python", fake)
        self.assertEqual(code, 2, out + err)
        self.assertFalse([l for l in out.splitlines() if l.startswith("FAIL")], out)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("NOT CHECKED")]), 3, out)

    def test_exit_1_with_stdout_and_no_module_named_is_not_checked(self):
        fake = self.script("outnomod", "echo 'a line on stdout'; echo 'No module named bifrost' >&2; exit 1")
        code, out, err = self.run_tool("b5-check", self.ledger, "--count-file", self.counts(), "--work", self.work, "--run", "--python", fake)
        self.assertEqual(code, 2, out + err)
        self.assertFalse([l for l in out.splitlines() if l.startswith("FAIL")], out)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("NOT CHECKED")]), 3, out)

    def test_b5_dangling_symlink_dest_is_refused_with_the_is_there_already_text(self):
        self.work.mkdir(parents=True, exist_ok=True)
        os.symlink(self.root / "no-such-target", self.work / "b5")                              # exists() is False for it, lexists() is True
        counts = self.counts()
        before = tree(self.root)
        code, out, err = self.run_tool("b5-check", self.ledger, "--count-file", counts, "--work", self.work, "--run")
        self.assertEqual((code, tree(self.root)), (2, before), out + err)
        self.assertIn("is there already", out + err)
        self.assertNotIn("FileExistsError", out + err)


class B3Safety(Base, Fake):
    def hold_wal(self):
        con = sqlite3.connect(str(self.ledger))
        self.addCleanup(con.close)
        self.assertEqual(con.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        con.execute("PRAGMA user_version=7")
        con.commit()
        self.assertTrue((self.src / "ledger.db-wal").exists())
        return con

    def test_a_wal_file_next_to_the_ledger_gives_a_manifest_or_no_kept_folder_never_a_crash(self):
        self.hold_wal()
        code, out, err = self.run_tool("b3-copy", self.ledger, "--work", self.work, "--run")
        kept = self.work / "kept"
        self.assertIn(code, (0, 2), out + err)
        self.assertNotIn("Traceback", out + err)
        if code == 0:
            man = json.loads((kept / "MANIFEST.json").read_text())
            self.assertEqual({f["name"] for f in man["files"]}, {"ledger.db", "ledger.db.backup.jsonl"})
            for f in man["files"]:
                self.assertTrue((kept / f["name"]).is_file())
        else:
            self.assertFalse(kept.exists())

    def test_a_failing_check_on_the_copy_removes_kept_and_a_fail_is_exit_1(self):
        fake = self.script("selffail", 'case "$*" in *selfcheck*) echo "ticket 1 differs"; exit 1;; esac\nexec %s "$@"' % sys.executable)
        code, out, err = self.run_tool("b3-copy", self.ledger, "--work", self.work, "--run", "--python", fake)
        self.assertEqual(code, 1, out + err)
        self.assertTrue([l for l in out.splitlines() if l.startswith("FAIL") and "selfcheck" in l], out)
        self.assertFalse((self.work / "kept").exists())

    def test_a_check_that_cannot_run_removes_kept_and_is_exit_2(self):
        code, out, err = self.run_tool("b3-copy", self.ledger, "--work", self.work, "--run", "--python", self.root / "no-python")
        self.assertEqual(code, 2, out + err)
        self.assertFalse((self.work / "kept").exists())

    def test_a_backup_that_is_behind_the_ledger_is_refused_by_the_check_on_the_copy(self):
        bk = self.src / "ledger.db.backup.jsonl"
        bk.write_text("".join(bk.read_text().splitlines(True)[:-1]))
        code, out, err = self.run_tool("b3-copy", self.ledger, "--work", self.work, "--run")
        self.assertEqual(code, 1, out + err)
        self.assertFalse((self.work / "kept").exists())

    def test_a_python_that_cannot_import_bifrost_is_not_checked_exit_2(self):
        fake = self.script("nomod", "echo 'No module named bifrost' >&2; exit 1")
        code, out, err = self.run_tool("b3-copy", self.ledger, "--work", self.work, "--run", "--python", fake)
        self.assertEqual(code, 2, out + err)
        self.assertFalse([l for l in out.splitlines() if l.startswith("FAIL")], out)
        self.assertFalse((self.work / "kept").exists())


class RollbackSafety(Base):
    def drill(self, target=None, *more):
        return self.run_tool("rollback-put-back", "--kept", self.work / "kept", "--target", target or self.work / "scratch" / "ledger.db", "--work", self.work,
                             "--run", *more)

    def scratch(self):
        kept = self.kept()
        s = self.work / "scratch"
        s.mkdir()
        for n in ("ledger.db", "ledger.db.backup.jsonl"):
            shutil.copy2(kept / n, s / n)
        return kept, s

    def test_a_symlinked_backup_pointing_outside_work_is_refused_and_the_outside_file_is_whole(self):
        kept, s = self.scratch()
        outside = self.root / "outside.txt"
        outside.write_text("precious")
        (s / "ledger.db.backup.jsonl").unlink()
        (s / "ledger.db.backup.jsonl").symlink_to(outside)
        before = tree(self.root)
        code, out, err = self.drill()
        self.assertEqual((code, tree(self.root)), (2, before), out + err)
        self.assertEqual(outside.read_text(), "precious")

    def test_a_symlinked_wal_pointing_outside_work_is_refused_and_the_outside_file_is_whole(self):
        kept, s = self.scratch()
        outside = self.root / "outside.wal"
        outside.write_text("precious")
        (s / "ledger.db-wal").symlink_to(outside)
        before = tree(self.root)
        code, out, err = self.drill()
        self.assertEqual((code, tree(self.root)), (2, before), out + err)
        self.assertTrue(outside.exists())

    def test_a_manifest_name_with_a_folder_part_is_refused(self):
        kept, s = self.scratch()
        mp = kept / "MANIFEST.json"
        man = json.loads(mp.read_text())
        for f in man["files"]:
            f["name"] = "../kept/" + f["name"]                                                # resolves to the same files by basename
        mp.write_text(json.dumps(man))
        before = tree(s)
        code, out, err = self.drill()
        self.assertEqual((code, tree(s)), (2, before), out + err)

    def test_a_target_that_is_the_named_live_ledger_is_refused(self):
        kept, s = self.scratch()
        before = tree(self.root)
        code, out, err = self.drill(s / "ledger.db", "--ledger", s / "ledger.db")
        self.assertEqual((code, tree(self.root)), (2, before), out + err)

    def test_a_target_in_the_folder_of_the_named_live_ledger_is_refused(self):
        kept, s = self.scratch()
        before = tree(self.root)
        code, out, err = self.drill(s / "other.db", "--ledger", s / "ledger.db")
        self.assertEqual((code, tree(self.root)), (2, before), out + err)

    # the four mutation survivors of the first review
    def test_a_target_inside_the_kept_folder_is_refused(self):
        kept, s = self.scratch()
        before = tree(self.root)
        code, out, err = self.drill(kept / "other.db")
        self.assertEqual((code, tree(self.root)), (2, before), out + err)

    def test_a_checksum_that_differs_from_the_manifest_is_fail(self):
        kept, s = self.scratch()
        mp = kept / "MANIFEST.json"
        man = json.loads(mp.read_text())
        man["checksum"] = "0" * 64
        mp.write_text(json.dumps(man))
        code, out, err = self.drill()
        self.assertEqual(code, 1, out + err)
        self.assertTrue([l for l in out.splitlines() if l.startswith("FAIL") and "checksum" in l], out)

    def test_a_manifest_that_names_only_one_of_the_two_files_is_refused(self):
        kept, s = self.scratch()
        mp = kept / "MANIFEST.json"
        man = json.loads(mp.read_text())
        man["files"] = [f for f in man["files"] if not f["name"].endswith(".backup.jsonl")]
        mp.write_text(json.dumps(man))
        before = tree(s)
        code, out, err = self.drill()
        self.assertEqual((code, tree(s)), (2, before), out + err)


if __name__ == "__main__":
    unittest.main()
