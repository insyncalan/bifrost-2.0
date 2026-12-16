"""Row 2336 (retire the SQLite path), slice 1: tools/ledger_recompute_daily.py loses --db (refused with one named line, exit 2) and with it the last caller of ledger.recompute.
The AP1 scan is a SHRINKING allowlist: the callers of ledger.submit / ledger.recompute that are still to go (REMAINING) must match what the code has EXACTLY, so a new caller, or a caller removed without shrinking the list, fails here. The last slice empties it = AP1's 0 callers.
Fakes only: no network, no live KV, no SQLite file is opened."""
import ast
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from bifrost import kv_ledger  # noqa: E402
import ledger_recompute_daily as rd  # noqa: E402

REMAINING = {      # callers of ledger.submit / ledger.recompute still to be retired (slices 2..n of row 2336); only ever shrinks
    "engine/bifrost/back_move.py", "engine/bifrost/cutover.py", "engine/bifrost/event_writers.py", "engine/bifrost/feed.py", "engine/bifrost/merge_event.py",
    "engine/bifrost/red_marker.py", "engine/bifrost/rederive.py", "engine/bifrost/seed_stage.py",
}
DEFINERS = {"engine/bifrost/ledger.py", "engine/bifrost/envelope.py"}      # where submit and recompute are defined (not callers)
DB_TOOLS_DONE = ("ledger_recompute_daily", "qa_submit", "rework_tick", "exit_tick", "exit_facts", "pickup_path", "release_tick")      # tools whose --db is refused (slices 1, 2); grows per slice
STDOUT_REFUSERS = ("exit_tick", "exit_facts")
EXTRA_ARGS = {"pickup_path": ["1"], "rework_tick": ["--prs", "/nonexistent/prs.json"], "exit_facts": ["--gh-facts", "/nonexistent/g", "--bodies", "/nonexistent/b", "--runlog", "/nonexistent/r", "--out", "/nonexistent/o"]}      # a tool whose parser needs more than --db to reach the refusal
KV_TOOLS = ("ledger_recompute_daily", "qa_submit", "rework_tick", "exit_tick", "exit_facts", "pickup_path", "release_tick")      # tools that must keep their --kv flag
REMOVED_TESTS = {      # R4: a removed test, its file, its reason (the PR body lists the same)
    "engine/tests/test_g13_release_tick_cli.py": "6 tests (1 to 6), every one drives release_tick --db on a SQLite ledger (dry run, apply 5 -> 6, second run, no tag, failing check, exit codes); --db is refused now; KV twins: test_kv_release_tick, test_g11_release_apply, test_g11_cut_run",
    "engine/tests/test_w3_3b_recompute_daily.py": "8 tests, every one builds a SQLite ledger and runs ledger_recompute_daily --db; the recompute they pin has no KV form (the KV holds no event log: --kv is NOT CHECKED, pinned by test_kv_ledger_recompute_daily.py)",
}

