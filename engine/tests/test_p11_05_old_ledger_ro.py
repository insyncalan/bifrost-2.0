"""P11-05 (draft, tests first): the old NATS ledger is read-only for the cutover path. In this repo the old ledger reaches the engine as the file the old side
writes (`ledger.py list --json` rows) and is read by three real entry points: `bifrost.cutover.main` (the Active Sprint list), `bifrost.seed.main` (the rows
file) and `bifrost.hourly.read_keeper_rows` (the hourly Keeper rows). No engine code opens that file as a sqlite database, so mode=ro / immutable=1 has no
meaning for it; what is pinned instead is the thing the plan row asks for: the command writes nothing to the old file or beside it.
Per entry point: (i) sha256, size and mtime_ns of every file in the old file's folder (so a created -wal/-shm shows as a new name) are the same before and
after; (ii) every open() of the old path is mode 'r' and no sqlite3.connect is made on it; (iii) the command works when the old file's folder is 0o555.
c4-check (os.access only, never opens the file) is pinned in tests.test_p11_c1_c4_checks; b3/b5/rollback/verify-backup work on the NEW ledger and are pinned in
tests.test_p11_cutover_day, tests.test_p11_rollback and tests.test_p11_a4_ledger_checks. Fixtures are local temp files; no network."""
import builtins
import hashlib
import io
import json
import os
import sqlite3
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
OLD_ROWS = [{"row": 1701, "title": "Help panel", "stage": 5, "release": "1.3", "verdict": "APPROVE", "pr": 2400, "ts": T0 - 100},
            {"row": 1702, "title": "Peek chips", "stage": 2, "release": "1.3", "ts": T0 - 90}]


def folder(path):
    """{name: (sha256, size, mtime_ns)} of everything in the folder: a new -wal/-shm or any changed byte shows."""
    out = {}
    for p in sorted(Path(path).iterdir()):
        st = p.stat()
        out[p.name] = (hashlib.sha256(p.read_bytes()).hexdigest(), st.st_size, st.st_mtime_ns)
    return out


