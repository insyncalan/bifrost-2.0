**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N12): `tools/drift_hourly.py` gets an exit-0 path for a clean `--kv` run whose stale-order part is declared not read, a `--print-cron` (flock, timeout, heartbeat env) and a safe `--board-json` read, and `docs/drift-install.md` documents the hourly and the daily drift tools with their cron lines; nothing is installed and nothing is written to a ledger.**

## Scope in and out

In: tools/drift_hourly.py (`main`, `main_kv`, new `cron_lines`, new flag `--stale-declared-not-read`), a new doc docs/drift-install.md (drift_hourly and drift_daily), new tests engine/tests/test_g11_v1_drift_hourly_exit.py.
Facts (read on main c92ea03f, 03-12-2026):
1. `main_kv` ends with `return 2 if out["board"] != "checked" or out["read_failed"] else 1 if out["alerts"] else 2` with the comment "the outbox is never checked in --kv: no clean 0" (tools/drift_hourly.py:114). `kv_hourly` always appends `NC_OUTBOX` = "NOT CHECKED: BOARD_SET and BOARD_ALERT orders are not in the KV" (drift_hourly.py:34, :80), and the summary prints `stale=not_checked` (:109). So a clean KV run always exits 2 and `heartbeat.run("drift_hourly", ...)` (:159) writes a FAIL beat every hour.
2. The sqlite path exits 0 when clean (:154). `--kv` with `--db` is refused by `kv_ledger.refuse_cli` (:123, kv_ledger.py:214).
3. The existing pin that a clean KV board is exit 2: engine/tests/test_kv_drift_hourly.py::Cli::test_a_clean_board_is_exit_2_because_the_outbox_is_not_checked (:164) and the summary pin at :161 (`stale=not_checked`). Both stay true when the new flag is absent: this row does not edit them.
4. tests/test_g11_v1_jobs_c2.py:34 pins `heartbeat\.run\("drift_hourly", ` and the JOBS entry `drift_hourly` interval 3600, schedule text containing "hourly" (heartbeat.py:35). Both stay unchanged (so exit 1 stays a fail beat; NOT CHANGED here).
5. `--board-json` is read by `shadow_daily.load_json` (shadow_daily.py:91): a plain `open`, so a FIFO blocks the run, a 70 MB file is read whole, and a RecursionError is not caught (only OSError, ValueError). `exit_tick._load` (exit_tick.py:226) is the existing safe reader (lstat, O_NONBLOCK|O_NOFOLLOW, fstat, MAX_INPUT 8 MB, nesting and bad UTF-8 as ValueError); build_progress_tick uses it.
6. No doc names drift_hourly; drift_daily is named only in docs/plan-v2.0.md and docs/keeper-off-run.md. drift_daily `--kv` exits 0 only when the closed log is read and no NOT CHECKED line exists, and `--old-merged` absent gives "NOT CHECKED: old_merged not given" (drift_daily.py:7-14 docstring, :172 exit rule). It writes a beat as job `drift_daily` (JOBS daily, :256).
7. Other cron lines on main follow `flock -n LOCK timeout -k 10 120 PY TOOL >> LOG 2>&1` (heartbeat_tick.py:37); the minutes in use are 7, 11, 14, 17, 20, 31, 37, 43. No doc on main sets `BIFROST_HEARTBEATS`; without it the tool prints nothing and writes no beat.
Out: the live board read and the tower crontab (NOT CHECKED), a `--apply` for drift_hourly (it never writes), the daily `--apply` (orders stay in the ledger file, not in this row), the producers of the daily `--closed-log` and `--old-merged` files, a separate wrapper file (the cron line is the wrapper: flock + timeout + env; no new tool file), the stale BOARD_SET and BOARD_ALERT check in the KV (the KV holds no outbox: it stays NOT CHECKED, declared, never guessed), any change to heartbeat.py or JOBS.
Rule used: exit 0 means everything that CAN be checked was checked and is clean; a part that cannot be read is exit 0 only when a PERSON declared it with the flag and the line says so; any other NOT CHECKED stays exit 2.

## Numbered points

