"""entry_facts --kv: the ledger facts (stage by name, Ready hash, tickets in stages 2-4, dependency merged) come from rows = {ticket: row dict} of the KV; facts the KV row does not hold are 'not checked'. Nothing is opened but the KV."""
import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from unittest import mock

from bifrost import entry_facts as ef, kv_ledger

BODIES = {"1233": "Fix `engine/bifrost/a.py`.\nDepends on: #7\n", "5": "Edit `engine/bifrost/b.py` and `engine/bifrost/a.py`.\n", "6": "no files named"}


def rows(**kw):
    return {"7": {"stage": 5, "stage_numbering": 2}, "1233": {"stage": 2, "stage_numbering": 2, "ready_hash": "h1"}, "5": {"stage": 2, "stage_numbering": 2}, "6": {"stage": 3, "stage_numbering": 2}, "9": {"stage": 1, "stage_numbering": 2}, **kw}


class Stub:
    def __init__(self, r, failed=None):
        self.r, self.failed, self.closed, self.n = r, failed or {}, False, 0

    def rows(self):
        self.n += 1
        return self.r

    def failed_lines(self):
        return kv_ledger.failed_lines(self.failed)

    def close(self):
        self.closed = True


class Pure(unittest.TestCase):
    def test_ledger_facts_stage_by_name_and_ready_hash(self):
        led, pk, rh = ef.kv_ledger_facts(rows(), "1233")
        self.assertEqual((led["state"], rh), ("Build", "h1"))
        self.assertTrue(ef.isnc(led["last_events"]) and ef.isnc(led["body_hash"]) and ef.isnc(pk))

    def test_a_row_without_ready_hash_is_not_checked_never_guessed(self):
        self.assertTrue(ef.isnc(ef.kv_ledger_facts(rows(), "5")[2]))

    def test_a_ticket_with_no_row_is_not_checked(self):
        led, pk, rh = ef.kv_ledger_facts(rows(), "404")
        self.assertTrue(all(ef.isnc(v) for v in (led["state"], led["last_events"], led["body_hash"], pk, rh)))

    def test_merged_is_engine_stage_5_or_more(self):
        self.assertIs(ef.kv_merged(rows(), "7"), True)
        self.assertIs(ef.kv_merged(rows(), "6"), False)
        self.assertTrue(ef.isnc(ef.kv_merged(rows(), "404")))

    def test_busy_is_engine_2_to_4_without_the_ticket_in_ticket_order(self):
        self.assertEqual(ef.kv_busy(rows(), "1233"), [("5", 2), ("6", 3)])

    def test_gather_kv_reads_ledger_facts_from_rows(self):
        f = ef.gather("1233", "ts", "/nonexistent", None, None, BODIES, None, None, "no board", kv=rows())
        self.assertEqual(f["ledger"]["state"], "Build")
        self.assertEqual(f["five_hash"]["ready"], "h1")
        self.assertEqual(f["depends_on"], [{"ticket": "7", "merged": True}])
        self.assertEqual([b["ticket"] for b in f["busy"]], ["5", "6"])

    def test_gather_kv_busy_lists_bodies_and_names_a_missing_body(self):
        f = ef.gather("1233", "ts", "/nonexistent", None, None, BODIES, None, None, "no board", kv=rows())
        self.assertEqual(f["busy"][0], {"ticket": "5", "stage": 2, "files": ["engine/bifrost/a.py", "engine/bifrost/b.py"]})
        f = ef.gather("1233", "ts", "/nonexistent", None, None, {"1233": BODIES["1233"]}, None, None, "no board", kv=rows())
        self.assertTrue(ef.isnc(f["busy"]) and "5, 6" in f["busy"])


class Read(unittest.TestCase):
    def test_kv_read_returns_rows_once(self):
        s = Stub(rows())
        r, lines = ef.kv_read(s)
        self.assertEqual((r, lines, s.n), (rows(), [], 1))

    def test_failed_key_and_out_of_range_stage_are_listed(self):
        r, lines = ef.kv_read(Stub(rows(**{"8": {"stage": 12, "stage_numbering": 2}}), {"3": "TimeoutError"}))
        self.assertEqual(lines, ["NOT CHECKED: read of ticket 3 failed: TimeoutError", "NOT CHECKED: ticket 8: KV stage 12 is not in 0..6"])


class Cli(unittest.TestCase):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = ef.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def base(self, *more):
        self.d = tempfile.mkdtemp()
        return ["--repo", "/nonexistent", "--ticket", "1233", "--out", self.d, "--ts", "t", *more]

    def test_kv_with_ledger_is_refused_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", side_effect=AssertionError), mock.patch.object(sqlite3, "connect", side_effect=AssertionError):
            rc, _o, e = self.run_main(self.base("--kv", "--ledger", "x.db"))
        self.assertEqual((rc, e.strip()), (2, kv_ledger.REFUSAL))

    def test_not_checked_open_is_one_line_and_exit_2_without_sqlite(self):
        with mock.patch.object(kv_ledger, "open_live", side_effect=kv_ledger.NotChecked("NOT CHECKED: no NATS")), mock.patch.object(sqlite3, "connect", side_effect=AssertionError):
            rc, _o, e = self.run_main(self.base("--kv"))
        self.assertEqual((rc, e.strip()), (2, "NOT CHECKED: no NATS"))

    def test_failed_key_is_exit_2_and_writes_nothing(self):
        s = Stub(rows(), {"3": "TimeoutError"})
        with mock.patch.object(kv_ledger, "open_live", return_value=s), mock.patch.object(sqlite3, "connect", side_effect=AssertionError):
            rc, _o, e = self.run_main(self.base("--kv"))
        self.assertEqual(rc, 2)
        self.assertIn("read of ticket 3 failed", e)
        self.assertTrue(s.closed)
        import os
        self.assertEqual(os.listdir(self.d), [])

    def test_kv_run_writes_facts_json_from_rows(self):
        import os
        s = Stub(rows())
        with mock.patch.object(kv_ledger, "open_live", return_value=s), mock.patch.object(sqlite3, "connect", side_effect=AssertionError):
            rc, o, _e = self.run_main(self.base("--kv"))
        self.assertIn(rc, (0, 1))
        f = json.load(open(os.path.join(self.d, "1233", "facts.json")))
        self.assertEqual((f["ledger"]["state"], f["five_hash"]["ready"], s.n, s.closed), ("Build", "h1", 1, True))

    def test_without_kv_the_ledger_is_still_required(self):
        rc, _o, _e = self.run_main(self.base())
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
