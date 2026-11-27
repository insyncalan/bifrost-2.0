"""P11 rollback steps C1 to C4 of docs/p11-cutover/steps.md as a script (engine/tools/p11_rollback.py). Dry by default; every path here is inside a temp directory."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))


def listing(root):
    return sorted((str(p.relative_to(root)), p.stat().st_size, 0 if p.is_dir() else p.stat().st_mtime_ns) for p in Path(root).rglob("*"))


class Rollback(unittest.TestCase):
    def setUp(self):
        import p11_rollback
        from bifrost import dume
        self.tool, self.dume = p11_rollback, dume
        self.tmp = tempfile.TemporaryDirectory(prefix="p11rb-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name, "root")
        self.live = self.root / "live"
        self.kept = self.root / "kept"
        self.live.mkdir(parents=True)
        self.kept.mkdir()
        self.path = str(self.live / "ledger.db")
        self.put(1)
        self.put(2)
        self.before = self.sum()
        for n in ("ledger.db", "ledger.db.backup.jsonl"):
            shutil.copy2(self.live / n, self.kept / n)
        self.put(3)                                                    # the import that is rolled back

    def put(self, n):
        gw = self.dume.Gateway(self.path, now=lambda: 1795000000 + n)
        try:
            got = gw.append({"ticket": str(n), "seq": 1, "source": "engine", "source_id": "t-%d" % n, "event": {"kind": "TICKET_CREATED"}, "stage": 0,
                             "actor": "dume-bot", "role": "Engine", "ts": 1795000000 + n})
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)

    def sum(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(self.dume.main([self.path, "checksum"]), 0)
        return out.getvalue().strip()

    def run_tool(self, *more, kept=None, live=None, root=None, checksum="default"):
        args = ["--ledger", live or self.path, "--kept", str(kept or self.kept), "--root", str(root or self.root)]
        if checksum == "default":
            checksum = self.before
        if checksum:
            args += ["--expect-checksum", checksum]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.tool.main(args + list(more))
        return code, out.getvalue(), err.getvalue()

    def test_a_dry_run_writes_nothing(self):
        was = listing(self.tmp.name)
        code, out, _ = self.run_tool()
        self.assertEqual((code, listing(self.tmp.name)), (0, was))
        for step in ("C1", "C2", "C3", "C4"):
            self.assertIn(step, out)
        self.assertIn("dry", out.lower())

    def test_a_path_outside_the_allowed_root_is_refused(self):
        with tempfile.TemporaryDirectory(prefix="p11out-") as other:
            shutil.copy2(self.kept / "ledger.db", Path(other, "ledger.db"))
            shutil.copy2(self.kept / "ledger.db.backup.jsonl", Path(other, "ledger.db.backup.jsonl"))
            was = listing(self.tmp.name)
            outside_live = self.run_tool(live=str(Path(other, "ledger.db")))
            outside_kept = self.run_tool(kept=other)
            dotdot = self.run_tool(live=str(self.live / ".." / ".." / "x.db"))
            link = Path(self.live, "link.db")
            os.symlink(Path(other, "ledger.db"), link)
            via_link = self.run_tool(live=str(link))
            os.unlink(link)
            self.assertEqual([r[0] for r in (outside_live, outside_kept, dotdot, via_link)], [2, 2, 2, 2])
            self.assertEqual(listing(self.tmp.name), was)

    def test_a_missing_backup_file_is_refused_and_nothing_changes(self):
        os.unlink(self.kept / "ledger.db.backup.jsonl")
        was = listing(self.tmp.name)
        dry, apply_ = self.run_tool(), self.run_tool("--apply")
        self.assertEqual((dry[0], apply_[0]), (2, 2))
        self.assertIn("backup", apply_[2])
        self.assertEqual(listing(self.tmp.name), was)

    def test_apply_without_the_checksum_of_the_copy_is_refused(self):
        was = listing(self.tmp.name)
        code, _, err = self.run_tool("--apply", checksum=None)
        self.assertEqual(code, 2)
        self.assertIn("expect-checksum", err)
        self.assertEqual(listing(self.tmp.name), was)

    def test_apply_with_another_checksum_is_refused_before_any_file_is_touched(self):
        was = listing(self.tmp.name)
        code, _, err = self.run_tool("--apply", checksum="0" * 64)
        self.assertEqual(code, 1)
        self.assertIn("checksum", err)
        self.assertEqual(listing(self.tmp.name), was)

    def test_a_kept_ledger_without_its_own_backup_agreeing_is_refused(self):
        with open(self.kept / "ledger.db.backup.jsonl", "a") as fh:
            fh.write("garbage\n")
        was = listing(self.tmp.name)
        code, _, _ = self.run_tool("--apply")
        self.assertEqual((code, listing(self.tmp.name)), (1, was))

    def test_apply_in_a_temp_root_puts_back_both_files_and_every_check_agrees(self):
        self.assertNotEqual(self.sum(), self.before)
        code, out, err = self.run_tool("--apply")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.sum(), self.before)
        for what in ("verify-backup", "selfcheck", "rebuild"):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(self.dume.main([self.path, what]), 0, what)
        self.assertIn("LIVE", out)                                     # C1 and C4 are named, not run

    def test_a_kept_ledger_with_the_wrong_backup_beside_it_is_exit_1_with_the_counts_and_touches_nothing(self):
        shutil.copy2(self.live / "ledger.db.backup.jsonl", self.kept / "ledger.db.backup.jsonl")   # the backup of the 3-event ledger, not the kept 2
        was = listing(self.tmp.name)
        code, _, err = self.run_tool("--apply")
        self.assertEqual((code, listing(self.tmp.name)), (1, was))
        self.assertIn("the ledger holds 2 event(s), the backup 3", err)


if __name__ == "__main__":
    unittest.main()
