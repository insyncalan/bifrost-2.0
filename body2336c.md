Built by: Parker

Row 2336 slice 3 (guarded: /tools/). DRAFT until 2 non-builder reads on the exact head and Wanda's per-head grant. Based on main b8bdb7cc. Slice 2 (PR 1326) is approved but not merged yet: both slices edit the allowlist test test_defect_2336_no_sqlite_caller.py (different lines of the same 3 sets), so whichever merges second takes one trivial merge-main commit from me.

## What changed
- `tools/rework_tick.py`: the SQLite ledger path is cut (`run`, `_tickets_checked`, `_tickets`, `_event`, the `ledger.submit` call). `--db` prints `REFUSED: --db is retired (row 2336) ...` on stderr, exit 2, nothing opened. `--kv` unchanged (tests test_kv_rework_tick 16, test_g13_rework_tick_kv_apply 9, test_tick_stage_via_dume 9, test_g11_v1_rework_chain 27, rework_prs/jobs/notify users: OK).
- Kept on purpose: `open_jobs_db`, `job_heads_db`, `outbox_writer`, `close_jobs`. `--kv --apply --outbox FILE` still writes its job rows to a small SQLite outbox file (not the ledger). That outbox is not a ledger.submit path; moving it is a different row.
- Allowlist test: rework_tick leaves REMAINING (ledger.submit caller gone), joins DB_TOOLS_DONE and KV_TOOLS; EXTRA_ARGS gives it `--prs` so its parser reaches the refusal. That test is the red-first one (on main rework_tick has no DB_RETIRED: 1 error).

## R4: every removed or changed test and why
Each removed test drove `rework_tick.run(...)` or `rework_tick --db`, the retired path; the KV form has its own tests (listed above, green).
- `test_c9_open_jobs.py`: test_an_open_job_row_holds_a_fail test_a_closed_job_does_not_hold test_the_outbox_cannot_be_read_is_not_checked test_a_job_payload_that_cannot_be_read_is_not_checked_for_that_ticket test_a_closed_at_of_0_false_or_empty_list_is_not_checked_never_closed test_the_json_flag_is_refused_and_the_source_is_named 
- `test_c9_rework_wire.py`: test_the_tick_is_dry_unless_apply_is_exactly_true test_a_fail_gives_one_job_row_once_over_two_runs test_a_pass_gives_one_queue_request_once_over_two_runs test_a_rejected_submit_leaves_the_outbox_empty test_a_submit_that_raises_leaves_the_outbox_empty_and_is_not_checked test_the_open_job_source_is_stated_not_invented 
- `test_defect_2192.py`: test_a_non_dict_legacy_row_is_not_checked test_an_open_job_of_an_old_head_does_not_hold_a_new_head_on_the_db_path 
- `test_g11_fifo_reads_tools_2.py`: test_rework_tick_refuses_a_fifo 
- `test_g11_v1_n8d_rework_queue_retire.py`: test_a_pass_submits_and_writes_no_queue_row_and_a_fail_still_writes_its_job_row 
- `test_g13_rework_tick.py`: test_dry_writes_nothing test_apply_takes_a_4r_ticket_with_a_passing_rework_to_4_by_t22 test_a_failing_rework_stays_in_4r test_a_rerun_is_a_no_op test_a_failed_write_is_not_checked_and_taken_again_next_run test_bad_input_exits_2 
- `test_g13_rework_tick.py`: its class Tick (6 tests: test_dry_writes_nothing, test_apply_takes_a_4r_ticket_with_a_passing_rework_to_4_by_t22, test_a_failing_rework_stays_in_4r, test_a_rerun_is_a_no_op, test_a_failed_write_is_not_checked_and_taken_again_next_run, test_bad_input_exits_2) removed, all `--db`. The file stays because test_g11_v1_n8d_rework_queue_retire imports its helper `rework_ticket`.
- Two emptied classes removed with their tests (OpenC95 in test_c9_rework_wire, Cli in test_c9_open_jobs).

## Ran (from engine/)
test_defect_2336_no_sqlite_caller 5, test_kv_db_refusal 10, test_g11_row_state_stores 15, test_g11_sa_tests_run_in_ci 9, test_p0_intake_writers_1795 8, test_g11_fifo_reads_tools_2 10, test_g11_heartbeat_jobs 46, test_c9_rework_wire 15, test_c9_open_jobs 3, test_defect_2192 8, test_g11_v1_n8d_rework_queue_retire 8, test_kv_rework_tick 16, test_g13_rework_tick_kv_apply 9: all OK. ci_scan clean. NOT CHECKED: the whole suite (CI runs it).

## Still to retire
exit_tick, pickup_path, release_tick (tools) and engine modules back_move, cutover, event_writers, feed, merge_event, red_marker, rederive, seed_stage. Row 2336 stays open.
