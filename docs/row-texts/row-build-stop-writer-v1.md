**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N3b): tools/build_progress_tick.py --apply --db LEDGER --switch FILE writes BUILD_STOPPED (through engine/bifrost/red_marker.send_back) for a stage 2 ticket the step says to stop; it stays REFUSED without the switch file a person makes, and the tick gets its heartbeat key and beat.**

## Scope in and out

In: tools/build_progress_tick.py (flags --db and --switch, one pure function `decide`, the writer, the heartbeat tail), engine/bifrost/heartbeat.py (one JOBS key), docs/build-progress-install.md (a stop-switch section; the one cron line is unchanged), the pins named in AP9, new tests.
Facts (read on main c92ea03f, 03-12-2026):
- tools/build_progress_tick.py:33 `WRITER = None`; :36 `REFUSED_APPLY = "REFUSED: --apply writes nothing: no writer is named"`; :95-98 `--apply` with no callable WRITER prints it, prints the summary and returns 2; judge (:55-73) turns a `step` result into a line text and says only "no movement" at the stop hour (comment :17-18: "nothing is stopped here"); the file ends `sys.exit(main())` (:134-135), so no heartbeat is written.
- engine/bifrost/build_progress.py:step (:30-48): action "stop" when `hour >= stop_hour()` (5 in engine/rules/sweep.json) and the count did not rise; `red_flag` (:56-61) is red only at hour 5.
- engine/bifrost/red_marker.py:send_back (:18-31): `send_back(con, ticket, hour, got, ts, now)` returns None unless `got["action"] == "stop"`, else `ledger.submit` of BUILD_STOPPED with source_id `stop:<ticket>:<hour>:<ts>`; at hour 5 the event carries `red` and a BOARD_SET order is queued. Because the source_id holds `ts`, a retry is a duplicate only when `ts` is the same: the caller must pass the window start (`since`), never the wall clock.
- tools/exit_tick.py:281-340 is the pattern: `--apply` with `--db` opens `db.migrate(db.connect(path))`, prints `<tool> writer=<name>` and writes through the ledger; `--apply` without a writer is REFUSED (:308-310; the writer is opened at :343-345).
- engine/bifrost/heartbeat.py:17-43: JOBS has 23 keys (24 after row NEW-N3a, 25 after NEW-N4: the builder sets the count to the merged main's count plus 1); engine/tests/test_g11_v1_build_progress_cron.py:66-77 pins that `--apply` with no --db is REFUSED, exit 2, and `WRITER` is None; :91-99 pins ONE cron line in docs/build-progress-install.md, every 5 minutes, with flock and timeout -k, no --apply.
- The sqlite ledger file is not the live KV: whether a BUILD_STOPPED in it moves the KV row from stage 2 to 1 is NOT CHECKED (the same open point as exit_tick, NEW-N1).
Out: the re-entry from BUILD_STOPPED (tools/reentry_tick.py), the board marker send (the BOARD_SET outbox row is only queued, as send_back does today), producing the results file (row NEW-N3a), turning the writer on (a person), the live KV, Dum-E, the tower crontab (NOT CHECKED).
Rule used: the stop is written only for an action "stop" read from a complete entry; anything NOT CHECKED stops nothing; a person, not this row, makes the switch file.

## Numbered points

| AP1 | `--apply` without `--db` is REFUSED exactly as on main (same text, summary line, exit 2, `WRITER` still None, nothing opened) | "refusal unchanged" | no layout | no layout | tests | engine/tests/test_g11_v1_n3b_build_stop.py::Refusal::test_apply_without_db_is_refused_as_before |
| AP2 | `--apply --db LEDGER` without `--switch FILE`, or with a switch path that is missing, a folder, a symlink or a FIFO (opened with `exit_tick.open_regular`, never blocks), is `REFUSED: --apply needs the stop switch file (a person makes it): <path>`, exit 2, ledger not opened | 0 writes, no hang | no layout | no layout | tests | engine/tests/test_g11_v1_n3b_build_stop.py::Refusal::test_apply_needs_a_regular_switch_file |
| AP3 | the pure `decide(ent)` returns the `build_progress.step` result for a good entry and raises ValueError for the same bad entries `judge` refuses; `judge` text is unchanged for every input of the existing tests | "same lines as before" | no layout | no layout | tests | engine/tests/test_g11_v1_n3b_build_stop.py::Decide::test_decide_and_judge_agree |
| AP4 | dry (no --apply): a ticket whose step is "stop" prints its existing line and then `would write: ticket <t> BUILD_STOPPED hour <h>`; the ledger file is not created or opened | line printed, 0 writes | no layout | no layout | tests | engine/tests/test_g11_v1_n3b_build_stop.py::Dry::test_dry_says_would_write_and_writes_nothing |
| AP5 | `--apply --db --switch` (switch exists): for each ticket with action "stop" the tool calls `red_marker.send_back(con, ticket, hour, got, ts=entry["since"], now=int(clock()))`; the ledger then holds ONE BUILD_STOPPED for that ticket (with `red` at hour 5 and its BOARD_SET order, not at hour 6 or more); the line is `written: ticket <t> BUILD_STOPPED hour <h>`; the tool prints `build_progress_tick writer=ledger-event` before the summary | 1 event per stopped ticket | no layout | no layout | tests | engine/tests/test_g11_v1_n3b_build_stop.py::Apply::test_stop_is_written_once_per_ticket_with_red_at_hour_5 |
| AP6 | a second run with the same entry is `already written: ticket <t> BUILD_STOPPED hour <h>` (send_back answered duplicate): 0 new events, 0 new orders, exit unchanged | 0 new rows | no layout | no layout | tests | engine/tests/test_g11_v1_n3b_build_stop.py::Apply::test_a_second_run_writes_nothing_new |
| AP7 | nothing is written for action baseline, keep (moved), already_done, not checked, a ticket not at stage 2, an entry with no whole `since`, or a ledger answer "rejected" (that one prints `NOT CHECKED: ticket <t>: the ledger refused BUILD_STOPPED (<reason>)`, exit 2); the other tickets are still handled | 0 events for those | no layout | no layout | tests | engine/tests/test_g11_v1_n3b_build_stop.py::Apply::test_only_a_stop_is_written_and_a_refusal_is_not_checked |
| AP8 | hostile input stays NOT CHECKED, exit 2, never a traceback: a results file that is a FIFO, symlink, 70 MB, bad UTF-8, NaN, nested 100000 deep; a `since` that is a bool, float, negative or 400 digits; KeyboardInterrupt and SystemExit propagate | exit 2, 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_n3b_build_stop.py::Hostile::test_hostile_results_and_since_are_not_checked |
| AP9 | JOBS gets `"build_progress_tick": dict(interval=300, at=None, tz="UTC", schedule="every 5 minutes")` (the cron line of docs/build-progress-install.md is `*/5`); the file ends `sys.exit(heartbeat.run("build_progress_tick", main, os.environ.get("BIFROST_HEARTBEATS")))`; existing-test edit needs a grant: engine/tests/test_g11_heartbeat_jobs.py:31 and :40 and engine/tests/test_g11_heartbeat_jobs_entry.py:46, :65 and :49 (the key set) (key count and key set, +1), engine/tests/test_g11_row_state_stores.py (the sqlite openers table: add "tools/build_progress_tick.py": "migrates a ledger file for the BUILD_STOPPED writer"); engine/tests/test_g11_v1_build_progress_cron.py is NOT edited (AP1 keeps its pins true) | "key, wrapper and pins" | no layout | no layout | tests | engine/tests/test_g11_v1_n3b_build_stop.py::Jobs::test_jobs_key_and_the_heartbeat_wrapper |
| AP10 | docs/build-progress-install.md says in one new section `## The stop switch` that the stop is written only with `--apply --db LEDGER --switch FILE` typed by a person, that the cron line never carries it, how to turn it off (remove the file), and that the KV effect of the sqlite ledger write is NOT CHECKED; the doc still has exactly one cron line (`*/5`, flock, timeout -k, no --apply) | "existing doc test still green" | no layout | no layout | tests | engine/tests/test_g11_v1_n3b_build_stop.py::Doc::test_doc_names_the_switch_and_keeps_one_cron_line |

## Words

New printed words, listed in full:
- `would write: ticket <t> BUILD_STOPPED hour <h>`
- `written: ticket <t> BUILD_STOPPED hour <h>`
- `already written: ticket <t> BUILD_STOPPED hour <h>`
- `build_progress_tick writer=ledger-event`
- `REFUSED: --apply needs the stop switch file (a person makes it): <path>`
- `NOT CHECKED: ticket <t>: the ledger refused BUILD_STOPPED (<reason>)`
- the refusal text of main (`REFUSED: --apply writes nothing: no writer is named`) is kept.

## Source of truth

tools/build_progress_tick.py (:33-36, :55-73, :95-98, :134), engine/bifrost/build_progress.py (step, red_flag), engine/bifrost/red_marker.py (send_back), tools/exit_tick.py (the writer pattern, open_regular), engine/bifrost/heartbeat.py, engine/tests/test_p0_red_marker.py (how a ledger is seeded for send_back tests), engine/tests/test_g11_v1_build_progress_cron.py.
First cited fact: tools/build_progress_tick.py:33 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The builder changes only tools/, docs/, engine/bifrost/heartbeat.py and engine/tests/; nothing under .github/.

## Open questions

1. KV effect NOT CHECKED: the writer targets the sqlite ledger (`--db`); whether the live KV row leaves stage 2 on a BUILD_STOPPED there is not known (same question as the exit_tick writer, row NEW-N1). Owner: the coordinator. Ruling: pending.
2. The stop reaches the board and the lead only through the queued BOARD_SET order and the sweep: no message is sent by this row (NEW-N11 owns the messages). Owner: the coordinator. Ruling: pending.
3. The switch is a plain file a person makes; whether the lead wants a second guard (the 3 clean dry runs rule) is a ruling, NOT CHECKED; this row only keeps it off. Owner: the coordinator.
4. Needs the results file of row NEW-N3a to be of use; with a hand-made file the tool still works. Owner: the coordinator. Ruling: pending.
5. R2 ruling (coordinator, WO-M42342, 03-12 04:00): NO crontab line may carry the sqlite-ledger writers (`exit_tick --db ... --apply`, `event_writers --apply`) while they write the sqlite ledger: the one ledger is the KV (owner ruling 30-11). It becomes allowed only after the KV move of row NEW-N1a exists and the writer goes through it; until then this row ships the tool dry and its install doc prints no `--apply` line. Owner: the coordinator.

## Definition of done

DoD-1 | AP1: --apply without --db is refused as before | engine/tests/test_g11_v1_n3b_build_stop.py::Refusal::test_apply_without_db_is_refused_as_before
DoD-2 | AP2: the switch must be a regular file | engine/tests/test_g11_v1_n3b_build_stop.py::Refusal::test_apply_needs_a_regular_switch_file
DoD-3 | AP3: decide and judge agree | engine/tests/test_g11_v1_n3b_build_stop.py::Decide::test_decide_and_judge_agree
DoD-4 | AP4: dry says would write | engine/tests/test_g11_v1_n3b_build_stop.py::Dry::test_dry_says_would_write_and_writes_nothing
DoD-5 | AP5: one BUILD_STOPPED per stopped ticket, red at hour 5 | engine/tests/test_g11_v1_n3b_build_stop.py::Apply::test_stop_is_written_once_per_ticket_with_red_at_hour_5
DoD-6 | AP6: a second run writes nothing new | engine/tests/test_g11_v1_n3b_build_stop.py::Apply::test_a_second_run_writes_nothing_new
DoD-7 | AP7: only a stop is written | engine/tests/test_g11_v1_n3b_build_stop.py::Apply::test_only_a_stop_is_written_and_a_refusal_is_not_checked
DoD-8 | AP8: hostile input | engine/tests/test_g11_v1_n3b_build_stop.py::Hostile::test_hostile_results_and_since_are_not_checked
DoD-9 | AP9: JOBS key and heartbeat wrapper | engine/tests/test_g11_v1_n3b_build_stop.py::Jobs::test_jobs_key_and_the_heartbeat_wrapper
DoD-10 | AP10: the doc names the switch | engine/tests/test_g11_v1_n3b_build_stop.py::Doc::test_doc_names_the_switch_and_keeps_one_cron_line

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: S
Split: one piece (the writer is about 60 lines, the rest is tests, the JOBS key and the doc); the results producer is row NEW-N3a
Risk: data
Test cases:
1. --apply without --db is refused as before | test: engine/tests/test_g11_v1_n3b_build_stop.py::Refusal::test_apply_without_db_is_refused_as_before
2. the switch must be a regular file | test: engine/tests/test_g11_v1_n3b_build_stop.py::Refusal::test_apply_needs_a_regular_switch_file
3. dry says would write and writes nothing | test: engine/tests/test_g11_v1_n3b_build_stop.py::Dry::test_dry_says_would_write_and_writes_nothing
4. one BUILD_STOPPED per stopped ticket, red at hour 5 | test: engine/tests/test_g11_v1_n3b_build_stop.py::Apply::test_stop_is_written_once_per_ticket_with_red_at_hour_5
5. a second run writes nothing new | test: engine/tests/test_g11_v1_n3b_build_stop.py::Apply::test_a_second_run_writes_nothing_new
6. only a stop is written, a ledger refusal is NOT CHECKED | test: engine/tests/test_g11_v1_n3b_build_stop.py::Apply::test_only_a_stop_is_written_and_a_refusal_is_not_checked
7. hostile input is NOT CHECKED | test: engine/tests/test_g11_v1_n3b_build_stop.py::Hostile::test_hostile_results_and_since_are_not_checked
8. JOBS key and heartbeat wrapper | test: engine/tests/test_g11_v1_n3b_build_stop.py::Jobs::test_jobs_key_and_the_heartbeat_wrapper
9. the doc names the switch and keeps one cron line | test: engine/tests/test_g11_v1_n3b_build_stop.py::Doc::test_doc_names_the_switch_and_keeps_one_cron_line
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
