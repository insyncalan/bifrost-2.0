**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N8b): `tools/rework_tick_run.py` gets an apply switch (a state file `rework-tick.apply`, like `merge-failed.apply`) that a person creates, and `rework_tick_run` goes into `heartbeat.JOBS` so its beat is watched. The row turns nothing live: the file does not exist after the merge.**

## Scope in and out

In: tools/rework_tick_run.py (`paths`, `_run`, `finish`, the docstring), docs/rework-tick-install.md, engine/bifrost/heartbeat.py (`JOBS`), new tests engine/tests/test_g11_v1_n8b_rework_apply_switch.py.
Facts (read on main c92ea03f, 03-12-2026):
- The wrapper has no `--apply`: the docstring says "This tool has NO --apply and never passes one" (tools/rework_tick_run.py:12); `_run` builds the tick command as `[python, rework_tick.py, "--kv", "--prs", prs]` only (:127) and `finish` prints the fixed word `mode=dry` and logs `"mode": "dry"` (:83-84).
- The tick itself takes `--apply` and `--outbox FILE`; `--kv --apply` without `--outbox` writes nothing and exits 2 (tools/rework_tick.py:15, :293-295, :319-320). With both, a PASS is one guarded `KVLedger.move` 4R -> 4 and a fail writes the job row to the outbox-only file (rework_tick.py:261-275).
- The pattern to copy: tools/merge_failed_run.py:118 `mode = "apply" if os.path.isfile(os.path.join(sd, "merge-failed.apply")) else "dry"`; tools/release_tick_run.py:99 and tools/cut_run.py:58 do the same with a state file. The printed cron line never carries the switch (tools/rework_tick_run.py:40-45).
- `heartbeat.JOBS` has `rework_tick` (interval 600, heartbeat.py:27) but NOT `rework_tick_run`, although the wrapper writes the beat `rework_tick_run` (rework_tick_run.py:174); a stopped wrapper is therefore not seen. The wrapper's cron line is every 5 minutes (rework_tick_run.py:44), so the interval is 300. `JOBS` has 23 keys (pinned at engine/tests/test_g11_heartbeat_jobs.py:31 and test_g11_heartbeat_jobs_entry.py:46,65).
- Existing wrapper tests that must stay green unchanged: engine/tests/test_g11_v1_rework_chain.py `Wrapper::test_apply_is_never_passed_to_the_tick` (no switch file, so no `--apply`; the `--apply` flag is still refused by argparse), `Doc::test_dry_default_and_one_cron_line` (doc regex `--apply[^\n]*person[^\n]*3 clean dry runs` must still match).
Out: any KV write by this row (the file is not created), the consumer of the outbox (row NEW-N8a), the retirement of the queue row (NEW-N8d), the crontab.
Rule used: live only behind a state file a PERSON creates; a switch that cannot be read as a plain file means dry (fail closed); the stop file wins.
Switch that stays OFF: `STATE/rework-tick.apply` is not created by code, the tests or the doc steps.

## Numbered points

| AP1 | with no `rework-tick.apply` the run is exactly as on main: the tick command has no `--apply` and no `--outbox`, the summary line says `mode=dry`, the log says `"mode": "dry"` | 0 `--apply` in the commands | no layout | no layout | tests | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_no_file_means_dry_and_the_same_command_as_main |
| AP2 | when `STATE/rework-tick.apply` is a regular file the tick command is `PYTHON CHECKOUT/tools/rework_tick.py --kv --prs STATE/rework-prs.json --apply --outbox STATE/rework-outbox.sqlite` (order as written), the summary says `mode=apply`, the log says `"mode": "apply"` | 1 `--apply`, 1 `--outbox` | no layout | no layout | tests | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_a_regular_apply_file_adds_apply_and_outbox_to_the_tick_only |
| AP3 | the producer command (`rework_prs.py`) never gets `--apply` or `--outbox`, in either mode | 0 | no layout | no layout | tests | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_the_producer_never_gets_apply |
| AP4 | a switch that is a symlink, a folder or a FIFO (anything but a regular file by `lstat`) is dry, with one added line `NOT CHECKED: rework-tick.apply is not a regular file, run is dry`; the FIFO is never opened | "dry, no hang" | no layout | no layout | tests | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Hostile::test_symlink_dir_and_fifo_switch_are_dry_and_never_opened |
| AP5 | the stop file wins: with both `rework-tick.stop` and `rework-tick.apply` nothing runs, the log mode is `stopped` | 0 commands | no layout | no layout | tests | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_stop_file_wins_over_the_apply_file |
| AP6 | `--print-cron` output is byte-identical to main and carries neither `--apply` nor `--outbox` | same 2 lines | no layout | no layout | tests | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Cron::test_print_cron_never_carries_the_switch |
| AP7 | exit and not-checked rules are unchanged in apply mode: the tick's exit 0 or 2 is the wrapper's exit, an `--apply` run that exits another code or prints nothing is `NOT CHECKED: rework run did not complete (...)`, exit 2 | "same as dry" | no layout | no layout | tests | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_apply_mode_keeps_the_exit_rules |
| AP8 | `heartbeat.JOBS` gets `"rework_tick_run": dict(interval=300, at=None, tz="UTC", schedule="every 5 minutes")`; the tool's last line still is `heartbeat.run("rework_tick_run", main, ...)`; a missing beat of 600 s (two intervals) is listed by `heartbeat_notify.missed` | key present, 1 entry | no layout | no layout | tests | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Jobs::test_rework_tick_run_is_a_watched_job_every_5_minutes |
| AP9 | the install doc says what the file does, who creates it (a person, after 3 clean dry runs), how to remove it, and that `--apply` writes an outbox file `STATE/rework-outbox.sqlite`; the old sentence "The tool has no `--apply` flag ..." is rewritten, the regex of the old Doc test still matches; no person names | "doc test passes" | no layout | no layout | tests | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Doc::test_install_doc_names_the_switch_file_and_the_person_step |
| AP10 | hostile input: a prs file or tick output that is huge, bad UTF-8, NaN or nested json, a run command that raises RecursionError or MemoryError: one NOT CHECKED line, exit 2, no traceback; KeyboardInterrupt and SystemExit propagate | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Hostile::test_bad_output_is_one_not_checked_line_and_interrupts_propagate |

