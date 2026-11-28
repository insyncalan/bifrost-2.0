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

    def test_a_live_wal_or_shm_beside_the_ledger_means_a_writer_is_open_and_is_refused_dry_and_apply(self):
        for side in ("-wal", "-shm"):
            Path(self.path + side).write_bytes(b"frames not yet in the main file")
            was = listing(self.tmp.name)
            dry, apply_ = self.run_tool(), self.run_tool("--apply")
            self.assertEqual((dry[0], apply_[0], listing(self.tmp.name)), (2, 2, was), side)
            self.assertIn("ledger.db" + side, apply_[2])
            self.assertIn("C1", apply_[2])
            os.unlink(self.path + side)

    def test_an_empty_wal_file_is_not_a_writer(self):
        Path(self.path + "-wal").write_bytes(b"")
        code, out, err = self.run_tool("--apply")
        self.assertEqual(code, 0, out + err)

    def test_dry_copies_only_into_its_own_scratch_dir_and_apply_copies_both_files_to_the_live_paths(self):
        calls = []
        real = shutil.copy2

        def spy(src, dst, *a, **k):
            calls.append(str(dst))
            return real(src, dst, *a, **k)
        scratch = os.path.join(tempfile.gettempdir(), "p11rb-scratch-")
        self.tool.shutil.copy2 = spy
        try:
            self.assertEqual(self.run_tool()[0], 0)
            self.assertTrue(calls and all(c.startswith(scratch) for c in calls), calls)
            del calls[:]
            self.assertEqual(self.run_tool("--apply")[0], 0)
        finally:
            self.tool.shutil.copy2 = real
        self.assertEqual([c for c in calls if not c.startswith(scratch)], [self.path, self.path + ".backup.jsonl"])

    def test_the_dry_run_output_names_c1_to_c4_in_order_and_says_dry_and_apply_says_apply(self):
        dry = self.run_tool()[1].splitlines()
        self.assertEqual(dry[0], "DRY RUN (nothing is changed)")
        self.assertEqual([l[:3] for l in dry[1:5]], ["C1 ", "C2 ", "C3 ", "C4 "])
        self.assertIn("LIVE", dry[1])
        self.assertIn("LIVE", dry[4])
        self.assertEqual(dry[5], "kept copy: checksum and checks agree")
        self.assertEqual(len(dry), 6)
        applied = self.run_tool("--apply")[1].splitlines()
        self.assertEqual((applied[0], applied[-1]), ("APPLY", "C3 ok"))

    def test_a_one_byte_wal_is_still_a_writer(self):
        Path(self.path + "-wal").write_bytes(b"x")
        self.assertEqual(self.run_tool("--apply")[0], 2)

    def test_a_bad_argument_is_exit_2_and_help_is_exit_0(self):
        self.assertEqual(self.run_tool("--no-such-flag")[0], 2)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.tool.main(["--help"]), 0)

    def test_c3_failing_after_the_put_back_is_exit_1_and_says_failed(self):
        real, n = self.tool.check_pair, []

        def second_fails(*a, **k):
            n.append(1)
            return [] if len(n) == 1 else ["forced"]
        self.tool.check_pair = second_fails
        try:
            code, out, err = self.run_tool("--apply")
        finally:
            self.tool.check_pair = real
        self.assertEqual((code, out.splitlines()[-1]), (1, "C3 FAILED"))
        self.assertIn("after put back: forced", err)

    def test_kept_dir_equal_to_root_is_allowed(self):
        for n in ("ledger.db", "ledger.db.backup.jsonl"):
            shutil.copy2(self.kept / n, self.root / n)
        code, out, err = self.run_tool(kept=self.root)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("outside", err)

    def test_dry_without_expect_checksum_is_exit_0_with_the_not_compared_line(self):
        was = listing(self.tmp.name)
        code, out, err = self.run_tool(checksum=None)
        self.assertEqual((code, listing(self.tmp.name)), (0, was), err)
        self.assertEqual(out.splitlines()[-1], "kept copy: checksum and checks agree (no --expect-checksum given: checksum not compared)")


if __name__ == "__main__":
    unittest.main()
