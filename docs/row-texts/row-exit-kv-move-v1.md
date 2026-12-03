**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N1a): exit_tick gets a --kv mode, so a passed exit check moves the live KV row from Build to QA (2 -> 3) and the board follows; today the writer only writes the sqlite ledger, which is not the live ledger (NATS KV ITEMS is).**

## Scope in and out

In: tools/exit_tick.py (new flag `--kv`, new flag `--outbox`, the `kv_writer` function, the split of the signal part of `tickets_from_runlog` into a shared function, `main` and `_main`), new tests, docs/exit-tick-install.md (one section, text only).
Facts (read on main c92ea03f, 03-12-2026):
1. The writer of row 1968 is `ledger_writer` (tools/exit_tick.py:113-131): `ledger.submit` into a sqlite file (event_log, ticket_state) plus `outbox_job_writer` (tools/exit_tick.py:97-110). It never opens the KV. The sqlite stage (`ticket_state`, the "stage 2" source of `tickets_from_runlog`, tools/exit_tick.py:171-176) is read from the same sqlite file.
2. The live ledger is the KV bucket ITEMS only (docs/row-state-stores.md:3: "NATS KV ITEMS is the only ledger"; engine/bifrost/kv_ledger.py:1). feed_events `--db` is the sqlite path and docs/feed-install.md:37 says the live ledger file is "NOT KNOWN yet". So a BUILD_EXIT_CHECKED written with `--db` T13 (rules/transitions.json: T13 BUILD_EXIT_CHECKED pass, from 2, to 3) moves a sqlite row and NO KV row: the KV row stays at stage 2 and the board stays at Build. This is the answer to the check asked: a pass does NOT move the KV row or the board today.
3. Nothing else in tools/ or engine/bifrost/ moves a KV row from 2 to 3 on a passed exit check (grep of `kvl.move(` and `plan_move(` callers: cutover, seed_stage, back_move, qa_record, merge_event, release_tick, rework_tick, merge_failed_tick, feed_events only).
4. The pattern to copy is tools/rework_tick.py `run_kv` (lines 247-275): one `kvl.move(t, "4", cmd=MOVE_CMD, reason=..., apply=True, sub_state=...)`, `if not got["applied"]` raise `kv_ledger.NotChecked`, then the job row to an outbox-only sqlite file (`notifier.open_outbox`). `KVLedger.move` (engine/bifrost/kv_ledger.py:354-368) takes `if_rev`; another revision raises NotChecked and writes nothing. Engine step "3" writes KV 3 + sub_state qa on a numbering 1 row and 3 + qa with the marker kept on a numbering 2 row (kv_ledger.py `plan_for_row`, `NEW_STEPS`).
5. The KV row has an optional field `builder` (kv_ledger.py `KVLedger.builder`, `field_of`); the stage 2 tickets are `kv_ledger.engine_view(row)[0] == 2` (as tools/build_progress_tick.py `stage_2`). The READY_FOR_QA signal stays the feed run log (`_runlog_events`, tools/exit_tick.py:134-168).
6. The tower guard (`ledger_guard.write`, tower file, not in this repo) may have its own gate for a move into stage 3: NOT CHECKED.
7. Pinned by existing tests, so kept as they are: engine/tests/test_g11_v1_exit_text.py (the exit_tick docstring has exactly 2 lines starting `LIMIT:`, the second names the hand-made facts file and "nothing produces the facts file"), engine/tests/test_g11_v1_exit_writer.py (the `--db` path), engine/tests/test_g11_v1_jobs_c1.py:66 (the install doc says `heartbeat.JOBS` lists `exit_tick_run`).
Out: the wrapper `tools/exit_tick_run.py` and the cron chain (row NEW-N1b), the `--db` path (unchanged), the facts producer (row 1987, merged), BUILD_ROUND_LIMIT_HIT for a fail round (see Open questions 2), the tower guard, GitHub, the board writer.
Rule used: a pass is written as ONE guarded KV move, once per ticket and head, only when the row is still at stage 2 at the revision that was read; a move that did not happen is NOT CHECKED and never a done head; dry is the default and `--apply` never turns itself on.