## Words

New printed words (all in tools/rework_tick_run.py):
1. `mode=apply` in the summary line (the other value `mode=dry` is on main).
2. `NOT CHECKED: rework-tick.apply is not a regular file, run is dry`.
The log field `mode` may now be `apply`.

## Source of truth

tools/rework_tick_run.py, tools/rework_tick.py (main_kv, run_kv, --apply/--outbox), tools/merge_failed_run.py (the switch pattern), engine/bifrost/heartbeat.py (JOBS, run), engine/bifrost/heartbeat_notify.py (missed), docs/rework-tick-install.md, engine/tests/test_g11_v1_rework_chain.py (Wrapper, Doc).
First cited fact: tools/rework_tick_run.py:12 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here; tools, engine and docs files only; nothing under .github/).

## Open questions

1. Existing-test edits that need a grant (the coordinator's WO id): engine/tests/test_g11_heartbeat_jobs.py:31 (23 -> 24) and :40 (19 -> 20, the watched-tools count), engine/tests/test_g11_heartbeat_jobs_entry.py:46 and :65 (23 -> 24) and :49 (the key set gets `rework_tick_run`). If another N row adds a JOBS key first, every number is that count plus one. NOT CHECKED whether other tests pin the JOBS size (grep found these three files only on c92ea03f). Owner: the coordinator. Ruling: pending.
2. In apply mode the outbox file name `rework-outbox.sqlite` is fixed in `paths()`; row NEW-N8a reads the same name. Order: either may merge first. Owner: the coordinator. Ruling: pending.
3. Whether a person wants `--apply` to move tickets 4R -> 4 on the first run after 3 clean dry runs, or a first run with the outbox only: the tick has no such split (rework_tick.py:261-275). Needs the owner. Owner: the coordinator. Ruling: pending.
4. Tower crontab, python and timezone: NOT CHECKED. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: no switch file, same command and mode=dry | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_no_file_means_dry_and_the_same_command_as_main
DoD-2 | AP2: a regular switch file adds --apply and --outbox to the tick | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_a_regular_apply_file_adds_apply_and_outbox_to_the_tick_only
DoD-3 | AP3: the producer never gets --apply | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_the_producer_never_gets_apply
DoD-4 | AP4: a symlink, folder or FIFO switch is dry | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Hostile::test_symlink_dir_and_fifo_switch_are_dry_and_never_opened
DoD-5 | AP5: the stop file wins | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_stop_file_wins_over_the_apply_file
DoD-6 | AP6: the cron line never carries the switch | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Cron::test_print_cron_never_carries_the_switch
DoD-7 | AP7: exit rules unchanged in apply mode | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_apply_mode_keeps_the_exit_rules
DoD-8 | AP8: rework_tick_run is a watched job | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Jobs::test_rework_tick_run_is_a_watched_job_every_5_minutes
DoD-9 | AP9: the doc names the switch and the person step | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Doc::test_install_doc_names_the_switch_file_and_the_person_step
DoD-10 | AP10: hostile output is one NOT CHECKED line | engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Hostile::test_bad_output_is_one_not_checked_line_and_interrupts_propagate

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: S
Split: one piece (the switch and the JOBS key touch the same wrapper and its beat; the grant edits are 5 lines)
Risk: data
Test cases:
1. no switch file gives the main command and mode=dry | test: engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_no_file_means_dry_and_the_same_command_as_main
2. a regular switch file adds --apply and --outbox to the tick only | test: engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_a_regular_apply_file_adds_apply_and_outbox_to_the_tick_only
3. the producer never gets --apply | test: engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_the_producer_never_gets_apply
4. a symlink, folder or FIFO switch is dry and never opened | test: engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Hostile::test_symlink_dir_and_fifo_switch_are_dry_and_never_opened
5. the stop file wins over the switch | test: engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_stop_file_wins_over_the_apply_file
6. the printed cron line never carries the switch | test: engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Cron::test_print_cron_never_carries_the_switch
7. exit rules are the same in apply mode | test: engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Switch::test_apply_mode_keeps_the_exit_rules
8. rework_tick_run is in JOBS with interval 300 | test: engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Jobs::test_rework_tick_run_is_a_watched_job_every_5_minutes
9. the doc names the switch and the person step | test: engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Doc::test_install_doc_names_the_switch_file_and_the_person_step
10. hostile output is one NOT CHECKED line, interrupts propagate | test: engine/tests/test_g11_v1_n8b_rework_apply_switch.py::Hostile::test_bad_output_is_one_not_checked_line_and_interrupts_propagate
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
