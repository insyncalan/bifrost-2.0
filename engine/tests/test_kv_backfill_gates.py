"""backfill_gates --kv: the stage-5 tickets are the KV rows at engine stage 5 (KV 7); the plan is pure over rows = {ticket: row dict} and the GitHub facts file; DRY ONLY.
The events the tool would write have no field in the KV row: they are listed as 'would record' lines, said NOT CHECKED as to their home. Nothing is opened, nothing is written."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import backfill_gates as b  # noqa: E402

HEAD, MERGE = "a" * 40, "c" * 40
NOHOME = "NOT CHECKED: the events would record have no field in the KV row yet: nothing is written"


def pr(n=101, ticket="1500", head=HEAD, comments=None, checks=None, **kw):
    p = {"number": n, "ticket": ticket, "title": "Row %s: x" % ticket, "head": {"sha": head, "ref": "row-%s" % ticket}, "user": {"login": "author"}, "merged": True,
         "merged_by": {"login": "mergify[bot]"}, "merge_commit_sha": MERGE, "merged_at": "2026-11-20T10:00:00Z", "comments": comments or [], "check_runs": checks or []}
    p.update(kw)
    return p


def cm(i, body, at="2026-11-20T09:00:00Z"):
    return {"id": i, "user": {"login": "reader"}, "body": body, "created_at": at}


def run_(i, concl="success"):
    return {"id": i, "name": "Tests", "head_sha": HEAD, "status": "completed", "conclusion": concl, "completed_at": "2026-11-20T09:30:00Z", "html_url": "https://x/%d" % i}


FULL = lambda t="1500", n=101: pr(n, t, comments=[cm(7, "READ %d aaaaaaaa APPROVE (Hawkeye)" % n)], checks=[run_(9)])      # noqa: E731


class Pure(unittest.TestCase):
    def test_only_rows_at_engine_5_are_touched(self):
        rows = {"1500": {"stage": 5, "stage_numbering": 2}, "1501": {"stage": 4, "stage_numbering": 2}, "1502": {"stage": 6, "stage_numbering": 2}, "1503": {"stage": 2, "stage_numbering": 2}}
        jobs, rep, outside = b.kv_plan(rows, [FULL("1500"), FULL("1501", 102)])
        self.assertEqual([t for t, _ in jobs], ["1500"])
        self.assertEqual((rep["not_at_stage_5"], outside), (["1501"], {}))

    def test_full_facts_give_merged_read_and_ci(self):
        jobs, rep, _ = b.kv_plan({"1500": {"stage": 5, "stage_numbering": 2}}, [FULL()])
        self.assertEqual(rep["tickets"]["1500"]["events"], ["MERGED", "QA_CHECK_RESULT", "CI_RESULT"])
        self.assertEqual(rep["tickets"]["1500"]["not_checked"], [])

    def test_a_missing_fact_is_not_checked_never_a_pass(self):
        _, rep, _ = b.kv_plan({"1500": {"stage": 5, "stage_numbering": 2}}, [pr(checks=[run_(9)])])
        t = rep["tickets"]["1500"]
        self.assertEqual(t["events"], ["MERGED", "CI_RESULT"])
        self.assertTrue(any("no READ line" in x for x in t["not_checked"]))

    def test_no_merged_pr_is_listed(self):
        _, rep, _ = b.kv_plan({"1500": {"stage": 5, "stage_numbering": 2}}, [])
        self.assertIn("PR none found", rep["tickets"]["1500"]["not_checked"][0])

    def test_skip_leaves_the_ticket_alone(self):
        jobs, rep, _ = b.kv_plan({"1500": {"stage": 5, "stage_numbering": 2}}, [FULL()], {"1500"})
        self.assertEqual((jobs, rep["tickets"]["1500"]["not_checked"]), ([], ["skipped by --skip"]))

    def test_several_prs_list_pr_null(self):
        _, rep, _ = b.kv_plan({"1500": {"stage": 5, "stage_numbering": 2}}, [FULL(n=101), FULL(n=102)])
        self.assertEqual((rep["tickets"]["1500"]["pr"], rep["tickets"]["1500"]["prs"]), (None, [101, 102]))

    def test_a_bad_pr_is_listed(self):
        _, rep, _ = b.kv_plan({"1500": {"stage": 5, "stage_numbering": 2}}, [dict(pr(), merged_at="nope")])
        self.assertEqual(len(rep["bad_prs"]), 1)

    def test_stage_out_of_range_and_pair_outside_the_rules_are_outside(self):
        rows = {"1": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2, "sub_state": "qa"}, "3": {"stage": "x", "stage_numbering": 2}, "4": {"stage": 5, "stage_numbering": 2}}
        jobs, _, outside = b.kv_plan(rows, [FULL("4")])
        self.assertEqual((sorted(outside), [t for t, _ in jobs]), (["1", "2", "3"], ["4"]))

    def test_would_record_lines_name_the_event_and_the_source_id(self):
        jobs, _, _ = b.kv_plan({"1500": {"stage": 5, "stage_numbering": 2}}, [FULL()])
        lines = b.would_record_lines(jobs)
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("would record: ticket 1500 MERGED pr 101 source_id pr:101:merged:%s" % MERGE))
        self.assertTrue(all(x.startswith("would record: ticket 1500 ") for x in lines))

    def test_the_input_rows_are_not_changed(self):
        rows = {"1500": {"stage": 5, "stage_numbering": 2}}
        before = json.dumps(rows)
        b.kv_plan(rows, [FULL()])
        self.assertEqual(json.dumps(rows), before)


class Stub:
    def __init__(self, rows, failed=None):
        self._rows, self.failed = rows, failed or {}
        self.closed = False

    def rows(self):
        return self._rows

    def failed_lines(self):
        return kv_ledger.failed_lines(self.failed)

    def close(self):
        self.closed = True


class RunKv(unittest.TestCase):
    def test_failed_key_and_outside_rows_are_listed(self):
        out = b.run_kv(Stub({"1": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 5, "stage_numbering": 2}}, {"3": "ConnectionError"}), [FULL("2")])
        self.assertIn("NOT CHECKED: read of ticket 3 failed: ConnectionError", out["not_checked"])
        self.assertTrue(any("ticket 1: KV stage 9" in x for x in out["not_checked"]))
        self.assertEqual(len(out["would_record"]), 3)


def boom(*a, **k):
    raise AssertionError("opened")


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.gh = os.path.join(self.d.name, "gh.json")
        with open(self.gh, "w") as f:
            json.dump({"prs": [FULL()]}, f)

    def run_main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = b.main(args)
        return rc, out.getvalue(), err.getvalue()

    def test_kv_with_db_is_refused_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--db", "x.db", "--github-json", self.gh])
        self.assertEqual((rc, out, err.strip()), (2, "", kv_ledger.REFUSAL))

    def test_not_checked_from_open_live_is_one_line_exit_2_no_db_fallback(self):
        line = "NOT CHECKED: live KV not reachable: test"
        op = mock.Mock(side_effect=kv_ledger.NotChecked(line))
        with mock.patch.object(kv_ledger, "open_live", op), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--github-json", self.gh])
        self.assertEqual((rc, out, err.strip()), (2, "", line))
        op.assert_called_once_with(by="backfill-gates")

    def test_apply_with_kv_is_not_built(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--apply", "--github-json", self.gh])
        self.assertEqual((rc, err.strip()), (2, "NOT CHECKED: --apply is not built for --kv"))

    def test_without_the_facts_file_is_a_usage_error_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom):
            with self.assertRaises(SystemExit) as c:
                self.run_main(["--kv"])
        self.assertEqual(c.exception.code, 2)

    def test_an_unreadable_facts_file_is_exit_2_before_the_kv_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom):
            rc, out, err = self.run_main(["--kv", "--github-json", os.path.join(self.d.name, "none.json")])
        self.assertEqual(rc, 2)
        self.assertIn("input", out)

    def test_clean_dry_run_lists_would_record_and_the_no_home_note_exit_0(self):
        stub = Stub({"1500": {"stage": 5, "stage_numbering": 2}})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--github-json", self.gh])
        self.assertEqual((rc, err), (0, ""))
        self.assertTrue(stub.closed)
        rep = json.loads(out)
        self.assertEqual((rep["applied"], rep["kv"], len(rep["would_record"]), rep["no_home"]), (False, True, 3, NOHOME))

    def test_failed_key_exits_2(self):
        stub = Stub({"1500": {"stage": 5, "stage_numbering": 2}}, {"9": "X"})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub):
            rc, out, err = self.run_main(["--kv", "--github-json", self.gh])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: read of ticket 9 failed: X", json.loads(out)["not_checked"])

    def test_neither_db_nor_kv_is_a_usage_error(self):
        with self.assertRaises(SystemExit):
            self.run_main(["--github-json", self.gh])


class TheKvOnlyTool(unittest.TestCase):
    """AP11 of row 1879: --db is refused with exit 2 and writes nothing, and the tool imports no sqlite3."""

    def test_db_is_refused_and_no_sqlite_is_imported(self):
        with tempfile.TemporaryDirectory() as d:
            path, gh = os.path.join(d, "x.sqlite"), os.path.join(d, "gh.json")
            for args in (["--db", path, "--github-json", gh], ["--kv", "--db", path, "--github-json", gh]):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()) as out:
                    try:
                        rc = b.main(args)
                    except SystemExit as e:
                        rc = e.code
                self.assertEqual(rc, 2, args)
                self.assertEqual(out.getvalue(), "", args)
                self.assertEqual(os.listdir(d), [], args)                 # nothing created: no database file, no github file
        self.assertNotIn("sqlite3", vars(b))
        self.assertNotIn("sqlite3", open(b.__file__).read())


if __name__ == "__main__":
    unittest.main()
