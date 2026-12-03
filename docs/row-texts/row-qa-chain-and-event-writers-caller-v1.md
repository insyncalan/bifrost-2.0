**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N7d): one end-to-end chain test of QA with no person (collect, feed, qa_tick --kv --apply, QA_PASSED or QA_FAILED in a fake KV) and `tools/event_writers_tick.py`, the scheduled caller of `event_writers.tick` that BUILD_ROUND_LIMIT_HIT and QA_TIMEOUT never had (plan P3 gaps 4 and 5; fourth of N7a to N7e).**

## Scope in and out

In: engine/tests/test_g11_v1_qa_chain.py (new, the chain test), tools/event_writers_tick.py (new), docs/event-writers-tick-install.md (new), engine/tests/test_g11_v1_event_writers_tick.py (new), engine/bifrost/heartbeat.py (one JOBS key), and the two existing pins that count JOBS.
Facts (read on main c92ea03f, 03-12-2026):
1. The consumer of the chain exists and is tested only in pieces: qa_tick.run_kv / apply_run (qa_tick.py:85-135) with a fake KV: engine/tests/test_g11_qa_apply_live.py::Cli (QA_PASSED 3 -> 4 and QA_FAILED 3 -> 2 on hand-made facts, test_apply_writes_results_and_moves_only_the_apply_step :371, test_a_second_apply_writes_nothing :434, test_a_server_fail_moves_the_row_to_2 :256); the fake is `engine/tests/kvfake_merge.py` (`kvl(rows)`, :53). The feed step has engine/tests/test_g11_qa_feed.py (qa_feed.feed_all). The collect step has `tools/gh_facts_collect.collect_one(client, n, read_at, ticket, repo, clock)` (gh_facts_collect.py:130) with the fake client `Fake` of engine/tests/test_gh_facts_collect.py:21. No test runs collect, then the producer, then the feed, then --apply together: grep for a test that imports both gh_facts_collect and qa_tick finds none.
2. A READY_FOR_QA is a TRIGGER with no KV row or field (feed.py:20, "triggers, no row"; docs/exit-tick-install.md "The KV field that holds the Ready for QA signal is NOT CHECKED"). So in the KV the "READY_FOR_QA entry" of a ticket is its row at engine stage 3 (`{row, stage: 3, sub_state: "qa", stage_numbering: 2, pr, owner, gh_state: {head_sha}}`, test_g11_qa_apply_live.py:37-38 shape); the test builds that row and says so.
3. event_writers.tick(con, now, live=False) (event_writers.py:107) is DRY by default and its docstring says "Nothing calls it on a schedule yet (a caller is a later row)" (event_writers.py:6). It walks `ticket_state` and `event_log` of a SQLITE ledger connection (event_writers.py:19-26, :72-105), writes BUILD_ROUND_LIMIT_HIT (3 failed rounds, ROUND_LIMIT :11) and QA_TIMEOUT (the hours of the stage 3 rung of rules/sweep.json, `qa_timeout_hours` :48) through `ledger.submit`, once per source id (`_written` :67). It returns `{live, round_limit, qa_timeout, not_written}` (:111).
4. The repo's other sqlite-ledger tools open the file with `db.migrate(db.connect(path))` for writes (drift_hourly.py:143, release_tick.py:715) and read-only with `sqlite3.connect("file:<path>?mode=ro", uri=True)` + `row_factory = sqlite3.Row` (exit_tick.py:247-250). The ledger path is the `--db <LEDGER.db>` of the feed (docs/feed-install.md:9).
5. The one-ledger rule: the KV is the only ledger (ruling 30-11, kv_ledger.py:1-5; `--kv` with `--db` is REFUSED in the KV tools). event_writers.py is written for the sqlite ledger. Whether an event written there reaches a KV row is NOT CHECKED (the same open point the exit writer has; docs/exit-tick-install.md "KV effect of the sqlite-ledger write"). See Open question 1.
6. heartbeat.JOBS has 23 keys (heartbeat.py:17-41); two existing tests pin the count: engine/tests/test_g11_heartbeat_jobs.py:31 and engine/tests/test_g11_heartbeat_jobs_entry.py:46 (`assertEqual(len(heartbeat.JOBS), 23)`). Used minutes of the hourly ticks: 7, 11, 14, 17, 20, 31, 37, 43; the new tick takes minute 49.
Out: the producer (NEW-N7b) and the wrapper (NEW-N7a) are used by the chain test only as they stand when this row is built (this row needs N7b merged); the `scope` line (no producer exists, see N7b Open question 1): the chain test supplies a fake `scope` line and says it is fake; moving a KV row on QA_TIMEOUT (a later row, after the one-ledger question is answered); sending the escalation of BUILD_ROUND_LIMIT_HIT (T09, "nothing is sent here", event_writers.py:5).
Rule used: dry is the default; going live is a person typing `--apply` after making the switch file; the row makes no switch file and writes no live ledger.

