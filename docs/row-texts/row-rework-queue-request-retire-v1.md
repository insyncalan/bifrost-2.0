**Bug (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N8d): `tools/rework_tick.py --apply` writes a `MERGE_QUEUED_REQUEST` outbox row for every passed rework ticket and nothing reads it (a dead letter); the label comes from `tools/queue_tick.py`, which reads the KV rows at stage 4. The row retires the write and pins that no reader exists.**

## Scope in and out

In: tools/rework_tick.py (the two `write(item)` functions in `run` and `run_kv`, the docstring lines naming the queue row), new tests engine/tests/test_g11_v1_n8d_rework_queue_retire.py, and one existing test edit (see Open questions 1).
Facts (read on main c92ea03f, 03-12-2026):
- `QUEUE_KIND = "MERGE_QUEUED_REQUEST"` is defined at tools/rework_tick.py:33 and used at :144 only (`kind, payload = (JOB_KIND, job) if job else (QUEUE_KIND, queue)` inside `outbox_writer`). `grep -rn "MERGE_QUEUED_REQUEST\|QUEUE_KIND" tools engine --include=*.py` outside tests finds only rework_tick.py. No tool reads an outbox row of that kind: rework_notify.py selects `kind = ?` with `rework_tick.JOB_KIND` and `kind = 'NOTIFY'` only (rework_notify.py:31-33); nothing else opens the rework outbox file.
- The row is written after the 4R -> 4 step in both paths: `run_kv.write` (rework_tick.py:261-275: `kvl.move(... "4" ...)` then `put(dict(item, head=head))`) and `run.write` (:168-179: `submit` then `put(...)`). A failure of that `put` after the move is reported as `RuntimeError("the move 4R -> 4 was written but the queue row failed ...")` (:271-273), so a dead row can even turn a good move into exit 2.
- The label is made by tools/queue_tick.py: it takes every KV row at engine stage 4 with an integer `pr`, not in rework and not held (queue_tick.py:3, `candidates` :37) and adds the `queue` label when the read gate and the check are green (queue_tick.py:3-8). A ticket moved 4R -> 4 by the tick (sub_state `ready_to_merge`, rework_tick.py:263) is such a row on the next queue tick. It never reads an outbox. So the request row adds nothing.
- Pinned by existing tests (also engine/tests/test_c9_rework_wire.py:126,155,168, see Open questions 1): engine/tests/test_g13_rework_tick_kv_apply.py::test_a_pass_queues_once_after_the_move (lines ~182-204: expects `["move", "row"]` order and `self.outbox() == [("1", rt.QUEUE_KIND)]` twice). Other `outbox()` expectations in that file are `[]` or `JOB_KIND` rows and stay true. engine/tests/test_g13_rework_tick.py counts rows with `self.count()` at :52-80 on the `--db` path (NOT CHECKED whether any of those counts includes a queue row; the builder runs the file).
Out: the REWORK_JOB row and its consumer (rework_notify), the move itself, `out["queue"]` (the list of passed tickets printed in the tick json stays), queue_tick.py, queue_label.py, .mergify.yml.
Rule used: a record nobody reads is not written; the stage-4 row is the one source for the label (queue_tick already works that way).
Switch: unchanged. The write only happens with `--apply`, which stays a person's choice (row NEW-N8b); this row removes a write, adds none.
Decision made here: retire, not add a consumer. A consumer would be a second way to cause a label next to queue_tick, which already labels from the same rows, and would need its own read gate. If the owner wants a consumer, it is a separate row (Open question 2).

## Numbered points