| AP1 | `drift_hourly.py --kv --stale-declared-not-read` with a board that is read, every KV row read, 0 differences and 0 alerts, and `out["not_checked"]` holding only the `NC_OUTBOX` line, prints the summary with `stale=declared_not_read` and exits 0 | exit 0, KV closed | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_clean_kv_run_with_the_flag_exits_0 |
| AP2 | the same run without the flag is as on main: exit 2 and `stale=not_checked` | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_clean_kv_run_without_the_flag_still_exits_2 |
| AP3 | with the flag: an alert is exit 1; a failed key read, a stage outside 0..8, a board entry with no status, a ticket with no readable release or a board that was not read is exit 2 (2 wins), each with its own NOT CHECKED line printed, and the declared stale line is never the reason for 0 in those cases | exit 1 / exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_flag_never_hides_an_alert_or_another_not_checked |
| AP4 | `--stale-declared-not-read` without `--kv` (with `--db` or alone) is REFUSED: one line, exit 2, nothing opened | exit 2, 0 opens | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_flag_without_kv_is_refused |
| AP5 | a clean flagged run through `heartbeat.run("drift_hourly", main, FILE)` writes ONE ok beat; the unflagged clean run writes a fail beat (as on main) | 1 beat each | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Beat::test_clean_flagged_run_is_an_ok_beat |
| AP6 | `--print-cron --state-dir DIR --heartbeats FILE [--python P] [--checkout C] [--logs-dir L]` prints a `mkdir -p` comment and ONE line: `25 * * * * BIFROST_HEARTBEATS=FILE flock -n DIR/drift-hourly.cron.lock timeout -k 10 120 P C/tools/drift_hourly.py --kv --stale-declared-not-read >> L/drift-hourly.out 2>&1`; every path shell-quoted; it writes nothing, opens no KV; a missing `--state-dir` or `--heartbeats` is REFUSED exit 2 | 2 lines, 0 files | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Cron::test_print_cron_line_and_writes_nothing |
| AP7 | the cron line never carries `--db`, `--board-json` or any write flag, and a path with a space or a quote is quoted so it is one word | "quoted" | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Cron::test_line_is_read_only_and_quotes_paths |
| AP8 | `--board-json` is read through `exit_tick._load`: a FIFO, a directory, a symlink, a 70 MB file, bad UTF-8, NaN, nested JSON 100000 deep (RecursionError) each give ONE line `drift_hourly <stamp> not_checked (the board could not be read)` and exit 2, no traceback, no hang; KeyboardInterrupt and SystemExit propagate | exit 2, 1 line | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Hostile::test_unsafe_board_files_are_not_checked_exit_2 |
| AP9 | a good `--board-json` gives the same board as `shadow_daily.load_json` did (same dict into `board_from_items`) | "same result" | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Hostile::test_good_board_file_reads_as_before |
| AP10 | docs/drift-install.md exists with: what one hourly run does, the exit codes (0 / 1 / 2 and the flag), the `--print-cron` command, the cron line, the beat file (`BIFROST_HEARTBEATS`), "never `--apply`", the NOT CHECKED section; and for drift_daily a daily section with its cron line, exit 0 only with `--closed-log` and `--old-merged` read, no `--apply` in the line | "words present" | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Doc::test_install_doc_has_the_hourly_and_the_daily_sections |
| AP11 | the doc's hourly cron line equals what `--print-cron` prints for the same arguments (one copy) | "equal" | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Doc::test_doc_cron_line_equals_the_printed_line |
| AP12 | the module docstring no longer says a `--kv` run with no alert is "exit 2, never 0": it says exit 0 only with the flag; the existing pins test_kv_drift_hourly.py:161/:164 and test_g11_v1_jobs_c2.py:34 still pass unedited | "pins green" | no layout | no layout | tests | engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_docstring_names_the_flag_and_old_pins_stay |

## Words

New printed words: (1) summary field `stale=declared_not_read` (replaces `stale=not_checked` ONLY when the flag is given); (2) one extra line after the alerts when the flag is given and the stale line was the only NOT CHECKED: "stale not read (declared by --stale-declared-not-read): BOARD_SET and BOARD_ALERT orders are not in the KV" (NEEDS JARVIS); (3) "REFUSED: --stale-declared-not-read needs --kv" (NEEDS JARVIS) (stdout, exit 2); (4) "REFUSED: --print-cron needs --state-dir and --heartbeats" (NEEDS JARVIS) (exit 2). The `not_checked=N` count in the summary does not count the declared stale line when the flag is given. Existing words unchanged.

## Source of truth

tools/drift_hourly.py (main, main_kv, kv_hourly, NC_OUTBOX), tools/drift_daily.py (docstring, main_kv), tools/exit_tick.py (_load, open_regular), tools/heartbeat_tick.py (cron_lines as the shape), engine/bifrost/heartbeat.py (JOBS, run), engine/tests/test_kv_drift_hourly.py, engine/tests/test_g11_v1_jobs_c2.py.
First cited fact: tools/drift_hourly.py:114 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here; the files are tools/, docs/ and engine/tests/ only, nothing under .github/). Switch that stays off: nothing here is live; the tool never writes, the cron line is printed not installed, and the daily line has no `--apply`.