## Numbered points

| AP1 | chain, PASS: a fake KV row at stage 3 (pr, owner, head), PR facts made by `gh_facts_collect.collect_one` with the fake client and written to a temp folder, run files of a passing `qa_run.sh` in a temp folder (verdict.txt `QA <pr> <head8> PASS ...`, test_honesty.json ok, ci_runs.json with `engine` success), the producer (NEW-N7b) with the fake scope line added, then `qa_tick.run_kv(kvl, facts, apply=True, state=..., gh_dir=...)`: exit 0, ONE write, the row at stage 4, `qa_events[-1].type == "QA_PASSED"`, the stored lines are test_honesty, scope, ci; the whole chain uses fakes only (the KV is `kvfake_merge`, the client and runner are fakes, `now` is given, git is injected, every file is in a temp folder: 0 real KV, GitHub, Dum-E, QA Server, clock or network calls) | stage 3 -> 4, 1 event | no layout | no layout | tests | engine/tests/test_g11_v1_qa_chain.py::Chain::test_pass_run_moves_the_row_to_4_with_qa_passed |
| AP2 | chain, FAIL: the same with a verdict.txt `QA <pr> <head8> QA_FAILED test_honesty` and a failing honesty json: exit 0, the row at stage 2, `qa_events[-1].type == "QA_FAILED"`, no QA_PASSED anywhere | stage 3 -> 2, 1 event | no layout | no layout | tests | engine/tests/test_g11_v1_qa_chain.py::Chain::test_failing_run_moves_the_row_to_2_with_qa_failed |
| AP3 | chain, server fail: a verdict naming `tests:test_x.py` gives a `server` fail line and the row moves 3 -> 2 with `cause: "server"` and the `server_run_id` in the qa_events entry | "cause server" | no layout | no layout | tests | engine/tests/test_g11_v1_qa_chain.py::Chain::test_server_fail_is_qa_failed_with_cause_server |
| AP4 | chain, owed: with NO scope line the row stays at stage 3, 0 events, 0 moves, and the report says scope is owed (the gap the producer leaves) | 0 writes | no layout | no layout | tests | engine/tests/test_g11_v1_qa_chain.py::Chain::test_without_a_scope_line_nothing_passes |
| AP5 | chain, repeat and stale: a second pass with the same state file writes 0 puts; a pass after the PR head moved (row head changed, run folder for the old head) writes 0 puts and prints NOT CHECKED, never a pass on the old head | 0 puts twice | no layout | no layout | tests | engine/tests/test_g11_v1_qa_chain.py::Chain::test_a_second_pass_and_a_moved_head_write_nothing |
| AP6 | `python3 tools/event_writers_tick.py --db LEDGER` is DRY: the ledger is opened read-only (`mode=ro`), `event_writers.tick(con, now, live=False)` runs, the output is the line `event_writers_tick live=0 round_limit=<n> qa_timeout=<n> not_written=<n>` plus one `would write BUILD_ROUND_LIMIT_HIT <t>` or `would write QA_TIMEOUT <t>` per ticket, and the ledger file is byte-identical after | "file unchanged" | no layout | no layout | tests | engine/tests/test_g11_v1_event_writers_tick.py::Dry::test_dry_lists_due_events_and_leaves_the_file_unchanged |
| AP7 | `--apply` needs `--live-file FILE` that exists as a regular file made by a person: without it `REFUSED: --apply needs --live-file FILE and that file must exist`, exit 2, nothing opened for writing; with it the ledger is opened with `db.migrate(db.connect(path))`, `tick(live=True)` writes BUILD_ROUND_LIMIT_HIT and QA_TIMEOUT once (a second run writes 0: `duplicate`), and the printed line says `live=1` | 1 + 1 events, rerun 0 | no layout | no layout | tests | engine/tests/test_g11_v1_event_writers_tick.py::Live::test_apply_needs_the_switch_file_and_writes_each_event_once |
| AP8 | exit codes and hostile input: 0 done or nothing due, 2 any `not_written` entry, a missing, FIFO, folder, symlink or non-ledger `--db` (one `NOT CHECKED: ...` line), a sqlite error or a file of 70 MB that is not sqlite; never a traceback; KeyboardInterrupt and SystemExit propagate; `--db` is required (usage, exit 2); no `--kv` flag exists (`--kv` is REFUSED with the one-ledger text) | 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_event_writers_tick.py::Hostile::test_bad_db_and_flags_are_not_checked_never_a_traceback |
| AP9 | the beat and the cron: `heartbeat.JOBS["event_writers_tick"] == dict(interval=3600, at=None, tz="UTC", schedule="hourly at minute 49")`; `__main__` is `heartbeat.run("event_writers_tick", main, os.environ.get("BIFROST_HEARTBEATS"))`; `--print-cron --db L --checkout C --python P --logs-dir D` prints the `mkdir -p` comment and `49 * * * * timeout -k 10 600 flock -n <L folder>/event-writers-tick.cron.lock P C/tools/event_writers_tick.py --db L >> D/event-writers-tick.out 2>&1` with no `--apply`; `--print-cron --apply` is REFUSED; docs/event-writers-tick-install.md names the two events, `--db`, the switch file, `--print-cron`, the one-ledger limit and minute 49 (the doc is read in the same test) | "key, minute and line equal the text" | no layout | no layout | tests | engine/tests/test_g11_v1_event_writers_tick.py::Cron::test_jobs_key_beat_name_and_cron_line_agree |
| AP10 | the two existing count pins are moved from 23 to 24 in the SAME commit: engine/tests/test_g11_heartbeat_jobs.py:31 and engine/tests/test_g11_heartbeat_jobs_entry.py:46 (EXISTING-TEST EDIT NEEDS A GRANT: the grant WO id must be named in the PR; without it the builder stops); no test is deleted or weakened | 2 pins at 24 | no layout | no layout | tests | engine/tests/test_g11_v1_event_writers_tick.py::Pins::test_the_two_count_pins_say_24 |

