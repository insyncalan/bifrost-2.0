**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N15a): `tools/keeper_off.py --observe` writes a read-only record file `keeper-off-record-observed-<ts>.jsonl` with one result per runbook step A..I for a tower where Keeper is already off, and `--check-record PATH` says which steps are accounted for; the doc gets the owner-run procedure (preconditions, who types what, what is not run and why).**

## Scope in and out

In: tools/keeper_off.py (`main`, new `observe`, new `check_record`, new `--observe` and `--check-record` flags), tools/keeper_off_env.py (read-only helpers only if one is missing; the existing `crontab`, `read_file`, `ps_keeper`, `keeper_state_mtimes`, `run_verifier`, `drift_check`, `shadow_daily`, `git_log` are reused), docs/keeper-off-run.md (new section "Observe and check the record (owner-run)"), engine/tests/test_g11_v1_keeper_off_observe.py (new).
Facts (read on main c92ea03f, 03-12-2026):
- The real run cannot produce an all-ok record any more. Keeper was switched off by hand on the tower on 29-11 (docs/plan-v2.0.md:108: `W9-4 Keeper off. Done 29-11 01:32:54 (tower fact ...): state/dume-keeper-inside.json enabled=false, the keeper cron paused`; the cutover `--apply` was done 29-11 01:36 by hand, W9-3). So under `--go`: step E finds the inside file already off and no saved original and is `not_checked` "inside file already off and no saved original: nothing changed" (tools/keeper_off.py:179), and step F is `already_applied` when the cutover says "already has events" (tools/keeper_off.py:207, :220), and `run` stops at the first step that is not ok (tools/keeper_off.py:288-300, exit 1 or 2 at :429).
- Step C looks for LIVE (uncommented) feed lines `run-feed.sh` and `run-feed-clark.sh` (tools/keeper_off.py:34 FEEDS, :89-100 `_c`, `_live` at :56). On the tower those two lines are `#STOPPED-SQLITE-01-12` and the live feed is `bifrost_feed.py` every 15 minutes (docs/keeper-off-dry-run-01-12.md "Tower facts", relayed, not re-run by the author), so step C is `not_checked` on the real tower today ("feed line missing").
- Step B counts any `keeper.py` line, commented or not (tools/keeper_off.py:73); on the tower the Keeper line is `#PAUSED-23-11` (docs/keeper-off-dry-run-01-12.md), so B can save it.
- The stored state of the last dry run (01-12): A ok; B not_checked (that host is not the tower); C and D not run by the tool; D by hand exit 0 rows 792 = expect 792; D `--kv` not_checked (live KV not reachable from that host); E to I not run (docs/keeper-off-dry-run-01-12.md "Steps", "Not run"). Whether the tower row count is 792 or the 47 of docs/plan-v2.0.md W9-3: NOT CHECKED.
- Step G needs a hand-made file `<state-dir>/ledger-verify-retired.txt` and runs `python3 ~/wo/ledger_verify.py`; `run_verifier` is "a guess ... to be checked by a person" (docs/keeper-off-run.md, Step G; tools/keeper_off_env.py:206-209). Step H moves a test ticket (a ledger write, `--go` only).
- The record format: one JSON line `{"step","result"}` per result, last line of a step wins, a bad line stops the run with `RecordUnreadable` (tools/keeper_off_env.py:229-241; docs/keeper-off-run.md "What runs and what does not"). Record name for a real run: `keeper-off-record-<ts>.jsonl` (tools/keeper_off.py:365).
- `main` prints the dry plan and returns 0 when none of `--run`, `--go`, `--rollback`, `--expect`, `--ts` is given (tools/keeper_off.py:391); `--go` and `--rollback` need `--kv` and refuse `--db` (:404).
Out: a real `--go` or `--rollback` run (needs the owner's go; it would change the crontab, the inside file and the ledger), any crontab, inside-file, ledger, KV or board write, the cutover `--apply`, moving a test ticket, the tower itself (NOT CHECKED), changing steps A to I of the real run, and the runbook text of docs/keeper-off-runbook.md.
Rule used: the observe mode reads and records what is there; a step it cannot read is `not_checked`, a step it will not do is `not_run` with the reason; nothing is ever recorded `ok` that was not read.
Dry/live gate: `--observe` is read-only by construction (an env with no writer is passed; the tests assert that every writer of the fake env was never called); the switch that stays off is `--go` (the owner's word); `--observe` with `--go`, `--rollback` or `--run` is REFUSED.

## Numbered points

| AP1 | `python3 tools/keeper_off.py --observe --ts TS --expect N --kv --state-dir STATE` runs the nine observe steps A..I below and writes one record file `STATE/keeper-off-record-observed-<ts>.jsonl`, one `{"step","result"}` line per step (`result` = `{status, seen, command, time}` with Dubai time as in the real run); the file is created new (`O_EXCL`) and an existing one is REFUSED (`keeper_off: REFUSED: <path> exists; nothing was run.`, exit 2); nothing else is created, changed or removed | 9 lines, 1 new file, 0 other writes | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Observe::test_writes_one_record_with_nine_steps_and_nothing_else |
| AP2 | `--observe` needs `--ts`, `--expect` and `--kv`; with `--go`, `--rollback`, `--run` or `--db` it is REFUSED (exit 2, nothing runs); without the flag the dry plan and every existing flag behave as on main (the plan text is unchanged) | "refused combos, plan text equal to main" | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Gate::test_observe_refuses_go_rollback_run_db_and_needs_ts_expect_kv |
| AP3 | step A: same check as the real step A (the four blockers in `git log origin/main --oneline`); ok or refused as there | "same result as `_a`" | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_a_reads_the_four_blockers |
| AP4 | step B: every `keeper.py` line of `crontab -l` is commented out (`#...`) = `ok` with `paused: <n> keeper.py lines, all commented`; any uncommented one = `refused` naming it; no `keeper.py` line = `not_checked` (as today); no file is saved | 3 outcomes | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_b_keeper_lines_all_commented_is_ok |
| AP5 | step C: an uncommented `bifrost_feed.py` line in `crontab -l` = `ok` with the line in `seen`; none = `not_checked` `no live bifrost_feed.py line`; the feed log is NOT read (its path is not known: Open question 2), and `seen` says `feed log not read` | 2 outcomes | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_c_reads_the_live_feed_line_not_the_retired_v2_lines |
| AP6 | steps D and F are `not_run` with the reason `done 29-11 by hand on the tower (docs/plan-v2.0.md W9-3, tower fact), the cutover is never run again by this mode`; D never calls the cutover, F never calls `--apply` (the fake env records 0 cutover calls) | 0 cutover calls | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_d_and_f_are_not_run_and_call_no_cutover |
| AP7 | step E: `ok` only when `<STATE>/dume-keeper-inside.json` reads as JSON with `enabled` false, `ps` shows no `keeper.py`, and the two mtimes of `keeper-state.json` (60 s apart, through the injected sleeper) are equal; a file that cannot be read, `enabled` true or missing, a `keeper.py` in ps, or mtimes that differ = `not_checked` with each fact in `seen`; the inside file is never written | ok / not_checked, 0 writes | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_e_reads_off_switch_ps_and_mtimes_and_writes_nothing |
| AP8 | step G: `ok` only when `<STATE>/ledger-verify-retired.txt` exists and `run_verifier()` returns exit 0 with no failing id; the verifier is the injected one (a fake in tests; the real call is the tower operator's); a missing file or a failing id = `not_checked` naming it | "ok / not_checked" | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_g_needs_the_retired_file_and_a_clean_verifier |
| AP9 | step H: `ok` when `drift_check()` has `not_checked` empty; `shadow_daily()` exit is written into `seen` (informational, as in the runbook); the test ticket is NOT moved (`test ticket not moved: a ledger write, only under --go`); drift not empty = `not_checked`. Step I is `not_run` with `rollback is never observed` | "H ok / not_checked, I not_run" | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_h_reads_drift_and_moves_no_ticket_and_i_is_not_run |
| AP10 | `python3 tools/keeper_off.py --check-record PATH` reads a record file (last line of a step wins) and prints one line per step A..I `<step>: <status> | <seen>` (a missing step: `<step>: missing`), then `keeper_off: record <file name>: accounted <n> of 9, open: <steps or none>`; accounted = `ok` or `not_run` (with a reason); open = `not_checked`, `refused`, `started`, `already_applied` or missing; `E2` lines are listed but not counted; exit 0 only when open is `none`, else 2; it works on a real-run record and on an observed record | exit 0 / 2 | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Check::test_check_record_counts_accounted_and_open_steps |
| AP11 | hostile input for `--check-record` and for the `--observe` reads: a path that is missing, a folder, a FIFO, a symlink, a 70 MB file (more than 8 MiB is refused), bad UTF-8, a line with NaN, nested json deeper than 100, a `step` that is not a string, or a RecursionError gives ONE `keeper_off: NOT CHECKED: <reason>` line and exit 2, never a traceback; the file is opened with `O_NONBLOCK| "O_NOFOLLOW` and an fstat regular-file check; `KeyboardInterrupt` and `SystemExit` propagate; a lone surrogate or control character in `seen` is escaped on print" | 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Hostile::test_bad_record_files_are_not_checked_not_a_traceback |
| AP12 | exit codes of `--observe`: 0 when all nine results are `ok` or `not_run`, 2 when any is `not_checked`, 1 when any is `refused` (as the real run); the record is still written in full (every step has a line even after a step is not ok: observe never stops early, it is read-only) | "codes as listed" | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Observe::test_exit_codes_and_no_early_stop |
| AP13 | docs/keeper-off-run.md has the new section with: the preconditions, who types what, the commands, what each observed step means, what is not run and why (Facts), and the sentence that a real `--go` run is the owner's separate decision and today ends E `not_checked`, F `already_applied` (exit 2) because Keeper was switched off by hand on 29-11 | the doc has these 5 parts | no layout | no layout | tests | engine/tests/test_g11_v1_keeper_off_observe.py::Doc::test_run_sheet_has_the_owner_run_procedure |

## Words

New printed words (full text): `keeper_off: REFUSED: <path> exists; nothing was run.`; `keeper_off: REFUSED: --observe is read only and does not take --go, --rollback, --run or --db; nothing was run.`; `keeper_off: NOT CHECKED: --observe needs --ts N, --expect N and --kv; nothing was run.`; the step texts of AP4 to AP9 (`paused: <n> keeper.py lines, all commented`, `no live bifrost_feed.py line`, `feed log not read`, `done 29-11 by hand on the tower (docs/plan-v2.0.md W9-3, tower fact), the cutover is never run again by this mode`, `test ticket not moved: a ledger write, only under --go`, `rollback is never observed`); `<step>: missing`; `keeper_off: record <file name>: accounted <n> of 9, open: <steps or none>`. A new status word `not_run` (record only; the real run never writes it).

## Source of truth

tools/keeper_off.py (STEPS, FUNCS, `run_step`, `run`, `main`), tools/keeper_off_env.py (RealEnv: `crontab`, `ps_keeper`, `keeper_state_mtimes`, `run_verifier`, `drift_check`, `shadow_daily`, `load_record`), docs/keeper-off-runbook.md (steps A..I, gates), docs/keeper-off-run.md, docs/keeper-off-dry-run-01-12.md, docs/plan-v2.0.md:108.

## Owner-run procedure (the text the builder puts in docs/keeper-off-run.md; nothing here is run by the builder)

Preconditions: (1) a tower shell with a bifrost-2.0 checkout, `git fetch origin main` done (step A reads `git log origin/main --oneline` and does not fetch); (2) the tower python that opens the KV; (3) the state folder (`~/wo/state`) readable; (4) `--ts` a number never used for an earlier record (the observed file is created new); (5) `--expect` the row count the cutover used (NOT CHECKED: 792 or 47, see Facts); (6) for the real `--go` only: the owner's go text, relayed with a WO id, and the owner's decision that a real run is wanted, which it should not be while Keeper is already off.
Who types what: the tower operator types `python3 tools/keeper_off.py --observe --kv --ts TS --expect N --state-dir ~/wo/state` and then `python3 tools/keeper_off.py --check-record ~/wo/state/keeper-off-record-observed-TS.jsonl`; the owner reads the printed lines and the file and decides whether the record is enough; nobody types `--go` or `--rollback`. The file is the evidence kept for G11.
What is not run, and why: D and F (the cutover was applied once by hand; a second `--apply` is refused by design), the test ticket move of H (a ledger write), I (rollback would put Keeper back), a real `--go` (changes crontab, inside file, ledger).

## Guarded

GUARDED: not checked (tools, docs and tests only; no .github/ file, no CODEOWNERS entry read). Existing-test edits: none expected (the no-flag plan text and all existing flags stay as on main); if an existing test in engine/tests/test_p6_keeper_off*.py or test_kv_keeper_off.py pins the argparse flag list or the `main` condition at tools/keeper_off.py:391, that line change needs a grant (the grant's WO id): NOT CHECKED, none read.

## Open questions

1. NOT CHECKED: the live tower (crontab, inside file, ps, mtimes, KV); every line above about the tower is the relayed fact of docs/keeper-off-dry-run-01-12.md and docs/plan-v2.0.md:108, not re-run. Owner: the coordinator. Ruling: pending.
2. NOT CHECKED: the path and the last-line format of the `bifrost_feed.py` log; AP5 therefore does not read it. A later row can add it once the path is known. Owner: the coordinator. Ruling: pending.
3. NOT CHECKED: whether `~/wo/ledger_verify.py` writes anything when run (tower code, not in this repo); the tests use a fake, and the tower operator reads the file before the first real observe run. Owner: the coordinator. Ruling: pending.
4. NOT CHECKED: whether the cutover dry run on an already applied KV prints "already has events" (so D could be observed instead of `not_run`); not read here. Owner: the coordinator. Ruling: pending.
5. Order: independent of the other new rows; N15b (the READ list of #587 and the others) is a separate file. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: one record with nine steps, nothing else written | engine/tests/test_g11_v1_keeper_off_observe.py::Observe::test_writes_one_record_with_nine_steps_and_nothing_else
DoD-2 | AP2: refused combinations, plan unchanged | engine/tests/test_g11_v1_keeper_off_observe.py::Gate::test_observe_refuses_go_rollback_run_db_and_needs_ts_expect_kv
DoD-3 | AP3: step A | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_a_reads_the_four_blockers
DoD-4 | AP4: step B | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_b_keeper_lines_all_commented_is_ok
DoD-5 | AP5: step C | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_c_reads_the_live_feed_line_not_the_retired_v2_lines
DoD-6 | AP6: steps D and F not run | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_d_and_f_are_not_run_and_call_no_cutover
DoD-7 | AP7: step E | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_e_reads_off_switch_ps_and_mtimes_and_writes_nothing
DoD-8 | AP8: step G | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_g_needs_the_retired_file_and_a_clean_verifier
DoD-9 | AP9: steps H and I | engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_h_reads_drift_and_moves_no_ticket_and_i_is_not_run
DoD-10 | AP10: the record check | engine/tests/test_g11_v1_keeper_off_observe.py::Check::test_check_record_counts_accounted_and_open_steps
DoD-11 | AP11: hostile files | engine/tests/test_g11_v1_keeper_off_observe.py::Hostile::test_bad_record_files_are_not_checked_not_a_traceback
DoD-12 | AP12: exit codes, no early stop | engine/tests/test_g11_v1_keeper_off_observe.py::Observe::test_exit_codes_and_no_early_stop
DoD-13 | AP13: the owner-run procedure in the run sheet | engine/tests/test_g11_v1_keeper_off_observe.py::Doc::test_run_sheet_has_the_owner_run_procedure

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (one new read-only mode and one checker in one tool, one doc section, one test file; steps reuse the existing env methods; about 200 lines of code plus tests)
Risk: data
Test cases:
1. one record with nine steps and nothing else written | test: engine/tests/test_g11_v1_keeper_off_observe.py::Observe::test_writes_one_record_with_nine_steps_and_nothing_else
2. observe refuses go, rollback, run and db, and needs ts, expect and kv | test: engine/tests/test_g11_v1_keeper_off_observe.py::Gate::test_observe_refuses_go_rollback_run_db_and_needs_ts_expect_kv
3. keeper cron lines all commented is ok | test: engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_b_keeper_lines_all_commented_is_ok
4. the live feed line is read, not the retired v2 lines | test: engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_c_reads_the_live_feed_line_not_the_retired_v2_lines
5. D and F are not run and call no cutover | test: engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_d_and_f_are_not_run_and_call_no_cutover
6. E reads the off switch, ps and mtimes and writes nothing | test: engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_e_reads_off_switch_ps_and_mtimes_and_writes_nothing
7. G needs the retired file and a clean verifier | test: engine/tests/test_g11_v1_keeper_off_observe.py::Steps::test_g_needs_the_retired_file_and_a_clean_verifier
8. the record check counts accounted and open steps | test: engine/tests/test_g11_v1_keeper_off_observe.py::Check::test_check_record_counts_accounted_and_open_steps
9. bad record files are NOT CHECKED, not a traceback | test: engine/tests/test_g11_v1_keeper_off_observe.py::Hostile::test_bad_record_files_are_not_checked_not_a_traceback
10. exit codes and no early stop | test: engine/tests/test_g11_v1_keeper_off_observe.py::Observe::test_exit_codes_and_no_early_stop
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
