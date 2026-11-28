"""P11 step A4 (docs/p11-cutover/steps.md): the exact lines and streams of selfcheck, verify-backup and rebuild for each outcome, from fresh fixtures
in a temp directory (no real ledger). Exit codes: 0 ok (stdout), 1 a problem (stdout), 2 not checked (stderr, nothing on stdout).
steps.md C2 quotes "the ledger holds N event(s), the backup M"; the code adds "whole one(s)".
Run: cd engine && python3 -m unittest tests.test_p11_a4_text"""
import os
import shutil
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
from test_p11_a4_ledger_checks import Fixture, run, raw  # noqa: E402


class Text(Fixture):
    def test_selfcheck_ok_line(self):
        code, out, err = run(self.db, "selfcheck")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"^self-check: 9 event\(s\), 3 ticket\(s\), 3 state row\(s\), schema \S+ \(\d+ migration\(s\)\)\n$")

    def test_selfcheck_mismatch_lines(self):
        p = self.db + ".x"
        shutil.copy(self.db, p)
        con = raw(p)
        con.execute("UPDATE ticket_state SET stage = 5 WHERE ticket='100'")
        con.commit()
        con.close()
        code, out, err = run(p, "selfcheck")
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.startswith("ticket 100: stage live 5 != recomputed "), out)

    def test_selfcheck_not_checked_is_on_stderr_only(self):
        gone = os.path.join(self.dir.name, "gone.db")
        code, out, err = run(gone, "selfcheck")
        self.assertEqual((code, out, err), (2, "", f"the ledger file {gone} is not there\n"))

    def test_verify_backup_ok_line(self):
        code, out, err = run(self.db, "verify-backup")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"^backup: 9 event\(s\), checksum [0-9a-f]{64}, the same as the ledger\n$")

    def test_verify_backup_mismatch_lines_quote_steps_md(self):
        lines = Path(self.backup).read_bytes().split(b"\n")
        Path(self.backup).write_bytes(b"\n".join(lines[:5]) + b"\n")
        code, out, err = run(self.db, "verify-backup")
        first, second = out.splitlines()
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(first, "the ledger holds 9 event(s), the backup 5 whole one(s)")
        self.assertRegex(second, r"^ledger 9 event\(s\) hash [0-9a-f]{64}; backup 5 event\(s\) hash [0-9a-f]{64}$")

    def _process_exit(self, *argv):
        import subprocess
        r = subprocess.run([sys.executable, "-m", "bifrost.dume", *argv], cwd=str(ENGINE), capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def test_verify_backup_process_exit_codes(self):
        code, out, err = self._process_exit(self.db, "verify-backup")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("backup: 9 event(s)"), out)
        lines = Path(self.backup).read_bytes().split(b"\n")
        Path(self.backup).write_bytes(b"\n".join(lines[:5]) + b"\n")
        code, out, err = self._process_exit(self.db, "verify-backup")
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.startswith("the ledger holds 9 event(s)"), out)

    def test_verify_backup_missing_backup_is_not_checked(self):
        os.remove(self.backup)
        code, out, err = run(self.db, "verify-backup")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith(f"not checked: the backup {self.backup} cannot be read: "), err)

    def test_rebuild_dry_and_out_lines(self):
        code, out, err = run(self.db, "rebuild")
        self.assertEqual((code, out, err), (0, "rebuild: 3 ticket(s) from 9 event(s), the same as the state table; dry, nothing kept\n", ""))
        new = os.path.join(self.dir.name, "new.db")
        code, out, err = run(self.db, "rebuild", "--out", new)
        self.assertEqual((code, out, err), (0, f"rebuild: 3 ticket(s) from 9 event(s), the same as the state table; written to {new}\n", ""))

    def test_rebuild_over_a_file_is_not_checked(self):
        code, out, err = run(self.db, "rebuild", "--out", self.db)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, f"not checked: {self.db} is there already: a rebuild never writes over a file\n")

    def test_not_a_ledger_is_not_checked_with_the_reason(self):
        text = os.path.join(self.dir.name, "n.txt")
        Path(text).write_text("x" * 300)
        for cmd in ("selfcheck", "rebuild"):
            code, out, err = run(text, cmd)
            self.assertEqual((code, out), (2, ""))
            self.assertTrue(err.startswith(f"not checked: {text} cannot be read as a sqlite file"), err)

    def test_selfcheck_ok_line_without_migrations_says_schema_unknown(self):
        p, con = self.crafted()
        con.execute("DROP TABLE schema_migrations")
        con.commit()
        con.close()
        code, out, err = run(p, "selfcheck")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "self-check: 9 event(s), 3 ticket(s), 3 state row(s), schema unknown (0 migration(s))\n")

    def test_cut_last_line_text_only_when_no_other_problem(self):
        lines = Path(self.backup).read_bytes().split(b"\n")
        lines[2] = lines[2][:-10] + b"garbage}}"                                  # line 3 cannot be read
        Path(self.backup).write_bytes(b"\n".join(lines[:5]))                        # and no end of line after the last: cut AND a problem found in the loop
        code, out, err = run(self.db, "verify-backup")
        self.assertEqual((code, err), (1, ""))
        self.assertEqual(out.splitlines()[0], "line 3 of the backup cannot be read")
        self.assertNotIn("no end", out)

    def test_verify_backup_of_a_file_without_ticket_state_is_exit_2(self):
        p, con = self.crafted()
        con.execute("DROP TABLE ticket_state")
        con.commit()
        con.close()
        shutil.copy(self.backup, p + ".backup.jsonl")
        for cmd in ("verify-backup", "selfcheck", "rebuild"):
            code, out, err = run(p, cmd)
            self.assertEqual((code, out), (2, ""), cmd)
            self.assertEqual(err, f"not checked: {p} is a sqlite file but not a ledger (no table ticket_state)\n", cmd)


if __name__ == "__main__":
    unittest.main()