## Numbered points

| AP1 | `exit_tick.py --kv --runlog FILE --facts FILE --done FILE` opens the KV (`kv_ledger.cli_open("exit-tick")`), takes the tickets at engine stage 2 from the KV rows, the builder from the row field `builder` (None when absent or not text), the signal from the run log (same checks as today: 40-hex head, `pr:<n>:ready` id, evidence PR url, same PR number) | tickets = stage 2 rows only | no layout | no layout | tests | engine/tests/test_g11_v1_n1a_exit_kv.py::Source::test_stage_two_rows_and_builder_come_from_the_kv |
| AP2 | `--kv` with `--db`, with `--tickets`, or without `--runlog` is refused: exit 2, one line, the KV is not opened | exit 2, 0 opens | no layout | no layout | tests | engine/tests/test_g11_v1_n1a_exit_kv.py::Args::test_kv_with_db_or_tickets_or_no_runlog_is_refused_before_opening |
| AP3 | dry (no `--apply`): the KV is read, `kvl.move` is never called with apply, the outbox file is not opened or made, the done file is not written, the lines say `would write` | 0 writes anywhere | no layout | no layout | tests | engine/tests/test_g11_v1_n1a_exit_kv.py::Dry::test_dry_kv_writes_nothing |
| AP4 | `--kv --apply` needs `--outbox` and `--done`: without either, REFUSED, exit 2, nothing opened | exit 2, 0 opens | no layout | no layout | tests | engine/tests/test_g11_v1_n1a_exit_kv.py::Args::test_apply_needs_outbox_and_done |
| AP5 | a passed check with `--apply`: ONE `kvl.move(ticket, "3", cmd="exit-tick", reason="BUILD_EXIT_CHECKED pass head <8 hex>", apply=True, if_rev=<the revision read>)`; the row is stage 3 + sub_state qa (numbering 1) or stage 3 + qa with the marker kept (numbering 2); the pair (ticket, head) is added to the done file only after the move was applied | 1 move per ticket, row at 3 | no layout | no layout | tests | engine/tests/test_g11_v1_n1a_exit_kv.py::Pass::test_a_pass_moves_the_kv_row_from_2_to_3_once |
| AP6 | a move that is not applied (`applied` False), a revision that changed (NotChecked), or a guard that refuses: `NOT CHECKED: ticket T: ...`, exit 2, the pair is NOT in the done file, no job row | 0 done pairs | no layout | no layout | tests | engine/tests/test_g11_v1_n1a_exit_kv.py::Pass::test_a_move_that_did_not_happen_is_not_checked_and_not_done |
| AP7 | a failed check with `--apply`: no KV move (the row stays at 2), ONE job row `EXIT_CHECK_JOB` in the outbox file per ticket and head (same key twice = one row); with no builder named it is NOT CHECKED and no job | 0 moves, 1 job | no layout | no layout | tests | engine/tests/test_g11_v1_n1a_exit_kv.py::Fail::test_a_fail_writes_one_job_row_and_no_move |
| AP8 | a ticket not at stage 2 (rows at 0, 1, 3, 4, 4R, 5, 6), a row outside the stage rules, a key whose read failed: never driven; the last two are listed `NOT CHECKED`; a second run after a pass drives 0 tickets (the row is at 3) | 0 repeat moves | no layout | no layout | tests | engine/tests/test_g11_v1_n1a_exit_kv.py::Source::test_other_stages_are_not_driven_and_a_rerun_moves_nothing |
| AP9 | a KV that cannot be opened (`cli_open` gives None): one line, exit 2, summary with `-` counts; a run log that is a FIFO, a symlink, 70 MB, bad UTF-8, nested json or not json: `NOT CHECKED`, exit 2, never a traceback; KeyboardInterrupt and SystemExit propagate | exit 2, 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_n1a_exit_kv.py::Hostile::test_bad_inputs_are_not_checked_and_interrupts_propagate |
| AP10 | the `--db` and `--tickets` paths are unchanged: engine/tests/test_g11_v1_exit_writer.py, engine/tests/test_exit_tick*.py and engine/tests/test_g11_v1_exit_text.py pass with NO edit | 0 edited lines in existing tests | no layout | no layout | tests | engine/tests/test_g11_v1_n1a_exit_kv.py::Regress::test_db_path_prints_the_same_lines_as_before |

