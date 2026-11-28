"""P11 cutover fixes: the ledger path is escaped when it is opened read-only (? # % in a directory name), and a title that cannot be stored refuses the whole list."""
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000


def rows(*titles):
    return [{"row": 1701 + n, "title": t} for n, t in enumerate(titles)]


class CutoverFixes(unittest.TestCase):
    def setUp(self):
        from bifrost import cutover
        self.cutover = cutover
        self.dir = tempfile.TemporaryDirectory(prefix="p11f-")
        self.addCleanup(self.dir.cleanup)
        self.list = os.path.join(self.dir.name, "list.json")

    def put(self, rs):
        Path(self.list).write_text(json.dumps(rs), encoding="utf-8")      # ensure_ascii: a lone surrogate is written as \ud800 and read back as one

    def cmd(self, ledger, *more):
        out = io.StringIO()
        return self.cutover.main([ledger, self.list, *more], out=out), out.getvalue()

    def test_a_ledger_path_with_query_fragment_and_percent_works_dry_and_apply(self):
        d = Path(self.dir.name) / "a?b#c%d"
        d.mkdir()
        ledger = str(d / "ledger.db")
        self.put(rows("one", "two", "three"))
        self.assertEqual(self.cmd(ledger, "--apply", "--now", str(T0))[0], 0)
        self.assertTrue(os.path.isfile(ledger))
        code, text = self.cmd(ledger)                                     # the ledger is there now: the dry run opens it read-only
        self.assertEqual(code, 0, text)
        self.assertIn("dry run: 3 rows, 0 refused", text)
        code, text = self.cmd(ledger, "--apply", "--now", str(T0))        # a second apply opens it too, and adds nothing
        self.assertEqual(code, 0, text)
        self.assertIn("0 created, 3 there before", text)
        self.assertEqual(sorted(os.listdir(self.dir.name)), ["a?b#c%d", "list.json"])   # no stray file made by a cut-off path

    def test_a_lone_surrogate_title_in_the_middle_refuses_the_whole_list(self):
        self.put(rows("one", "\ud800", "three"))
        ledger = os.path.join(self.dir.name, "ledger.db")
        for extra in ((), ("--apply", "--now", str(T0))):
            code, text = self.cmd(ledger, *extra)
            self.assertEqual(code, 1, text)                               # the same exit as a row with no number
            self.assertIn("refused: 1702: the title cannot be stored (UnicodeEncodeError)", text)
            self.assertFalse(os.path.exists(ledger), "no ledger made, no event written")

    def test_the_refusal_exit_is_the_one_of_a_row_with_no_number(self):
        self.put(rows("one") + [{"title": "no number"}])
        self.assertEqual(self.cmd(os.path.join(self.dir.name, "x.db"), "--apply")[0], 1)

    def test_a_refused_title_writes_nothing_into_an_existing_ledger(self):
        ledger = os.path.join(self.dir.name, "ledger.db")
        self.put(rows("one"))
        self.assertEqual(self.cmd(ledger, "--apply", "--now", str(T0))[0], 0)
        self.put(rows("one", "\ud800", "three"))
        self.assertEqual(self.cmd(ledger, "--apply", "--now", str(T0))[0], 1)
        from bifrost import dume
        gw = dume.Gateway(ledger, now=lambda: T0)
        try:
            self.assertEqual(gw.con.execute("SELECT count(*) FROM event_log").fetchone()[0], 1)
        finally:
            gw.close()

    def test_only_the_bad_title_is_named_when_the_first_and_last_rows_are_bad_too(self):
        envs, bad = self.cutover.envelopes(rows("\ud800", "ok", "\udfff"), T0)
        self.assertEqual([b[0] for b in bad], ["1701", "1703"])
        self.assertEqual(len(envs), 1)

    def test_unicode_titles_are_still_accepted(self):
        self.put(rows("café", "中文", "\U0001f600 emoji"))
        ledger = os.path.join(self.dir.name, "ledger.db")
        code, text = self.cmd(ledger, "--apply", "--now", str(T0))
        self.assertEqual(code, 0, text)
        self.assertIn("3 created", text)

    def test_a_missing_or_non_text_title_is_as_before(self):
        envs, bad = self.cutover.envelopes([{"row": 1701}, {"row": 1702, "title": None}, {"row": 1703, "title": 5}], T0)
        self.assertEqual(bad, [])
        self.assertEqual([e["event"]["title"] for e in envs], [None, None, None])


