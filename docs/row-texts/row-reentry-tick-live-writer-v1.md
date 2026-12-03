**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N7e): `tools/reentry_tick.py --apply`, the live writer of the re-entry (C12, BUILD_STOPPED -> 1 Ready for Build -> 2 Build): each stopped ticket the plan lets enter gets ONE guarded KV move 1 -> 2 and the branch order, through the same mover and the same Dum-E key as `pickup_path --kv --apply`; dry stays the default and a person turns it live (plan P2 "the nine-ticket put-back with no operator"; last of N7a to N7e).**

## Scope in and out

In: tools/reentry_tick.py (the live path and its flags), tools/qa_tick_run.py (let `--job reentry_tick --apply` through; this file is NEW-N7a's), docs/reentry-tick-install.md (new; or the reentry section of docs/qa-tick-install.md of NEW-N7a), engine/tests/test_g11_v1_reentry_writer.py (new), and the existing-test edits of AP9.
Facts (read on main c92ea03f, 03-12-2026):
1. Today reentry_tick is DRY only on purpose: its docstring says "It WRITES NOTHING: there is no --apply and no writer, no event is recorded, no branch is ordered" (reentry_tick.py:3-6); `main` has the flags --kv --queue --facts --lead --have --limit (:110-117) and prints the plan json (:130); the plan is `plan(rows, queue, facts, lead, have, limit, failed)` (:58-94) returning `{dry: True, lead, stopped, queue, enter: [{lead, ticket, re_entry}], skipped, shortfall, not_checked}`; exit 0 or 2 (:12, :107). `--have` is the Build count of `--lead` and today defaults to 0 (:117): nothing reads the real count.
2. The stopped tickets come from the KV rows' `stopped` field (`kv_ledger.stopped_rows`, kv_ledger.py:429; reentry_tick.py:31-46) and are at KV engine stage 1; `plan` skips a ticket not at engine stage 1 (:76-77). `pickup.pickup_plan` lets a stopped ticket enter only for its claim lead (pickup.py:16-17).
3. The same move already exists in the pickup path: `pickup_path.kv_run` does, for an action `pick`, `mover(t, 2, "pickup-path", quote)` where the default mover is `kvl.move(t, step, cmd=cmd, reason=reason, apply=True)` (pickup_path.py:253, :282-283) and then orders the branch `row-<ticket>` from the head with `client("git.ref.create", {"ref": "refs/heads/row-<t>", "sha": head}, "pickup:row-<t>:<head12>")` (:285); the client is `_dume_client()` (pickup_path.py:378-385), the head is `git rev-parse origin/main` in `--repo` (:424). A stopped ticket keeps its `stopped` field and its owner (pickup_path.py docstring :16: "The ticket keeps its `stopped` field and its owner"). `KVLedger.move` (kv_ledger.py:353-367) is ONE compare-and-set write through the guard and writes nothing when the stage is already 2. So the dedup is the KV itself plus the Dum-E key: a ticket the pickup path moved first is "not in Ready for Build" for this tool, and a branch ordered by either tool is `noop` for the other.
4. The pickup path honours a pause and holds: `ctl_mod.pause_view(ctl, "pickup")` stops the run and `ctl_mod.hold_view(controls, rows, tickets)` skips a held row (pickup_path.py:263, :417-425; the flag `--controls`, :445). The re-entry writer must not step around them.
5. Existing tests that say "no writer" and must change: engine/tests/test_g13_reentry_tick.py::test_no_second_copy_and_no_writer_in_the_source (:114-117) asserts the source holds none of `sqlite3`, `:memory:`, `--apply`, `.backup(`, `guard.write`, `.move(`; and test_it_reads_the_rows_once_and_changes_nothing (:107) for the dry path stays true. Also NEW-N7a's test `Apply::test_apply_reaches_qa_tick_and_read_tick_and_is_refused_for_reentry` (engine/tests/test_g11_v1_qa_tick_run.py) says the wrapper refuses reentry `--apply`.
Out: the entry check and the queue (reentry_tick's plan is not changed), the pickup path itself, rework moves, stop writers (who writes the `stopped` field is another path), the Build count reader (the count is given by the caller, see AP2), Dum-E's side of git.ref.create (NOT CHECKED), the tower KV (NOT CHECKED; the tests use `kvfake_merge`).
Rule used: dry is the default; the live path needs the explicit `--apply` AND a switch file a person made; every other input that could widen the write (`--have`, `--lead`, `--quote`, `--repo`) is required, never defaulted, when `--apply` is given.

## Numbered points

| AP1 | without `--apply` nothing changes: the plan, the json and the exit code are byte-for-byte what main prints for the same input, `dry` is true, the fake KV sees 0 writes and the Dum-E fake 0 calls | 0 writes, 0 calls, same json | no layout | no layout | tests | engine/tests/test_g11_v1_reentry_writer.py::Dry::test_without_apply_the_output_and_the_writes_are_unchanged |
| AP2 | `--apply` is REFUSED, exit 2, nothing opened for writing, when any of `--lead`, `--have` (explicit number), `--quote` (non-blank), `--repo DIR`, `--live-file FILE` is missing, or the live file is not an existing regular file (`REFUSED: --apply needs <flag>`; the default `--have 0` is never used to write) | 5 refusals, 0 writes | no layout | no layout | tests | engine/tests/test_g11_v1_reentry_writer.py::Gate::test_apply_needs_every_input_and_the_switch_file |
| AP3 | `--apply` over a fake KV with 3 stopped tickets at stage 1 and one non-stopped queue ticket: ONLY the re-entry entries (`re_entry` true, at most the free slots `limit - have`) get `kvl.move(t, 2, cmd="reentry-tick", reason=<quote>, apply=True)`; each row ends at stage 2 with its `stopped` field and owner unchanged; the queue ticket (not stopped) is NOT moved (that is the pickup path's) | 3 moved, 1 untouched | no layout | no layout | tests | engine/tests/test_g11_v1_reentry_writer.py::Apply::test_only_stopped_tickets_enter_and_keep_their_stop_field_and_owner |
| AP4 | after each move the branch is ordered with the key `pickup:row-<t>:<head12>` (the same key the pickup path uses), `git.ref.create` `refs/heads/row-<t>` on `git rev-parse origin/main` of `--repo`; Dum-E `done` or `noop` gives `branch` in the row of the output; any other answer is `NOT DONE: Dum-E answered <status>; the ticket stays at stage 2; a re-run orders the branch only`, exit 2; no Dum-E client (cannot be imported) is `NOT DONE: Dum-E is not wired`, exit 2 | 3 keys equal to pickup's | no layout | no layout | tests | engine/tests/test_g11_v1_reentry_writer.py::Apply::test_branch_order_uses_the_pickup_key_and_a_bad_answer_is_not_done |
| AP5 | idempotent and race-safe: a second `--apply` over the same KV moves 0 rows (they are at stage 2: the plan skips them) and orders no branch for them; a ticket the pickup path moved between the read and the write is a refused guarded write (`NotChecked` or a guard refusal) listed for that ticket only (`skipped: ... the move was not written`), the others go on | rerun 0 writes | no layout | no layout | tests | engine/tests/test_g11_v1_reentry_writer.py::Apply::test_second_apply_writes_nothing_and_a_lost_race_skips_one_ticket |
| AP6 | pause and holds: with `pickup.pause` set in the controls folder (`--controls`, same default as the pickup path) the run prints the pause line, opens nothing for writing, writes 0 and exits 0 (a pause that cannot be read: exit 2); a held row is skipped in live mode and only reported as WOULD HOLD in dry | 0 writes when paused | no layout | no layout | tests | engine/tests/test_g11_v1_reentry_writer.py::Controls::test_pause_and_hold_stop_the_writer_like_the_pickup_path |
| AP7 | the claim lead is enforced twice: the plan only lets a stopped ticket enter for its claim lead, and the writer re-checks `claim_lead(facts[t]) == --lead` for each entry and skips a mismatch with `REFUSED: ticket <t>: claim lead is <x>, caller is <lead>`, writing nothing for it (exit 1 when nothing else is wrong) | 1 refusal, 0 writes | no layout | no layout | tests | engine/tests/test_g11_v1_reentry_writer.py::Lead::test_writer_refuses_a_ticket_whose_claim_lead_is_another |
| AP8 | hostile input and exits: the `--queue`, `--facts` and `--live-file` paths that are a FIFO, symlink, folder, 70 MB, bad UTF-8, NaN or nested json 100k deep give one `NOT CHECKED: ...` line, exit 2, never a traceback; `--have -1`, a huge or non-number `--have`/`--limit` is REFUSED; exit 0 all done or nothing to do, 1 a rule REFUSED a ticket, 2 anything NOT CHECKED; KeyboardInterrupt and SystemExit propagate; the quote is printed once and is cut to 200 characters | 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_reentry_writer.py::Hostile::test_bad_files_and_numbers_are_not_checked_never_a_traceback |
| AP9 | existing-test edits, in the same commit, each needing a grant (the grant WO id in the PR): engine/tests/test_g13_reentry_tick.py::test_no_second_copy_and_no_writer_in_the_source is narrowed to the source of the DRY path (it still forbids `sqlite3`, `:memory:`, `.backup(`, a second ledger copy; `--apply`, `guard.write` and `.move(` are allowed only inside the one `apply` function) and engine/tests/test_g11_v1_qa_tick_run.py::Apply::test_apply_reaches_qa_tick_and_read_tick_and_is_refused_for_reentry is turned into "reaches reentry_tick with --quote --repo --have --lead --live-file and refuses it when one is missing"; no other existing test changes, none is deleted | 2 edits listed | no layout | no layout | tests | engine/tests/test_g11_v1_reentry_writer.py::Pins::test_the_two_edited_tests_still_forbid_a_second_ledger_copy |
| AP10 | the doc says: the writer and its five required inputs, the switch file stays OFF until a person makes it, run it dry 3 times first (the N7a wrapper's guard), the same move and key as the pickup path, the pause, and the NOT CHECKED list (live KV, Dum-E, the tower crontab, the real Build count) | 5 items | no layout | no layout | tests | engine/tests/test_g11_v1_reentry_writer.py::Doc::test_doc_names_the_switch_the_inputs_and_the_pickup_key |

## Words

New printed words (tools/reentry_tick.py):
1. `REFUSED: --apply needs --lead`, `... --have`, `... --quote`, `... --repo`, `... --live-file FILE and that file must exist`
2. `reentry_tick applied moved=<n> branches=<n> skipped=<n> not_checked=<n>`
3. `skipped <ticket>: <the move was not written: NOT CHECKED|REFUSED: why>`
4. `REFUSED: ticket <t>: claim lead is <x>, caller is <lead>`
5. `NOT DONE: Dum-E answered <status>; the ticket stays at stage 2; a re-run orders the branch only` and `NOT DONE: Dum-E is not wired` (same sentences as the pickup path, pickup_path.py:288-289)
The json key set of the dry plan is unchanged; the live output adds `dry: false`, `moved`, `branch`.

## Source of truth

tools/reentry_tick.py, tools/pickup_path.py (kv_run :257-295, `_dume_client` :378, `main_kv` :411), engine/bifrost/kv_ledger.py (move :353, stopped_rows :429), engine/bifrost/pickup.py (pickup_plan, reentry_queue), engine/bifrost/kv_pickup_plan.py (stopped_gate), engine/bifrost/controls.py (pause_view, hold_view), engine/tests/test_g13_reentry_tick.py, engine/tests/kvfake_merge.py.
First cited fact: reentry_tick.py:3 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). tools/, docs/ and engine/tests/ only. The tower guard (ledger_guard.py) that accepts the write is NOT in this repo.

## Open questions

1. DOUBLE PATH: `pickup_path --kv --apply` (pickup_tick_run, every 5 minutes) already orders stopped tickets first and re-enters them for their claim lead (kv_pickup_plan.order, pickup_path.py:229, docstring :16). So the writer here duplicates a path that exists. This row builds it because the brief asks for it and the safe-together argument (AP5) holds, but the lead should say whether the nine-ticket put-back is run by the pickup path (then this row can be dropped and only the claims file must name the lead) or by this tool. NOT CHECKED which is wanted. Owner: the coordinator. Ruling: pending.
2. The Build count (`--have`): no reader of the real count exists; the caller types it. If it is wrong the 10-in-Build limit can be passed. NOT CHECKED whether a reader row is wanted (count the KV rows at engine stage 2 whose claim lead is `--lead`). Owner: the coordinator. Ruling: pending.
3. Dum-E `git.ref.create` answers and the real KV guard's acceptance of the 1 -> 2 move of a stopped row are NOT CHECKED (no live run); the same move is what the pickup path does. Owner: the coordinator. Ruling: pending.
4. Existing-test edits (AP9) need a grant: no WO id is known to the writer of this text. Owner: the coordinator. Ruling: pending.
5. Order: this row needs NEW-N7a merged (the wrapper file and its test). Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: dry is unchanged | engine/tests/test_g11_v1_reentry_writer.py::Dry::test_without_apply_the_output_and_the_writes_are_unchanged
DoD-2 | AP2: every input and the switch file | engine/tests/test_g11_v1_reentry_writer.py::Gate::test_apply_needs_every_input_and_the_switch_file
DoD-3 | AP3: only stopped tickets enter | engine/tests/test_g11_v1_reentry_writer.py::Apply::test_only_stopped_tickets_enter_and_keep_their_stop_field_and_owner
DoD-4 | AP4: the branch order and key | engine/tests/test_g11_v1_reentry_writer.py::Apply::test_branch_order_uses_the_pickup_key_and_a_bad_answer_is_not_done
DoD-5 | AP5: second apply and lost race | engine/tests/test_g11_v1_reentry_writer.py::Apply::test_second_apply_writes_nothing_and_a_lost_race_skips_one_ticket
DoD-6 | AP6: pause and holds | engine/tests/test_g11_v1_reentry_writer.py::Controls::test_pause_and_hold_stop_the_writer_like_the_pickup_path
DoD-7 | AP7: the claim lead | engine/tests/test_g11_v1_reentry_writer.py::Lead::test_writer_refuses_a_ticket_whose_claim_lead_is_another
DoD-8 | AP8: hostile input | engine/tests/test_g11_v1_reentry_writer.py::Hostile::test_bad_files_and_numbers_are_not_checked_never_a_traceback
DoD-9 | AP9: the two edited tests | engine/tests/test_g11_v1_reentry_writer.py::Pins::test_the_two_edited_tests_still_forbid_a_second_ledger_copy
DoD-10 | AP10: the doc | engine/tests/test_g11_v1_reentry_writer.py::Doc::test_doc_names_the_switch_the_inputs_and_the_pickup_key

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one piece (one tool, one wrapper line, one doc, one test file; the pickup mover and key are reused, not rebuilt)
Risk: data
Test cases:
1. without --apply the output and the writes are unchanged | test: engine/tests/test_g11_v1_reentry_writer.py::Dry::test_without_apply_the_output_and_the_writes_are_unchanged
2. --apply needs every input and the switch file | test: engine/tests/test_g11_v1_reentry_writer.py::Gate::test_apply_needs_every_input_and_the_switch_file
3. only stopped tickets enter and keep their stop field and owner | test: engine/tests/test_g11_v1_reentry_writer.py::Apply::test_only_stopped_tickets_enter_and_keep_their_stop_field_and_owner
4. the branch order uses the pickup key and a bad answer is NOT DONE | test: engine/tests/test_g11_v1_reentry_writer.py::Apply::test_branch_order_uses_the_pickup_key_and_a_bad_answer_is_not_done
5. a second --apply writes nothing and a lost race skips one ticket | test: engine/tests/test_g11_v1_reentry_writer.py::Apply::test_second_apply_writes_nothing_and_a_lost_race_skips_one_ticket
6. pause and hold stop the writer like the pickup path | test: engine/tests/test_g11_v1_reentry_writer.py::Controls::test_pause_and_hold_stop_the_writer_like_the_pickup_path
7. the writer refuses a ticket whose claim lead is another | test: engine/tests/test_g11_v1_reentry_writer.py::Lead::test_writer_refuses_a_ticket_whose_claim_lead_is_another
8. bad files and numbers are NOT CHECKED, never a traceback | test: engine/tests/test_g11_v1_reentry_writer.py::Hostile::test_bad_files_and_numbers_are_not_checked_never_a_traceback
9. the two edited tests still forbid a second ledger copy | test: engine/tests/test_g11_v1_reentry_writer.py::Pins::test_the_two_edited_tests_still_forbid_a_second_ledger_copy
10. the doc names the switch, the inputs and the pickup key | test: engine/tests/test_g11_v1_reentry_writer.py::Doc::test_doc_names_the_switch_the_inputs_and_the_pickup_key
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
