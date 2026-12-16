Built by: Parker
Part of clark-plan #2336 (slice 1 of N; do NOT close #2336 on this PR)

# Row 2336 slice 1: ledger_recompute_daily loses its SQLite path; a shrinking allowlist of the remaining SQLite callers

HEAD: c3342061598f39b52e57c5f7ebca56b37459d9c8 (1 commit on main 036b2847). DRAFT until 2 non-builder reads and the per-head WO-GRANT (guarded: /tools/).

## Why a slice
Read of main 036b2847: `ledger.submit` has 16 non-test call sites in 13 modules still to retire after this slice (17 in 14 before it, counting the recompute) (engine: rederive, red_marker, cutover, merge_event, seed_stage, feed, event_writers, back_move; tools: pickup_path, release_tick, exit_tick, rework_tick, qa_submit); 4 of them (feed, merge_event, event_writers, red_marker) have no --kv flag, so their KV form is NOT CHECKED; about 36 tools and modules take --db; 165 of 676 test files mention submit, recompute, sqlite or --db. One PR for all of that is not size M and cannot be read safely (Risk: data). I proposed Split=yes to Jarvis, Wanda and Romanoff (WO-M69302 reply); Romanoff's ruling is NOT CHECKED at this head. This slice is inside the ticket whatever the ruling: AP2 and AP5 name ledger_recompute_daily.

## What changed (6 files, +129/-150)
- `tools/ledger_recompute_daily.py`: `--db` is refused with one named line on stderr (`REFUSED: --db is retired (row 2336) ...`), exit 2, nothing opened; `--kv` is required; `ledger` and `shadow_daily` imports and the SQLite branch removed. `--kv` with `--db` keeps the shared kv_ledger.refuse_cli refusal. `--kv` output and exit 2 are unchanged. Docstring updated.
- `docs/ledger-recompute-install.md`: usage, reads and the cron line say `--kv`.
- `engine/tests/test_defect_2336_no_sqlite_caller.py`: new, 5 tests. AP1 is an AST scan with a SHRINKING allowlist (REMAINING, 13 files): a new caller, or a removed caller without shrinking the list, fails; the last slice empties it = 0 callers.
- R4, tests removed or edited (each listed with its reason):
  - REMOVED `engine/tests/test_w3_3b_recompute_daily.py` (8 tests: test_a_clean_ledger_is_ok, test_a_tampered_ticket_is_an_alert_naming_it, test_more_than_five_differences_are_cut_and_the_cut_is_said, test_a_missing_file_is_not_checked, test_a_file_that_is_not_a_ledger_is_not_checked, test_a_recompute_that_raises_is_not_a_pass, test_the_ledger_file_is_unchanged_by_a_run, test_the_day_comes_from_the_injected_clock): every one builds a SQLite ledger and runs `--db`; the recompute they pin has no KV form (the KV holds no event log; `--kv` stays pinned by test_kv_ledger_recompute_daily.py, 11 tests, unchanged and green).
  - EDITED `engine/tests/test_g11_install_docs_two.py` line 18 and `test_g11_install_docs_two_gap.py` line 11: the expected extra cron argument `--db LEDGER` -> `--kv` (the doc cron line changed with the tool). Nothing else changed in them.

## Per-AP (from engine/, `PYTHONPATH=.:tests python3 -m unittest -v tests.test_defect_2336_no_sqlite_caller`, head c3342061598f39b52e57c5f7ebca56b37459d9c8: Ran 5, OK)
| AP | Test | Output |
|---|---|---|
| AP1 | test_no_module_calls_ledger_submit_or_recompute_on_sqlite (allowlist exact, ledger_recompute_daily not in it) | ok (slice 1; end state = empty list) |
| AP2 | test_every_db_tool_refuses_db_or_lost_the_flag (rc 2, 0 stdout, the one named line, sqlite3.connect patched to fail) | ok |
| AP3 | test_every_tool_keeps_its_kv_flag | ok (pin) |
| AP4 | test_every_removed_test_is_listed_in_the_pr_body (file gone, reason present; list above) | ok |
| AP5 | test_recompute_daily_kv_is_unchanged_and_db_is_refused (--kv: 1 line, NOT CHECKED, exit 2, 0 ok lines; --kv --db refused) | ok (pin for --kv) |
| AP6 | live `--kv` and ledger_verify after the merge | NOT CHECKABLE HERE (Jarvis pastes) |
Also run, all OK: test_kv_ledger_recompute_daily (11), test_g11_install_docs_two (2), _gap (2), test_g11_print_cron_all (2), test_g11_heartbeat_jobs (46), _entry (7), test_g11_derived_pins_p4 (3), test_kv_stage_numbering (4).

## Red first (the new file on a clean worktree of main 036b2847)
`Ran 5, FAILED (failures=3)`: FAIL AP1, AP2, AP4. Pass before and after (pins): AP3, AP5.

## Local checks
ci_scan: `python3 tools/ci_scan.py --repo . --base 036b2847 --head HEAD` -> "clean", rc 0. frozen_shas.json: 0 hits for ledger_recompute_daily and test_w3_3b.

## NOT CHECKED
Bifrost CI on this head; the full engine suite; the cron line on the tower (it still says `--db LEDGER` there until Jarvis or Alan flips it AFTER the merge: until then the tower job exits 2 with the named line); the later slices.
