**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N2a): tools/sweep_events.py makes the sweep-events.json file the hourly sweep reads (the stage clocks), from the KV rows and the engine stage event log; today nothing makes it, so every ticket at stage 1 to 5 is NOT CHECKED.**

## Scope in and out

In: tools/sweep_events.py (new), engine/bifrost/heartbeat.py (one JOBS key), docs/sweep-tick-install.md (text only), new tests.
Facts (read on main c92ea03f, 03-12-2026):
1. tools/sweep_tick.py reads `--events FILE`, a json list of `{ticket, event, ts}` (events_from_file, tools/sweep_tick.py:199-212; at most 8 MB; a bad entry is counted). Its doc says the file is "made by the caller" (docs/sweep-tick-install.md, "Stage clocks come from `--events FILE`") and the cron line carries `--events STATE/sweep-events.json`. No file in tools/ or engine/ writes that file (V1 re-run P2: "sweep-events.json (stage clocks) has NO producer").
2. The clock of a stage is the latest event of the names in `clocks` of engine/rules/sweep.json: "1": READY_CHECK_PASSED, BUILD_STOPPED; "2": BUILD_ENTRY_CHECKED, QA_FAILED; "3": BUILD_EXIT_CHECKED; "4": QA_PASSED; "4R": MERGE_FAILED; "5": MERGED; "0": none (counts from the row field `entered`). `sweep_runner.hour_of` (engine/bifrost/sweep_runner.py:27-42) keeps only events whose name is in the list of the ticket's current stage, so ONE event per ticket with a name of that list is enough.
3. The KV row holds no event log (engine/bifrost/kv_ledger.py:4). The engine stage event log is the JetStream stream ENGINE_EVENTS, one event per KV stage change `{ticket, from, to, ts, actor, role, basis, pr, source_rev}` (engine/bifrost/stage_events.py:15-19, `event_of`: no event when the stage number does not change), read through `stage_events.read_events(store)` and `stage_events_store.open_reader()` (a sync `read_all()`, tower python with nats-py; stage_events_store.py:84-99). `from` and `to` are KV stage numbers. Whether the stream exists and `ledger_guard` publishes to it live: NOT CHECKED (tower).
4. Numbering: a row is numbering 1 (old KV 0..8) or 2 (new 0..6) by the field `stage_numbering` (`kv_ledger.numbering_of`, kv_ledger.py:42-52); numbering 1 maps KV 3, 4, 5 to engine 3, KV 6 to engine 4, KV 7 to 5, KV 8 to 6 (`engine_view`, `ENGINE_TO_KV`, STAGE_NAMES_KV, kv_ledger.py:21-27). tools/stage_renumber.py writes through `kv_ledger.cli_open("stage-renumber")`, so the actor of its stage events is `stage-renumber` (tools/stage_renumber.py:207; that `ledger_guard` passes `by` as the event actor: `event_of` takes `by`, stage_events.py:44-56).
5. A move into rework keeps the KV stage number (sub_state only), so it makes NO stage event; tools/merge_failed_tick.py:236-237 writes `merge_failed_seen: {"at": <iso>}` in the same write when it moves a row to 4R without a job (and `rework_job` when it makes a job). So the 4R clock (MERGE_FAILED) can only come from that row field.
6. The rows and their engine stage: `sweep_tick.tickets_from_rows(rows)` (tools/sweep_tick.py:42-60) returns `{ticket: {stage, ...}}` (stage "4R" for sub_state rework) and the NOT CHECKED lines for rows outside the rules: reused, not copied.
7. `heartbeat.JOBS` (engine/bifrost/heartbeat.py:17-41) has 23 keys; engine/tests/test_g11_heartbeat_jobs.py:31 pins `len(heartbeat.JOBS) == 23`. The minutes in use: feed 3,8,13,..; 7 merge; 11 board; 14 exit; 17 sweep; 20 release; 31 qa; 37 read; 43 reentry. New key `sweep_events`: interval 3600, schedule `hourly at minute 12` (before the sweep at 17, off the others).
Out: the readers of the rungs (rows NEW-N2b, NEW-N2c), sweep_tick itself, the exit move (row NEW-N1a), the stage 0 clock (`entered`: no tool writes it, NOT CHECKED), installing the cron line, the tower stream.
Rule used: the tool is READ ONLY on the KV and the stream; its only write is the local `--out` file, and only with `--write`; a clock it cannot read is a NOT CHECKED line and no entry, never a guessed time; an old file is never emptied by a failed run. The sweep stays dry (`ALLOWED` ships empty, sweep_tick.py:30): nothing here turns it live.

