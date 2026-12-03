**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N13): `tools/heartbeat_tick.py` gets the seam where the tower hands in its sender (`--send-cmd`, a JSON argv the tower owns, never a sender in the repo), a live gate (a state file with 3 clean dry runs, a stop file, `--outbox` and `--deadline`), `--state` in `--print-cron`, and `docs/heartbeat-tick-install.md`; the tick stays dry by default and this row turns nothing live.**

## Scope in and out

In: tools/heartbeat_tick.py (`main`, `_run`, `cron_lines`, new `--send-cmd`, new `--state`, new helpers `load_state`, `save_state`), a new doc docs/heartbeat-tick-install.md, new tests engine/tests/test_g11_v1_heartbeat_tick_live.py. The command runner is the existing one: `auto_stamp_tick.argv_of` and `auto_stamp_tick.runner` are imported (one copy), not copied.
Facts (read on main c92ea03f, 03-12-2026):
1. `main(argv, now, sender, out, jobs, unscheduled)` takes the sender only as a Python argument (heartbeat_tick.py:40); the `__main__` block calls `heartbeat.run("heartbeat_tick", main, ...)` with none (:111-113). `--live` with `sender is None`, no `--outbox` or a blank `--deadline` prints "REFUSED: --live needs a sender, --outbox and --deadline", exit 2 (:61-63). The module docstring says a shell run refuses `--live` (NOT CHECKED: no real sender exists in the repo) (:7); no test pins those words (grep on engine/tests).
2. Live send: `_run` opens the outbox with `notifier.open_outbox` and calls `heartbeat_notify.send_notes(ms, a.deadline, now, con=con, sender=sender, dry=False)`; `notifier.notify` returns a status in sent, duplicate, failed, invalid, no_lead and calls `sender(to, text, key)`, a raise leaves the row pending (heartbeat_notify.py:107-121, notifier.py:69-85, :107-135). One note per job per Dubai day (the key).
3. A file `<FILE>.off` ends the run with one line, exit 0 (:64-66); the run flocks `<FILE>.lock` (:74-86); a non-regular `--file` is never opened (:67-72).
4. `--print-cron --file F --outbox DB` prints exactly 2 lines (a `mkdir -p` comment, then `*/10 * * * * flock -n F.cron.lock timeout -k 10 120 PY TOOL --file F --outbox DB >> LOGS/heartbeat-tick.out 2>&1`) and writes nothing (heartbeat_tick.py:31-37, :54-60), pinned by engine/tests/test_g11_heartbeat_jobs.py (the `test_cron_line_has_a_120_s_timeout_inside_the_flock` test, len(out) == 2). The line carries no `--live`. It sets no `BIFROST_HEARTBEATS`: no doc on main does, and without it the tool writes no beat of its own (docstring :9).
5. The existing live tests inject `sender=` into `main` and expect the old gate only: test_g11_heartbeat_jobs.py (the `test_cli_live_with_all_three_sends_and_exits_1` test and the `test_cli_refuses_live_without_sender_outbox_or_deadline` test). They stay valid: the new gate applies only to the `--send-cmd` (shell) path.
6. The pattern to copy is tools/auto_stamp_tick.py: `CLEAN_NEEDED = 3`, `TIMEOUT = 60` (:22-23), `argv_of` (:65: a JSON list of non-empty strings, never a shell string), `runner` (:75: `subprocess.run(argv, input=json, shell=False, timeout, capture_output)`; a non-zero exit, a timeout or a missing binary raises RuntimeError), state JSON `{clean_dry: n}` written with tmp + os.replace, and the REFUSED text "--live needs 3 clean dry runs in the state file (have N)" (:107).
7. JOBS already has `heartbeat_tick` (interval 600, "every 10 minutes", heartbeat.py:28), matching the cron line.
Out: any sender, notifier or Dum-E client inside the repo (the command is the tower's: NOT CHECKED), the rows of other ticks (queue/ready/exit send switches are theirs), editing heartbeat_notify.py or notifier.py, the live switch itself: a PERSON adds `--live --send-cmd '[...]'` to the crontab line after reading the 3 dry lines; this row prints no line with `--live`.
Rule used: the live path is closed unless all of these hold: `--live`, `--send-cmd` (valid argv), `--outbox`, `--deadline`, `--state` with clean_dry >= 3, no `<FILE>.live-stop`. A state or command that cannot be read is REFUSED, exit 2, nothing opened or sent. Dry stays the default and the only mode of every printed cron line.

## Numbered points

| AP1 | with `--live --send-cmd ARGV --outbox DB --deadline T --state S` (clean_dry >= 3, no stop file) the tick sends one note per missed job through the command: the command gets ONE JSON line on stdin `{"key": job, "text": ..., "to": lead}` (sorted keys), the run prints `heartbeat tick missed=N not_checked=0 sent=N` and exits 1 | "N commands run, sent=N" | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Live::test_send_cmd_sends_one_note_per_missed_job |
| AP2 | `--live` without `--send-cmd` and without an injected sender is as on main: "REFUSED: --live needs a sender, --outbox and --deadline", exit 2, no outbox file made | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_live_without_a_sender_is_refused_as_before |
| AP3 | `--send-cmd` with `--live` and an injected sender (two sources) is REFUSED "REFUSED: --send-cmd and an injected sender are two senders", exit 2; `--send-cmd` without `--live` is REFUSED "REFUSED: --send-cmd needs --live", exit 2; nothing run | exit 2, 0 commands | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_send_cmd_needs_live_and_is_the_only_sender |
| AP4 | a `--send-cmd` that is not a JSON list of non-empty strings (a shell string, an empty list, a number, a nested list) is REFUSED with `argv_of`'s own text, exit 2 | exit 2, 0 commands | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_send_cmd_must_be_an_argv_list |
| AP5 | `--live --send-cmd` with no `--state`, or a state with clean_dry < 3, is REFUSED "REFUSED: --live needs 3 clean dry runs in the state file (have N)" (N = 0 when there is no file), exit 2, the outbox is not opened, nothing run | exit 2, 0 opens | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_live_needs_three_clean_dry_runs_in_the_state_file |
| AP6 | a dry run with `--state S` counts: clean_dry +1 when the run exits 0 or 1 (nothing NOT CHECKED), back to 0 when it exits 2; a run that ends at `<FILE>.off` or at a held lock counts nothing and does not reset; 3 dry runs in a row then allow AP1 | 0,1,2,3 | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::State::test_dry_runs_count_and_a_not_checked_run_resets |
| AP7 | the stop file `<FILE>.live-stop`: when it exists a `--live --send-cmd` run sends nothing, prints "heartbeat-tick live is stopped: <FILE>.live-stop exists, running dry" plus the dry "would send" lines, resets clean_dry to 0 and exits as a dry run would | 0 sends, count 0 | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Stop::test_stop_file_makes_the_run_dry_and_resets_the_count |
| AP8 | a state file that is a FIFO, a directory, a symlink, 70 MB, bad UTF-8, NaN, nested JSON deep enough for RecursionError, a bool or negative clean_dry, or any non-dict, is "NOT CHECKED: the state file cannot be read": a live run is REFUSED exit 2, a dry run still prints its notes and exits 2; never a traceback, never a hang; KeyboardInterrupt and SystemExit propagate | exit 2, 1 line | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::State::test_unsafe_state_files_are_not_checked |
| AP9 | a command that exits non-zero, times out, or is a missing binary leaves the note pending (as `notifier` does); the run prints "NOT CHECKED: note for <job>: <status>" for each status other than sent or duplicate, exits 2 (this applies to the `--send-cmd` path only) | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Live::test_failing_command_is_not_checked_exit_2 |
| AP10 | a second run on the same Dubai day for the same missed job sends nothing again (status duplicate): 0 further commands | 0 commands | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Live::test_same_day_second_run_sends_nothing |
| AP11 | `--print-cron ... --state S` prints the same 2 lines with `--state S` added before `>>`; without `--state` the 2 lines are byte-equal to main; neither line ever has `--live` or `--send-cmd` | 2 lines | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Cron::test_print_cron_adds_state_and_never_live |
| AP12 | docs/heartbeat-tick-install.md exists with: what one run does, exit codes, the beat file (`BIFROST_HEARTBEATS=FILE` as a crontab variable line above the cron line), `--print-cron`, the cron line, the dry step (3 clean dry lines), the live step (a person adds `--live --send-cmd '["..."]' --deadline "..."`, the command reads one JSON line on stdin, exit 0 = sent), the stop file, removal, a NOT CHECKED section (tower sender command, crontab, python) | "words present" | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Doc::test_install_doc_pins |
| AP13 | the doc's cron line equals the printed one; the doc has no `--live` inside a code block that is a cron line | "equal" | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Doc::test_doc_cron_line_equals_the_printed_line_and_is_dry |
| AP14 | the docstring line 7 now names the seam (`--send-cmd`, the state file, the stop file) instead of "no real sender exists in the repo"; the existing heartbeat tests pass unedited | "old tests green" | no layout | no layout | tests | engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_docstring_names_the_seam_and_old_gate_stays |

## Words

New printed words: (1) "REFUSED: --send-cmd and an injected sender are two senders" (NEEDS JARVIS); (2) "REFUSED: --send-cmd needs --live" (NEEDS JARVIS); (3) "REFUSED: --live needs 3 clean dry runs in the state file (have N)" (NEEDS JARVIS) (same words as auto_stamp_tick); (4) "heartbeat-tick live is stopped: <FILE>.live-stop exists, running dry" (NEEDS JARVIS); (5) "NOT CHECKED: the state file cannot be read" (NEEDS JARVIS); (6) "NOT CHECKED: note for <job>: <status>" (NEEDS JARVIS). The `<job>` is passed through the existing `heartbeat_notify._name` clean-up. `argv_of`'s text is reused as is. Existing words unchanged.

## Source of truth

tools/heartbeat_tick.py, tools/auto_stamp_tick.py (argv_of, runner, CLEAN_NEEDED), engine/bifrost/heartbeat_notify.py (send_notes, would_send), engine/bifrost/notifier.py (notify, open_outbox), engine/tests/test_g11_heartbeat_jobs.py, engine/bifrost/heartbeat.py (JOBS).
First cited fact: heartbeat_tick.py:40 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here; tools/, docs/ and engine/tests/ only, nothing under .github/). Switch that stays off: `--live` and `--send-cmd` are absent from every printed cron line and from the doc's cron block; a person adds them after 3 clean dry runs; `<FILE>.live-stop` switches it off again; `<FILE>.off` switches the whole tick off (as on main).

