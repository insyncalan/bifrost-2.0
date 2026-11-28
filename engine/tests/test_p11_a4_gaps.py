"""P11 step A4 gap tests (C5): damaged-backup shapes, a damaged state table, a repeated seq, an empty ledger line, rebuild into a folder that is not there.
Every test runs on a fresh COPY made in a temp directory (the Fixture of test_p11_a4_ledger_checks); no real or shadow ledger is opened.
Run: cd engine && python3 -m unittest tests.test_p11_a4_gaps"""
import json
import os
import shutil
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
from bifrost import dume, ledger_check  # noqa: E402
from test_p11_a4_ledger_checks import Fixture, raw, run, sha_of  # noqa: E402


def backup_lines(path):
    return Path(path).read_bytes().split(b"\n")[:-1]


def chained(rows):
    """Backup text for these event rows, chained the way Dum-E writes it."""
    sha, out = "", []
    for row in rows:
        sha = dume._chain(sha, row)
        out.append(dume.canon({"event": row, "sha256": sha}).encode("utf-8") + b"\n")
    return b"".join(out)


def events_of(path):
    return [json.loads(x)["event"] for x in backup_lines(path)]


class BackupDamage(Fixture):
    def test_a_backup_ahead_of_the_ledger_is_exit_1_with_both_counts(self):
        rows = events_of(self.backup)
        extra = dict(rows[-1], id=rows[-1]["id"] + 1, seq=rows[-1]["seq"] + 1, event_id="engine:300-5")
        Path(self.backup).write_bytes(chained(rows + [extra]))
        r = ledger_check.verify_backup(self.db, self.backup)
        self.assertEqual((r["code"], r["db_events"], r["backup_events"]), (1, 9, 10), r)
        self.assertEqual(r["lines"][0], "the ledger holds 9 event(s), the backup 10 whole one(s)")
        self.assertEqual(run(self.db, "verify-backup")[0], 1)

    def test_a_backup_whose_last_line_has_no_end_is_cut_though_every_event_is_there(self):
        Path(self.backup).write_bytes(Path(self.backup).read_bytes().rstrip(b"\n"))
        r = ledger_check.verify_backup(self.db, self.backup)
        self.assertEqual((r["code"], r["db_events"], r["backup_events"]), (1, 9, 9), r)
        self.assertEqual(r["db_hash"], r["backup_hash"])
        self.assertEqual(r["lines"][0], "the last line of the backup has no end: it was cut")
        self.assertEqual(run(self.db, "verify-backup")[0], 1)

    def test_a_backup_that_chains_but_holds_another_event_names_the_line(self):
        rows = events_of(self.backup)
        rows[3] = dict(rows[3], body="not what the ledger holds")
        Path(self.backup).write_bytes(chained(rows))
        r = ledger_check.verify_backup(self.db, self.backup)
        self.assertEqual((r["code"], r["backup_events"]), (1, 3), r)                  # three whole lines before the one that differs
        self.assertEqual(r["lines"][0], "line 4 of the backup is not event 4 of the ledger")

    def test_a_ledger_event_changed_after_the_backup_was_written_names_the_line(self):
        p, con = self.crafted()
        con.execute("UPDATE event_log SET body = 'changed in the ledger' WHERE id = 5")
        con.commit()
        con.close()
        r = ledger_check.verify_backup(p, self.backup)
        self.assertEqual(r["code"], 1, r)
        self.assertEqual(r["lines"][0], "line 5 of the backup is not event 5 of the ledger")
        self.assertEqual(run(p, "verify-backup", "--backup", self.backup)[0], 1)

    def test_two_lines_swapped_do_not_chain(self):
        lines = backup_lines(self.backup)
        lines[1], lines[2] = lines[2], lines[1]
        Path(self.backup).write_bytes(b"\n".join(lines) + b"\n")
        r = ledger_check.verify_backup(self.db, self.backup)
        self.assertEqual((r["code"], r["backup_events"]), (1, 1), r)
        self.assertEqual(r["lines"][0], "line 2 of the backup does not chain")

    def test_a_line_written_twice_is_exit_1(self):
        lines = backup_lines(self.backup)
        Path(self.backup).write_bytes(b"\n".join(lines + [lines[-1]]) + b"\n")
        r = ledger_check.verify_backup(self.db, self.backup)
        self.assertEqual((r["code"], r["backup_events"]), (1, 9), r)
        self.assertEqual(r["lines"][0], "line 10 of the backup does not chain")

    def test_a_blank_line_inside_the_backup_is_a_line_that_cannot_be_read(self):
        lines = backup_lines(self.backup)
        Path(self.backup).write_bytes(b"\n".join(lines[:2] + [b""] + lines[2:]) + b"\n")
        r = ledger_check.verify_backup(self.db, self.backup)
        self.assertEqual((r["code"], r["backup_events"]), (1, 2), r)
        self.assertEqual(r["lines"][0], "line 3 of the backup cannot be read")

    def test_a_good_backup_is_not_changed_by_any_of_these_checks(self):
        before = self.snapshot()
        self.assertEqual(ledger_check.verify_backup(self.db, self.backup)["code"], 0)
        self.assertEqual(self.snapshot(), before)