## Numbered points

| AP1 | for every KV row at engine stage 1, 2, 3, 4 or 5 whose latest stage event enters that stage, one entry `{ticket, event, ts}` with `event` = the FIRST name of `clocks[stage]` in sweep.json (read from the file, not repeated in code) and `ts` = the whole-second `ts` of the event that entered the stage; the output list is accepted by `sweep_tick.events_from_file` with 0 skipped entries | "one entry per ticket" | no layout | no layout | tests | engine/tests/test_g11_v1_n2a_sweep_events.py::Entries::test_each_stage_gets_one_clock_entry_the_sweep_reads |
| AP2 | the entry time is the move INTO the engine stage, not a move inside it: numbering 1 KV 3 -> 4 -> 5 stays engine 3, the clock is the move into KV 3 | "ts of the first move" | no layout | no layout | tests | engine/tests/test_g11_v1_n2a_sweep_events.py::Entries::test_a_move_inside_an_engine_stage_does_not_restart_the_clock |
| AP3 | stage 4R: `ts` = `merge_failed_seen.at` of the row (iso text with an offset, read with `datetime.fromisoformat`), event MERGE_FAILED; a row with no such field (a `rework_job` row), or a time with no offset, or text that does not parse: `NOT CHECKED: ticket T: ...`, no entry | "entry or NOT CHECKED" | no layout | no layout | tests | engine/tests/test_g11_v1_n2a_sweep_events.py::Rework::test_4r_clock_comes_from_merge_failed_seen_or_is_not_checked |
| AP4 | a row whose latest stage event does not enter the row's stage (the log and the row disagree), a row with no stage event, an event with a `to` outside the map: NOT CHECKED for that ticket, no entry; the other tickets are still done; stage 0 rows give no entry and no NOT CHECKED line (their clock is `entered`); rows outside the stage rules and keys whose read failed are listed as the sweep lists them | 0 entries for it | no layout | no layout | tests | engine/tests/test_g11_v1_n2a_sweep_events.py::Entries::test_log_and_row_that_disagree_are_not_checked |
| AP5 | renumber: events of actor `stage-renumber` are never a clock; stage events before the first of them are read with numbering 1, the ones after with the row's numbering (a ticket renumbered while at KV 6 keeps the clock of its move into QA_PASSED, not the renumber time) | "clock = true entry" | no layout | no layout | tests | engine/tests/test_g11_v1_n2a_sweep_events.py::Renumber::test_a_renumber_event_is_not_a_clock_and_old_events_use_old_numbers |
| AP6 | dry is the default: prints the lines and the summary, writes nothing; `--write` writes the whole file at once (temp file in the same folder, then `os.replace`, mode 0600); an `--out` that exists and is a link, folder, FIFO or device is REFUSED (exit 2) even dry | 0 writes dry | no layout | no layout | tests | engine/tests/test_g11_v1_n2a_sweep_events.py::Output::test_dry_writes_nothing_and_write_is_atomic |
| AP7 | a stage event log that cannot be read (the reader raises, a stored line is not an event) or a KV that cannot be opened: one NOT CHECKED line, exit 2, an existing `--out` file is left exactly as it was, nothing is emptied | "old file kept" | no layout | no layout | tests | engine/tests/test_g11_v1_n2a_sweep_events.py::Output::test_unreadable_log_or_kv_keeps_the_old_file |
| AP8 | read only: no `kvl.move`, no write to the stream, no GitHub call; hostile data (a ticket text with control characters or a lone surrogate, a huge or negative or bool `ts`, nested json in `basis`, 100k events) gives NOT CHECKED or a counted skip, never a traceback; every printed line is escaped (`exit_tick.safe_line`); KeyboardInterrupt and SystemExit propagate | exit 2, 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_n2a_sweep_events.py::Hostile::test_hostile_events_are_not_checked_and_interrupts_propagate |
| AP9 | the chain works: the output file given to `sweep_tick.main` (stub KV, `--events`) gives a stage 2 ticket its hour (`sweep T stage 2 hour N rung ...`), and a ticket moved since the file was made is NOT CHECKED "no stage clock start", never a wrong hour | "sweep reads the file" | no layout | no layout | tests | engine/tests/test_g11_v1_n2a_sweep_events.py::Chain::test_sweep_tick_reads_the_file_and_a_stale_file_is_safe |
| AP10 | `heartbeat.JOBS` has the key `sweep_events` (interval 3600, schedule `hourly at minute 12`), the tool beats under that name (`heartbeat.run_exit1_ok("sweep_events", main, env BIFROST_HEARTBEATS)`), and `--print-cron --state-dir DIR` prints the `mkdir -p` comment and `12 * * * * timeout -k 10 300 flock -n DIR/sweep-events.cron.lock <python> <checkout>/tools/sweep_events.py --out DIR/sweep-events.json --write >> DIR/logs/sweep-events.out 2>&1` (never anything else installed) | "key and line" | no layout | no layout | tests | engine/tests/test_g11_v1_n2a_sweep_events.py::Cron::test_jobs_key_beat_and_print_cron |

