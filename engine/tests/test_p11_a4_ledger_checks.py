"""P11 step A4 (docs/p11-cutover/steps.md): selfcheck, verify-backup and rebuild of a ledger file, all on a FRESH COPY made in a temp directory by the test
(filled through the repo's own Gateway; no real or shadow ledger is ever opened). Read-only on every input; rebuild writes a NEW file only.
Exit codes: 0 ok, 1 a problem found, 2 not checked (not a readable ledger file, a missing backup, a path that is not there).
Run: cd engine && python3 -m unittest tests.test_p11_a4_ledger_checks"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
from bifrost import dume, ledger_check  # noqa: E402
from test_p1_ledger_gateway import env, T0  # noqa: E402


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = dume.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def sha_of(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def raw(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


class Fixture(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p11a4-")
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "copy.db")
        self.backup = self.db + ".backup.jsonl"
        gw = dume.Gateway(self.db, now=lambda: T0)
        for t, n in (("100", 3), ("200", 2), ("300", 4)):
            for s in range(1, n + 1):
                r = gw.append(env(ticket=t, seq=s, kind="TICKET_CREATED" if s == 1 else "NOTE", stage=min(s - 1, 2), ts=T0 + s))
                assert r["status"] == "accepted", r
        gw.close()
        self.events = 9

    def snapshot(self):
        return {p: sha_of(p) for p in (self.db, self.backup) if os.path.exists(p)}

    def crafted(self, name="crafted.db"):
        """A copy of the fixture whose event_log lost its constraints and triggers, so a damaged ledger can be made."""
        p = os.path.join(self.dir.name, name)
        shutil.copy(self.db, p)
        con = raw(p)
        con.execute("PRAGMA foreign_keys = OFF")
        con.execute("PRAGMA journal_mode = DELETE")                    # the test keeps this connection open: no live -wal may be left beside the copy
        for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='event_log'").fetchall():
            con.execute(f"DROP TRIGGER {n}")
        con.execute("CREATE TABLE el2 AS SELECT * FROM event_log")
        con.execute("DROP TABLE event_log")
        con.execute("ALTER TABLE el2 RENAME TO event_log")
        con.commit()
        return p, con


class Selfcheck(Fixture):
    def test_a_good_copy_reports_counts_schema_and_exits_0_without_writing(self):
        before = self.snapshot()
        r = ledger_check.selfcheck(self.db)
        self.assertEqual(r["code"], 0, r)
        self.assertEqual((r["events"], r["tickets"], r["ticket_rows"]), (9, 3, 3), r)
        self.assertEqual(r["schema_version"], "0008_ledger_gateway.sql", r)          # the last migration applied
        self.assertEqual((r["gaps"], r["duplicate_event_ids"], r["orphans"], r["state_differences"]), ([], [], [], []), r)
        code, out, _ = run(self.db, "selfcheck")
        self.assertEqual(code, 0, out)
        self.assertIn("9 event(s)", out)
        self.assertIn("0008_ledger_gateway.sql", out)
        self.assertEqual(self.snapshot(), before)                                     # no byte of the db or the backup changed

    def test_a_gap_in_one_tickets_seq_is_found_with_the_ticket_and_the_number(self):
        p, con = self.crafted()
        con.execute("DELETE FROM event_log WHERE ticket='300' AND seq=2")
        con.commit()
        r = ledger_check.selfcheck(p)
        self.assertEqual(r["code"], 1)
        self.assertEqual(r["gaps"], [{"ticket": "300", "missing": [2]}], r)
        code, out, _ = run(p, "selfcheck")
        self.assertEqual(code, 1)
        self.assertIn("300", out)

    def test_a_duplicate_event_id_is_found(self):
        p, con = self.crafted()
        con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, content_sha, writer) "
                    "SELECT 'zz', 1, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, content_sha, writer FROM event_log WHERE ticket='100' AND seq=1")
        con.commit()
        r = ledger_check.selfcheck(p)
        self.assertEqual(r["code"], 1)
        self.assertEqual([d["event_id"] for d in r["duplicate_event_ids"]], ["engine:100-1"], r)

    def test_orphan_rows_are_found_both_ways(self):
        p, con = self.crafted()
        con.execute("DELETE FROM ticket_state WHERE ticket='200'")                    # events with no state row
        con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since, event_id) SELECT 'ghost', seq, stage, sub_state, work_state, state, since, 'x:ghost' FROM ticket_state WHERE ticket='100'") \
            if "event_id" in [c[1] for c in con.execute("PRAGMA table_info(ticket_state)")] else con.execute(
            "INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) SELECT 'ghost', seq, stage, sub_state, work_state, state, since FROM ticket_state WHERE ticket='100'")
        con.commit()
        r = ledger_check.selfcheck(p)
        self.assertEqual(r["code"], 1)
        self.assertEqual(sorted((o["ticket"], o["kind"]) for o in r["orphans"]), [("200", "events without a state row"), ("ghost", "state row without events")], r)

    def test_a_state_row_that_differs_from_the_events_is_a_problem(self):
        con = raw(self.db)
        shutil.copy(self.db, self.db + ".x")
        con.close()
        p = self.db + ".x"
        con = raw(p)
        con.execute("UPDATE ticket_state SET stage = 5 WHERE ticket='100'")
        con.commit()
        con.close()                                                    # a closed writer leaves no live -wal
        r = ledger_check.selfcheck(p)
        self.assertEqual(r["code"], 1)
        self.assertEqual(len(r["state_differences"]), 1, r)

    def test_a_path_that_is_not_a_readable_sqlite_file_is_exit_2(self):
        text = os.path.join(self.dir.name, "notes.txt")
        Path(text).write_text("this is not a database, just text " * 20)
        empty_dir = os.path.join(self.dir.name, "adir")
        os.mkdir(empty_dir)
        sqlite_other = os.path.join(self.dir.name, "other.db")                        # a real sqlite file that is not a ledger
        c = sqlite3.connect(sqlite_other)
        c.execute("CREATE TABLE t (a)")
        c.commit()
        c.close()
        for bad in (text, empty_dir, os.path.join(self.dir.name, "missing.db"), sqlite_other):
            before = sha_of(bad) if os.path.isfile(bad) else None
            code, out, err = run(bad, "selfcheck")
            self.assertEqual(code, 2, (bad, out, err))
            self.assertEqual(ledger_check.selfcheck(bad)["code"], 2, bad)
            if before:
                self.assertEqual(sha_of(bad), before)                                 # a refused file is not touched
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "missing.db")))   # nothing was made for a missing path

    def test_an_empty_ledger_is_ok_with_zero_counts(self):
        p = os.path.join(self.dir.name, "empty.db")
        dume.Gateway(p, now=lambda: T0).close()
        r = ledger_check.selfcheck(p)
        self.assertEqual((r["code"], r["events"], r["tickets"]), (0, 0, 0), r)


class VerifyBackup(Fixture):
    def test_the_backup_equals_the_db_by_counts_and_content_hash(self):
        before = self.snapshot()
        r = ledger_check.verify_backup(self.db, self.backup)
        self.assertEqual(r["code"], 0, r)
        self.assertEqual((r["db_events"], r["backup_events"]), (9, 9), r)
        self.assertEqual(r["db_hash"], r["backup_hash"])
        self.assertEqual(r["db_hash"], dume.Gateway(self.db, backup=False, catch_up=False).checksum())
        code, out, _ = run(self.db, "verify-backup")
        self.assertEqual(code, 0, out)
        self.assertIn(r["db_hash"], out)
        self.assertEqual(self.snapshot(), before)

    def test_an_explicit_backup_path_is_read(self):
        other = os.path.join(self.dir.name, "kept.jsonl")
        shutil.copy(self.backup, other)
        os.rename(self.backup, self.backup + ".gone")
        self.assertEqual(run(self.db, "verify-backup", "--backup", other)[0], 0)
        self.assertEqual(run(self.db, "verify-backup")[0], 2)                         # no default backup now: not checked

    def test_a_truncated_backup_is_a_failure(self):
        data = Path(self.backup).read_bytes()
        lines = data.split(b"\n")
        Path(self.backup).write_bytes(b"\n".join(lines[:5]) + b"\n")                  # three events lost, whole lines
        r = ledger_check.verify_backup(self.db, self.backup)
        self.assertEqual((r["code"], r["db_events"], r["backup_events"]), (1, 9, 5), r)
        self.assertIn("the ledger holds 9 event(s), the backup 5", "\n".join(r["lines"]), r)           # the sentence steps.md (C2) quotes
        Path(self.backup).write_bytes(data[: len(data) - 40])                         # the last line cut in the middle
        self.assertEqual(ledger_check.verify_backup(self.db, self.backup)["code"], 1)
        self.assertEqual(run(self.db, "verify-backup")[0], 1)

    def test_a_corrupt_backup_is_a_failure(self):
        lines = Path(self.backup).read_text().split("\n")
        lines[3] = lines[3].replace("NOTE", "NOPE") if "NOTE" in lines[3] else lines[3][:-10] + "garbage}}"
        Path(self.backup).write_text("\n".join(lines))
        self.assertEqual(ledger_check.verify_backup(self.db, self.backup)["code"], 1)
        Path(self.backup).write_bytes(b"\x00\xff not json at all\n")
        self.assertEqual(ledger_check.verify_backup(self.db, self.backup)["code"], 1)

    def test_a_backup_that_is_empty_while_the_db_is_not_is_a_failure_and_a_missing_one_is_not_checked(self):
        Path(self.backup).write_bytes(b"")
        self.assertEqual(ledger_check.verify_backup(self.db, self.backup)["code"], 1)
        os.remove(self.backup)
        self.assertEqual(ledger_check.verify_backup(self.db, self.backup)["code"], 2)

    def test_a_db_that_is_not_a_ledger_is_not_checked(self):
        text = os.path.join(self.dir.name, "n.txt")
        Path(text).write_text("x" * 300)
        self.assertEqual(run(text, "verify-backup", "--backup", self.backup)[0], 2)


class Rebuild(Fixture):
    def state_rows(self, path):
        con = raw(path)
        try:
            return [dict(r) for r in con.execute("SELECT ticket, seq, stage, sub_state, work_state, state, since FROM ticket_state ORDER BY ticket")]
        finally:
            con.close()

    def test_rebuild_makes_a_new_file_equal_to_the_original_state_and_leaves_the_input_alone(self):
        out = os.path.join(self.dir.name, "new.db")
        before = self.snapshot()
        r = ledger_check.rebuild(self.db, out)
        self.assertEqual((r["code"], r["tickets"], r["events"]), (0, 3, 9), r)
        self.assertEqual(self.state_rows(out), self.state_rows(self.db))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(sqlite3.connect(out).execute("SELECT count(*) FROM event_log").fetchone()[0], 9)
        self.assertEqual(dume.Gateway(out, backup=False, catch_up=False).checksum(), dume.Gateway(self.db, backup=False, catch_up=False).checksum())

    def test_it_never_writes_over_an_existing_file_nor_the_input_itself(self):
        existing = os.path.join(self.dir.name, "there.db")
        Path(existing).write_text("mine")
        for target in (existing, self.db):
            before = sha_of(target)
            self.assertEqual(ledger_check.rebuild(self.db, target)["code"], 2, target)
            self.assertEqual(run(self.db, "rebuild", "--out", target)[0], 2)
            self.assertEqual(sha_of(target), before)

    def test_the_command_with_out_and_without(self):
        out = os.path.join(self.dir.name, "cli.db")
        before = self.snapshot()
        code, text, _ = run(self.db, "rebuild", "--out", out)
        self.assertEqual(code, 0, text)
        self.assertTrue(os.path.isfile(out))
        code, text, _ = run(self.db, "rebuild")                                       # steps.md A4 form: a dry rebuild, nothing kept, input untouched
        self.assertEqual(code, 0, text)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(sorted(os.listdir(self.dir.name)), sorted(["copy.db", "copy.db.backup.jsonl", "cli.db"] + [f for f in os.listdir(self.dir.name) if f.endswith(("-wal", "-shm"))]))

    def test_a_damaged_state_table_in_the_input_is_told_and_the_new_file_is_right(self):
        p = os.path.join(self.dir.name, "dmg.db")
        shutil.copy(self.db, p)
        con = raw(p)
        con.execute("UPDATE ticket_state SET stage = 6 WHERE ticket='200'")
        con.commit()
        con.close()
        out = os.path.join(self.dir.name, "fixed.db")
        r = ledger_check.rebuild(p, out)
        self.assertEqual(r["code"], 1, r)                                             # the old table differed: told
        self.assertEqual(self.state_rows(out), self.state_rows(self.db))              # and the new file is the right one

    def test_hostile_empty_log(self):
        p = os.path.join(self.dir.name, "empty.db")
        dume.Gateway(p, now=lambda: T0).close()
        out = os.path.join(self.dir.name, "empty-new.db")
        r = ledger_check.rebuild(p, out)
        self.assertEqual((r["code"], r["tickets"], r["events"]), (0, 0, 0), r)
        self.assertEqual(self.state_rows(out), [])

    def test_hostile_a_log_with_a_gap_is_refused_and_no_file_is_left(self):
        p, con = self.crafted()
        con.execute("DELETE FROM event_log WHERE ticket='300' AND seq=2")
        con.commit()
        con.close()
        out = os.path.join(self.dir.name, "gap-new.db")
        r = ledger_check.rebuild(p, out)
        self.assertEqual(r["code"], 1, r)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(run(p, "rebuild", "--out", out)[0], 1)
        self.assertFalse(os.path.exists(out))

    def test_hostile_a_duplicate_event_id_is_refused_and_no_file_is_left(self):
        p, con = self.crafted()
        con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, content_sha, writer) "
                    "SELECT 'zz', 1, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, content_sha, writer FROM event_log WHERE ticket='100' AND seq=1")
        con.commit()
        con.close()
        out = os.path.join(self.dir.name, "dup-new.db")
        r = ledger_check.rebuild(p, out)
        self.assertEqual(r["code"], 1, r)
        self.assertFalse(os.path.exists(out))

    def test_a_non_ledger_input_is_not_checked(self):
        text = os.path.join(self.dir.name, "n.txt")
        Path(text).write_text("x" * 300)
        out = os.path.join(self.dir.name, "o.db")
        self.assertEqual(ledger_check.rebuild(text, out)["code"], 2)
        self.assertFalse(os.path.exists(out))


class NoSideFiles(Fixture):
    """The directory of the ledger is the same before and after each command (no -wal / -shm / journal left beside it)."""

    def listing(self):
        return sorted(os.listdir(self.dir.name))

    def test_the_fixture_is_a_wal_database(self):
        self.assertEqual(raw(self.db).execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_selfcheck_leaves_the_directory_as_it_was(self):
        before = self.listing()
        self.assertEqual(ledger_check.selfcheck(self.db)["code"], 0)
        self.assertEqual(self.listing(), before)

    def test_verify_backup_leaves_the_directory_as_it_was(self):
        Path(self.backup).write_text("")
        before = self.listing()
        ledger_check.verify_backup(self.db, self.backup)
        self.assertEqual(self.listing(), before)

    def test_rebuild_leaves_the_directory_as_it_was(self):
        other = tempfile.TemporaryDirectory(prefix="p11a4-out-")
        self.addCleanup(other.cleanup)
        before = self.listing()
        self.assertEqual(ledger_check.rebuild(self.db, os.path.join(other.name, "new.db"))["code"], 0)
        self.assertEqual(ledger_check.rebuild(self.db)["code"], 0)
        self.assertEqual(self.listing(), before)

    def test_an_unreplayed_wal_is_not_checked_not_hidden(self):
        """immutable=1 does not read a live -wal; so a ledger with frames in its -wal is reported as not checked."""
        live = sqlite3.connect(self.db)
        live.execute("PRAGMA wal_autocheckpoint = 0")
        live.execute("DELETE FROM ticket_state WHERE ticket = '100'")
        live.commit()
        self.addCleanup(live.close)
        self.assertGreater(os.path.getsize(self.db + "-wal"), 0)
        before = self.listing()
        for r in (ledger_check.selfcheck(self.db), ledger_check.verify_backup(self.db, self.backup), ledger_check.rebuild(self.db)):
            self.assertEqual(r["code"], 2, r)
            self.assertIn("wal", " ".join(r["lines"]).lower())
        self.assertEqual(self.listing(), before)


if __name__ == "__main__":
    unittest.main()


class CliOptions(Fixture):
    """The command line of A4: an option that does not belong to a command is exit 2 (not checked) and touches nothing."""
    def test_options_that_do_not_belong_are_exit_2_with_a_message_and_nothing_is_written(self):
        out = os.path.join(self.dir.name, "never.db")
        before, names = self.snapshot(), sorted(os.listdir(self.dir.name))
        for argv, said in (((self.db, "selfcheck", "--out", out), "selfcheck takes no option"),
                           ((self.db, "selfcheck", "--backup", self.backup), "selfcheck takes no option"),
                           ((self.db, "verify-backup", "--out", out), "verify-backup takes no --out"),
                           ((self.db, "rebuild", "--backup", self.backup), "rebuild takes no --backup")):
            code, text, err = run(*argv)
            self.assertEqual((code, text), (2, ""), argv)
            self.assertIn(said, err)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(sorted(os.listdir(self.dir.name)), names)

    def test_an_option_without_its_path_is_exit_2(self):
        for argv, name in (((self.db, "rebuild", "--out"), "--out"), ((self.db, "verify-backup", "--backup"), "--backup")):
            code, text, err = run(*argv)
            self.assertEqual((code, text), (2, ""), argv)
            self.assertIn(f"{name} needs a path", err)

    def test_the_three_steps_md_commands_each_exit_0_on_a_good_copy(self):
        self.assertTrue(os.path.exists(self.backup))
        for cmd in ("selfcheck", "verify-backup", "rebuild"):
            self.assertEqual(run(self.db, cmd)[0], 0, cmd)


class SeededState(unittest.TestCase):
    """C5: a ledger the seed filled (state written by seed.decide: engine, release and seed keys) must pass selfcheck and a rebuild from the log must equal the live table.
    The seed keys are a pure function of the logged events (release and title in the SEEDED event), so replay stays honest."""

    def setUp(self):
        from bifrost import seed
        self.dir = tempfile.TemporaryDirectory(prefix="p11a4-seed-")
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "shadow-copy.db")
        gw = dume.Gateway(self.db, now=lambda: T0 + 100, decide=seed.decide)
        for t, stage, rel in (("500", 4, "1.3"), ("600", 2, None)):
            ev = {"kind": "SEEDED_FROM_OLD_LEDGER", "release": rel, "title": "x", "owner": "owner", "pr": 7}
            r = gw.append(env(ticket=t, seq=1, kind="SEEDED_FROM_OLD_LEDGER", sid=f"{t}-s", stage=stage, event=ev, source="oldledger", actor="old-ledger-seed", role="Dum-E", ts=T0 + 1))
            assert r["status"] == "accepted", r
        gw.close()

    def test_the_live_state_has_the_seed_keys_the_plain_fold_lacks(self):
        con = raw(self.db)
        st = json.loads(con.execute("SELECT state FROM ticket_state WHERE ticket='500'").fetchone()[0])
        con.close()
        self.assertTrue({"engine", "release", "seed"} <= set(st), st)

    def test_selfcheck_of_a_seeded_ledger_is_ok(self):
        r = ledger_check.selfcheck(self.db)
        self.assertEqual((r["code"], r["state_differences"]), (0, []), r)

    def test_a_dry_rebuild_of_a_seeded_ledger_equals_the_live_table(self):
        r = ledger_check.rebuild(self.db)
        self.assertEqual(r["code"], 0, r)

    def test_a_rebuilt_file_keeps_the_seed_keys(self):
        out = os.path.join(self.dir.name, "new.db")
        self.assertEqual(ledger_check.rebuild(self.db, out)["code"], 0)
        con = raw(out)
        st = json.loads(con.execute("SELECT state FROM ticket_state WHERE ticket='600'").fetchone()[0])
        con.close()
        self.assertEqual((st["release"], st["seed"]["owner"], st["engine"]["state"]), (None, "owner", "2"), st)

    def test_a_real_state_difference_in_a_seeded_ledger_is_still_found(self):
        p = os.path.join(self.dir.name, "bad.db")
        shutil.copy(self.db, p)
        con = raw(p)
        con.execute("PRAGMA journal_mode = DELETE")
        con.execute("UPDATE ticket_state SET stage = 1 WHERE ticket='500'")
        con.commit()
        con.close()
        self.assertEqual(ledger_check.selfcheck(p)["code"], 1)


class PreD6SeededState(unittest.TestCase):
    """C5 on the real shadow copy (27-11): its 535 SEEDED_FROM_OLD_LEDGER events were logged before the seed copied the old row's pr, so they carry no pr key and the live seed has no pr key.
    The replay must not invent seed.pr = null for them."""

    def setUp(self):
        from bifrost import seed
        self.dir = tempfile.TemporaryDirectory(prefix="p11a4-pred6-")
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "shadow-copy.db")
        gw = dume.Gateway(self.db, now=lambda: T0 + 100, decide=seed.decide)
        ev = {"kind": "SEEDED_FROM_OLD_LEDGER", "release": "1.3", "title": "x", "owner": ""}
        r = gw.append(env(ticket="500", seq=1, kind="SEEDED_FROM_OLD_LEDGER", sid="500-s", stage=4, event=ev, source="oldledger", actor="old-ledger-seed", role="Dum-E", ts=T0 + 1))
        assert r["status"] == "accepted", r
        gw.close()
        con = raw(self.db)                                             # the live row as the seed wrote it before it copied pr: no pr key
        con.execute("PRAGMA journal_mode = DELETE")
        st = json.loads(con.execute("SELECT state FROM ticket_state WHERE ticket='500'").fetchone()[0])
        st["seed"].pop("pr", None)
        con.execute("UPDATE ticket_state SET state = ? WHERE ticket='500'", (json.dumps(st, sort_keys=True, separators=(",", ":")),))
        con.commit()
        con.close()

    def test_selfcheck_of_a_pre_d6_seeded_ledger_is_ok(self):
        r = ledger_check.selfcheck(self.db)
        self.assertEqual((r["code"], r["state_differences"]), (0, []), r)

    def test_a_dry_rebuild_of_a_pre_d6_seeded_ledger_equals_the_live_table(self):
        self.assertEqual(ledger_check.rebuild(self.db)["code"], 0)