class CutoverDeepList(unittest.TestCase):
    """P11-19: a list nested too deep for the JSON reader cannot be run (exit 2), it does not end in a traceback (exit 1, the code of a refused list)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p11d-")
        self.addCleanup(self.dir.cleanup)
        self.list = os.path.join(self.dir.name, "list.json")
        self.ledger = os.path.join(self.dir.name, "ledger.db")

    def run_cli(self, text, *more):
        Path(self.list).write_text(text, encoding="utf-8")
        r = subprocess.run([sys.executable, "-m", "bifrost.cutover", self.ledger, self.list, *more], cwd=str(ENGINE), capture_output=True, text=True,
                           env=dict(os.environ, PYTHONPATH=str(ENGINE)))
        return r.returncode, r.stdout + r.stderr

    def test_a_list_100000_deep_exits_2_with_a_message_and_writes_nothing(self):
        for extra in ((), ("--apply", "--now", str(T0))):
            code, text = self.run_cli("[" * 100000, *extra)
            self.assertEqual(code, 2, text)
            self.assertIn("nested too deep: " + self.list, text)
            self.assertNotIn("Traceback", text)
            self.assertFalse(os.path.exists(self.ledger))

    def test_a_list_10000_deep_exits_2_too_closed_or_open(self):
        code, text = self.run_cli("[" * 10000)
        self.assertEqual(code, 2, text)
        code, text = self.run_cli("[" * 10000 + "]" * 10000)
        self.assertEqual(code, 2, text)
        self.assertIn("nested too deep", text)

    def test_a_deep_object_exits_2_too(self):
        code, text = self.run_cli('{"a":' * 10000 + "1" + "}" * 10000)
        self.assertEqual(code, 2, text)

    def test_the_cap_is_100_levels_whatever_the_python(self):
        code, text = self.run_cli("[" * 100 + "1" + "]" * 100)
        self.assertEqual(code, 1, text)                                # read, then refused as a row: the scan does not stop it
        code, text = self.run_cli("[" * 101 + "1" + "]" * 101)
        self.assertEqual(code, 2, text)
        code, text = self.run_cli('["' + "[" * 500 + '"]')            # brackets inside a string do not count
        self.assertEqual(code, 1, text)

    def test_a_normal_list_is_read_and_a_shallow_nested_row_is_refused_as_before(self):
        self.assertEqual(self.run_cli(json.dumps([{"row": 1701, "title": "one"}]), "--apply", "--now", str(T0))[0], 0)
        code, text = self.run_cli(json.dumps([[[[1]]]]))
        self.assertEqual(code, 1, text)
        self.assertIn("the row has no number", text)

    def test_load_names_the_path_in_the_error(self):
        from bifrost import cutover
        Path(self.list).write_text("[" * 100000, encoding="utf-8")
        with self.assertRaises(ValueError) as cm:
            cutover.load(self.list)
        self.assertIn(self.list, str(cm.exception))


class CutoverDryRunLeavesBehind(unittest.TestCase):
    """P11-20: the dry run opens an existing ledger read-only (mode=ro). In WAL mode that may create ledger.db-wal (0 bytes) and ledger.db-shm (the 32 KiB
    wal index, no ledger content). It never changes the ledger bytes and never writes an event. immutable=1 would avoid the files but ignore a live -wal."""

    def setUp(self):
        from bifrost import cutover, dume
        self.cutover, self.dume = cutover, dume
        self.dir = tempfile.TemporaryDirectory(prefix="p11w-")
        self.addCleanup(self.dir.cleanup)
        self.list = os.path.join(self.dir.name, "list.json")
        self.ledger = os.path.join(self.dir.name, "ledger.db")
        Path(self.list).write_text(json.dumps(rows("one", "two", "three")), encoding="utf-8")

    def cmd(self, *more):
        out = io.StringIO()
        return self.cutover.main([self.ledger, self.list, *more], out=out), out.getvalue()

    def sha(self):
        return hashlib.sha256(Path(self.ledger).read_bytes()).hexdigest()

    def events(self):
        con = sqlite3.connect("file:" + urllib.parse.quote(self.ledger) + "?mode=ro", uri=True)
        try:
            return con.execute("SELECT count(*), coalesce(max(id), 0) FROM event_log").fetchone(), con.execute("SELECT count(*) FROM rejected").fetchone()[0]
        finally:
            con.close()

    def test_a_dry_run_on_an_existing_ledger_leaves_the_ledger_bytes_and_events_alone(self):
        self.assertEqual(self.cmd("--apply", "--now", str(T0))[0], 0)
        sha, ev = self.sha(), self.events()
        for _ in range(2):
            code, text = self.cmd()
            self.assertEqual(code, 0, text)
            self.assertEqual(self.sha(), sha)
            self.assertEqual(self.events(), ev)                           # no event, no rejected row
        names = set(os.listdir(self.dir.name))
        self.assertEqual(names - {"ledger.db-wal", "ledger.db-shm"}, {"list.json", "ledger.db", "ledger.db.backup.jsonl"})   # an extra file would show
        wal = os.path.join(self.dir.name, "ledger.db-wal")
        if os.path.exists(wal):
            self.assertEqual(os.path.getsize(wal), 0, "a -wal made by a dry run holds nothing")

    def test_a_dry_run_counts_rows_of_a_live_wal_that_is_not_in_the_db_file_yet(self):
        self.assertEqual(self.cmd("--apply", "--now", str(T0))[0], 0)
        gw = self.dume.Gateway(self.ledger, now=lambda: T0)
        try:
            gw.con.execute("PRAGMA wal_autocheckpoint = 0")
            res = gw.append({"ticket": "1800", "seq": 1, "source": "other", "source_id": "1800", "stage": 0, "actor": "cutover", "role": "Engine", "ts": T0,
                             "event": {"kind": "TICKET_CREATED", "active_sprint": True, "title": "x"}})
            self.assertEqual(res["status"], "accepted", res)
            self.assertGreater(os.path.getsize(os.path.join(self.dir.name, "ledger.db-wal")), 0, "the row is in the -wal only")
            Path(self.list).write_text(json.dumps(rows("one") + [{"row": 1800, "title": "n"}]), encoding="utf-8")
            code, text = self.cmd()
            self.assertEqual(code, 1, text)                               # 1800 has an event that is not the cutover's: seen only if the -wal is read
            self.assertIn("refused: 1800: the ticket has events in the ledger that are not the cutover's", text)
        finally:
            gw.close()


if __name__ == "__main__":
    unittest.main()
