**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N7a): one scheduled wrapper `tools/qa_tick_run.py` for qa_tick, read_tick and reentry_tick, with its install doc and the printed cron lines (plan P3 gap 1: "no caller/cron/install doc for qa_tick, read_tick, reentry_tick"; N7 is split into N7a to N7e, this is the first).**

## Scope in and out

In: tools/qa_tick_run.py (new), docs/qa-tick-install.md (new), engine/tests/test_g11_v1_qa_tick_run.py (new). No change to qa_tick.py, read_tick.py, reentry_tick.py or heartbeat.py.
Facts (read on main c92ea03f, 03-12-2026):
1. heartbeat.JOBS already holds the three keys: qa_tick (interval 3600, "hourly at minute 31") at engine/bifrost/heartbeat.py:34, read_tick ("hourly at minute 37") at :35, reentry_tick ("hourly at minute 43") at :36. So this row adds NO JOBS key and edits no pin.
2. Each tool already writes its own beat under that key when started as a script: tools/qa_tick.py:243-246 (`heartbeat.run("qa_tick", main, ...)`), tools/read_tick.py:173-176 (`"read_tick"`), tools/reentry_tick.py:134-137 (`"reentry_tick"`). The beat key is the name in that call. So the wrapper writes NO beat of its own: it starts the tool as a subprocess that inherits the environment (BIFROST_HEARTBEATS), and the tool's beat is the job's beat. A run that is stopped or finds the lock held starts no tool and beats nothing (heartbeat_tick then escalates after two intervals, which is the wanted signal).
3. The model to copy is tools/exit_tick_run.py: stop file, guard for --apply (3 clean dry runs), non-blocking lock, runner injected, one run line, one json log line, `--print-cron`. Its helpers are importable: `open_regular` (exit_tick_run.py:41), `clean_dry_runs` (:49), `append_log` (:84), `safe_line` (exit_tick.py:47). `clean_dry_runs(log_path)` is path-based, so the wrapper reuses it for its own log files.
4. The three tools' command lines on main: `qa_tick.py --kv --facts FILE [--gh-facts DIR] [--apply --state FILE]` (qa_tick.py:174-181; --apply without --state is exit 2); `read_tick.py --kv [--facts-dir DIR | --facts FILE ...] [--apply]` (read_tick.py:140-147); `reentry_tick.py --kv [--queue F] [--facts F] [--lead L] [--have N] [--limit N]` (reentry_tick.py:110-117, NO --apply: dry only, docstring :3-4). Exit codes: qa_tick 0/1/2 (qa_tick.py:14), read_tick 0/1/2 (read_tick.py:4), reentry_tick 0/2 (reentry_tick.py:12).
5. The KV tools need the tower python that has nats-py: kv_ledger.py:372 ("Run the --kv CLIs with the tower python that has nats-py (~/wo/venv/bin/python)"). The printed cron line takes it from `--python`.
6. docs/ has no page for these three: ls docs on main shows exit-tick-install.md, ready-tick-install.md, merge-tick-install.md and others, none for qa_tick, read_tick or reentry_tick; the only mention is docs/qa-server.md (QA Server, no tick).
Out: the producer of the facts file (NEW-N7b), the by-eye runner (NEW-N7c), the chain test and the event_writers caller (NEW-N7d), the reentry writer (NEW-N7e), the tower crontab (nothing installs a line), any KV or GitHub access in the tests.
Rule used: tools are DRY by default; going live is a person typing `--apply` into the crontab after 3 clean dry runs; the row turns nothing live and the printed cron never carries --apply.

## Numbered points