## Words

New printed words (tools/event_writers_tick.py):
1. `event_writers_tick live=<0|1> round_limit=<n> qa_timeout=<n> not_written=<n>`
2. `would write BUILD_ROUND_LIMIT_HIT <ticket>` and `would write QA_TIMEOUT <ticket>`; live: `wrote BUILD_ROUND_LIMIT_HIT <ticket>` and `wrote QA_TIMEOUT <ticket>`
3. `REFUSED: --apply needs --live-file FILE and that file must exist`
4. `REFUSED: --print-cron never takes --apply`
5. `NOT CHECKED: <ticket>: <event>: <why>` (a `not_written` entry), `NOT CHECKED: --db <path>: <why>`
6. `REFUSED: this tool has no --kv mode: the events are written to the sqlite ledger (--db)`
The chain test prints nothing new.

## Source of truth

engine/bifrost/event_writers.py (tick, round_limit, qa_timeout, qa_timeout_hours), tools/qa_tick.py, engine/bifrost/qa_record.py, qa_feed.py, tools/gh_facts_collect.py, engine/tests/test_g11_qa_apply_live.py, engine/tests/kvfake_merge.py, engine/tests/test_g11_event_writers.py (the ledger fixtures), tools/exit_tick.py:247 (read-only open), engine/bifrost/heartbeat.py.

## Guarded

GUARDED: not checked (no CODEOWNERS read here). engine/bifrost/heartbeat.py (one key), tools/, docs/ and engine/tests/ only; not .github/.

## Open questions

1. ONE LEDGER: event_writers.tick works on the sqlite ledger (`ticket_state`, `event_log`); the KV is the only ledger (30-11). So `--apply` writes events that no KV row shows, and QA_TIMEOUT does not move a KV row 3 -> its timeout stage. NOT CHECKED whether the sqlite file is still fed on the tower (the feed has `--db`, docs/feed-install.md:9) or the writer should be re-built over KV rows (needs a ruling and a later row). Until then the tool is useful as a DRY report ("what is overdue"); the lead decides whether `--apply` may be typed into a crontab. Owner: the coordinator.
2. `scope` has no producer (N7b Open question 1): the chain test's PASS case uses a fake scope line, so it proves the wiring, not that QA can pass on the tower. Owner: the coordinator. Ruling: pending.
3. Tower python and the ledger path are NOT CHECKED (no tower access); the sqlite tool needs no nats, so any python 3 will do, NOT CHECKED. Owner: the coordinator. Ruling: pending.
4. Size: about 450 changed lines with tests; if the builder is past 400 the caller (AP6-AP10) is cut out as its own row and the chain test stays here. Owner: the coordinator. Ruling: pending.
5. The two count pins (AP10): the exact lines are read on main c92ea03f; a later row that also adds a JOBS key changes them again, so the second merger rebases the number. Owner: the coordinator. Ruling: pending.
6. R2 ruling (coordinator, WO-M42342, 03-12 04:00): NO crontab line may carry the sqlite-ledger writers (`exit_tick --db ... --apply`, `event_writers --apply`) while they write the sqlite ledger: the one ledger is the KV (owner ruling 30-11). It becomes allowed only after the KV move of row NEW-N1a exists and the writer goes through it; until then this row ships the tool dry and its install doc prints no `--apply` line. Owner: the coordinator.