## Open questions

1. The tower's sender command (what it is, its stdin contract, which Dum-E op it calls) is NOT CHECKED: the doc states the contract this tool uses (one JSON line `{key, text, to}`, exit 0 = sent) and the tower side must match it. Owner: the coordinator. Ruling: pending.
2. Whether the command may be an argv list or the lead wants an injected Python hook only: NOT CHECKED. The row chose the argv form because the repo's own auto_stamp_tick uses it and the tower python is not importable here. Owner: the coordinator. Ruling: pending.
3. The notifier escalates a failed note to the escalation leads through the SAME sender (notifier.py:87-105): with a down command that is up to 3 attempts per missed job per run, each bounded by TIMEOUT 60 s inside the cron `timeout 120`: NOT CHECKED against the real command; the doc says so. Owner: the coordinator. Ruling: pending.
4. The crontab, the tower python path and the beat file path are NOT CHECKED. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: the command sends one note per missed job | engine/tests/test_g11_v1_heartbeat_tick_live.py::Live::test_send_cmd_sends_one_note_per_missed_job
DoD-2 | AP2: live without a sender is refused as before | engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_live_without_a_sender_is_refused_as_before
DoD-3 | AP3: one sender, and --send-cmd needs --live | engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_send_cmd_needs_live_and_is_the_only_sender
DoD-4 | AP4: the command must be an argv list | engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_send_cmd_must_be_an_argv_list
DoD-5 | AP5: live needs 3 clean dry runs | engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_live_needs_three_clean_dry_runs_in_the_state_file
DoD-6 | AP6: dry runs count and a NOT CHECKED run resets | engine/tests/test_g11_v1_heartbeat_tick_live.py::State::test_dry_runs_count_and_a_not_checked_run_resets
DoD-7 | AP7: the stop file makes the run dry | engine/tests/test_g11_v1_heartbeat_tick_live.py::Stop::test_stop_file_makes_the_run_dry_and_resets_the_count
DoD-8 | AP8: unsafe state files are NOT CHECKED | engine/tests/test_g11_v1_heartbeat_tick_live.py::State::test_unsafe_state_files_are_not_checked
DoD-9 | AP9: a failing command is NOT CHECKED, exit 2 | engine/tests/test_g11_v1_heartbeat_tick_live.py::Live::test_failing_command_is_not_checked_exit_2
DoD-10 | AP10: a second run the same day sends nothing | engine/tests/test_g11_v1_heartbeat_tick_live.py::Live::test_same_day_second_run_sends_nothing
DoD-11 | AP11: --print-cron adds --state, never --live | engine/tests/test_g11_v1_heartbeat_tick_live.py::Cron::test_print_cron_adds_state_and_never_live
DoD-12 | AP12: the install doc pins | engine/tests/test_g11_v1_heartbeat_tick_live.py::Doc::test_install_doc_pins
DoD-13 | AP13: the doc line equals the printed line and is dry | engine/tests/test_g11_v1_heartbeat_tick_live.py::Doc::test_doc_cron_line_equals_the_printed_line_and_is_dry
DoD-14 | AP14: the docstring names the seam, old gate stays | engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_docstring_names_the_seam_and_old_gate_stays

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (the seam, the gate and the doc share one function and one file; about 90 changed lines of code, 14 tests, one doc)
Risk: none
Test cases:
1. the command sends one note per missed job | test: engine/tests/test_g11_v1_heartbeat_tick_live.py::Live::test_send_cmd_sends_one_note_per_missed_job
2. live without a sender is refused as before | test: engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_live_without_a_sender_is_refused_as_before
3. live needs 3 clean dry runs in the state file | test: engine/tests/test_g11_v1_heartbeat_tick_live.py::Gate::test_live_needs_three_clean_dry_runs_in_the_state_file
4. dry runs count and a NOT CHECKED run resets | test: engine/tests/test_g11_v1_heartbeat_tick_live.py::State::test_dry_runs_count_and_a_not_checked_run_resets
5. the stop file makes the run dry and resets the count | test: engine/tests/test_g11_v1_heartbeat_tick_live.py::Stop::test_stop_file_makes_the_run_dry_and_resets_the_count
6. unsafe state files are NOT CHECKED, never a traceback | test: engine/tests/test_g11_v1_heartbeat_tick_live.py::State::test_unsafe_state_files_are_not_checked
7. a failing command is NOT CHECKED, exit 2 | test: engine/tests/test_g11_v1_heartbeat_tick_live.py::Live::test_failing_command_is_not_checked_exit_2
8. --print-cron adds --state and never --live | test: engine/tests/test_g11_v1_heartbeat_tick_live.py::Cron::test_print_cron_adds_state_and_never_live
9. the install doc pins | test: engine/tests/test_g11_v1_heartbeat_tick_live.py::Doc::test_install_doc_pins
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