## Words

New printed words (tools/sweep_events.py):
- `NOT CHECKED: ticket <t>: <why>` per ticket not written (why: `no stage event`, `the stage log says stage <n>, the row says stage <m>`, `no merge_failed_seen.at on the row`, `merge_failed_seen.at has no offset or does not parse`, `an event has a stage outside the map`).
- `NOT CHECKED: the stage event log could not be read (<why>), nothing written`
- `NOT CHECKED: the KV could not be opened, nothing written` (after the line `cli_open` prints)
- `REFUSED: --out <path> exists and is not a regular file`
- `sweep_events tickets=<n> entries=<n> not_checked=<n> written=<path or ->` (the one summary line; exit 0 = nothing NOT CHECKED, 2 = anything NOT CHECKED or REFUSED or a bad argument).
- the heartbeat JOBS entry text `hourly at minute 12`.

## Source of truth

engine/rules/sweep.json (clocks), engine/bifrost/sweep_runner.py (`hour_of`), engine/bifrost/stage_events.py (`read_events`, `event_of`), engine/bifrost/stage_events_store.py (`open_reader`), engine/bifrost/kv_ledger.py (`numbering_of`, `engine_view`, `cli_open`, `rows`), tools/sweep_tick.py (`tickets_from_rows`, `events_from_file`), tools/merge_failed_tick.py (`merge_failed_seen`), tools/stage_renumber.py, tools/exit_facts.py (`_out_ok`, `_write_atomic`: the same write rules), docs/sweep-tick-install.md.
First cited fact: tools/sweep_tick.py:199 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). tools/, engine/bifrost/heartbeat.py, engine/tests/ and docs/ only; no file under .github/.

Existing-test edit needs a grant: engine/tests/test_g11_heartbeat_jobs.py:31 (`len(heartbeat.JOBS)` 23 becomes 24) and any other test line that pins the exact key list of `heartbeat.JOBS` (the builder greps `JOBS` in engine/tests and lists each line before asking).

## Open questions

