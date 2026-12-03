**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N2b): the hourly sweep reads the Build rungs (build_progress) and the QA rungs (checks), so sweep_tick is no longer NOT CHECKED on them; read only, the sweep stays dry.**

## Scope in and out

In: engine/bifrost/sweep_readers.py (new, pure functions), tools/sweep_tick.py (`default_gather`, `default_verify`, `_sweep`, one new flag `--build-results`, `cron_line`), docs/sweep-tick-install.md (text only), new tests.
Facts (read on main c92ea03f, 03-12-2026):
1. `sweep_tick.default_gather(rows, facts)` (tools/sweep_tick.py:81-98) reads only `intake_check` and `branch_exists`; every other gather name returns None ("Every other gather in sweep.json (build_progress, checks, merge_queue, cut) needs a fact the row does not hold: None = not read = NOT CHECKED"). `default_verify` (:101-110) answers only `intake_clean` and `branch_exists`; every other verify is None. No code anywhere implements the verifies `movement` and `blocking_checks_have_result` (grep of engine/ and tools/: only sweep.json names them).
2. The runner (engine/bifrost/sweep_runner.py:49-90): a rung with verify `always` passes whenever the gather gives data (not None); the Build rungs at hours 0, 2, 4 and the QA rung at hour 0 are `always`; Build hour 5 is verify `movement` (fail event BUILD_STOPPED, escalate the two named roles, `ends: true`); QA hours 2 and 3 are `blocking_checks_have_result` (fail: escalate; hour 3 event QA_TIMEOUT). `gather(name, ticket)` and `verify(name, ticket, data)` get no hour; the runner only logs, `ALLOWED` ships empty (tools/sweep_tick.py:30), so nothing is written.
3. Build data: `tools/build_progress_tick.py` already judges one entry of a results file `{"<ticket>": {"named": [...], "results": {...}, "hour": int, "history": [int, ...]}}` (`judge`, `build_progress.passing`, `build_progress.step`, engine/bifrost/build_progress.py:23-46). Its docstring: "Who produces this file is NOT CHECKED (another row)": row NEW-N3 (the build-results producer) makes it. `step` returns `{action, moved, count, last}`; `moved` is True, False or None (baseline, already done, not checked).
4. QA data: the row field `qa` = `{head sha8: [{check, head, result, run_id, finished_at}]}` is the QA record on the KV row (engine/bifrost/qa_record.py docstring lines 3-6), read by `kv_ledger.qa_results_of(row, head8)` (kv_ledger.py:157-160); the newest line per check is `qa.latest(results)` -> `{head: {check: result}}` (engine/bifrost/qa.py:67-78). The current head of the PR is `gh_state.head_sha` (40-hex) of the row (engine/bifrost/gh_state_writer.py FACT_KEYS). The checks that block EVERY ticket are `qa.ALWAYS` = test_honesty, scope, ci (qa.py:13); `read` and `by_eye` block only when `need` says so, and `need` (qa.required from the declared size and risk) is NOT on the row.
5. Pinned by an existing test that must keep passing with NO edit: engine/tests/test_g11_v1_sweep_wiring.py:130-137 expects `gather build_progress was not read` for a stage 2 row and `gather checks was not read` for a stage 3 row with no results file and no `gh_state` (this row gives None in exactly those cases); the same test also expects `gather merge_queue` and `gather cut` unread: those two stay unread here (row NEW-N2c).
6. File reading rules to reuse: `exit_tick.open_regular` / `exit_tick._load` (regular file only, `O_NONBLOCK|O_NOFOLLOW`, at most `MAX_INPUT` = 8 MiB, bad UTF-8 or nested json is ValueError).
Out: merge_queue and cut (row NEW-N2c), the stage-5 hour-0 verify `done_check_passes` (needs the tower `done_check.py`: NOT CHECKED), the producer of the results file (row NEW-N3), the stage clocks (row NEW-N2a), any message for a flag (row N11), any write: `ALLOWED` stays empty and `--apply` is not touched.
Rule used: a fact that was not read is None and NOT CHECKED, never a pass and never `no movement`; a verdict is given only from facts the file or the row holds; the one thing the row cannot say (whether a read or by-eye check is also owed) is never guessed.

## Numbered points

