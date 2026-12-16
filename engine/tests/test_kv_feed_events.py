"""feed_events --kv: the DRY plan over rows = {ticket: KV row dict} and the caller's collector events (a json list; the tool never polls). Nothing is opened to write, no ledger copy. No bucket stand-in: run_kv takes a plain stub with rows()/failed_lines()."""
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
import feed_events as fe  # noqa: E402


def e(name, ticket="1", **more):
    return dict(event_id="github:%s:%s" % (name, ticket), source="github", source_id="%s:%s" % (name, ticket), name=name, ticket=ticket, head_sha="h" * 40, actor="x", time="2026-11-28T08:00:00+04:00", result="pass", evidence=None, outside_pipeline=False, **more)


def plan(rows, events):
    return fe.kv_plan(rows, events)


def moves(out):
    return [(m["ticket"], m["event"], m["frm"], m["to"], m["sub"]) for m in out["moves"]]


class Pure(unittest.TestCase):
    def test_merged_moves_a_pr_open_row_to_kv_7(self):
        out = plan({"1": {"stage": 3, "stage_numbering": 2}}, [e("MERGED")])
        self.assertEqual(moves(out), [("1", "MERGED", 3, 5, None)])
        self.assertEqual(out["not_checked"], [])

    def test_merged_from_ready_to_merge_and_from_not_started(self):
        out = plan({"1": {"stage": 4, "sub_state": "ready_to_merge", "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2}}, [e("MERGED", "1"), e("MERGED", "2")])
        self.assertEqual([(m[0], m[3]) for m in moves(out)], [("1", 5), ("2", 5)])

    def test_release_check_passed_moves_merged_to_released(self):
        self.assertEqual(moves(plan({"1": {"stage": 5, "stage_numbering": 2}}, [e("RELEASE_CHECK_PASSED")])), [("1", "RELEASE_CHECK_PASSED", 5, 6, None)])

    def test_merge_failed_is_rework_and_keeps_the_kv_stage(self):
        self.assertEqual(moves(plan({"1": {"stage": 4, "stage_numbering": 2, "sub_state": "ready_to_merge"}}, [e("MERGE_FAILED")])), [("1", "MERGE_FAILED", 4, 4, "rework")])

    def test_pr_reverted_depends_on_the_stage(self):
        out = plan({"1": {"stage": 5, "stage_numbering": 2}, "2": {"stage": 6, "stage_numbering": 2, "release": "v1"}}, [e("PR_REVERTED", "1"), e("PR_REVERTED", "2")])
        self.assertEqual(moves(out), [("1", "PR_REVERTED", 5, 2, None)])
        self.assertEqual(out["no_move"], 1)

    def test_events_of_one_ticket_chain_on_the_working_copy_and_the_input_is_not_changed(self):
        rows = {"1": {"stage": 3, "stage_numbering": 2}}
        before = json.dumps(rows)
        out = plan(rows, [e("MERGED"), e("RELEASE_CHECK_PASSED")])
        self.assertEqual([(m[2], m[3]) for m in moves(out)], [(3, 5), (5, 6)])
        self.assertEqual(json.dumps(rows), before)

    def test_a_same_stage_event_is_no_move(self):
        out = plan({"1": {"stage": 5, "stage_numbering": 2}}, [e("RELEASE_PUBLISHED"), e("RELEASE_CHECK_FAILED"), e("HEAD_CHANGED")])
        self.assertEqual((moves(out), out["no_move"], out["outside"]), ([], 2, 1))      # HEAD_CHANGED has no row at engine 5

    def test_an_event_with_no_matching_stage_is_outside_the_pipeline_and_moves_nothing(self):
        out = plan({"1": {"stage": 1, "stage_numbering": 2}}, [e("RELEASE_CHECK_PASSED"), e("MERGE_QUEUED", "9")])
        self.assertEqual((moves(out), out["outside"]), ([], 2))

    def test_ticket_created_with_no_row_is_not_checked_there_is_no_create_path(self):
        out = plan({}, [e("TICKET_CREATED", "5")])
        self.assertEqual(moves(out), [])
        self.assertTrue(any("ticket 5" in x and "create" in x for x in out["not_checked"]))

    def test_triggers_facts_unknown_names_and_ticket_less_are_counted_never_planned(self):
        out = plan({"1": {"stage": 3, "stage_numbering": 2}}, [e("READY_FOR_QA"), e("PICKUP_REQUESTED"), e("CI_RESULT"), e("TAG_CREATED"), e("SOMETHING_NEW"), e("MERGED", None)])
        self.assertEqual(moves(out), [])
        self.assertEqual((out["trigger"], out["fact"], out["not_in_list"], out["ticket_less"]), ({"READY_FOR_QA": 1, "PICKUP_REQUESTED": 1}, {"CI_RESULT": 1, "TAG_CREATED": 1}, {"SOMETHING_NEW": 1}, {"MERGED": 1}))

    def test_issue_closed_is_listed_for_the_closed_log_and_moves_nothing(self):
        out = plan({"1": {"stage": 3, "stage_numbering": 2}}, [e("ISSUE_CLOSED")])
        self.assertEqual((moves(out), [c["ticket"] for c in out["closed_by_hand"]], out["outside"]), ([], ["1"], 1))      # recorded outside the pipeline, state stays

    def test_body_changed_same_hash_is_body_same(self):
        out = plan({"1": {"stage": 1, "stage_numbering": 2, "ready_hash": "aa"}}, [e("BODY_CHANGED", body_hash="aa")])
        self.assertEqual((out["body_same"], moves(out)), (1, []))

    def test_body_changed_at_stage_1_goes_back_to_0_and_in_flight_does_not_move(self):
        out = plan({"1": {"stage": 1, "stage_numbering": 2, "ready_hash": "aa"}, "2": {"stage": 2, "stage_numbering": 2, "ready_hash": "aa"}, "3": {"stage": 5, "stage_numbering": 2, "ready_hash": "aa"}}, [e("BODY_CHANGED", t, body_hash="bb") for t in "123"])
        self.assertEqual(moves(out), [("1", "BODY_CHANGED", 1, 0, None)])
        self.assertEqual((out["no_move"], out["body_ignored"]), (1, {"stage_5": 1}))

    def test_body_changed_without_ready_hash_in_the_row_is_not_checked(self):
        out = plan({"1": {"stage": 1, "stage_numbering": 2}}, [e("BODY_CHANGED", body_hash="bb")])
        self.assertEqual(moves(out), [])
        self.assertTrue(any("ticket 1" in x and "ready_hash" in x for x in out["not_checked"]))

    def test_stage_outside_range_and_pair_outside_the_rules_are_not_checked_and_not_planned(self):
        out = plan({"1": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 1, "sub_state": "qa", "stage_numbering": 2}, "3": {"stage": 3, "stage_numbering": 2}}, [e("MERGED", "1"), e("MERGED", "2"), e("MERGED", "3")])
        self.assertEqual(moves(out), [("3", "MERGED", 3, 5, None)])
        self.assertEqual(len([x for x in out["not_checked"] if x.startswith("NOT CHECKED: ticket")]), 2)

    def test_line_says_dry_and_counts(self):
        out = plan({"1": {"stage": 3, "stage_numbering": 2}}, [e("MERGED"), e("READY_FOR_QA")])
        ln = fe.kv_line(out)
        self.assertTrue(ln.startswith("feed kv events=2 moves=1 "), ln)
        self.assertTrue(ln.endswith("dry-run"), ln)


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
    def test_failed_key_is_listed_first(self):
        out = fe.run_kv(Stub({"1": {"stage": 3, "stage_numbering": 2}}, {"2": "ConnectionError"}), [e("MERGED")])
        self.assertEqual(out["not_checked"][0], "NOT CHECKED: read of ticket 2 failed: ConnectionError")
        self.assertEqual(len(out["moves"]), 1)

    def test_rows_are_read_once(self):
        s = Stub({"1": {"stage": 3, "stage_numbering": 2}})
        s.rows = mock.Mock(return_value={"1": {"stage": 3, "stage_numbering": 2}})
        fe.run_kv(s, [e("MERGED")])
        s.rows.assert_called_once_with()


def boom(*a, **k):
    raise AssertionError("opened")


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.ev = os.path.join(self.d.name, "ev.json")

    def put(self, events):
        with open(self.ev, "w") as f:
            json.dump(events, f)

    def run_main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fe.main(args)
        return rc, out.getvalue(), err.getvalue()

    def test_kv_with_db_is_refused_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--db", "x.db", "--events", self.ev])
        self.assertEqual((rc, out, err.strip()), (2, "", kv_ledger.REFUSAL))

    def test_apply_with_kv_is_not_built(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--apply", "--events", self.ev])
        self.assertEqual((rc, out, err.strip()), (2, "", "NOT CHECKED: --apply is not built for --kv"))

    def test_not_checked_from_open_live_is_one_line_exit_2_no_db_fallback(self):
        self.put([])
        line = "NOT CHECKED: live KV not reachable: test"
        op = mock.Mock(side_effect=kv_ledger.NotChecked(line))
        with mock.patch.object(kv_ledger, "open_live", op), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--events", self.ev])
        self.assertEqual((rc, err.strip()), (2, line))
        op.assert_called_once_with(by="feed-events")

    def test_no_events_file_is_not_checked_and_the_kv_is_not_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom):
            rc, out, err = self.run_main(["--kv"])
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED: --events not given", out + err)
            open(self.ev, "w").write("{not json")
            rc, out, err = self.run_main(["--kv", "--events", self.ev])
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED: the events file could not be read", out + err)

    def test_full_run_lists_failed_key_out_of_range_row_and_exits_2(self):
        self.put([e("MERGED", "1"), e("MERGED", "2")])
        stub = Stub({"1": {"stage": 3, "stage_numbering": 2}, "2": {"stage": 9, "stage_numbering": 2}}, {"3": "X"})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--events", self.ev])
        self.assertEqual(rc, 2)
        self.assertTrue(stub.closed)
        self.assertIn("NOT CHECKED: read of ticket 3 failed: X", out)
        self.assertIn("ticket 2: KV stage 9", out)
        self.assertIn("plan: ticket 1 MERGED move KV 3 -> 5", out)

    def test_clean_run_exits_0_and_writes_nothing(self):
        self.put([e("MERGED")])
        stub = Stub({"1": {"stage": 3, "stage_numbering": 2}})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--events", self.ev])
        self.assertEqual((rc, err), (0, ""), out)
        self.assertIn("dry-run", out)
        self.assertEqual(os.listdir(self.d.name), ["ev.json"])

    def test_without_kv_the_old_arguments_are_still_required(self):
        for args in (["--repo", "o/n"], []):      # row 2336 slice 7: the SQLite --db path is gone, so without --kv the run is NOT CHECKED (rc 2) and nothing is opened
            rc, out, err = self.run_main(args)
            self.assertEqual(rc, 2, args)
            self.assertIn("NOT CHECKED: --kv is required", out)


if __name__ == "__main__":
    unittest.main()