| AP1 | `python3 tools/qa_tick_run.py --job qa_tick\|read_tick\|reentry_tick --state-dir DIR` builds ONE command per job and runs it through an injected runner: qa_tick = `<python> tools/qa_tick.py --kv --facts DIR/qa-facts.json` (adds `--gh-facts X` only when the wrapper got `--gh-facts X`); read_tick = `... tools/read_tick.py --kv` (adds `--facts-dir X` only when given); reentry_tick = `... tools/reentry_tick.py --kv [--queue DIR/reentry-queue.json] [--facts DIR/reentry-facts.json] [--lead L --have N --limit N]` (each only when given or when the file exists); an unknown or missing `--job` is exit 2 with usage | 3 commands, each equal to the text above | no layout | no layout | tests | engine/tests/test_g11_v1_qa_tick_run.py::Command::test_the_three_jobs_build_the_exact_command |
| AP2 | the wrapper writes no beat of its own and starts the tool with the beat file untouched: the key a job's tool beats under (the first argument of `heartbeat.run` in its `__main__`) is equal to the job name, and each of the three names is a key of `heartbeat.JOBS` | 3 of 3 equal and in JOBS | no layout | no layout | tests | engine/tests/test_g11_v1_qa_tick_run.py::Heartbeat::test_beat_key_of_each_tool_equals_the_job_name_and_is_in_jobs |
| AP3 | `--print-cron --job J --state-dir DIR` prints two lines and writes nothing: the comment `# once, by hand, before installing the line below: mkdir -p LOGS` and one hourly line whose minute is the one in the JOBS schedule text of that job (31, 37, 43), under `timeout -k 10 600 flock -n DIR/<job>.cron.lock`, logging to LOGS/<job>.out, with NO `--apply` in it; `--print-cron --apply` is REFUSED, exit 2 | 3 lines with minutes 31, 37, 43; 0 files written | no layout | no layout | tests | engine/tests/test_g11_v1_qa_tick_run.py::Cron::test_cron_minute_equals_the_jobs_schedule_and_never_carries_apply |
| AP4 | order of a run: (1) stop file DIR/<job>.stop present (any content, even a symlink): one line `qa-tick-run stopped: <path> is present, nothing run`, logged as mode `stopped`, exit 0, runner not called; (2) `--apply` without 3 clean dry runs at the end of DIR/<job>-runs.jsonl: `REFUSED: --apply needs 3 clean dry runs in a row`, exit 2, runner not called; (3) lock DIR/<job>.lock held: `qa-tick-run busy: another run holds the lock, nothing done`, exit 0; (4) the command | 3 early exits, 0 runner calls | no layout | no layout | tests | engine/tests/test_g11_v1_qa_tick_run.py::Order::test_stop_guard_and_lock_come_before_the_runner |
| AP5 | `--apply` adds `--apply` to qa_tick (plus `--state DIR/qa-tick-state.json`) and to read_tick; for `--job reentry_tick` it is REFUSED, exit 2, `REFUSED: reentry_tick has no --apply yet`, runner not called (NEW-N7e lifts this) | qa_tick and read_tick get --apply, reentry refused | no layout | no layout | tests | engine/tests/test_g11_v1_qa_tick_run.py::Apply::test_apply_reaches_qa_tick_and_read_tick_and_is_refused_for_reentry |
| AP6 | the run line is `qa-tick-run <date time Dubai> job=<job> mode=<dry\|apply> exit=<rc> lines=<n>` (n = the number of lines the tool printed; the tool's own REFUSED and NOT CHECKED lines are printed first, unchanged) and one json line `{ts, job, mode, rc}` is appended to DIR/<job>-runs.jsonl; a tool exit code outside 0, 1, 2, a timeout or a crash gives `NOT CHECKED: <job> did not run (<reason>)`, exit 2, the run line with `exit=2 lines=-`, never a traceback | "line and log equal the text" | no layout | no layout | tests | engine/tests/test_g11_v1_qa_tick_run.py::RunLine::test_run_line_log_line_and_bad_exit_code |
| AP7 | hostile files: the lock, the stop file and the log are opened with lstat + O_NONBLOCK|O_NOFOLLOW + fstat (the exit_tick_run helpers): a FIFO cannot hang a run, a symlink or folder is refused (`NOT CHECKED: <job> did not run (lock file cannot be opened)`, exit 2); a log that cannot be written is `NOT CHECKED: run log <path> not written`, exit 2; a `--state-dir` that is not a folder is `REFUSED`, exit 2; a relative `--state-dir`, `--facts` or `--logs-dir` is made absolute before the tool (cwd = checkout) starts; bad UTF-8 in tool output is replaced, a control character in a printed line is made safe by `safe_line`; KeyboardInterrupt and SystemExit from the runner propagate | 0 hangs, 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_qa_tick_run.py::Hostile::test_fifo_symlink_folder_and_bad_bytes_never_hang_or_trace |
| AP8 | docs/qa-tick-install.md exists and names: what each of the three tools does and which input file it reads (qa-facts.json made by NEW-N7b, gh-facts folder made by tools/gh_facts_collect.py, reentry queue and facts files), the state folder table (stop, lock, cron lock, runs.jsonl, qa-tick-state.json, logs), the `--print-cron` command, the tower python (`~/wo/venv/bin/python`), the stop file, "going live = a person types --apply after 3 clean dry runs", and a NOT CHECKED section (not run against the live KV, the tower crontab, the tower python path, the timezone) | the page holds all 8 items | no layout | no layout | tests | engine/tests/test_g11_v1_qa_tick_run.py::Doc::test_install_doc_names_the_cron_command_the_switch_and_the_stop_file |
| AP9 | the three printed cron minutes are different from each other and from the minutes of the other printed lines in docs (7 merge, 11 board, 14 exit, 17 sweep, 20 release) | 31, 37, 43 not in that set | no layout | no layout | tests | engine/tests/test_g11_v1_qa_tick_run.py::Cron::test_minutes_do_not_clash_with_the_other_hourly_ticks |

## Words

New printed words (the wrapper's own, tools/qa_tick_run.py):
1. `qa-tick-run stopped: <path> is present, nothing run`
2. `qa-tick-run busy: another run holds the lock, nothing done`
3. `REFUSED: --apply needs 3 clean dry runs in a row`
4. `REFUSED: reentry_tick has no --apply yet`
5. `REFUSED: --print-cron never takes --apply`
6. `NOT CHECKED: <job> did not run (<reason>)`
7. `NOT CHECKED: run log <path> not written`
8. `qa-tick-run <ts> job=<job> mode=<dry|apply> exit=<rc> lines=<n>`
Same sentence forms as tools/exit_tick_run.py; no word printed by the three tools changes.

## Source of truth

tools/exit_tick_run.py and docs/exit-tick-install.md (the model), tools/qa_tick.py, tools/read_tick.py, tools/reentry_tick.py (the commands and exit codes), engine/bifrost/heartbeat.py:34-36 (JOBS), engine/bifrost/kv_ledger.py:372 (tower python).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The row touches tools/, docs/ and engine/tests/ only; it does not touch .github/.

## Open questions

1. Which folder holds DIR and who creates qa-facts.json: DIR is the one `--state-dir` of the other ticks; the file is made by NEW-N7b. Until it exists the qa_tick job prints `not checked: ...` and exits 2 (an honest NOT CHECKED, a fail beat). NOT CHECKED on the tower. Owner: the coordinator. Ruling: pending.
2. Whether any existing test pins "no cron doc for these tools": NOT CHECKED (the builder greps engine/tests for qa_tick, read_tick, reentry_tick and docs; an existing-test edit needs a grant, the grant WO id). Owner: the coordinator. Ruling: pending.
3. read_tick facts folder default `~/wo/state/gh-facts` (read_tick.py:16) is used when the wrapper passes no `--facts-dir`: whether the tower folder is there is NOT CHECKED. Owner: the coordinator. Ruling: pending.
4. qa_tick exit 1 (a rule REFUSED a write) is a fail beat of the tool (heartbeat.run, row 1977 ruling A2 is for the six newer ticks only): left as it is, NOT CHECKED whether that is wanted. Owner: the coordinator.

## Definition of done

DoD-1 | AP1: the exact command per job | engine/tests/test_g11_v1_qa_tick_run.py::Command::test_the_three_jobs_build_the_exact_command
DoD-2 | AP2: beat key equals job name and is in JOBS | engine/tests/test_g11_v1_qa_tick_run.py::Heartbeat::test_beat_key_of_each_tool_equals_the_job_name_and_is_in_jobs
DoD-3 | AP3: the cron lines | engine/tests/test_g11_v1_qa_tick_run.py::Cron::test_cron_minute_equals_the_jobs_schedule_and_never_carries_apply
DoD-4 | AP4: stop, guard and lock before the runner | engine/tests/test_g11_v1_qa_tick_run.py::Order::test_stop_guard_and_lock_come_before_the_runner
DoD-5 | AP5: --apply reaches two tools and is refused for the third | engine/tests/test_g11_v1_qa_tick_run.py::Apply::test_apply_reaches_qa_tick_and_read_tick_and_is_refused_for_reentry
DoD-6 | AP6: the run line, the log line and the bad exit code | engine/tests/test_g11_v1_qa_tick_run.py::RunLine::test_run_line_log_line_and_bad_exit_code
DoD-7 | AP7: hostile files | engine/tests/test_g11_v1_qa_tick_run.py::Hostile::test_fifo_symlink_folder_and_bad_bytes_never_hang_or_trace
DoD-8 | AP8: the install doc | engine/tests/test_g11_v1_qa_tick_run.py::Doc::test_install_doc_names_the_cron_command_the_switch_and_the_stop_file
DoD-9 | AP9: the minutes do not clash | engine/tests/test_g11_v1_qa_tick_run.py::Cron::test_minutes_do_not_clash_with_the_other_hourly_ticks

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (one wrapper for three jobs, one doc, one test file; N7 is split in five rows, this is the first and the others do not need it to be tested)
Risk: data
Test cases:
1. the three jobs build the exact command | test: engine/tests/test_g11_v1_qa_tick_run.py::Command::test_the_three_jobs_build_the_exact_command
2. each tool's beat key equals the job name and is in JOBS | test: engine/tests/test_g11_v1_qa_tick_run.py::Heartbeat::test_beat_key_of_each_tool_equals_the_job_name_and_is_in_jobs
3. the cron minute equals the JOBS schedule and never carries --apply | test: engine/tests/test_g11_v1_qa_tick_run.py::Cron::test_cron_minute_equals_the_jobs_schedule_and_never_carries_apply
4. stop file, guard and lock come before the runner | test: engine/tests/test_g11_v1_qa_tick_run.py::Order::test_stop_guard_and_lock_come_before_the_runner
5. --apply reaches qa_tick and read_tick and is refused for reentry_tick | test: engine/tests/test_g11_v1_qa_tick_run.py::Apply::test_apply_reaches_qa_tick_and_read_tick_and_is_refused_for_reentry
6. the run line, the log line and a bad exit code | test: engine/tests/test_g11_v1_qa_tick_run.py::RunLine::test_run_line_log_line_and_bad_exit_code
7. a FIFO, a symlink, a folder and bad bytes never hang or trace | test: engine/tests/test_g11_v1_qa_tick_run.py::Hostile::test_fifo_symlink_folder_and_bad_bytes_never_hang_or_trace
8. the install doc names the cron command, the switch and the stop file | test: engine/tests/test_g11_v1_qa_tick_run.py::Doc::test_install_doc_names_the_cron_command_the_switch_and_the_stop_file
9. the minutes do not clash with the other hourly ticks | test: engine/tests/test_g11_v1_qa_tick_run.py::Cron::test_minutes_do_not_clash_with_the_other_hourly_ticks
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
