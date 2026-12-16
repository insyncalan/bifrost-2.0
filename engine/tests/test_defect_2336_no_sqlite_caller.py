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
    "engine/bifrost/back_move.py", "engine/bifrost/cutover.py", "engine/bifrost/rederive.py", "engine/bifrost/seed_stage.py",      # slice 7 retired event_writers, feed, merge_event, red_marker
    "tools/pickup_path.py", "tools/release_tick.py",
}
DEFINERS = {"engine/bifrost/ledger.py", "engine/bifrost/envelope.py"}      # where submit and recompute are defined (not callers)
DB_TOOLS_DONE = ("ledger_recompute_daily", "qa_submit", "rework_tick", "exit_tick", "exit_facts", "feed_events", "build_progress_tick")      # tools whose --db is refused (slices 1, 2); grows per slice
STDOUT_REFUSERS = ("exit_tick", "exit_facts", "feed_events", "build_progress_tick")
EXTRA_ARGS = {"build_progress_tick": ["--results", "/nonexistent/r.json"], "rework_tick": ["--prs", "/nonexistent/prs.json"], "exit_facts": ["--gh-facts", "/nonexistent/g", "--bodies", "/nonexistent/b", "--runlog", "/nonexistent/r", "--out", "/nonexistent/o"]}      # a tool whose parser needs more than --db to reach the refusal
KV_TOOLS = ("ledger_recompute_daily", "qa_submit", "rework_tick", "exit_tick", "exit_facts", "feed_events", "build_progress_tick")      # tools that must keep their --kv flag
REMOVED_TESTS = {      # R4: a removed test, its file, its reason (the PR body lists the same)
    "engine/tests/test_w3_3b_recompute_daily.py": "8 tests, every one builds a SQLite ledger and runs ledger_recompute_daily --db; the recompute they pin has no KV form (the KV holds no event log: --kv is NOT CHECKED, pinned by test_kv_ledger_recompute_daily.py)",
}