## Open questions

1. The exit-0 path is a flag a person types into the crontab line. NOT CHECKED: whether the lead wants it as the default for `--kv` instead (then the two main pins at test_kv_drift_hourly.py:161/:164 existing-test edit needs a grant (WO id)). This row keeps the pins and adds the flag. Owner: the coordinator. Ruling: pending.
2. Cron minute 25 and the 120 s timeout are chosen from the minutes on main; the tower crontab is NOT CHECKED. The tower python (kv_ledger needs it) and the live board read (Dum-E, `shadow_daily.read_board_live`) are NOT CHECKED. Owner: the coordinator. Ruling: pending.
3. drift_daily: the cron time of day, and who produces `--closed-log` and `--old-merged`, are NOT CHECKED (no producer found on main); the doc says so. The daily section is doc-only (no `--print-cron` added to drift_daily). Owner: the coordinator. Ruling: pending.
4. exit 1 (an ALERT) is a fail beat because JOBS/heartbeat.run stay as pinned (test_g11_v1_jobs_c2.py:34); a fail beat is still a beat (not "missing"). Switching to run_exit1_ok needs a grant for that pin: NOT CHANGED here. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: a clean flagged --kv run exits 0 | engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_clean_kv_run_with_the_flag_exits_0
DoD-2 | AP2: unflagged stays exit 2 | engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_clean_kv_run_without_the_flag_still_exits_2
DoD-3 | AP3: the flag never hides an alert or another NOT CHECKED | engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_flag_never_hides_an_alert_or_another_not_checked
DoD-4 | AP4: the flag without --kv is refused | engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_flag_without_kv_is_refused
DoD-5 | AP5: a clean flagged run is an ok beat | engine/tests/test_g11_v1_drift_hourly_exit.py::Beat::test_clean_flagged_run_is_an_ok_beat
DoD-6 | AP6: --print-cron prints the line and writes nothing | engine/tests/test_g11_v1_drift_hourly_exit.py::Cron::test_print_cron_line_and_writes_nothing
DoD-7 | AP7: the line is read only and quoted | engine/tests/test_g11_v1_drift_hourly_exit.py::Cron::test_line_is_read_only_and_quotes_paths
DoD-8 | AP8: unsafe board files are NOT CHECKED, exit 2 | engine/tests/test_g11_v1_drift_hourly_exit.py::Hostile::test_unsafe_board_files_are_not_checked_exit_2
DoD-9 | AP9: a good board file reads as before | engine/tests/test_g11_v1_drift_hourly_exit.py::Hostile::test_good_board_file_reads_as_before
DoD-10 | AP10: the install doc has both sections | engine/tests/test_g11_v1_drift_hourly_exit.py::Doc::test_install_doc_has_the_hourly_and_the_daily_sections
DoD-11 | AP11: the doc line equals the printed line | engine/tests/test_g11_v1_drift_hourly_exit.py::Doc::test_doc_cron_line_equals_the_printed_line
DoD-12 | AP12: docstring updated, old pins stay | engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_docstring_names_the_flag_and_old_pins_stay

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (the flag, the cron printer, the board read and the doc touch the same tool; about 60 changed lines of code, 12 tests and one doc of about 80 lines)
Risk: none
Test cases:
1. clean flagged --kv run exits 0 | test: engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_clean_kv_run_with_the_flag_exits_0
2. unflagged clean run exits 2 as before | test: engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_clean_kv_run_without_the_flag_still_exits_2
3. the flag hides neither an alert nor another NOT CHECKED | test: engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_flag_never_hides_an_alert_or_another_not_checked
4. the flag without --kv is refused | test: engine/tests/test_g11_v1_drift_hourly_exit.py::Exit::test_flag_without_kv_is_refused
5. a clean flagged run is an ok beat | test: engine/tests/test_g11_v1_drift_hourly_exit.py::Beat::test_clean_flagged_run_is_an_ok_beat
6. --print-cron prints one line and writes nothing | test: engine/tests/test_g11_v1_drift_hourly_exit.py::Cron::test_print_cron_line_and_writes_nothing
7. the line is read only and quoted | test: engine/tests/test_g11_v1_drift_hourly_exit.py::Cron::test_line_is_read_only_and_quotes_paths
8. unsafe board files give exit 2 and one line | test: engine/tests/test_g11_v1_drift_hourly_exit.py::Hostile::test_unsafe_board_files_are_not_checked_exit_2
9. the install doc has the hourly and daily sections | test: engine/tests/test_g11_v1_drift_hourly_exit.py::Doc::test_install_doc_has_the_hourly_and_the_daily_sections
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
