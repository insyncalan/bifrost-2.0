"""P11 live steps B3, B5 and C2-C3 as a script (engine/tools/cutover_day.py), dry by default. Ledgers are made here with the repo's own bifrost.dume Gateway in a
temp folder; nothing is read from a box. One test per behaviour of docs/p11-live-steps/done.json."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))


def tree(root):
    """every file under root -> its sha256 (the whole folder, so a write anywhere shows)"""
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(root).rglob("*")) if p.is_file()}


class Base(unittest.TestCase):
    def setUp(self):
        import cutover_day
        from bifrost import dume
        self.tool, self.dume = cutover_day, dume
        self.tmp = tempfile.TemporaryDirectory(prefix="p11d-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.src = self.root / "src"
        self.src.mkdir()
        self.work = self.root / "work"
        self.ledger = self.src / "ledger.db"
        self.make(self.ledger, 3)

    def make(self, path, n):
        gw = self.dume.Gateway(str(path), now=lambda: 1795000000 + n)
        try:
            for i in range(1, n + 1):
                got = gw.append({"ticket": str(i), "seq": 1, "source": "engine", "source_id": "t-%d" % i, "event": {"kind": "TICKET_CREATED"}, "stage": 0,
                                 "actor": "dume-bot", "role": "Engine", "ts": 1795000000 + i})
                self.assertEqual(got["status"], "accepted", got)
        finally:
            gw.close()

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = self.tool.main([str(a) for a in args])
            except SystemExit as e:                                                              # argparse refuses with exit 2
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def dume_checksum(self, path):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(self.dume.main([str(path), "checksum"]), 0)
        return out.getvalue().strip()

    def kept(self):
        code, out, err = self.run_tool("b3-copy", self.ledger, "--work", self.work, "--run")
        self.assertEqual(code, 0, out + err)
        return self.work / "kept"


class B3Copy(Base):
    def test_dry_prints_the_plan_and_writes_nothing(self):
        before = tree(self.root)
        code, out, _ = self.run_tool("b3-copy", self.ledger, "--work", self.work)
        self.assertEqual((code, tree(self.root), self.work.exists()), (0, before, False))
        self.assertIn("DRY", out)
        self.assertIn("ledger.db.backup.jsonl", out)

    def test_run_copies_both_files_and_writes_the_dume_checksum_and_a_manifest(self):
        want = self.dume_checksum(self.ledger)
        src_before = tree(self.src)
        kept = self.kept()
        man = json.loads((kept / "MANIFEST.json").read_text())
        self.assertEqual((man["checksum"], tree(self.src)), (want, src_before))
        self.assertEqual({f["name"] for f in man["files"]}, {"ledger.db", "ledger.db.backup.jsonl"})
        for f in man["files"]:
            self.assertEqual(hashlib.sha256((kept / f["name"]).read_bytes()).hexdigest(), f["sha256"])
        self.assertEqual(self.dume_checksum(kept / "ledger.db"), want)
        self.assertIn(want, (kept / "MANIFEST.json").read_text())

    def test_a_missing_backup_file_or_ledger_is_refused_and_nothing_is_written(self):
        (self.src / "ledger.db.backup.jsonl").unlink()
        before = tree(self.root)
        code, out, err = self.run_tool("b3-copy", self.ledger, "--work", self.work, "--run")
        self.assertEqual((code, tree(self.root), self.work.exists()), (2, before, False))
        self.assertIn("NOT CHECKED", out + err)
        code, out, err = self.run_tool("b3-copy", self.root / "nowhere.db", "--work", self.work, "--run")
        self.assertEqual((code, self.work.exists()), (2, False))

    def test_there_is_no_apply_flag_and_a_work_folder_that_is_the_source_is_refused(self):
        self.assertEqual(self.run_tool("b3-copy", self.ledger, "--work", self.work, "--apply")[0], 2)
        before = tree(self.root)
        self.assertEqual(self.run_tool("b3-copy", self.ledger, "--work", self.src, "--run")[0], 2)
        self.assertEqual(tree(self.root), before)


class B5Check(Base):
    def counts(self, n):
        p = self.root / "list.json"
        p.write_text(json.dumps([{"n": i} for i in range(n)]))
        return p

    def check(self, count_file, *more):
        return self.run_tool("b5-check", self.ledger, "--count-file", count_file, "--work", self.work, "--run", *more)

    def test_a_ledger_that_agrees_gives_four_ok_lines_with_command_and_exit_code(self):
        src_before = tree(self.src)
        code, out, err = self.check(self.counts(3))
        lines = [l for l in out.splitlines() if l.split(" ", 1)[0] in ("OK", "FAIL", "NOT")]
        self.assertEqual((code, len(lines), [l.split(" ")[0] for l in lines], tree(self.src)), (0, 4, ["OK"] * 4, src_before), out + err)
        self.assertTrue(any("rebuild" in l and "exit 0" in l for l in lines), lines)
        self.assertTrue(any("verify-backup" in l and "exit 0" in l for l in lines), lines)

    def test_a_count_that_differs_from_the_list_is_fail(self):
        code, out, _ = self.check(self.counts(4))
        self.assertEqual(code, 1)
        fails = [l for l in out.splitlines() if l.startswith("FAIL")]
        self.assertEqual(len(fails), 1, out)
        self.assertIn("3", fails[0])
        self.assertIn("4", fails[0])

    def test_a_count_file_that_is_a_bare_number_is_read(self):
        n = self.root / "n.txt"
        n.write_text("3\n")
        self.assertEqual(self.check(n)[0], 0)

    def test_a_command_that_errors_is_not_checked_never_ok(self):
        code, out, _ = self.check(self.counts(3), "--python", str(self.root / "no-python"))
        got = [l for l in out.splitlines() if l.startswith("NOT CHECKED")]
        self.assertEqual((code, len(got)), (2, 3), out)                                          # the three dume commands; the row count needs no command
        self.assertFalse([l for l in out.splitlines() if l.startswith("OK") and ("rebuild" in l or "selfcheck" in l or "verify-backup" in l)], out)

    def test_a_file_that_is_not_a_ledger_is_not_checked(self):
        bad = self.src / "bad.db"
        bad.write_bytes(b"not a database at all" * 50)
        (self.src / "bad.db.backup.jsonl").write_text("")
        code, out, _ = self.run_tool("b5-check", bad, "--count-file", self.counts(3), "--work", self.work, "--run")
        self.assertEqual(code, 2, out)
        self.assertIn("NOT CHECKED", out)
        self.assertFalse([l for l in out.splitlines() if l.startswith("OK")], out)

    def test_a_backup_that_is_ahead_of_the_ledger_is_fail_on_verify_backup(self):
        import shutil
        old = self.root / "old"
        old.mkdir()
        shutil.copy2(self.ledger, old / "ledger.db")                                             # 3 events
        gw = self.dume.Gateway(str(self.ledger), now=lambda: 1795000100)
        gw.append({"ticket": "9", "seq": 1, "source": "engine", "source_id": "t-9", "event": {"kind": "TICKET_CREATED"}, "stage": 0, "actor": "dume-bot",
                   "role": "Engine", "ts": 1795000009})
        gw.close()
        shutil.copy2(old / "ledger.db", self.ledger)                                             # the ledger file alone put back: the backup is ahead
        code, out, _ = self.check(self.counts(3))
        self.assertEqual(code, 1, out)
        self.assertTrue([l for l in out.splitlines() if l.startswith("FAIL") and "verify-backup" in l], out)

    def test_a_missing_ledger_count_file_or_work_folder_inside_the_source_is_not_checked(self):
        before = tree(self.root)
        self.assertEqual(self.run_tool("b5-check", self.root / "nowhere.db", "--count-file", self.counts(3), "--work", self.work, "--run")[0], 2)
        self.assertEqual(self.check(self.root / "no-list.json")[0], 2)
        self.assertEqual(self.run_tool("b5-check", self.ledger, "--count-file", self.counts(3), "--work", self.src, "--run")[0], 2)
        self.assertEqual({k: v for k, v in tree(self.root).items() if not k.startswith("list.json")}, {k: v for k, v in before.items() if not k.startswith("list.json")})

    def test_a_missing_backup_file_is_not_checked_and_no_new_one_is_made(self):
        (self.src / "ledger.db.backup.jsonl").unlink()
        counts = self.counts(3)
        before = tree(self.root)
        code, out, _ = self.check(counts)
        self.assertEqual((code, tree(self.root)), (2, before), out)
        self.assertFalse([l for l in out.splitlines() if l.startswith("OK")], out)

    def test_dry_writes_nothing_and_names_the_commands(self):
        counts = self.counts(3)
        before = tree(self.root)
        code, out, _ = self.run_tool("b5-check", self.ledger, "--count-file", counts, "--work", self.work)
        self.assertEqual((code, tree(self.root), self.work.exists()), (0, before, False))
        self.assertIn("DRY", out)
        self.assertIn("verify-backup", out)


class RollbackPutBack(Base):
    def drill(self, *more, target=None):
        target = target or self.work / "scratch" / "ledger.db"
        return self.run_tool("rollback-put-back", "--kept", self.work / "kept", "--target", target, "--work", self.work, *more)

    def after_an_import(self):
        kept = self.kept()
        scratch = self.work / "scratch"
        scratch.mkdir()
        import shutil
        for n in ("ledger.db", "ledger.db.backup.jsonl"):
            shutil.copy2(kept / n, scratch / n)
        gw = self.dume.Gateway(str(scratch / "ledger.db"), now=lambda: 1795000200)
        gw.append({"ticket": "9", "seq": 1, "source": "engine", "source_id": "t-9", "event": {"kind": "TICKET_CREATED"}, "stage": 0, "actor": "dume-bot",
                   "role": "Engine", "ts": 1795000009})
        gw.close()
        return kept, scratch

    def test_put_back_of_both_files_restores_the_written_down_checksum_and_every_check_is_ok(self):
        kept, scratch = self.after_an_import()
        want = json.loads((kept / "MANIFEST.json").read_text())["checksum"]
        self.assertNotEqual(self.dume_checksum(scratch / "ledger.db"), want)
        code, out, err = self.drill("--run")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.dume_checksum(scratch / "ledger.db"), want)
        self.assertEqual([l.split(" ")[0] for l in out.splitlines() if l.split(" ")[0] in ("OK", "FAIL", "NOT")], ["OK"] * 4, out)

    def test_dry_changes_nothing(self):
        self.after_an_import()
        before = tree(self.root)
        code, out, _ = self.drill()
        self.assertEqual((code, tree(self.root)), (0, before))
        self.assertIn("DRY", out)

    def test_a_target_outside_the_work_folder_is_refused_and_not_touched(self):
        self.after_an_import()
        before = tree(self.src)
        code, out, err = self.drill("--run", target=self.ledger)
        self.assertEqual((code, tree(self.src)), (2, before), out + err)

    def test_a_kept_file_that_no_longer_matches_its_manifest_is_refused_and_the_target_is_not_touched(self):
        kept, scratch = self.after_an_import()
        with open(kept / "ledger.db.backup.jsonl", "ab") as f:
            f.write(b"x")
        before = tree(scratch)
        code, out, err = self.drill("--run")
        self.assertEqual((code, tree(scratch)), (2, before), out + err)

    def test_a_missing_kept_folder_or_backup_is_refused(self):
        kept, scratch = self.after_an_import()
        (kept / "ledger.db.backup.jsonl").unlink()
        before = tree(scratch)
        self.assertEqual((self.drill("--run")[0], tree(scratch)), (2, before))
        code, out, err = self.run_tool("rollback-put-back", "--kept", self.root / "none", "--target", scratch / "ledger.db", "--work", self.work, "--run")
        self.assertEqual((code, tree(scratch)), (2, before))


if __name__ == "__main__":
    unittest.main()