class OldLedgerReadOnly(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory(prefix="p11-05-")
        self.addCleanup(self.root.cleanup)
        self.old_dir = os.path.join(self.root.name, "old")
        self.new_dir = os.path.join(self.root.name, "new")
        os.mkdir(self.old_dir)
        os.mkdir(self.new_dir)
        self.old = os.path.join(self.old_dir, "ledger-rows.json")
        Path(self.old).write_text(json.dumps(OLD_ROWS), encoding="utf-8")
        os.utime(self.old, (T0, T0))
        self.new = os.path.join(self.new_dir, "ledger.db")
        self.before = folder(self.old_dir)

    def run_spied(self, fn):
        """-> (result, the modes the old path was opened with, the sqlite3.connect targets naming the old path)"""
        opened, connected = [], []
        real_open, real_connect = builtins.open, sqlite3.connect

        def spy_open(file, mode="r", *a, **k):
            if isinstance(file, (str, os.PathLike)) and os.path.abspath(os.fspath(file)) == os.path.abspath(self.old):
                opened.append(mode)
            return real_open(file, mode, *a, **k)

        def spy_connect(target, *a, **k):
            if self.old in str(target):
                connected.append(str(target))
            return real_connect(target, *a, **k)

        with mock.patch("builtins.open", spy_open), mock.patch("sqlite3.connect", spy_connect):
            res = fn()
        return res, opened, connected

    def cutover(self, *extra):
        from bifrost import cutover
        out = io.StringIO()
        return cutover.main([self.new, self.old, "--now", str(T0)] + list(extra), out=out), out.getvalue()

    def seed(self, *extra):
        from bifrost import seed
        lines = []
        return seed.main([self.old, "--ledger", self.new] + list(extra), out=lines.append, now=lambda: T0), lines

    def keeper(self):
        from bifrost import hourly
        return hourly.read_keeper_rows(self.old, T0)

    def assert_old_untouched(self):
        self.assertEqual(sorted(os.listdir(self.old_dir)), ["ledger-rows.json"])       # no -wal, -shm or any other file made beside it
        self.assertEqual(folder(self.old_dir), self.before)

    # cutover

    def test_cutover_dry_leaves_the_old_file_and_its_folder_byte_and_mtime_identical(self):
        code, text = self.cutover()
        self.assertEqual((code, text.splitlines()[-1]), (0, "dry run: 2 rows, 0 refused, nothing written"))
        self.assert_old_untouched()

    def test_cutover_apply_leaves_the_old_file_and_its_folder_byte_and_mtime_identical(self):
        code, text = self.cutover("--apply")
        self.assertEqual(code, 0)
        self.assertEqual(text.splitlines()[-1], "2 rows in the list, 2 in the ledger (2 created, 0 there before); rebuild equals live: yes")
        self.assert_old_untouched()

    def test_cutover_opens_the_old_file_only_with_mode_r_and_never_as_sqlite(self):
        (code, _), opened, connected = self.run_spied(lambda: self.cutover("--apply"))
        self.assertEqual((code, opened, connected), (0, ["r"], []))

    def test_cutover_works_when_the_old_files_folder_is_read_only(self):
        os.chmod(self.old_dir, 0o555)
        self.addCleanup(os.chmod, self.old_dir, 0o755)
        self.assertEqual(stat.S_IMODE(os.stat(self.old_dir).st_mode), 0o555)
        code, text = self.cutover("--apply")
        self.assertEqual((code, text.splitlines()[-1]), (0, "2 rows in the list, 2 in the ledger (2 created, 0 there before); rebuild equals live: yes"))
        self.assert_old_untouched()

    # seed (rows file of the old ledger)

    def test_seed_dry_and_apply_leave_the_old_file_and_its_folder_byte_and_mtime_identical(self):
        code, lines = self.seed()
        self.assertEqual((code, lines[0]), (0, "DRY RUN 2 rows read: 2 would be written, 0 already there, 0 skipped"))
        self.assert_old_untouched()
        code, lines = self.seed("--apply")
        self.assertEqual((code, lines[0]), (0, "SEEDED 2 rows read: 2 written, 0 already there, 0 skipped"))
        self.assert_old_untouched()

    def test_seed_opens_the_old_file_only_with_mode_r_and_never_as_sqlite(self):
        (code, _), opened, connected = self.run_spied(lambda: self.seed("--apply"))
        self.assertEqual((code, opened, connected), (0, ["r"], []))

    def test_seed_works_when_the_old_files_folder_is_read_only(self):
        os.chmod(self.old_dir, 0o555)
        self.addCleanup(os.chmod, self.old_dir, 0o755)
        code, lines = self.seed("--apply")
        self.assertEqual((code, lines[0]), (0, "SEEDED 2 rows read: 2 written, 0 already there, 0 skipped"))
        self.assert_old_untouched()

    # hourly Keeper rows reader

    def test_keeper_rows_reader_leaves_the_old_file_and_its_folder_byte_and_mtime_identical(self):
        self.assertEqual(self.keeper(), {"1701": "4", "1702": "2"})
        self.assert_old_untouched()

    def test_keeper_rows_reader_opens_the_old_file_only_with_mode_r_and_never_as_sqlite(self):
        got, opened, connected = self.run_spied(self.keeper)
        self.assertEqual((got, opened, connected), ({"1701": "4", "1702": "2"}, ["r"], []))

    def test_keeper_rows_reader_works_when_the_old_files_folder_is_read_only(self):
        os.chmod(self.old_dir, 0o555)
        self.addCleanup(os.chmod, self.old_dir, 0o755)
        self.assertEqual(self.keeper(), {"1701": "4", "1702": "2"})
        self.assert_old_untouched()


if __name__ == "__main__":
    unittest.main()
