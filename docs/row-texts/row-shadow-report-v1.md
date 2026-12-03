**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N16a): `tools/shadow_report.py` is a read-only report that prints, for each live tick that has an owner switch, how many runs its log shows, how many clean runs in a row, the NOT CHECKED count, the last run time and the last heartbeat, and says `ready for the owner switch: yes|no` (yes = 3 clean runs in a row); it is the evidence file each tick needs before its owner switch, and it turns nothing on.**

## Scope in and out

In: tools/shadow_report.py (new), docs/shadow-report-install.md (new), engine/tests/test_g11_v1_shadow_report.py (new).
Facts (read on main c92ea03f, 03-12-2026): no shadow report tool exists for the ticks (tools/shadow_daily.py is a different thing: the daily Keeper-against-engine compare, tools/shadow_daily.py:1); the install docs name the rule "3 clean shadow runs (dry runs) in a row before live" but each defines clean by its own run line, so a report needs one profile per tick:
- queue tick: run line `queue-tick-run <ts> exit=<code> mode=<dry|send>[ not run]` (tools/queue_tick_run.py:98); clean = `exit=0`, `mode=dry`, no `not run` (docs/queue-tick-install.md:21); switch file `STATE/queue-tick.send` (docs/queue-tick-install.md:37); log `LOGS/queue-tick.out` (:29); heartbeat key `queue_tick` (engine/bifrost/heartbeat.py JOBS).
- merge-failed: `merge-failed-run <ts> poll=<s> events=<n> mode=<dry|apply> exit=<code>[ not run clean]` (tools/merge_failed_run.py:121); clean = `exit=0` and `mode=dry` (docs/merge-failed-tick-install.md:17: exit 0, not_checked=0, failed=0 of the tick's own lines); switch `STATE/merge-failed.apply` (:118 of the runner); log `LOGS/merge-failed-tick.out`; heartbeat `merge_failed_run` (JOBS has it and `merge_failed_tick`; which one the cron wrapper writes: NOT CHECKED, docs/merge-failed-tick-install.md:15 says the `merge_failed_tick` beat is never written under the cron).
- release tick: `release-tick-run <ts> mode=<dry|apply> exit=<code> writes=<n> kv_not_checked=<n> clean=<yes|no|->` (tools/release_tick_run.py:63); clean = `clean=yes` (docs/release-tick-install.md:21), the 3 on 3 different hours (:23); switch `STATE/release-tick.apply` (:44); log `LOGS/release-tick.out`; heartbeat `release_tick`.
- cut: `CUT RUN dry|apply: <cmd>; state=<s>; cut_file=<f>; alert=<no|...>` (tools/cut_run.py:553; `alerted = "no"` at :540); no exit code in the line; switch `STATE/cut.apply` (docs/cut-run-install.md:45; the Dum-E switch `daily_cut` is a second switch, NOT readable by this tool); log `LOGS/cut.out`; heartbeat `cut_run`.
- exit tick: `exit-tick-run <ts> tickets=<n> checked=<n> jobs=<n> written=<n> not_checked=<n> exit=<code>` (tools/exit_tick_run.py:234); no mode field; switch: `--apply` typed into the crontab by a person (docs/exit-tick-install.md:52), guarded by 3 clean dry runs in `exit-tick-runs.jsonl`; log `LOGS/exit-tick.out`; heartbeat `exit_tick_run`.
- rework tick: `rework-tick-run <ts> mode=dry tickets=<n> jobs=<n> not_checked=<n> exit=<code>` (tools/rework_tick_run.py:83); switch: a person adds `--apply --outbox FILE` to the tick by hand, the wrapper has none (docs/rework-tick-install.md:19); log `LOGS/rework-tick.out`; heartbeat `rework_tick`.
- ready tick: `ready-tick-run <ts> mode=<dry|apply> rc=<n> <summary>` (tools/ready_tick_run.py:199); clean = `mode=dry` and `rc=0` (docs/ready-tick-install.md:34); switch: `--apply --requester ID` typed by a person; log `LOGS/ready-tick.out`; heartbeat `ready_fix_tick`.
- pickup tick: `pickup-tick-run <ts> mode=<dry|live> tickets=<n> picked=<n> skipped=<n> exit=<code>` (tools/pickup_tick_run.py:246); clean = `mode=dry`, `exit=0` and no NOT CHECKED or REFUSED line (docs/pickup-tick-install.md:26); switch: `--apply` typed into the crontab; log `LOGS/pickup-tick.out`; heartbeat `pickup_tick_run`.
- sweep tick: `sweep tick visits=<n> waiting=<n> pass=<n> fail=<n> not_checked=<n> would_write=<n> shadow=<True|False>` (tools/sweep_tick.py:375); no ts and no exit in the line; clean = `not_checked=0` and `shadow=True`; switch: `--apply --state FILE` typed by a person (docs/sweep-tick-install.md:49); log `LOGS/sweep-tick.out`; heartbeat `sweep_tick`. The doc says exit 2 is the EXPECTED shadow result today (docs/sweep-tick-install.md:43), so the report will say `no` for it until the gather readers exist.
The heartbeat file: json lines `{job, ts, result: ok|fail}` read by the shared safe reader `bifrost.heartbeat.last(path)` (engine/bifrost/heartbeat.py:212), which raises `BeatsUnreadable` for a bad file; jobs are written with `os.environ.get("BIFROST_HEARTBEATS")` as path (tools/exit_tick_run.py:245).
The controls tool already asks for evidence: `controls.py switch <job> live --evidence <shadow lines file>` needs at least 3 non-blank lines (docs/controls-install.md:23-26).
Out: any switch (no switch file is made, no crontab line, no `--apply` anywhere), the tower crontab and logs (NOT CHECKED), the owner's go, the Dum-E `daily_cut` switch, a scheduled run of the report (it is run by a person), any change to the 9 ticks.
Rule used: a report is evidence, not a go; anything it cannot read is `no`, never `yes`; the owner switch stays off.

## Numbered points

| AP1 | `python3 tools/shadow_report.py --state-dir STATE [--logs-dir LOGS] [--beats FILE] [--window N] [--tick NAME ...]` prints one line per tick of the 9 profiles (queue-tick, merge-failed, release-tick, cut, exit-tick, rework-tick, ready-tick, pickup-tick, sweep-tick), then one summary line; with `--tick` only the named ones; an unknown name is REFUSED exit 2. `--logs-dir` defaults to `STATE/logs`, `--beats` to the env `BIFROST_HEARTBEATS`, `--window` to 50 runs | 9 lines + 1 | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Report::test_one_line_per_tick_and_a_summary |
| AP2 | line form (one line, plain words): `shadow-report <tick> runs=<n> clean_in_a_row=<n> not_checked=<n> last_run=<ts or none> beat=<ok\|fail\|none\|NOT CHECKED> switch=<on\|off\|typed in crontab: not read> ready for the owner switch: <yes\|no>`; summary: `shadow-report ticks=<n> ready=<n> not_ready=<n> not_checked=<n>` | "exact words" | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Report::test_line_words_are_exact |
| AP3 | a run = the lines of the log up to and including a run line of the tick's prefix; `runs` counts the run lines in the last `--window` runs; a run is clean by the tick's rule (Facts) AND its block has no line that starts `NOT CHECKED`, `REFUSED` or `Traceback`; `clean_in_a_row` = the clean runs at the END of the log (the newest) counted back to the first one that is not clean | "counts match a fixture log per tick" | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Clean::test_clean_rule_per_tick |
| AP4 | `not_checked` = the number of lines in the window that start `NOT CHECKED`; a `busy` line (lock held) is no run and breaks nothing; a `stopped` line is a run that is not clean (it breaks the streak, as the wrapper's own 3-clean gate does) | "counts match" | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Clean::test_busy_is_no_run_and_stopped_breaks_the_streak |
| AP5 | `ready for the owner switch: yes` only when `clean_in_a_row >= 3`, the last run is a dry/shadow run, and the log was read; a log that is missing, unreadable or empty is `no` with `runs=0`; for the release tick the 3 clean runs must be on 3 different hours of the run line time | 2 clean = no, 3 clean = yes, release 3 in one hour = no | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Ready::test_three_clean_in_a_row_is_yes_and_two_is_no |
| AP6 | the last run being in a live mode (`mode=send`, `mode=apply`, `mode=live`, `CUT RUN apply`, `shadow=False`) is printed as `ready ... no` with the note `already live: the last run is not a shadow run` (a report never says yes about a tick that is already on) | "no" | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Ready::test_a_live_last_run_is_no |
| AP7 | `switch=` is read with lstat only for the four ticks that have a switch FILE (`queue-tick.send`, `merge-failed.apply`, `release-tick.apply`, `cut.apply`) in `STATE`: on = a regular file exists, off = it does not; the other five print `typed in crontab: not read`; the tool never creates, touches or removes any file | "files unchanged (hash and mtime) after a run" | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Switch::test_switch_is_read_and_nothing_is_written |
| AP8 | `beat=` is the newest beat of the tick's key (Facts) from `bifrost.heartbeat.last`: `ok` or `fail` with its age in minutes, `none` when the key has no beat, `NOT CHECKED` when no `--beats` and no env, the file is missing or `BeatsUnreadable` is raised; a beat never changes `ready` (the log decides) | 4 states | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Beat::test_beat_states |
| AP9 | `--evidence-dir DIR` writes, for each tick that is `ready ... yes`, ONE new file `DIR/<tick>-evidence.txt` holding the last 3 clean run lines (the lines `controls.py switch --evidence` reads, at least 3 non-blank) and the report line; an existing file is never overwritten (that tick prints `NOT CHECKED: <file> exists, not overwritten`, exit 2); a tick that is `no` writes no file; the write is atomic (temporary file in DIR, then rename) | 1 file per yes tick, 0 for no | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Evidence::test_evidence_file_only_for_yes_and_never_overwritten |
| AP10 | exit codes: 0 the report was printed (also when every tick is `no`), 2 a bad argument, a `--state-dir` that is not a folder, an unknown `--tick`, or an evidence file that exists; the exit is never 1 | "codes as listed" | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Exit::test_exit_codes |
| AP11 | hostile input: each log and the beat file is opened with lstat, `O_NONBLOCK|O_NOFOLLOW`, fstat regular-file check; a FIFO, a folder, a symlink, a 70 MB file (only the last 1 MiB is read), bad UTF-8, a 1 MB single line, a lone surrogate or control character in a line, NaN or nested json in the beat file: that tick prints `runs=0 ... ready for the owner switch: no` plus ONE `NOT CHECKED: <tick>: <reason>` line, exit stays 0 or 2 as AP10 says, never a traceback; printed text is escaped so a log line cannot forge a report line; `KeyboardInterrupt` and `SystemExit` propagate | 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Hostile::test_hostile_logs_are_not_checked_not_a_traceback |
| AP12 | the tool is read-only: no network, no KV, no Dum-E, no subprocess, no crontab call, no clock call other than an injected `now` for the beat age (tests inject it); `main(argv, out, now)` is the one entry | 0 outside calls | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Pure::test_no_outside_call_is_made |
| AP13 | the install doc docs/shadow-report-install.md names the command, the 9 profiles with their clean rule, that the report is evidence and not the owner's go, that no cron line is given (a person runs it before an owner switch), and that the owner switch stays off | the doc has those 5 statements | no layout | no layout | tests | engine/tests/test_g11_v1_shadow_report.py::Doc::test_install_doc_says_the_five_things |

## Words

New printed words (the full text, no other new words): the line of AP2 `shadow-report <tick> runs=<n> clean_in_a_row=<n> not_checked=<n> last_run=<ts or none> beat=<...> switch=<...> ready for the owner switch: <yes|no>`; the summary `shadow-report ticks=<n> ready=<n> not_ready=<n> not_checked=<n>`; the note `already live: the last run is not a shadow run`; `NOT CHECKED: <tick>: <reason>`; `NOT CHECKED: <file> exists, not overwritten`; `REFUSED: unknown tick <name>`. The words `clean`, `NOT CHECKED` and `REFUSED` keep the meaning they have in the install docs.

## Source of truth

The nine run-line sources and install docs in the Facts (tools/queue_tick_run.py, merge_failed_run.py, release_tick_run.py, cut_run.py, exit_tick_run.py, rework_tick_run.py, ready_tick_run.py, pickup_tick_run.py, sweep_tick.py; docs/*-install.md), engine/bifrost/heartbeat.py (JOBS, `last`, `BeatsUnreadable`), docs/controls-install.md (the evidence file).
First cited fact: tools/shadow_daily.py:1 (read on main).

## Guarded

GUARDED: not checked (tools, docs and tests only; no .github/ file, no CODEOWNERS entry read). Existing-test edits: none expected; if a pin in engine/tests that lists the files of tools/ changes, it needs a grant (the grant's WO id): NOT CHECKED, none read.

## Open questions

1. NOT CHECKED: the tower logs, tower crontab and the real beat file: the profiles are read from the code and docs on main; a first run on the tower must be read by eye. Owner: the coordinator. Ruling: pending.
2. NOT CHECKED: which heartbeat key the merge-failed cron wrapper writes (`merge_failed_run` or `merge_failed_tick`); the builder reads tools/merge_failed_run.py and uses the key it writes, and says so in the doc. Owner: the coordinator. Ruling: pending.
3. NOT CHECKED: the `alert=` values of the cut line other than `no` (the clean rule treats only `no` as clean); and whether `cut.apply` alone turns the cut live (the Dum-E switch `daily_cut` is also needed and is not read). Owner: the coordinator. Ruling: pending.
4. A tick whose `--apply` is typed in the crontab shows `switch=typed in crontab: not read`; the last run mode (AP6) is the only sign that it is already on. Owner: the coordinator. Ruling: pending.
5. Order: independent of the other new rows; it reads the logs of ticks that already exist on main. The owner switch itself (queue, merge-failed, release, cut, exit, rework, ready, pickup, sweep) is the owner's, each in its own row. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: one line per tick and a summary | engine/tests/test_g11_v1_shadow_report.py::Report::test_one_line_per_tick_and_a_summary
DoD-2 | AP2: exact words | engine/tests/test_g11_v1_shadow_report.py::Report::test_line_words_are_exact
DoD-3 | AP3: the clean rule per tick | engine/tests/test_g11_v1_shadow_report.py::Clean::test_clean_rule_per_tick
DoD-4 | AP4: busy and stopped lines | engine/tests/test_g11_v1_shadow_report.py::Clean::test_busy_is_no_run_and_stopped_breaks_the_streak
DoD-5 | AP5: 3 clean in a row is yes, 2 is no | engine/tests/test_g11_v1_shadow_report.py::Ready::test_three_clean_in_a_row_is_yes_and_two_is_no
DoD-6 | AP6: a live last run is no | engine/tests/test_g11_v1_shadow_report.py::Ready::test_a_live_last_run_is_no
DoD-7 | AP7: the switch is read, nothing is written | engine/tests/test_g11_v1_shadow_report.py::Switch::test_switch_is_read_and_nothing_is_written
DoD-8 | AP8: the beat states | engine/tests/test_g11_v1_shadow_report.py::Beat::test_beat_states
DoD-9 | AP9: the evidence file | engine/tests/test_g11_v1_shadow_report.py::Evidence::test_evidence_file_only_for_yes_and_never_overwritten
DoD-10 | AP10: exit codes | engine/tests/test_g11_v1_shadow_report.py::Exit::test_exit_codes
DoD-11 | AP11: hostile files | engine/tests/test_g11_v1_shadow_report.py::Hostile::test_hostile_logs_are_not_checked_not_a_traceback
DoD-12 | AP12: no outside call | engine/tests/test_g11_v1_shadow_report.py::Pure::test_no_outside_call_is_made
DoD-13 | AP13: the install doc | engine/tests/test_g11_v1_shadow_report.py::Doc::test_install_doc_says_the_five_things

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (one read-only tool with a table of nine profiles, one doc, one test file; the profiles are data rows, the code is one reader and one printer; about 250 lines of code plus tests, over the S line, under two M)
Risk: none
Test cases:
1. one line per tick and a summary | test: engine/tests/test_g11_v1_shadow_report.py::Report::test_one_line_per_tick_and_a_summary
2. the line words are exact | test: engine/tests/test_g11_v1_shadow_report.py::Report::test_line_words_are_exact
3. the clean rule per tick | test: engine/tests/test_g11_v1_shadow_report.py::Clean::test_clean_rule_per_tick
4. busy is no run, stopped breaks the streak | test: engine/tests/test_g11_v1_shadow_report.py::Clean::test_busy_is_no_run_and_stopped_breaks_the_streak
5. 3 clean in a row is yes and 2 is no | test: engine/tests/test_g11_v1_shadow_report.py::Ready::test_three_clean_in_a_row_is_yes_and_two_is_no
6. a live last run is no | test: engine/tests/test_g11_v1_shadow_report.py::Ready::test_a_live_last_run_is_no
7. the switch is read and nothing is written | test: engine/tests/test_g11_v1_shadow_report.py::Switch::test_switch_is_read_and_nothing_is_written
8. the beat states | test: engine/tests/test_g11_v1_shadow_report.py::Beat::test_beat_states
9. the evidence file only for yes and never overwritten | test: engine/tests/test_g11_v1_shadow_report.py::Evidence::test_evidence_file_only_for_yes_and_never_overwritten
10. hostile logs are NOT CHECKED, not a traceback | test: engine/tests/test_g11_v1_shadow_report.py::Hostile::test_hostile_logs_are_not_checked_not_a_traceback
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