| AP1 | `--build-results FILE` (default STATE/build-results.json) is read once per run with `exit_tick._load`; a ticket with an entry judged by the same code as `build_progress_tick.judge` (moved out to `sweep_readers.build_progress_of(entry)` and called from both, output lines of the tick tool unchanged) gives data `{count, last, action, moved}`; no file, a bad file or no entry for the ticket is None | "data or None" | no layout | no layout | tests | engine/tests/test_g11_v1_n2b_sweep_readers.py::Build::test_entry_gives_data_and_no_file_or_entry_is_not_read |
| AP2 | verify `movement`: `moved` True is True (a pass), `moved` False is False (no movement: the Build hour 5 rung then proposes BUILD_STOPPED, dry), `moved` None (baseline, already done) is None (no verdict) | "True / False / None" | no layout | no layout | tests | engine/tests/test_g11_v1_n2b_sweep_readers.py::Build::test_movement_verdict_follows_moved |
| AP3 | the Build rungs `always` (hours 0, 2, 4) now pass for a ticket with data and stay NOT CHECKED without it; the sweep report lines read `sweep T stage 2 hour 5 rung build_progress fail` for a ticket with no movement | "pass or not checked" | no layout | no layout | tests | engine/tests/test_g11_v1_n2b_sweep_readers.py::Build::test_sweep_tick_rungs_use_the_reader |
| AP4 | checks gather: head = `gh_state.head_sha` (40-hex, else None = not read); results = the newest result of each check on that head from `row["qa"][head8]` (`qa_results_of`, `qa.latest`); data `{head, results: {check: result}}`; a row with no `qa` field gives `results: {}` (a ticket whose checks have not started is read, with nothing) | "data or None" | no layout | no layout | tests | engine/tests/test_g11_v1_n2b_sweep_readers.py::Checks::test_head_and_newest_results_come_from_the_row |
| AP5 | verify `blocking_checks_have_result`: False when any of test_honesty, scope, ci has no result or the result `not checked` on the head; None (no verdict) when all three have a result, because whether `read` or `by_eye` is also owed is not on the row (never a pass); a line of another head never counts | "False or None" | no layout | no layout | tests | engine/tests/test_g11_v1_n2b_sweep_readers.py::Checks::test_missing_blocking_check_is_a_fail_and_all_present_is_no_verdict |
| AP6 | hostile: results file FIFO, symlink, folder, 70 MB, bad UTF-8, nested json, `named` not a list, `history` with bools or NaN, `qa` not an object, `qa[head8]` not a list, lines that are not objects, a `result` that is a list: None or no verdict, never a traceback; KeyboardInterrupt and SystemExit propagate | 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_n2b_sweep_readers.py::Hostile::test_bad_files_and_rows_are_not_read_and_interrupts_propagate |
| AP7 | the sweep stays dry and the old default does not change: with no `--build-results` file and rows without `gh_state` the rungs are NOT CHECKED exactly as engine/tests/test_g11_v1_sweep_wiring.py expects (that test passes with no edit); `would_write` stays 0 (ALLOWED empty); the cron line is unchanged unless `--build-results` is given | "old lines" | no layout | no layout | tests | engine/tests/test_g11_v1_n2b_sweep_readers.py::Regress::test_default_run_and_cron_line_are_unchanged |
| AP8 | the gather lines for `--verbose`: `sweep gather <t> build_progress count=<n> last=<m or ->` and `sweep gather <t> checks head=<8 hex> results=<n>`; every printed line is escaped with `exit_tick.safe_line` | "lines" | no layout | no layout | tests | engine/tests/test_g11_v1_n2b_sweep_readers.py::Lines::test_verbose_gather_lines |
| AP9 | `build_progress_tick.py` prints the same lines as before for the same file (the shared function changed place only): engine/tests/test_g11_v1_build_progress_cron.py passes with no edit | "no diff" | no layout | no layout | tests | engine/tests/test_g11_v1_n2b_sweep_readers.py::Regress::test_build_progress_tick_lines_are_unchanged |

## Words

New printed words (tools/sweep_tick.py, only with `--verbose`): `sweep gather <t> build_progress count=<n> last=<m or ->` and `sweep gather <t> checks head=<8 hex> results=<n>`. The existing lines (`sweep T stage S hour H rung <gather> pass|fail|not checked`, `NOT CHECKED: ticket T: gather X was not read`, `NOT CHECKED: ticket T: no verdict for Y`, the summary `sweep tick visits=... shadow=True`) are reused unchanged. The new flag text: `--build-results FILE: the named-test results of the Build tickets (default STATE/build-results.json)`.

## Source of truth

tools/sweep_tick.py, engine/bifrost/sweep_runner.py, engine/rules/sweep.json, engine/bifrost/build_progress.py, tools/build_progress_tick.py (`judge`), engine/bifrost/qa.py (`ALWAYS`, `latest`), engine/bifrost/qa_record.py (the `qa` field), engine/bifrost/kv_ledger.py (`qa_results_of`), engine/bifrost/gh_state_writer.py (`head_sha`), docs/design-v2.0.md (QA rungs: "Hour +4: Verify: a blocking check still has no result"; Build progress: movement = the count rose).
First cited fact: tools/sweep_tick.py:81 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). engine/bifrost/, tools/, engine/tests/ and docs/ only; no file under .github/.

