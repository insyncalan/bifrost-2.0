**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N14a): `tools/auto_stamp_tick.py` gets `--print-cron` and a safe read of its facts and state files, and `docs/auto-stamp-tick-install.md` documents the shadow tick (cron line every 10 minutes, exit 1 = an ok beat, the 3 clean dry runs and the person-typed live switch); nothing is installed and nothing goes live.**

## Scope in and out

In: tools/auto_stamp_tick.py (`main`, `load_facts`, `load_state`, new `cron_lines`, new `--print-cron` and its path options), a new doc docs/auto-stamp-tick-install.md, new tests engine/tests/test_g11_v1_auto_stamp_install.py.
Facts (read on main c92ea03f, 03-12-2026):
1. The tool has no doc on any docs/*.md and no `cron` word in its source (grep on main). Its beat is written by `heartbeat.run_exit1_ok("auto_stamp_tick", main, os.environ.get("BIFROST_HEARTBEATS"))` (auto_stamp_tick.py:144): exit 0 and 1 are ok beats, 2 is fail. JOBS has `auto_stamp_tick` interval 600, "every 10 minutes" (heartbeat.py:40), so the cron interval must be 10 minutes.
2. Exit rule: `return 2 if rep["not_checked"] else (1 if jobs else 0)` (:139); a shadow run with `--state` adds 1 to `clean_dry` when nothing is not checked and sets it to 0 otherwise (:133-139); live needs `--live --requester --state --write-cmd --send-cmd` and clean_dry >= `CLEAN_NEEDED` 3 (:22, :105-108). Shadow is the default; `--live` is never implied.
3. `load_facts` (:30) and `load_state` (:44) read with a plain `open` and catch only OSError and ValueError: a FIFO as `--facts` blocks the run (isfile is False for a FIFO in `load_state`, so a FIFO state is treated as absent and then replaced by `save_state`'s os.replace); a RecursionError from deeply nested JSON is not caught (traceback); a 70 MB file is read whole. The safe reader on main is `exit_tick._load` (exit_tick.py:226: lstat, O_NONBLOCK|O_NOFOLLOW, fstat, 8 MB cap, ValueError/OSError).
4. Existing tests of the tool: engine/tests/test_g11_auto_stamp_tick.py (shadow, live gate, state, facts shape; e.g. test_facts_invalid_json_is_exit_2, test_unreadable_state_is_exit_2_and_no_write). They stay unedited: the messages "the facts file is not readable" and "the state file is not readable" are kept.
5. The cron shapes on main: `flock -n LOCK timeout -k 10 120 PY TOOL ... >> LOG 2>&1` (heartbeat_tick.py:37); minutes in use on main: 7, 11, 14, 17, 20, 31, 37, 43; no doc sets `BIFROST_HEARTBEATS`.
6. The facts file is produced by "the tower side" (docstring :6); no producer on main: NOT CHECKED.
Out: the facts producer, the real write and send commands, `--live` in any printed line, JOBS (already present), heartbeat.py, auto_stamp.py (engine), any tower file.
Rule used: a file the tick cannot read safely is NOT CHECKED and exit 2 (a clean dry run is never counted); the printed cron line is dry only, and the person who types `--live ...` into the crontab owns the switch.

## Numbered points

| AP1 | `auto_stamp_tick.py --print-cron --facts F --state S --heartbeats H [--python P] [--checkout C] [--logs-dir L]` prints a `mkdir -p L` comment and ONE line `*/10 * * * * BIFROST_HEARTBEATS=H flock -n S.cron.lock timeout -k 10 120 P C/tools/auto_stamp_tick.py --facts F --state S >> L/auto-stamp-tick.out 2>&1` (all paths shell-quoted), writes nothing and exits 0; L defaults to the folder of S | 2 lines, 0 files | no layout | no layout | tests | engine/tests/test_g11_v1_auto_stamp_install.py::Cron::test_print_cron_prints_one_dry_line_and_writes_nothing |
| AP2 | a `--print-cron` without `--facts`, `--state` or `--heartbeats` is REFUSED "REFUSED: --print-cron needs --facts, --state and --heartbeats", exit 2; the printed line never has `--live`, `--requester`, `--write-cmd` or `--send-cmd`, even when they are given on the same command line (they are ignored for the line and the run prints no more) | exit 2 / no live words | no layout | no layout | tests | engine/tests/test_g11_v1_auto_stamp_install.py::Cron::test_print_cron_refuses_missing_paths_and_never_prints_live |
| AP3 | the interval of the printed line equals the JOBS interval: `*/10` is 600 s and `heartbeat.JOBS["auto_stamp_tick"]["interval"]` is 600 | "equal" | no layout | no layout | tests | engine/tests/test_g11_v1_auto_stamp_install.py::Cron::test_cron_interval_equals_the_jobs_interval |
| AP4 | `--facts` that is a FIFO, a directory, a symlink, a 70 MB file, bad UTF-8, NaN, nested JSON 100000 deep (RecursionError) or a list of the wrong shape is "not checked: the facts file is not readable, nothing written", exit 2, no traceback, no hang; KeyboardInterrupt and SystemExit propagate | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_unsafe_facts_files_are_not_checked |
| AP5 | the same set of bad inputs as `--state` (a FIFO is NOT treated as absent and is never replaced: the file stays a FIFO): "not checked: the state file is not readable, nothing written", exit 2 | exit 2, file untouched | no layout | no layout | tests | engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_unsafe_state_files_are_not_checked_and_left_alone |
| AP6 | a good facts file and a good state file read as before: the same report lines, the same state after a shadow run (clean_dry +1) | "same output" | no layout | no layout | tests | engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_good_files_read_as_before |
| AP7 | three clean shadow runs from the printed line's arguments give clean_dry 3, and exit 1 (a ticket got a job) is an ok beat while exit 2 is a fail beat (through `heartbeat.run_exit1_ok`) | "beats ok, ok, fail" | no layout | no layout | tests | engine/tests/test_g11_v1_auto_stamp_install.py::Beat::test_exit_1_is_an_ok_beat_and_exit_2_a_fail_beat |
| AP8 | docs/auto-stamp-tick-install.md has: what one run does (the lint verdicts come from the facts file; this tick does not run ticket_lint), the facts file shape, the state file, exit codes (0 / 1 / 2 and the beat each gives), `--print-cron`, the cron line, the dry step (3 clean dry runs), the live step typed by a person (`--live --requester NAME --write-cmd JSON --send-cmd JSON`, both argv lists), removal, NOT CHECKED (the facts producer, the real commands, the crontab, the python path) | "words present" | no layout | no layout | tests | engine/tests/test_g11_v1_auto_stamp_install.py::Doc::test_install_doc_pins |
| AP9 | the doc's cron line equals the printed line and the doc's cron block has no `--live` | "equal, dry" | no layout | no layout | tests | engine/tests/test_g11_v1_auto_stamp_install.py::Doc::test_doc_cron_line_equals_the_printed_line_and_is_dry |
| AP10 | no regression: the tests of engine/tests/test_g11_auto_stamp_tick.py and test_g11_auto_stamp.py pass unedited (named in the PR body with the result of ONE command) | "all green" | no layout | no layout | tests | engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_old_messages_are_kept |

## Words

New printed words: (1) "REFUSED: --print-cron needs --facts, --state and --heartbeats" (NEEDS JARVIS) (stdout, exit 2). The `--print-cron` output lines (a comment and the cron line). No other new words: the facts and state messages keep their existing text.

## Source of truth

tools/auto_stamp_tick.py, tools/exit_tick.py (_load), engine/bifrost/heartbeat.py (JOBS, run_exit1_ok), tools/heartbeat_tick.py (cron_lines as the shape), engine/tests/test_g11_auto_stamp_tick.py.
First cited fact: auto_stamp_tick.py:144 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here; tools/, docs/ and engine/tests/ only, nothing under .github/). Switch that stays off: `--live` (and its four arguments) is typed by a person into the crontab line after 3 clean dry runs; the tool's own gate (clean_dry >= 3) stays; this row does not touch it.

## Open questions

1. Who produces the facts file (`--facts`) and with what lint run: NOT CHECKED (the tower side; no producer on main). Without it the cron line runs with "the facts file is not readable" exit 2 (a fail beat) until a producer exists; the doc says so. Owner: the coordinator. Ruling: pending.
2. Whether JOBS' 600 s fits the facts producer's own cadence: NOT CHECKED. Owner: the coordinator. Ruling: pending.
3. The tower crontab, python path and heartbeat file path: NOT CHECKED. The exact `BIFROST_HEARTBEATS` file the panel reads is the tower's choice. Owner: the coordinator. Ruling: pending.
4. The remaining tools on main with NO install doc (grep matrix on main c92ea03f: `grep -l TOOL docs/*.md`, per tool in tools/*.py): auto_stamp_tick (this row), builder_assign_tick (row NEW-N14b), drift_hourly (NEW-N12), heartbeat_tick (NEW-N13), qa_tick, read_tick, reentry_tick (NEW-N7a), gh_state_write, heartbeat_check, read_gate_check, read_record_write, rework_extra, stage_renumber, tower_patch_tests (not scheduled: no JOBS key, no beat, not in this row), and ledger_recompute_daily and board_apply (JOBS daily, a beat, no doc of their own: not in this row; ledger_recompute_daily `--kv` always exits 2 because the recompute is NOT CHECKED in the KV, so a daily cron of it writes a fail beat every day: a follow-up row must decide). drift_daily is named only in plan-v2.0.md and keeper-off-run.md (NEW-N12 adds its doc). build_progress_tick has a doc (docs/build-progress-install.md) and its JOBS key is NEW-N3's. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: --print-cron prints one dry line and writes nothing | engine/tests/test_g11_v1_auto_stamp_install.py::Cron::test_print_cron_prints_one_dry_line_and_writes_nothing
DoD-2 | AP2: missing paths are refused and the line never has live words | engine/tests/test_g11_v1_auto_stamp_install.py::Cron::test_print_cron_refuses_missing_paths_and_never_prints_live
DoD-3 | AP3: the cron interval equals the JOBS interval | engine/tests/test_g11_v1_auto_stamp_install.py::Cron::test_cron_interval_equals_the_jobs_interval
DoD-4 | AP4: unsafe facts files are NOT CHECKED | engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_unsafe_facts_files_are_not_checked
DoD-5 | AP5: unsafe state files are NOT CHECKED and left alone | engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_unsafe_state_files_are_not_checked_and_left_alone
DoD-6 | AP6: good files read as before | engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_good_files_read_as_before
DoD-7 | AP7: exit 1 is an ok beat, exit 2 a fail beat | engine/tests/test_g11_v1_auto_stamp_install.py::Beat::test_exit_1_is_an_ok_beat_and_exit_2_a_fail_beat
DoD-8 | AP8: the install doc pins | engine/tests/test_g11_v1_auto_stamp_install.py::Doc::test_install_doc_pins
DoD-9 | AP9: the doc line equals the printed line and is dry | engine/tests/test_g11_v1_auto_stamp_install.py::Doc::test_doc_cron_line_equals_the_printed_line_and_is_dry
DoD-10 | AP10: the old messages are kept | engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_old_messages_are_kept

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (the cron printer, the safe reads and the doc share one file; about 70 changed lines of code, 10 tests, one doc)
Risk: none
Test cases:
1. --print-cron prints one dry line and writes nothing | test: engine/tests/test_g11_v1_auto_stamp_install.py::Cron::test_print_cron_prints_one_dry_line_and_writes_nothing
2. the printed line never has live words | test: engine/tests/test_g11_v1_auto_stamp_install.py::Cron::test_print_cron_refuses_missing_paths_and_never_prints_live
3. the cron interval equals the JOBS interval | test: engine/tests/test_g11_v1_auto_stamp_install.py::Cron::test_cron_interval_equals_the_jobs_interval
4. unsafe facts files are NOT CHECKED, exit 2 | test: engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_unsafe_facts_files_are_not_checked
5. unsafe state files are NOT CHECKED and left alone | test: engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_unsafe_state_files_are_not_checked_and_left_alone
6. good files read as before | test: engine/tests/test_g11_v1_auto_stamp_install.py::Hostile::test_good_files_read_as_before
7. exit 1 is an ok beat, exit 2 a fail beat | test: engine/tests/test_g11_v1_auto_stamp_install.py::Beat::test_exit_1_is_an_ok_beat_and_exit_2_a_fail_beat
8. the install doc pins | test: engine/tests/test_g11_v1_auto_stamp_install.py::Doc::test_install_doc_pins
9. the doc line equals the printed line and is dry | test: engine/tests/test_g11_v1_auto_stamp_install.py::Doc::test_doc_cron_line_equals_the_printed_line_and_is_dry
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