## Definition of done

DoD-1 | AP1: chain PASS | engine/tests/test_g11_v1_qa_chain.py::Chain::test_pass_run_moves_the_row_to_4_with_qa_passed
DoD-2 | AP2: chain FAIL | engine/tests/test_g11_v1_qa_chain.py::Chain::test_failing_run_moves_the_row_to_2_with_qa_failed
DoD-3 | AP3: server fail | engine/tests/test_g11_v1_qa_chain.py::Chain::test_server_fail_is_qa_failed_with_cause_server
DoD-4 | AP4: no scope, no pass | engine/tests/test_g11_v1_qa_chain.py::Chain::test_without_a_scope_line_nothing_passes
DoD-5 | AP5: repeat and stale head | engine/tests/test_g11_v1_qa_chain.py::Chain::test_a_second_pass_and_a_moved_head_write_nothing
DoD-6 | AP6: dry caller | engine/tests/test_g11_v1_event_writers_tick.py::Dry::test_dry_lists_due_events_and_leaves_the_file_unchanged
DoD-7 | AP7: the live gate | engine/tests/test_g11_v1_event_writers_tick.py::Live::test_apply_needs_the_switch_file_and_writes_each_event_once
DoD-8 | AP8: hostile input | engine/tests/test_g11_v1_event_writers_tick.py::Hostile::test_bad_db_and_flags_are_not_checked_never_a_traceback
DoD-9 | AP9: beat and cron | engine/tests/test_g11_v1_event_writers_tick.py::Cron::test_jobs_key_beat_name_and_cron_line_agree
DoD-10 | AP10: the two pins | engine/tests/test_g11_v1_event_writers_tick.py::Pins::test_the_two_count_pins_say_24

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: two parts in one row (the chain test and the small caller share the QA_TIMEOUT story); about 450 lines with tests, the caller is cut out as its own row if the builder is past 400
Risk: data
Test cases:
1. chain PASS moves the row to 4 with QA_PASSED | test: engine/tests/test_g11_v1_qa_chain.py::Chain::test_pass_run_moves_the_row_to_4_with_qa_passed
2. chain FAIL moves the row to 2 with QA_FAILED | test: engine/tests/test_g11_v1_qa_chain.py::Chain::test_failing_run_moves_the_row_to_2_with_qa_failed
3. a server fail is QA_FAILED with cause server | test: engine/tests/test_g11_v1_qa_chain.py::Chain::test_server_fail_is_qa_failed_with_cause_server
4. without a scope line nothing passes | test: engine/tests/test_g11_v1_qa_chain.py::Chain::test_without_a_scope_line_nothing_passes
5. a second pass and a moved head write nothing | test: engine/tests/test_g11_v1_qa_chain.py::Chain::test_a_second_pass_and_a_moved_head_write_nothing
6. dry lists due events and leaves the ledger file unchanged | test: engine/tests/test_g11_v1_event_writers_tick.py::Dry::test_dry_lists_due_events_and_leaves_the_file_unchanged
7. --apply needs the switch file and writes each event once | test: engine/tests/test_g11_v1_event_writers_tick.py::Live::test_apply_needs_the_switch_file_and_writes_each_event_once
8. a bad --db and bad flags are NOT CHECKED, never a traceback | test: engine/tests/test_g11_v1_event_writers_tick.py::Hostile::test_bad_db_and_flags_are_not_checked_never_a_traceback
9. the JOBS key, the beat name and the cron line agree | test: engine/tests/test_g11_v1_event_writers_tick.py::Cron::test_jobs_key_beat_name_and_cron_line_agree
10. the two count pins say 24 | test: engine/tests/test_g11_v1_event_writers_tick.py::Pins::test_the_two_count_pins_say_24
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
