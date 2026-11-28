"""P11 cutover, the behaviour the module defines (plan P11-03, P11-06, P11-07; docs/implementation-plan.md): exit codes of the command for a sqlite error and for a
missing or read-only ledger, a dry run that touches nothing, and an unwritable ledger path on a dry run. Tests only; what test_p11_cutover.py already pins is not repeated."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
ROWS = [{"row": 1701, "title": "Help panel"}, {"row": 1702, "title": "Peek chips"}, {"row": 1703, "title": "Menu icons"}]


class CutoverDefined(unittest.TestCase):
    def setUp(self):
        from bifrost import cutover, dume
        self.cutover, self.dume = cutover, dume
        self.dir = tempfile.TemporaryDirectory(prefix="p11d-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.list = os.path.join(self.dir.name, "active-sprint.json")
        Path(self.list).write_text(json.dumps(ROWS), encoding="utf-8")

    def main(self, *args):
        out = io.StringIO()
        return self.cutover.main([self.path, self.list, *args], out=out), out.getvalue()

    def snapshot(self, root):
        """Every file under root: (relative name, size, mtime in ns, bytes)."""
        got = []
        for dirpath, _, names in os.walk(root):
            for n in sorted(names):
                p = os.path.join(dirpath, n)
                st = os.stat(p)
                got.append((os.path.relpath(p, root), st.st_size, st.st_mtime_ns, Path(p).read_bytes()))
        return sorted(got)

    def test_a_sqlite_error_exits_2(self):
        Path(self.path).write_bytes(b"this is not a database, " * 200)
        code, text = self.main("--apply", "--now", str(T0))
        self.assertEqual(code, 2, text)
        self.assertIn("cutover cannot be run", text)
        code, text = self.main()
        self.assertEqual(code, 2, text)

    def test_a_dry_run_leaves_an_existing_ledger_backup_and_list_as_they_were(self):
        self.assertEqual(self.main("--apply", "--now", str(T0))[0], 0)
        gw = self.dume.Gateway(self.path, now=lambda: T0)
        try:
            checksum = gw.checksum()
        finally:
            gw.close()
        for name in os.listdir(self.dir.name):
            os.utime(os.path.join(self.dir.name, name), ns=(1_600_000_000_000_000_000, 1_600_000_000_000_000_000))
        before = [f for f in self.snapshot(self.dir.name) if not f[0].endswith(("-wal", "-shm"))]
        self.assertEqual(sorted(f[0] for f in before), ["active-sprint.json", "ledger.db", "ledger.db.backup.jsonl"])
        code, text = self.main("--now", str(T0 + 60))
        self.assertEqual(code, 0, text)
        self.assertIn("dry run: 3 rows", text)
        self.assertEqual([f for f in self.snapshot(self.dir.name) if not f[0].endswith(("-wal", "-shm"))], before)
        gw = self.dume.Gateway(self.path, now=lambda: T0)
        try:
            self.assertEqual(gw.checksum(), checksum)
        finally:
            gw.close()

    def test_a_dry_run_with_no_ledger_makes_no_ledger_backup_wal_or_shm(self):
        before = self.snapshot(self.dir.name)
        code, text = self.main()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.snapshot(self.dir.name), before)
        self.assertEqual(sorted(os.listdir(self.dir.name)), ["active-sprint.json"])

    def test_apply_to_a_directory_that_is_not_there_exits_2(self):
        self.path = os.path.join(self.dir.name, "no", "such", "ledger.db")
        code, text = self.main("--apply", "--now", str(T0))
        self.assertEqual(code, 2, text)
        self.assertIn("cutover cannot be run", text)
        self.assertFalse(os.path.exists(os.path.dirname(self.path)))

    def test_apply_to_a_read_only_ledger_exits_2_and_changes_nothing(self):
        self.assertEqual(self.main("--apply", "--now", str(T0))[0], 0)
        os.chmod(self.path, 0o444)
        self.addCleanup(os.chmod, self.path, 0o644)
        if os.access(self.path, os.W_OK):
            self.skipTest("the file stays writable for this user (root)")
        before = Path(self.path).read_bytes()
        Path(self.list).write_text(json.dumps(ROWS + [{"row": 1704, "title": "new"}]), encoding="utf-8")
        code, text = self.main("--apply", "--now", str(T0 + 60))
        self.assertEqual(code, 2, text)
        self.assertEqual(Path(self.path).read_bytes(), before)

    def test_a_dry_run_to_a_path_that_cannot_be_written_exits_0(self):
        self.path = os.path.join(self.dir.name, "no", "such", "ledger.db")
        code, text = self.main()
        self.assertEqual(code, 0, text)
        self.assertIn("dry run: 3 rows, 0 refused, nothing written", text)
        self.assertFalse(os.path.exists(os.path.dirname(self.path)))

    def test_a_dry_run_in_a_read_only_directory_exits_0(self):
        ro = os.path.join(self.dir.name, "ro")
        os.mkdir(ro)
        os.chmod(ro, 0o555)
        self.addCleanup(os.chmod, ro, 0o755)
        if os.access(ro, os.W_OK):
            self.skipTest("the directory stays writable for this user (root)")
        self.path = os.path.join(ro, "ledger.db")
        code, text = self.main()
        self.assertEqual(code, 0, text)
        self.assertEqual(os.listdir(ro), [])

    def run_cli(self, listfile):
        env = dict(os.environ, PYTHONPATH=str(ENGINE), PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, "-m", "bifrost.cutover", self.path, listfile], cwd=self.dir.name, env=env, capture_output=True, text=True, timeout=120)

    def test_a_list_file_that_is_not_utf8_exits_2_not_1(self):
        bad = os.path.join(self.dir.name, "bad.json")
        Path(bad).write_bytes(b"\xff\xfe not utf-8")
        got = self.run_cli(bad)
        self.assertEqual(got.returncode, 2, got.stderr[-300:])


if __name__ == "__main__":
    unittest.main()