| AP1 | `rework_tick.py --kv --apply --outbox FILE` for a passing ticket does the guarded move 4R -> 4 and writes NO outbox row of kind `MERGE_QUEUED_REQUEST`; the move, the tick json (`queue` list, `applied`, `writes` counting the move) and the exit code are as before | 1 move, 0 queue rows | no layout | no layout | tests | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Kv::test_a_pass_moves_and_writes_no_queue_row |
| AP2 | the same on the `--db` path: a PASS submits REWORK_SUBMITTED and writes no queue row; a fail still writes its `REWORK_JOB` row once per ticket and head (a rerun adds nothing) | 0 queue rows, 1 job row | no layout | no layout | tests | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Db::test_a_pass_submits_and_writes_no_queue_row_and_a_fail_still_writes_its_job_row |
| AP3 | a move that is refused or fails stays NOT CHECKED, exit 2, ticket still 4R, as on main; the former "the move was written but the queue row failed" error can no longer happen: the string is gone from the file | "message absent" | no layout | no layout | tests | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Kv::test_a_failed_move_is_still_not_checked_and_the_queue_row_error_is_gone |
| AP4 | pin: no tool or engine module outside tests reads or writes a row of kind `MERGE_QUEUED_REQUEST` (an AST walk of tools/*.py and engine/bifrost/*.py finds the string only in the retirement comment and `QUEUE_KIND`'s one definition); `outbox_writer` itself still accepts a job item and refuses an item with both or neither | 0 other users | no layout | no layout | tests | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Pin::test_no_module_reads_or_writes_the_queue_request_kind |
| AP5 | pin: the label path does not depend on the request: with a KV row at stage 4 `ready_to_merge` that the tick just moved and an outbox file with 0 rows, `queue_tick.candidates` lists the row | 1 candidate | no layout | no layout | tests | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Pin::test_queue_tick_finds_the_moved_row_without_any_outbox_row |
| AP6 | the docstring of tools/rework_tick.py no longer says a MERGE_QUEUED request goes to the outbox (lines 4, 15 and the `outbox_writer` docstring), and says the label comes from queue_tick; no person names | 0 mentions of a queue request row | no layout | no layout | tests | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Pin::test_docstring_names_queue_tick_not_a_request_row |
| AP7 | hostile input is unchanged: a `--prs` file that is a FIFO, a folder, 70 MB, bad UTF-8, NaN or nested json 100 deep, or an `--outbox` that is not a sqlite file, is one `not checked:` line on stderr, exit 2, no traceback | exit 2 | no layout | no layout | tests | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Hostile::test_bad_prs_and_outbox_stay_not_checked_exit_2 |

## Words

None new. The error text `the move 4R -> 4 was written but the queue row failed (...)` is removed; the docstring wording changes only.

## Source of truth

tools/rework_tick.py (QUEUE_KIND, outbox_writer, run, run_kv), tools/rework_notify.py (the only reader of the rework outbox), tools/queue_tick.py (candidates, decide), engine/tests/test_g13_rework_tick_kv_apply.py, engine/tests/test_g13_rework_tick.py, engine/tests/test_kv_rework_tick.py.
First cited fact: tools/rework_tick.py:33 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here; tools and engine test files only; nothing under .github/).

## Open questions

1. Existing-test edit that needs a grant (the coordinator's WO id): engine/tests/test_g13_rework_tick_kv_apply.py::test_a_pass_queues_once_after_the_move expects the queue row (`[("1", rt.QUEUE_KIND)]` at the two `self.outbox()` asserts, and the order `["move", "row"]`); it must change to `[]` and `["move"]` (rename to `test_a_pass_moves_once_and_queues_nothing`). ALSO pinned (coordinator fact check on c92ea03f, WO-M42250): engine/tests/test_c9_rework_wire.py:126 (`test_queue_request_is_written_once`: `outbox_writer` called twice with a `queue` item writes one `rt.QUEUE_KIND` row; this one stays green if `outbox_writer` keeps accepting a queue item and only the two `write(item)` functions in `run` and `run_kv` stop passing one) and :155, :168 (the `outbox()` helper selects `(rt.JOB_KIND, rt.QUEUE_KIND)`; `test_a_pass_gives_one_queue_request_once_over_two_runs` expects `[("T1", rt.QUEUE_KIND, ...)]` after a `run(... apply=True)` of a pass: this one must change to `[]`): the production grep agrees: `QUEUE_KIND` is used only at tools/rework_tick.py:33 and :144. The builder lists every such assert and asks for the same grant for the whole set (test_g13_rework_tick_kv_apply.py:202,204; test_c9_rework_wire.py:126,155,168). Any test of engine/tests/test_g13_rework_tick.py that counts a queue row on the `--db` path: NOT CHECKED, the builder lists them and asks for the same grant. Owner: the coordinator. Ruling: pending.
2. Option B (a consumer) is valid too: a reader that turns each request row into a `queue` label call. It is the less safe default: it duplicates queue_tick's read gate and head re-read, and a label put on a stale request could skip them. Default here: retire. Needs the owner if a consumer is wanted. Owner: the coordinator. Ruling: pending.
3. Whether any request rows already exist in a tower outbox file: NOT CHECKED (the apply switch has not been used; no tower access). They would stay in the file unread, harmless. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: a pass moves and writes no queue row on the KV path | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Kv::test_a_pass_moves_and_writes_no_queue_row
DoD-2 | AP2: the same on the db path, a fail still writes its job row | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Db::test_a_pass_submits_and_writes_no_queue_row_and_a_fail_still_writes_its_job_row
DoD-3 | AP3: a failed move is still NOT CHECKED | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Kv::test_a_failed_move_is_still_not_checked_and_the_queue_row_error_is_gone
DoD-4 | AP4: no module reads or writes the kind | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Pin::test_no_module_reads_or_writes_the_queue_request_kind
DoD-5 | AP5: queue_tick finds the moved row with no outbox row | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Pin::test_queue_tick_finds_the_moved_row_without_any_outbox_row
DoD-6 | AP6: the docstring names queue_tick | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Pin::test_docstring_names_queue_tick_not_a_request_row
DoD-7 | AP7: hostile input stays NOT CHECKED | engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Hostile::test_bad_prs_and_outbox_stay_not_checked_exit_2

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: S
Split: one piece (two small deletions in one file, the pins and one grant-edited test)
Risk: data
Test cases:
1. a pass moves and writes no queue row (KV path) | test: engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Kv::test_a_pass_moves_and_writes_no_queue_row
2. the same on the db path and a fail still writes its job row | test: engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Db::test_a_pass_submits_and_writes_no_queue_row_and_a_fail_still_writes_its_job_row
3. a failed move is still NOT CHECKED | test: engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Kv::test_a_failed_move_is_still_not_checked_and_the_queue_row_error_is_gone
4. no module reads or writes the request kind | test: engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Pin::test_no_module_reads_or_writes_the_queue_request_kind
5. queue_tick finds the moved row with no outbox row | test: engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Pin::test_queue_tick_finds_the_moved_row_without_any_outbox_row
6. the docstring names queue_tick not a request row | test: engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Pin::test_docstring_names_queue_tick_not_a_request_row
7. hostile input stays NOT CHECKED | test: engine/tests/test_g11_v1_n8d_rework_queue_retire.py::Hostile::test_bad_prs_and_outbox_stay_not_checked_exit_2
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