1. Does the stream ENGINE_EVENTS exist on the tower and does `ledger_guard` publish to it (`STAGE_EVENT_STORE`): NOT CHECKED (tower files). If not, every ticket is NOT CHECKED (AP7) and the sweep stays as it is today; the tower owner must create the stream first (`stage_events_store.py ensure --dry`). Owner: the coordinator. Ruling: pending.
2. Rows whose entry move happened before the log existed: the log was seeded by `stage_events_import` from movements.jsonl; a ticket with no event is NOT CHECKED (AP4), not guessed from the row field `ts`. NOT CHECKED how many rows that is. Owner: the coordinator. Ruling: pending.
3. The 4R clock comes from `merge_failed_seen.at` only for a row moved with no job; a row moved with a job (`rework_job`) has no time on it: NOT CHECKED (AP3). A separate row can add a time to the job. Owner: the coordinator. Ruling: pending.
4. The tower python (nats-py) must run this tool: `--python` of the cron line; NOT CHECKED. Owner: the coordinator. Ruling: pending.
5. A clock of `QA_FAILED` (a return from QA to Build) is the move into stage 2 like any other entry: assumed right because the sweep takes the latest of the stage's names (sweep.json); NOT CHECKED against a real return. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: one clock entry per ticket, accepted by the sweep | engine/tests/test_g11_v1_n2a_sweep_events.py::Entries::test_each_stage_gets_one_clock_entry_the_sweep_reads
DoD-2 | AP2: a move inside an engine stage does not restart the clock | engine/tests/test_g11_v1_n2a_sweep_events.py::Entries::test_a_move_inside_an_engine_stage_does_not_restart_the_clock
DoD-3 | AP3: the 4R clock | engine/tests/test_g11_v1_n2a_sweep_events.py::Rework::test_4r_clock_comes_from_merge_failed_seen_or_is_not_checked
DoD-4 | AP4: log and row that disagree are NOT CHECKED | engine/tests/test_g11_v1_n2a_sweep_events.py::Entries::test_log_and_row_that_disagree_are_not_checked
DoD-5 | AP5: renumber events | engine/tests/test_g11_v1_n2a_sweep_events.py::Renumber::test_a_renumber_event_is_not_a_clock_and_old_events_use_old_numbers
DoD-6 | AP6: dry and atomic write | engine/tests/test_g11_v1_n2a_sweep_events.py::Output::test_dry_writes_nothing_and_write_is_atomic
DoD-7 | AP7: an unreadable log or KV keeps the old file | engine/tests/test_g11_v1_n2a_sweep_events.py::Output::test_unreadable_log_or_kv_keeps_the_old_file
DoD-8 | AP8: read only and hostile data | engine/tests/test_g11_v1_n2a_sweep_events.py::Hostile::test_hostile_events_are_not_checked_and_interrupts_propagate
DoD-9 | AP9: the sweep reads the file | engine/tests/test_g11_v1_n2a_sweep_events.py::Chain::test_sweep_tick_reads_the_file_and_a_stale_file_is_safe
DoD-10 | AP10: JOBS key, beat and cron line | engine/tests/test_g11_v1_n2a_sweep_events.py::Cron::test_jobs_key_beat_and_print_cron

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (one new tool of about 250 lines, one JOBS line, doc text; tests about 300 lines). The readers of the rungs are rows NEW-N2b and NEW-N2c, which do not need this file to merge but need it to give a clock.
Risk: data
Test cases:
1. each stage gets one clock entry the sweep reads | test: engine/tests/test_g11_v1_n2a_sweep_events.py::Entries::test_each_stage_gets_one_clock_entry_the_sweep_reads
2. a move inside an engine stage does not restart the clock | test: engine/tests/test_g11_v1_n2a_sweep_events.py::Entries::test_a_move_inside_an_engine_stage_does_not_restart_the_clock
3. the 4R clock comes from merge_failed_seen or is NOT CHECKED | test: engine/tests/test_g11_v1_n2a_sweep_events.py::Rework::test_4r_clock_comes_from_merge_failed_seen_or_is_not_checked
4. log and row that disagree are NOT CHECKED | test: engine/tests/test_g11_v1_n2a_sweep_events.py::Entries::test_log_and_row_that_disagree_are_not_checked
5. a renumber event is not a clock | test: engine/tests/test_g11_v1_n2a_sweep_events.py::Renumber::test_a_renumber_event_is_not_a_clock_and_old_events_use_old_numbers
6. dry writes nothing and write is atomic | test: engine/tests/test_g11_v1_n2a_sweep_events.py::Output::test_dry_writes_nothing_and_write_is_atomic
7. an unreadable log or KV keeps the old file | test: engine/tests/test_g11_v1_n2a_sweep_events.py::Output::test_unreadable_log_or_kv_keeps_the_old_file
8. hostile data is NOT CHECKED, interrupts propagate | test: engine/tests/test_g11_v1_n2a_sweep_events.py::Hostile::test_hostile_events_are_not_checked_and_interrupts_propagate
9. the sweep reads the file and a stale file is safe | test: engine/tests/test_g11_v1_n2a_sweep_events.py::Chain::test_sweep_tick_reads_the_file_and_a_stale_file_is_safe
10. JOBS key, beat and cron line | test: engine/tests/test_g11_v1_n2a_sweep_events.py::Cron::test_jobs_key_beat_and_print_cron
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
