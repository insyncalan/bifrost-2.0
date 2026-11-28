"""P11 pins, third set: seven mutants of the rollback tool, the cutover_day checks and verify-backup that no other test_p11_* file kills. One test per mutant.
Run: cd engine/tests && PYTHONPATH=.. python3 -m unittest test_p11_pins3"""
import json
import os
import shutil
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
from bifrost import dume  # noqa: E402
from test_p11_a4_ledger_checks import Fixture, run  # noqa: E402
from tests import test_p11_rollback as rb  # noqa: E402
from tests.test_p11_cutover_day import Base, tree  # noqa: E402
from tests.test_p11_cutover_day_fixes import Fake  # noqa: E402


class RollbackRoot(unittest.TestCase):
    setUp, put, sum, run_tool = rb.Rollback.setUp, rb.Rollback.put, rb.Rollback.sum, rb.Rollback.run_tool

    def test_a_sibling_folder_sharing_the_root_as_a_text_prefix_is_outside(self):
        sibling = Path(str(self.root) + "x")                            # /t/root and /t/rootx
        self.addCleanup(shutil.rmtree, sibling, True)
        sibling.mkdir()
        for n in ("ledger.db", "ledger.db.backup.jsonl"):
            shutil.copy2(self.kept / n, sibling / n)
        code, out, err = self.run_tool(kept=sibling)
        self.assertEqual(code, 2, out + err)
        self.assertIn("outside the allowed root", err)

    def test_a_ledger_that_is_a_link_to_a_file_inside_the_root_is_accepted(self):
        for n in ("ledger.db", "ledger.db.backup.jsonl"):
            shutil.copy2(self.kept / n, self.kept / n.replace("ledger.db", "link.db"))
        link = self.live / "link.db"
        os.symlink(self.live / "ledger.db", link)
        code, out, err = self.run_tool(live=str(link))
        self.assertEqual(code, 0, out + err)
        self.assertIn("DRY RUN", out)


class CutoverDayChecks(Base, Fake):
    def count_file(self, text):
        p = self.root / "count.txt"
        p.write_text(text)
        return p

    def b5(self, fake, count=None):
        return self.run_tool("b5-check", self.ledger, "--count-file", count or self.count_file("3"), "--work", self.work, "--run", "--python", fake)

    def test_an_exit_above_1_with_stdout_and_no_traceback_is_not_checked_not_fail(self):
        code, out, err = self.b5(self.script("exit2", "echo x; exit 2"))
        self.assertEqual(code, 2, out + err)
        self.assertFalse([l for l in out.splitlines() if l.startswith("FAIL")], out)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("NOT CHECKED")]), 3, out)

    def test_the_not_checked_detail_is_the_last_stderr_line(self):
        code, out, err = self.b5(self.script("twoerr", "echo first-err-line >&2; echo second-err-line >&2; exit 3"))
        self.assertEqual(code, 2, out + err)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("NOT CHECKED") and l.endswith(": second-err-line")]), 3, out)
        self.assertNotIn("first-err-line", out)

    def test_a_count_file_holding_the_bare_number_0_is_accepted_for_an_empty_ledger(self):
        empty = self.src / "empty.db"
        self.make(empty, 0)
        code, out, err = self.run_tool("b5-check", empty, "--count-file", self.count_file("0"), "--work", self.work, "--run")
        self.assertEqual(code, 0, out + err)
        self.assertIn("OK row count: the ledger holds 0 row(s), the list 0", out)
        self.assertNotIn("NOT CHECKED", out)

    def test_a_target_that_is_the_work_folder_itself_is_refused(self):
        self.kept()
        before = tree(self.root)
        code, out, err = self.run_tool("rollback-put-back", "--kept", self.work / "kept", "--target", self.work, "--work", self.work)
        self.assertEqual(code, 2, out + err)
        self.assertIn("is not inside the work folder", out + err)
        self.assertEqual(tree(self.root), before)


class VerifyBackupLastLine(Fixture):
    def test_a_last_backup_line_that_chains_but_differs_from_the_last_event_says_so(self):
        lines = Path(self.backup).read_bytes().split(b"\n")
        rows = [json.loads(l) for l in lines if l]
        sha = ""
        for x in rows[:-1]:
            sha = dume._chain(sha, x["event"])
        rows[-1]["event"]["ts"] += 1                                   # a different last event ...
        rows[-1]["sha256"] = dume._chain(sha, rows[-1]["event"])       # ... that still chains
        Path(self.backup).write_text("".join(json.dumps(x) + "\n" for x in rows))
        code, out, err = run(self.db, "verify-backup")
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(out.splitlines()[0], "line 9 of the backup is not event 9 of the ledger")
        self.assertNotIn("checksum of the backup", out)


if __name__ == "__main__":
    unittest.main()