REMOVED_TEST_NAMES = {      # R4, slice 4: a removed test (the file stays), its reason, its KV twin or why it is SQLite-only (the PR body lists the same)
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

REMOVED_TESTS.update({      # R4, slice 7: a whole test file (every test drove the SQLite red marker, feed or build_progress path)
    "engine/tests/test_defect_2155.py": "8 tests, every one drove red_marker.send_back, feed or build_progress_tick --apply --db on a SQLite ledger (all removed in row 2336 slice 7); the KV stop and move is pinned by test_g11_v2136_build_stopped_kv_move",
})
for _file, _names in {
    "engine/tests/test_w9_4e_feed.py": {
        "test_a_crash_after_the_inbox_and_before_the_state_is_saved_changes_nothing_in_the_end": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); the helpers Fake, S0 and ev stay for test_p0_intake; KV twins: test_kv_feed_events and test_defect_2237 Paths",
        "test_a_crash_in_the_middle_of_the_ledger_append_resumes_where_it_stopped_and_an_engine_failure_waits": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); the helpers Fake, S0 and ev stay for test_p0_intake; KV twins: test_kv_feed_events and test_defect_2237 Paths",
        "test_a_first_run_only_primes_and_replays_no_history": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); the helpers Fake, S0 and ev stay for test_p0_intake; KV twins: test_kv_feed_events and test_defect_2237 Paths",
        "test_a_name_the_list_gains_is_picked_up_without_a_code_change": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); the helpers Fake, S0 and ev stay for test_p0_intake; KV twins: test_kv_feed_events and test_defect_2237 Paths",
        "test_a_recorded_stream_gives_the_expected_ledger_and_counters": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); the helpers Fake, S0 and ev stay for test_p0_intake; KV twins: test_kv_feed_events and test_defect_2237 Paths",
        "test_a_trigger_is_counted_and_logged_with_its_head_actor_and_time_and_never_submitted_or_rejected": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); the helpers Fake, S0 and ev stay for test_p0_intake; KV twins: test_kv_feed_events and test_defect_2237 Paths",
        "test_the_command_takes_the_paths_as_arguments_appends_one_run_line_and_runs_one_at_a_time": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); the helpers Fake, S0 and ev stay for test_p0_intake; KV twins: test_kv_feed_events and test_defect_2237 Paths",
        "test_the_same_stream_twice_changes_nothing": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); the helpers Fake, S0 and ev stay for test_p0_intake; KV twins: test_kv_feed_events and test_defect_2237 Paths",
    },
    "engine/tests/test_c15_collector_events.py": {
        "test_live_writes_through_the_ledger_once_and_a_second_run_writes_nothing": "SQLite-only: wrote through merge_event.ledger_writer into a SQLite ledger (that test-only writer is removed, row 2336 slice 7); no KV twin mapped",
    },
    "engine/tests/test_c15_merge_event.py": {
        "test_a_row_already_at_stage_5_is_a_no_op_and_an_unread_stage_is_not_checked": "SQLite-only: drove merge_event.ledger_writer on a SQLite ledger (the writer is removed, row 2336 slice 7); no KV twin mapped",
        "test_no_body_hash_and_the_row_ends_at_stage_5": "SQLite-only: drove merge_event.ledger_writer on a SQLite ledger (the writer is removed, row 2336 slice 7); no KV twin mapped",
        "test_the_real_table_has_no_external_row_so_stages_1_to_4_use_merged_and_stage_0_is_the_named_gap": "SQLite-only: drove merge_event.ledger_writer on a SQLite ledger (the writer is removed, row 2336 slice 7); no KV twin mapped",
        "test_the_real_table_takes_a_stage_0_row_to_5_with_merged_external": "SQLite-only: drove merge_event.ledger_writer on a SQLite ledger (the writer is removed, row 2336 slice 7); no KV twin mapped",
        "test_the_same_sweep_twice_writes_once_and_a_failed_write_is_retried": "SQLite-only: drove merge_event.ledger_writer on a SQLite ledger (the writer is removed, row 2336 slice 7); no KV twin mapped",
        "test_the_envelope_goes_through_the_ledger_to_stage_5_and_queues_the_board_move": "SQLite-only: drove merge_event.ledger_writer on a SQLite ledger (the writer is removed, row 2336 slice 7); no KV twin mapped",
    },
    "engine/tests/test_g11_event_writers.py": {
        "test_a_qa_failed_is_a_round_of_the_same_cycle": "SQLite-only: event_writers.tick(live=True) wrote BUILD_ROUND_LIMIT_HIT or QA_TIMEOUT through ledger.submit into a SQLite ledger; live=True now writes nothing (NO_WRITER); no KV twin mapped",
        "test_a_raising_ledger_for_one_ticket_does_not_stop_the_others": "SQLite-only: event_writers.tick(live=True) wrote BUILD_ROUND_LIMIT_HIT or QA_TIMEOUT through ledger.submit into a SQLite ledger; live=True now writes nothing (NO_WRITER); no KV twin mapped",
        "test_qa_timeout_event_written_once": "SQLite-only: event_writers.tick(live=True) wrote BUILD_ROUND_LIMIT_HIT or QA_TIMEOUT through ledger.submit into a SQLite ledger; live=True now writes nothing (NO_WRITER); no KV twin mapped",
        "test_round_limit_event_written_once": "SQLite-only: event_writers.tick(live=True) wrote BUILD_ROUND_LIMIT_HIT or QA_TIMEOUT through ledger.submit into a SQLite ledger; live=True now writes nothing (NO_WRITER); no KV twin mapped",
        "test_the_round_count_restarts_with_each_build_cycle": "SQLite-only: event_writers.tick(live=True) wrote BUILD_ROUND_LIMIT_HIT or QA_TIMEOUT through ledger.submit into a SQLite ledger; live=True now writes nothing (NO_WRITER); no KV twin mapped",
    },
    "engine/tests/test_g11_v1_exit_writer.py": {
        "test_the_feed_run_log_entry_carries_the_event_id": "SQLite-only: drove feed.run_once (the SQLite feed run, removed in row 2336 slice 7); no KV twin mapped",
    },
    "engine/tests/test_p0_intake.py": {
        "test_an_unplaced_event_is_counted": "SQLite-only: drove feed.run_once on a SQLite ledger (removed in row 2336 slice 7); no KV twin mapped",
    },
    "engine/tests/test_ready_hash_guard.py": {
        "test_the_hash_now_feeds_the_readers": "SQLite-only: read feed.last_body_hash from a SQLite ledger (removed in row 2336 slice 7); no KV twin mapped",
    },
    "engine/tests/test_w9_5_ready_records_hash.py": {
        "test_a_body_change_after_the_ready_check_changes_the_last_hash": "SQLite-only: read feed.last_body_hash from a SQLite ledger (removed in row 2336 slice 7); no KV twin mapped",
        "test_last_body_hash_after_ready_check_is_the_recorded_hash": "SQLite-only: read feed.last_body_hash from a SQLite ledger (removed in row 2336 slice 7); no KV twin mapped",
    },
    "engine/tests/test_w9_4c_issue_intake.py": {
        "test_a_closed_plan_issue_is_listed_with_ticket_actor_and_time_once_even_when_read_twice": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
        "test_the_command_writes_the_list_next_to_the_run_log": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
        "test_a_failed_refresh_is_counted_and_a_close_and_the_drops_show_in_the_run_counters": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
        "test_a_failed_refresh_is_kept_in_the_state_and_tried_again_until_it_works": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
        "test_an_edit_at_stage_0_or_for_an_unknown_ticket_is_counted_not_sent_and_with_no_hash_known_an_edit_is_sent": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
        "test_an_edit_at_stage_1_is_body_changed_and_goes_back_to_backlog_and_refreshes_once": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
        "test_an_edit_in_flight_is_escalated_by_name_and_the_stage_does_not_move": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
        "test_an_edit_in_the_same_poll_as_its_ticket_creation_and_ready_check_is_not_lost": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
        "test_a_reopened_issue_is_submitted_as_a_fact_after_its_close_and_the_stage_stays": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
        "test_a_ticket_closed_by_hand_in_build_keeps_its_stage_and_gets_a_flagged_event": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
        "test_the_same_section_again_or_an_edit_outside_it_changes_nothing_and_makes_no_refresh": "SQLite-only: drove feed.run_once or the feed_events --db path on a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped one to one",
    },
    "engine/tests/test_p0_red_marker.py": {
        "test_a_red_ticket_is_red_on_the_board": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
        "test_a_failed_entry_check_does_not_clear": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
        "test_a_second_send_back_at_hour_5_is_red_again": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
        "test_re_entry_clears_the_red_flag": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
        "test_a_send_back_at_hour_5_is_red_in_the_ledger": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
        "test_a_step_that_does_not_stop_is_not_red_at_hour_5": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
        "test_a_stop_at_another_hour_is_not_red_anywhere": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
        "test_a_red_ticket_has_a_red_chip": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
        "test_a_crash_between_the_ledger_and_the_outbox_still_gives_one_clear_order": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
        "test_a_crash_between_the_ledger_and_the_outbox_still_gives_one_red_order": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
        "test_re_entry_without_a_prior_red_queues_no_order": "SQLite-only: built the red marker with red_marker.send_back or enter_build through ledger.submit into a SQLite ledger (both removed in row 2336 slice 7); no KV twin mapped",
    },
    "engine/tests/test_p0_pipeline_page.py": {
        "test_a_red_ticket_shows_on_the_page_and_a_clear_page_shows_none": "SQLite-only: set the red chip with red_marker.send_back on a SQLite ledger (removed in row 2336 slice 7); no KV twin mapped",
        "test_re_entry_clears_the_chip_on_the_page": "SQLite-only: set the red chip with red_marker.send_back on a SQLite ledger (removed in row 2336 slice 7); no KV twin mapped",
    },
    "engine/tests/test_p2_reentry.py": {
        "test_the_nine_ticket_put_back_runs_with_no_operator": "SQLite-only: used red_marker.send_back on a SQLite ledger to stop and re-enter a ticket (removed in row 2336 slice 7); no KV twin mapped",
        "test_a_re_entry_clears_the_red_marker": "SQLite-only: used red_marker.send_back on a SQLite ledger to stop and re-enter a ticket (removed in row 2336 slice 7); no KV twin mapped",
        "test_a_failed_entry_check_leaves_it_stopped": "SQLite-only: used red_marker.send_back on a SQLite ledger to stop and re-enter a ticket (removed in row 2336 slice 7); no KV twin mapped",
        "test_a_stopped_ticket_is_listed_until_it_re_enters": "SQLite-only: used red_marker.send_back on a SQLite ledger to stop and re-enter a ticket (removed in row 2336 slice 7); no KV twin mapped",
    },
    "engine/tests/test_g11_v1_n3b_build_stop.py": {
        "test_stop_is_written_once_per_ticket_with_red_at_hour_5": "SQLite-only: wrote BUILD_STOPPED into the SQLite event_log and outbox through build_progress_tick --db; KV twin for the stop and the move: test_g11_v2136_build_stopped_kv_move BuildStoppedKvMove test_bundle_ok_then_run_kv_called_once",
        "test_a_second_run_writes_nothing_new": "SQLite-only: wrote BUILD_STOPPED into the SQLite event_log and outbox through build_progress_tick --db; KV twin for the stop and the move: test_g11_v2136_build_stopped_kv_move BuildStoppedKvMove test_bundle_ok_then_run_kv_called_once",
        "test_only_a_stop_is_written_and_a_refusal_is_not_checked": "SQLite-only: wrote BUILD_STOPPED into the SQLite event_log and outbox through build_progress_tick --db; KV twin for the stop and the move: test_g11_v2136_build_stopped_kv_move BuildStoppedKvMove test_bundle_ok_then_run_kv_called_once",
    },
    "engine/tests/test_defect_2237.py": {
        "test_a_last_id_outside_the_window_is_a_named_gap_rc_2_on_the_dry_path": "SQLite-only: dry --db path of feed_events on a SQLite ledger (the path is retired in row 2336 slice 7); KV twin for the gap and the reset: Paths test_a_last_id_outside_the_window_is_a_named_gap_rc_2 and test_reset_cursor_needs_a_reason_and_logs_once",
        "test_reset_cursor_on_the_dry_path_moves_once_logs_once_and_hands_nothing_on": "SQLite-only: dry --db path of feed_events on a SQLite ledger (the path is retired in row 2336 slice 7); KV twin for the gap and the reset: Paths test_a_last_id_outside_the_window_is_a_named_gap_rc_2 and test_reset_cursor_needs_a_reason_and_logs_once",
        "test_reset_cursor_on_the_dry_path_with_no_gap_is_refused_and_changes_nothing": "SQLite-only: dry --db path of feed_events on a SQLite ledger (the path is retired in row 2336 slice 7); KV twin for the gap and the reset: Paths test_a_last_id_outside_the_window_is_a_named_gap_rc_2 and test_reset_cursor_needs_a_reason_and_logs_once",
        "test_a_dry_run_on_an_unmigrated_ledger_does_not_migrate_and_says_not_checked": "SQLite-only: checked the bytes or the mtime of a SQLite ledger file after a feed_events --db dry run (retired in row 2336 slice 7); no KV twin mapped",
        "test_a_gap_run_on_a_migrated_ledger_leaves_bytes_and_mtime": "SQLite-only: checked the bytes or the mtime of a SQLite ledger file after a feed_events --db dry run (retired in row 2336 slice 7); no KV twin mapped",
        "test_a_missing_ledger_is_not_checked_and_is_not_made": "SQLite-only: checked the bytes or the mtime of a SQLite ledger file after a feed_events --db dry run (retired in row 2336 slice 7); no KV twin mapped",
    },
}.items():      # R4, slice 7: removed tests, the files stay
    REMOVED_TEST_NAMES.setdefault(_file, {}).update(_names)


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