REMOVED_TEST_NAMES = {      # R4, slices 4, 5: a removed test (the file stays), its reason, its KV twin or why it is SQLite-only (the PR body lists the same)
    "engine/tests/test_w5_1c_pickup_path.py": {
        "test_a_failed_check_records_pickup_and_the_fail_but_no_branch": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_a_later_body_change_is_ignored_with_a_recorded_hash": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_a_missing_input_is_not_checked_and_fails_the_check": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_a_ticket_not_in_stage_1_is_skipped_and_nothing_is_written": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_an_input_not_given_is_not_checked_and_the_ticket_does_not_pass": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_body_changed_after_ready_is_a_mismatch": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_body_unchanged_since_ready_passes_on_the_hash": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_dry_run_is_the_default_and_writes_nothing": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_dum_e_refusal_means_no_branch_event": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_facts_have_the_entry_check_schema_and_the_pickup_record": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_main_dry_run_prints_json_and_exit_code": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_no_dume_client_means_no_branch_event": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_no_override_takes_the_hash_the_ledger_recorded_and_a_mismatch_fails": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_no_ready_check_and_no_override_is_not_checked": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_override_wins": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_ready_check_without_a_hash_falls_back_to_the_earlier_hash": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_ready_check_without_any_hash_is_not_checked": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_ready_is_the_last_hash_before_ready_check_passed": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_rerun_after_a_refusal_orders_only_the_branch_then_skips": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_rerun_uses_the_head_of_the_passed_check_not_the_new_main": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_seeded_the_487_way_a_full_run_passes_hash_matches": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_seeded_the_487_way_the_entry_check_passes_the_hash": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_submit_records_pickup_check_and_branch_in_order": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_the_entry_check_refuses_a_stale_stamp_a_lint_fail_no_tests_and_a_file_already_on_main": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_the_hash_on_ready_check_passed_wins_over_an_earlier_one": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_the_hash_on_ready_check_passed_wins_when_no_earlier_hash": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_the_last_ready_check_passed_is_the_one_read": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
        "test_the_second_ticket_of_a_run_sees_the_first_in_build": "SQLite-only: built a SQLite ledger (db.migrate, ledger.submit) and ran pickup_path.run / one / main --db, which are gone; KV twin: test_kv_pickup_path (entry check, ready hash, stage 1 -> 2 move, branch order, exit codes) and the 5 kept Rows/Tool tests here",
    },
    "engine/tests/test_g11_fifo_writes_release_tick.py": {
        "test_8_main_end_of_run_fifo_tmp_prints_the_approved_line": "SQLite-only: drove release_tick main --db to the end-of-run state write; KV twin: test_14_kv_apply_fifo_tmp_does_not_hang_and_prints_the_existing_line in this file",
        "test_9_main_end_of_run_symlink_tmp_not_overwritten": "SQLite-only: drove release_tick main --db to the end-of-run state write; KV twin: test_15_kv_apply_symlink_tmp_target_not_overwritten in this file",
        "test_10_main_end_of_run_valid_and_stale_tmp": "SQLite-only: drove release_tick main --db for the valid and stale temp file; KV twin: test_11_save_state_refuses_each_kind and test_15 in this file",
        "test_12_non_kv_end_of_run_refuses_each_kind": "SQLite-only: the non-kv (--db) end-of-run layout; --db is now refused whole (test_defect_2336_no_sqlite_caller AP2), the kv form is pinned by test 13",
    },
    "engine/tests/test_pickup_report_queue_skipped.py": {
        "test_the_sqlite_row_of_ticket_3_names_skipped_row_1_and_the_report_has_the_line": "SQLite-only: ran pickup_path.run on a SQLite ledger; KV twin: test_the_row_of_ticket_3_names_the_skipped_row_1_with_its_why and test_the_report_line_and_the_kv_run_report in this file",
        "test_the_sqlite_row_of_ticket_1_has_an_empty_queue_skipped": "SQLite-only: ran pickup_path.run on a SQLite ledger; KV twin: test_the_row_of_ticket_1_has_an_empty_list_and_still_fails_with_its_reason in this file",
    },
    "engine/tests/test_sa_ledger_authority.py": {
        "test_pickup_path_submits_the_jarvis_role_as_the_jarvis_writer": "SQLite-only: called pickup_path._sub / _env, the SQLite ledger writer, which is gone; no KV twin mapped (the KV path writes no event, the move goes through KVLedger.move: test_kv_pickup_path)",
    },
    "engine/tests/test_g11_v1_exit_writer.py": {
        "test_apply_writes_one_row_per_ticket_and_head": "SQLite-only: asserts rows in the SQLite event_log (BUILD_EXIT_CHECKED through ledger.submit) and outbox; KV twins for the job row and the once-only pass: test_g11_v1_n1a_exit_kv test_a_fail_writes_one_job_row_and_no_move and test_a_pass_moves_the_kv_row_from_2_to_3_once (the KV has no event log, so no event twin)",
        "test_no_writer_is_still_refused_and_the_summary_names_the_writer": "SQLite-only: pins the printed line writer=ledger-event+outbox-job of the removed ledger_writer; the no-writer REFUSED stays pinned by test_exit_tick test_apply_is_not_wired_yet and Honesty in the same file",
        "test_tickets_input_comes_from_the_ready_for_qa_event_not_a_row_field": "drove tickets_from_runlog on a SQLite ledger; KV twin: test_g11_v1_n1a_exit_kv test_stage_two_rows_and_builder_come_from_the_kv",
        "test_no_event_or_a_short_head_is_not_checked": "drove tickets_from_runlog on a SQLite ledger; KV twin for the short head (not 40-hex = NOT CHECKED): test_g11_v1_n1a_exit_kv test_stage_two_rows_and_builder_come_from_the_kv; no KV twin mapped for the no-event case (NOT CHECKED)",
        "test_the_pr_number_comes_from_the_event_id_and_the_url_must_agree": "drove the --db path; the check itself (_signal_of) is shared with --kv; no KV twin mapped one to one (NOT CHECKED); the url shape stays pinned by test_regex_newline_exit_tick_pr_url",
        "test_an_event_with_no_id_or_an_id_that_is_not_a_ready_id_is_not_checked": "drove the --db path; the check (_signal_of) is shared with --kv; no KV twin mapped one to one (NOT CHECKED)",
        "test_a_rerun_after_a_lost_done_file_makes_no_rejected_row_and_loses_no_job": "SQLite-only: counts SQLite event_log and outbox rows after a lost done file; KV twin: test_g11_v1_n1a_exit_kv test_other_stages_are_not_driven_and_a_rerun_moves_nothing",
        "test_facts_for_another_head_or_pr_than_the_event_are_not_checked": "drove the --db path; the check is shared with --kv; no KV twin mapped one to one (NOT CHECKED)",
    },
    "engine/tests/test_g11_exit_writer_2300.py": {
        "test_a_scratch_ledger_with_a_stage_2_row_and_a_ready_for_qa_line_gives_facts_with_db": "SQLite-only: builds a scratch SQLite ledger and runs exit_facts_run --db; KV twins: test_defect_2139_kv test_kv_reads_the_stage_2_rows_from_the_kv_and_needs_no_db and test_kv_passes_kv_to_exit_facts_and_no_db",
    },
    "engine/tests/test_g11_v1_exit_tick_doc_writer.py": {
        "test_doc_names_the_writer_and_the_wrapper_limit": "SQLite-only: pins the ledger_writer function and the --db text in exit_tick.py and its doc; both are gone (the doc now says --db is retired)",
        "test_doc_does_not_contradict_the_writer": "SQLite-only: needs ledger_writer in exit_tick.py; gone",
    },
}