## Words

New printed words (tools/exit_tick.py):
- `exit_tick writer=kv-move+outbox-job` (printed before the summary on `--kv --apply`, as `exit_tick writer=ledger-event+outbox-job` is for `--db`).
- `REFUSED: --kv needs --runlog and takes neither --db nor --tickets` (exit 2).
- `REFUSED: --kv --apply needs --outbox and --done (the job rows and the checked heads must be kept)` (exit 2).
- `NOT CHECKED: ticket <t>: the KV move 2 -> 3 wrote nothing` (AP6, when `applied` is not True).
Reused unchanged: the `NOT CHECKED: ticket <t>: <why>` lines, `written:` / `would write:` lines, the one summary line `exit_tick tickets=.. checked=.. jobs=.. written=.. not_checked=..` (the wrapper reads only this).

## Source of truth

tools/exit_tick.py (`ledger_writer`, `outbox_job_writer`, `tickets_from_runlog`, `_runlog_events`, `drive`), engine/bifrost/exit_driver.py, engine/bifrost/kv_ledger.py (`KVLedger.move`, `plan_for_row`, `engine_view`, `cli_open`, `refuse_cli`), tools/rework_tick.py (`run_kv`), rules/transitions.json (T12, T13), docs/row-state-stores.md, row 1968 and row 1987 texts.
First cited fact: tools/exit_tick.py:113 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The files named are tools/, engine/tests/ and docs/ only; no file under .github/. The tower `ledger_guard.py` is not touched and not in this repo.

## Open questions

1. Does the tower `ledger_guard.write` allow a move 2 -> 3 with `cmd="exit-tick"` and `by="exit-tick"`: NOT CHECKED (tower file). If it refuses, AP6 holds (NOT CHECKED, nothing done); the owner of the tower must allow it before `--apply`. Owner: the coordinator. Ruling: pending.
2. A failed check writes the job row only: the KV holds no event log, so the BUILD_EXIT_CHECKED fail is not recorded as an event and `event_writers.py` (rounds counted from the sqlite event_log, lines 36-40) cannot count it. NOT CHECKED whether the tower stage event stream (row 1879) will carry rounds; a separate row if not. Owner: the coordinator. Ruling: pending.
3. Whether the stage event of the 2 -> 3 move is published (ledger_guard `STAGE_EVENT_STORE` is set on the tower): NOT CHECKED. Row NEW-N2a reads that event as the QA clock. Owner: the coordinator. Ruling: pending.
4. The outbox-only file path on the tower (`--outbox`): NOT CHECKED, the owner names it. Owner: the coordinator. Ruling: pending.
5. R2 ruling (coordinator, WO-M42342, 03-12 04:00): NO crontab line may carry the sqlite-ledger writers (`exit_tick --db ... --apply`, `event_writers --apply`) while they write the sqlite ledger: the one ledger is the KV (owner ruling 30-11). It becomes allowed only after the KV move of row NEW-N1a exists and the writer goes through it; until then this row ships the tool dry and its install doc prints no `--apply` line. Owner: the coordinator.

## Definition of done