class SelfcheckGaps(Fixture):
    def test_a_repeated_seq_is_found_with_the_ticket_and_the_number(self):
        p, con = self.crafted()
        con.execute("UPDATE event_log SET seq = 2 WHERE ticket='300' AND seq = 3")      # 300 now has seq 1, 2, 2, 4
        con.commit()
        con.close()
        r = ledger_check.selfcheck(p)
        self.assertEqual(r["code"], 1, r)
        self.assertEqual(r["gaps"], [{"ticket": "300", "missing": [3]}, {"ticket": "300", "repeated_seq": [2]}], r)
        self.assertIn("gap: ticket 300 misses seq 3", r["lines"])
        self.assertIn("gap: ticket 300 repeats seq 2", r["lines"])

    def test_a_changed_state_row_is_told_with_the_column_and_both_values(self):
        p = os.path.join(self.dir.name, "dmg.db")
        shutil.copy(self.db, p)
        con = raw(p)
        con.execute("PRAGMA journal_mode = DELETE")
        con.execute("UPDATE ticket_state SET stage = 5 WHERE ticket='100'")
        con.commit()
        con.close()
        r = ledger_check.selfcheck(p)
        self.assertEqual(r["code"], 1, r)
        self.assertEqual([d["ticket"] for d in r["state_differences"]], ["100"], r)
        self.assertEqual(r["state_differences"][0]["diff"], ["stage live 5 != recomputed 2"], r)
        code, out, _ = run(p, "selfcheck")
        self.assertEqual((code, out.strip()), (1, "ticket 100: stage live 5 != recomputed 2"))

    def test_an_empty_ledger_says_so_in_its_one_line(self):
        p = os.path.join(self.dir.name, "empty.db")
        dume.Gateway(p).close()
        code, out, _ = run(p, "selfcheck")
        self.assertEqual(code, 0, out)
        self.assertRegex(out.strip(), r"^self-check: 0 event\(s\), 0 ticket\(s\), 0 state row\(s\), schema 0008_ledger_gateway\.sql \(\d+ migration\(s\)\)$")


class RebuildGaps(Fixture):
    def test_a_dry_rebuild_of_a_damaged_table_is_exit_1_keeps_nothing_and_changes_nothing(self):
        p = os.path.join(self.dir.name, "dmg.db")
        shutil.copy(self.db, p)
        con = raw(p)
        con.execute("PRAGMA journal_mode = DELETE")
        con.execute("UPDATE ticket_state SET stage = 6 WHERE ticket='200'")
        con.commit()
        con.close()
        before, names = sha_of(p), sorted(os.listdir(self.dir.name))
        r = ledger_check.rebuild(p)
        self.assertEqual((r["code"], r["tickets"], r["events"]), (1, 3, 9), r)
        self.assertEqual(r["lines"], ["rebuild: 3 ticket(s) from 9 event(s), the state table differed from the log; dry, nothing kept"])
        self.assertEqual(run(p, "rebuild")[0], 1)
        self.assertEqual(sha_of(p), before)
        self.assertEqual(sorted(os.listdir(self.dir.name)), names)

    def test_the_rebuilt_file_holds_the_exact_values_of_the_log(self):
        out = os.path.join(self.dir.name, "new.db")
        self.assertEqual(ledger_check.rebuild(self.db, out)["code"], 0)
        con = raw(out)
        try:
            rows = [(r["ticket"], r["seq"], r["stage"]) for r in con.execute("SELECT ticket, seq, stage FROM ticket_state ORDER BY ticket")]
        finally:
            con.close()
        self.assertEqual(rows, [("100", 3, 2), ("200", 2, 1), ("300", 4, 2)])

    def test_an_out_in_a_folder_that_is_not_there_is_not_checked_and_makes_no_folder(self):
        out = os.path.join(self.dir.name, "nodir", "x.db")
        before = self.snapshot()
        r = ledger_check.rebuild(self.db, out)
        self.assertEqual(r["code"], 2, r)
        self.assertIn("nodir", r["lines"][0])
        self.assertFalse(os.path.exists(os.path.dirname(out)))
        self.assertEqual(run(self.db, "rebuild", "--out", out)[0], 2)
        self.assertEqual(self.snapshot(), before)

    def test_a_refused_rebuild_leaves_no_scratch_folder(self):
        names = sorted(os.listdir(self.dir.name))
        for target in (self.db, os.path.join(self.dir.name, "nodir", "x.db")):
            ledger_check.rebuild(self.db, target)
        self.assertEqual(sorted(os.listdir(self.dir.name)), names)


if __name__ == "__main__":
    unittest.main()