## Open questions

1. `need` (is `read` or `by_eye` owed) is not on the KV row: the QA pass path of `blocking_checks_have_result` stays NOT CHECKED (AP5) until a row writes `need` on the row or a file names it. A QA hour-2/3 rung therefore reports a FAIL when an always-check is missing and NOT CHECKED otherwise. NOT CHECKED whether a later row adds the field. Owner: the coordinator. Ruling: pending.
2. The runner gives gather and verify no hour, so the Build hour comes from the results file entry (`hour`, `history`) as `build_progress_tick` already does; a file made at another time than the sweep can disagree with the sweep's own hour. The producer (row NEW-N3) is told to write the hour from the same clock; NOT CHECKED here. Owner: the coordinator. Ruling: pending.
3. `gh_state.head_sha` is filled by `gh_state_writer` from a collector event; whether live rows carry it: NOT CHECKED (no KV access). A row without it is None (not read). Owner: the coordinator. Ruling: pending.
4. The `qa` field is written by `qa_record` only after `qa_tick --apply` runs; before that every stage 3 ticket reads `results: {}` and hours 2 and 3 FAIL. That is the honest report for "a blocking check still has no result"; NOT CHECKED whether the owner wants the fail lines before `qa_tick` is installed. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: results file entry gives data | engine/tests/test_g11_v1_n2b_sweep_readers.py::Build::test_entry_gives_data_and_no_file_or_entry_is_not_read
DoD-2 | AP2: movement verdict | engine/tests/test_g11_v1_n2b_sweep_readers.py::Build::test_movement_verdict_follows_moved
DoD-3 | AP3: the Build rungs use the reader | engine/tests/test_g11_v1_n2b_sweep_readers.py::Build::test_sweep_tick_rungs_use_the_reader
DoD-4 | AP4: head and newest results from the row | engine/tests/test_g11_v1_n2b_sweep_readers.py::Checks::test_head_and_newest_results_come_from_the_row
DoD-5 | AP5: blocking check verdict | engine/tests/test_g11_v1_n2b_sweep_readers.py::Checks::test_missing_blocking_check_is_a_fail_and_all_present_is_no_verdict
DoD-6 | AP6: hostile input | engine/tests/test_g11_v1_n2b_sweep_readers.py::Hostile::test_bad_files_and_rows_are_not_read_and_interrupts_propagate
DoD-7 | AP7: default run and cron line unchanged | engine/tests/test_g11_v1_n2b_sweep_readers.py::Regress::test_default_run_and_cron_line_are_unchanged
DoD-8 | AP8: verbose gather lines | engine/tests/test_g11_v1_n2b_sweep_readers.py::Lines::test_verbose_gather_lines
DoD-9 | AP9: the build progress tool is unchanged | engine/tests/test_g11_v1_n2b_sweep_readers.py::Regress::test_build_progress_tick_lines_are_unchanged

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (one new pure module of about 130 lines, about 40 changed lines in sweep_tick and build_progress_tick, tests about 300 lines). merge_queue and cut are row NEW-N2c, which merges after this row because it adds to the same module.
Risk: data
Test cases:
1. a results entry gives data, no file or entry is not read | test: engine/tests/test_g11_v1_n2b_sweep_readers.py::Build::test_entry_gives_data_and_no_file_or_entry_is_not_read
2. the movement verdict follows moved | test: engine/tests/test_g11_v1_n2b_sweep_readers.py::Build::test_movement_verdict_follows_moved
3. the Build rungs use the reader | test: engine/tests/test_g11_v1_n2b_sweep_readers.py::Build::test_sweep_tick_rungs_use_the_reader
4. head and newest results come from the row | test: engine/tests/test_g11_v1_n2b_sweep_readers.py::Checks::test_head_and_newest_results_come_from_the_row
5. a missing blocking check is a fail, all present is no verdict | test: engine/tests/test_g11_v1_n2b_sweep_readers.py::Checks::test_missing_blocking_check_is_a_fail_and_all_present_is_no_verdict
6. bad files and rows are not read, interrupts propagate | test: engine/tests/test_g11_v1_n2b_sweep_readers.py::Hostile::test_bad_files_and_rows_are_not_read_and_interrupts_propagate
7. the default run and the cron line are unchanged | test: engine/tests/test_g11_v1_n2b_sweep_readers.py::Regress::test_default_run_and_cron_line_are_unchanged
8. the verbose gather lines | test: engine/tests/test_g11_v1_n2b_sweep_readers.py::Lines::test_verbose_gather_lines
9. the build progress tool prints the same lines | test: engine/tests/test_g11_v1_n2b_sweep_readers.py::Regress::test_build_progress_tick_lines_are_unchanged
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