DoD-1 | AP1: stage 2 rows, builder and signal come from the KV and the run log | engine/tests/test_g11_v1_n1a_exit_kv.py::Source::test_stage_two_rows_and_builder_come_from_the_kv
DoD-2 | AP2: bad flag mixes are refused before opening | engine/tests/test_g11_v1_n1a_exit_kv.py::Args::test_kv_with_db_or_tickets_or_no_runlog_is_refused_before_opening
DoD-3 | AP3: dry writes nothing | engine/tests/test_g11_v1_n1a_exit_kv.py::Dry::test_dry_kv_writes_nothing
DoD-4 | AP4: apply needs outbox and done | engine/tests/test_g11_v1_n1a_exit_kv.py::Args::test_apply_needs_outbox_and_done
DoD-5 | AP5: a pass moves the row 2 -> 3 once | engine/tests/test_g11_v1_n1a_exit_kv.py::Pass::test_a_pass_moves_the_kv_row_from_2_to_3_once
DoD-6 | AP6: a move that did not happen is not done | engine/tests/test_g11_v1_n1a_exit_kv.py::Pass::test_a_move_that_did_not_happen_is_not_checked_and_not_done
DoD-7 | AP7: a fail writes one job row and no move | engine/tests/test_g11_v1_n1a_exit_kv.py::Fail::test_a_fail_writes_one_job_row_and_no_move
DoD-8 | AP8: other stages are not driven, a rerun moves nothing | engine/tests/test_g11_v1_n1a_exit_kv.py::Source::test_other_stages_are_not_driven_and_a_rerun_moves_nothing
DoD-9 | AP9: hostile inputs are NOT CHECKED, interrupts propagate | engine/tests/test_g11_v1_n1a_exit_kv.py::Hostile::test_bad_inputs_are_not_checked_and_interrupts_propagate
DoD-10 | AP10: the --db path is unchanged | engine/tests/test_g11_v1_n1a_exit_kv.py::Regress::test_db_path_prints_the_same_lines_as_before

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (the KV source, the writer and the flag checks share `_main`; about 150 changed lines of code and 250 of tests). The wrapper and the cron chain are row NEW-N1b, which merges after this row.
Risk: data
Test cases:
1. stage 2 rows, builder and signal come from the KV and the run log | test: engine/tests/test_g11_v1_n1a_exit_kv.py::Source::test_stage_two_rows_and_builder_come_from_the_kv
2. bad flag mixes are refused before anything is opened | test: engine/tests/test_g11_v1_n1a_exit_kv.py::Args::test_kv_with_db_or_tickets_or_no_runlog_is_refused_before_opening
3. dry writes nothing anywhere | test: engine/tests/test_g11_v1_n1a_exit_kv.py::Dry::test_dry_kv_writes_nothing
4. apply needs outbox and done | test: engine/tests/test_g11_v1_n1a_exit_kv.py::Args::test_apply_needs_outbox_and_done
5. a pass moves the KV row 2 -> 3 once | test: engine/tests/test_g11_v1_n1a_exit_kv.py::Pass::test_a_pass_moves_the_kv_row_from_2_to_3_once
6. a move that did not happen is NOT CHECKED and not done | test: engine/tests/test_g11_v1_n1a_exit_kv.py::Pass::test_a_move_that_did_not_happen_is_not_checked_and_not_done
7. a fail writes one job row and no move | test: engine/tests/test_g11_v1_n1a_exit_kv.py::Fail::test_a_fail_writes_one_job_row_and_no_move
8. other stages are not driven and a rerun moves nothing | test: engine/tests/test_g11_v1_n1a_exit_kv.py::Source::test_other_stages_are_not_driven_and_a_rerun_moves_nothing
9. hostile inputs are NOT CHECKED, interrupts propagate | test: engine/tests/test_g11_v1_n1a_exit_kv.py::Hostile::test_bad_inputs_are_not_checked_and_interrupts_propagate
10. the --db path is unchanged | test: engine/tests/test_g11_v1_n1a_exit_kv.py::Regress::test_db_path_prints_the_same_lines_as_before
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