def callers():
    found = set()
    for sub in ("engine/bifrost", "tools"):
        for name in sorted(os.listdir(os.path.join(ROOT, sub))):
            rel = "%s/%s" % (sub, name)
            if not name.endswith(".py") or rel in DEFINERS:
                continue
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                tree = ast.parse(f.read(), rel)
            for n in ast.walk(tree):
                if isinstance(n, ast.Call):
                    f_ = n.func
                    if isinstance(f_, ast.Attribute) and f_.attr in ("submit", "recompute") and isinstance(f_.value, ast.Name) and f_.value.id in ("ledger", "envelope"):
                        found.add(rel)
                    elif isinstance(f_, ast.Name) and f_.id in ("submit", "recompute") and name != "ledger.py":
                        found.add(rel)
    return found


class Scan(unittest.TestCase):
    def test_no_module_calls_ledger_submit_or_recompute_on_sqlite(self):      # AP1 (slice 1: the allowlist is exact; the end state is the empty set)
        found = callers()
        self.assertEqual(sorted(found - REMAINING), [], "a NEW caller of ledger.submit / ledger.recompute")
        self.assertEqual(sorted(REMAINING - found), [], "a caller is gone: shrink REMAINING")
        self.assertNotIn("tools/ledger_recompute_daily.py", found)

    def test_every_db_tool_refuses_db_or_lost_the_flag(self):      # AP2: each finished tool refuses --db with ONE named line on stderr, exit 2, and opens nothing
        for tool in DB_TOOLS_DONE:
            mod = __import__(tool)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("sqlite3.connect", side_effect=AssertionError("sqlite opened")):
                rc = mod.main(["--db", "/nonexistent/l.db"] + EXTRA_ARGS.get(tool, []))
            self.assertEqual(rc, 2, tool)
            said = out if tool in STDOUT_REFUSERS else err      # exit_tick and exit_facts print their refusal lines on stdout (their reports all go there)
            self.assertEqual([l for l in said.getvalue().splitlines() if l.startswith("REFUSED: --db is retired")], [mod.DB_RETIRED], tool)
            if tool not in STDOUT_REFUSERS:
                self.assertEqual(out.getvalue(), "", tool)

    def test_every_tool_keeps_its_kv_flag(self):      # AP3 pin (passes before and after): the KV flag is still there
        for tool in KV_TOOLS:
            with open(os.path.join(ROOT, "tools", tool + ".py"), encoding="utf-8") as f:
                self.assertIn('"--kv"', f.read(), tool)

    def test_every_removed_test_is_listed_in_the_pr_body(self):      # AP4: each removed test file is gone and has a reason (the PR body carries this same list)
        for rel, why in REMOVED_TESTS.items():
            self.assertFalse(os.path.exists(os.path.join(ROOT, rel)), rel)
            self.assertGreater(len(why), 20, rel)

    def test_every_removed_test_name_is_gone_and_has_a_reason(self):      # AP4 (slice 4): each listed test is no longer in its file and carries a reason with its KV twin or its SQLite-only cause
        for rel, names in REMOVED_TEST_NAMES.items():
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                have = {n.name for n in ast.walk(ast.parse(f.read(), rel)) if isinstance(n, ast.FunctionDef)}
            for name, why in names.items():
                self.assertNotIn(name, have, rel)
                self.assertTrue(why.startswith("SQLite-only") or "KV twin" in why or "no KV twin mapped" in why, name)
                self.assertGreater(len(why), 40, name)

    def test_recompute_daily_kv_is_unchanged_and_db_is_refused(self):      # AP5: --kv prints the one NOT CHECKED line, exit 2, 0 ok lines; --db is refused (above); --kv with --db keeps the shared refusal
        class Fake:
            def rows(self):
                return {"1": {"stage": 2, "stage_numbering": 2}}

            def failed_lines(self):
                return []

            def close(self):
                pass
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(kv_ledger, "cli_open", lambda by: Fake()):
            rc = rd.main(["--kv", "--day", "2026-11-28"])
        lines = out.getvalue().splitlines()
        self.assertEqual(rc, 2)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("NOT CHECKED: the KV holds no event log to recompute from", lines[0])
        self.assertFalse(any(l.endswith(" ok") for l in lines))
        err2 = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err2):
            self.assertEqual(rd.main(["--kv", "--db", "x"]), 2)
        self.assertIn("--db", err2.getvalue())


if __name__ == "__main__":
    unittest.main()
