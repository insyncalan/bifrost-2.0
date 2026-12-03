**Feature (Bifrost 2.0, Pipeline, release none, G11, Row NEW-N11a): every sweep rung flag becomes exactly one message per recipient: a new pure module `engine/bifrost/sweep_flags.py` turns the sweep runner's report into messages (ticket, recipient, text, key), with ONE TEST PER rung flag of engine/rules/sweep.json (Build hour 1 and hour 5, QA hour 2 and the QA timeout, Ready to Merge hours 2, 4 and 6, Rework hours 2 and 4, Merged hours 0 and 1 on, and the intake flags a, b and c). It sends nothing: the sender wiring is row NEW-N11b.**

## Scope in and out

In: a new module engine/bifrost/sweep_flags.py (`FLAGS`, `flag_id`, `messages`, `DEADLINE`), new tests engine/tests/test_g11_v1_sweep_flags.py. Pure: no clock, no KV, no outbox, no sender, no GitHub.
Facts (read on main c92ea03f, 03-12-2026): `tools/sweep_tick.py` has no notifier call: it imports `controls, intake_check, kv_ledger, sweep_runner` only (tools/sweep_tick.py:32); `ALLOWED = frozenset()` (:35) and the writer refuses every `fail` item (`kind == "fail"` raises, :158), so a rung's `fail` action (an event, an escalation, a job) is never carried out. The report of `sweep_runner.run` lists for each ticket the rung, the result `pass|fail|not checked` and `would` (a `fail` entry is the rung's `action.fail`: `{event, escalate, job, ends, once}`) (engine/bifrost/sweep_runner.py:74-86). The rungs of engine/rules/sweep.json that have a `fail` action (read in full): stage 0 every hour from 0 (intake_check, `job make_it_compliant`, no escalate); stage 1 every hour from 0 (same); stage 2 hour 1 (branch_exists, `job lead`); stage 2 hour 5 (movement, event BUILD_STOPPED, `ends`, escalate list); stage 3 hour 2 (blocking_checks_have_result, escalate list); stage 3 hour 3 (same verify, event QA_TIMEOUT, escalate list); stage 4 hours 2, 4, 6 (left_stage, escalate lists); stage "4R" hours 2 and 4 (left_stage, escalate lists); stage 5 hour 0 (done_check_passes, escalate list); stage 5 every hour from 1 (not_left_out_of_a_cut, escalate list, `once: true`). Rungs without a `fail` action: stage 2 hours 0, 2, 4 (log only) and stage 3 hour 0, stage 4 hour 0 (empty action). The recipients are the names in each rung's `escalate` list (the file is the only place they are named); the job rungs go to the row's owner (`owner`, engine/bifrost/kv_ledger.py:3).
Facts (the send path that exists): `notifier.notify(con, flag, now, sender, deadline, key)` sends ONE message to `flag["lead"]` with text `_text(ticket, reason, deadline)` = reason, ticket, deadline joined by single spaces; it dedupes by ticket, lead, key (else a hash of the reason) and Dubai day; a blank deadline or reason is `invalid`, a blank lead is `no_lead` (engine/bifrost/notifier.py:65-66, 107-135). There is NO function named `send` in notifier.py (the entry points are `notify`, `escalate_ready_fix`, `digest`). The deadline text `before the next sweep` already exists (tools/ready_fix_tick.py:230).
Facts (what the flags are made of): the intake flags are `{ticket, flag: "a"|"b"|"c", why, ...}` from `intake_check.kv_decide` (engine/bifrost/intake_check.py:87-117): (a) a READY_CHECK_PASSED with no body_hash, (b) the live five-item hash differs, (c) the ledger stage differs from the board Status, or the issue is closed at stage 0 to 4. The tool passes no bodies and no board to it (tools/sweep_tick.py:87), so today (a) and (b) are NOT CHECKED for every row and (c) needs a board file: an intake flag cannot appear in a live run yet. Every other gather (build_progress, checks, merge_queue, cut) returns None in the tool (tools/sweep_tick.py:81-98), so those rung flags are reachable only with an injected gather until each reader row exists.
Out: sending anything, the outbox, the sender, the cron line and the install doc (row NEW-N11b); the red marker board order (row NEW-N11c); the readers that make a rung fail (each is its own row); changing sweep_runner.py or sweep.json.
Rule used: one flag = one message per recipient, text from one table; a flag nobody listed (a rung with a `fail` action and no table entry) fails a test, so a new rung cannot ship silent; a fact not read gives no message (NOT CHECKED stays NOT CHECKED); the recipients come from sweep.json, never from the code.

## Numbered points

| AP1 | coverage: `sweep_flags.FLAGS` has one entry for each rung of sweep.json that has a `fail` action (13 rungs, keyed by stage and hour as in the file) and none for a rung without one; a test reads sweep.json and fails when a rung is missing from the table or the table names a rung that is not in the file | 13 = 13 | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Table::test_every_failing_rung_of_sweep_json_has_one_flag_and_no_other |
| AP2 | `messages(rep, rows, data)` is pure: from a report of the REAL `sweep_runner.run` (the tests build it with a fake gather and verify and the real sweep.json), one message `{flag, ticket, to, reason, deadline, key, once}` for each recipient of each item whose result is `fail`; an item with `pass`, `not checked`, `waiting` or a rung with no `fail` action gives none | 0 messages without a fail | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Table::test_pass_not_checked_waiting_and_log_only_rungs_give_no_message |
| AP3 | intake flag (a): a stage 1 ticket whose gathered `flags` hold `{flag: "a", why}` gives ONE message to the row's owner with the reason `sweep flag intake (a) at stage 1: <why>`, deadline `before the next sweep`, key `sweep-intake-a` | 1 message, exact text | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Intake::test_flag_a_is_one_message_to_the_owner |
| AP4 | intake flag (b): same for `{flag: "b", why}` at stage 1 (key `sweep-intake-b`); at stage 0 the reason says `at stage 0` | 1 message, exact text | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Intake::test_flag_b_is_one_message_to_the_owner |
| AP5 | intake flag (c): same for `{flag: "c", why}` (key `sweep-intake-c`); two different flags on one ticket (a and c) give two messages, the same flag twice gives one | 1 message per distinct flag | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Intake::test_flag_c_is_one_message_and_two_flags_are_two_messages |
| AP6 | Build hour 1, branch_exists false (job `lead`): ONE message to the row's owner `sweep flag branch: Build hour 1, the ticket has no branch`, key `sweep-branch` | 1 message | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_build_hour_1_branch_is_one_message_to_the_owner |
| AP7 | Build hour 5, movement false (BUILD_STOPPED): ONE message for each name in the rung's `escalate` list, reason `sweep flag BUILD_STOPPED: Build hour 5, no movement, the ticket is red`, key `sweep-build-stopped` | 1 message per recipient | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_build_hour_5_build_stopped_goes_to_each_escalate_name |
| AP8 | QA hour 2, blocking checks without a result: one message per `escalate` name, reason `sweep flag QA hour 2: a blocking check has no result`, key `sweep-qa-2` | 1 message per recipient | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_qa_hour_2_is_one_message_per_recipient |
| AP9 | QA hour 3 (QA_TIMEOUT): one message per `escalate` name, reason `sweep flag QA_TIMEOUT: QA hour 3, a blocking check has no result`, key `sweep-qa-timeout` | 1 message per recipient | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_qa_timeout_hour_3_is_one_message_per_recipient |
| AP10 | Ready to Merge hour 2, still in the stage: one message per `escalate` name, reason `sweep flag Ready to Merge hour 2: still in the stage`, key `sweep-rtm-2` | 1 message per recipient | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_ready_to_merge_hour_2 |
| AP11 | Ready to Merge hour 4: same, reason `... hour 4 ...`, key `sweep-rtm-4`, recipients as the rung lists them | 1 message per recipient | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_ready_to_merge_hour_4 |
| AP12 | Ready to Merge hour 6: same, reason `... hour 6 ...`, key `sweep-rtm-6` | 1 message per recipient | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_ready_to_merge_hour_6 |
| AP13 | Rework (stage 4R) hour 2: one message per `escalate` name, reason `sweep flag Rework hour 2: still in the stage`, key `sweep-rework-2` | 1 message per recipient | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_rework_hour_2 |
| AP14 | Rework hour 4: same, reason `... hour 4 ...`, key `sweep-rework-4` | 1 message per recipient | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_rework_hour_4 |
| AP15 | Merged hour 0, done check not passed: one message per `escalate` name, reason `sweep flag Merged hour 0: the done check did not pass`, key `sweep-merged-0` | 1 message per recipient | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_merged_hour_0_done_check |
| AP16 | Merged from hour 1 on, not in a cut: one message per `escalate` name, reason `sweep flag Merged hour <h>: not in a cut yet` with the real hour, key `sweep-merged-cut` (the same key at every hour) and `once: true` on the message (the rung's `once` flag is carried, never decided here) | 1 message per recipient, once | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_merged_hour_1_on_not_in_a_cut_is_once |
| AP17 | the text a recipient reads is `notifier._text(ticket, reason, "before the next sweep")` for every flag; no reason or ticket is blank; a ticket or `why` with a newline or control character is cleaned to single spaces and cut to 300 characters; a job rung whose row has no `owner` gives a message with `to: None` (the notifier then counts it `no_lead`) and is listed, never dropped | 0 blank texts | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Text::test_text_is_built_by_the_notifier_form_cleaned_and_a_missing_owner_is_kept |
| AP18 | hostile input: `rep`, `rows` or `data` that is not the expected shape (None, a list, an item with no rung, a `rung` with no `action`, a flag with a non-string `why`, a 100,000-item report, nested 5,000 deep) gives `([], [NOT CHECKED line])` or skips that item with a NOT CHECKED line, never a traceback; KeyboardInterrupt propagates | 0 tracebacks | no layout | no layout | tests | engine/tests/test_g11_v1_sweep_flags.py::Hostile::test_bad_shapes_are_not_checked_lines_never_a_traceback |

## Words

New message words (printed to a person, listed so they can be read; each is the `reason`, the message is reason + ticket + deadline): the 14 reason texts of AP3 to AP16 exactly as written there, the deadline `before the next sweep` (already used by tools/ready_fix_tick.py:230), and the key names `sweep-intake-a`, `sweep-intake-b`, `sweep-intake-c`, `sweep-branch`, `sweep-build-stopped`, `sweep-qa-2`, `sweep-qa-timeout`, `sweep-rtm-2`, `sweep-rtm-4`, `sweep-rtm-6`, `sweep-rework-2`, `sweep-rework-4`, `sweep-merged-0`, `sweep-merged-cut`. Words that already exist and are reused: `BUILD_STOPPED`, `QA_TIMEOUT` (sweep.json event names).

## Source of truth

engine/rules/sweep.json (the rungs and the recipients), engine/bifrost/sweep_runner.py (`run`, the report shape :74-86), engine/bifrost/notifier.py (`notify`, `_text`, the dedupe key), engine/bifrost/intake_check.py (`kv_decide`, the flags a, b, c), tools/sweep_tick.py (:32-35, :81-98, :158), tools/ready_fix_tick.py (:224-236, the deadline text and the owner-job send), engine/tests/test_p2_sweep_runner.py (the rung tests this row does not change).
First cited fact: tools/sweep_tick.py:32 (read on main).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). engine/ and tests only; no .github/ file, no sweep.json change.

## Open questions

1. The first row of the brief says `notifier.send`: there is no such function; this row builds messages for `notifier.notify` (row NEW-N11b calls it). If a new `send` is wanted that is a different row. Owner: the coordinator. Ruling: pending.
2. The intake flags use their own keys (`sweep-intake-a/b/c`), not the ready-fix job key `make-it-compliant-<ticket>` (tools/ready_fix_tick.py:231), so an owner may get both notes in one day for one ticket. Share the key (one note) or keep two: needs Jarvis. Owner: the coordinator. Ruling: pending.
3. `once: true` of the Merged hour 1 rung: the notifier dedupes per Dubai day, not for ever; row NEW-N11b decides how `once` is kept. Here the flag only carries it. Owner: the coordinator. Ruling: pending.
4. Reachability: with the readers of tools/sweep_tick.py today only the intake and branch rungs can read, and none can fail (AP-facts above); the per-flag tests inject the gather and verify. Each reader is its own row (Out). Owner: the coordinator. Ruling: pending.
5. The reason texts are new words: Jarvis reads them once (Words) before the build. Owner: the coordinator. Ruling: pending.

## Definition of done

DoD-1 | AP1: one flag per failing rung of sweep.json | engine/tests/test_g11_v1_sweep_flags.py::Table::test_every_failing_rung_of_sweep_json_has_one_flag_and_no_other
DoD-2 | AP2: no fail, no message | engine/tests/test_g11_v1_sweep_flags.py::Table::test_pass_not_checked_waiting_and_log_only_rungs_give_no_message
DoD-3 | AP3: intake flag a | engine/tests/test_g11_v1_sweep_flags.py::Intake::test_flag_a_is_one_message_to_the_owner
DoD-4 | AP4: intake flag b | engine/tests/test_g11_v1_sweep_flags.py::Intake::test_flag_b_is_one_message_to_the_owner
DoD-5 | AP5: intake flag c, two flags two messages | engine/tests/test_g11_v1_sweep_flags.py::Intake::test_flag_c_is_one_message_and_two_flags_are_two_messages
DoD-6 | AP6: Build hour 1 branch | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_build_hour_1_branch_is_one_message_to_the_owner
DoD-7 | AP7: Build hour 5 BUILD_STOPPED | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_build_hour_5_build_stopped_goes_to_each_escalate_name
DoD-8 | AP8: QA hour 2 | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_qa_hour_2_is_one_message_per_recipient
DoD-9 | AP9: QA_TIMEOUT hour 3 | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_qa_timeout_hour_3_is_one_message_per_recipient
DoD-10 | AP10: Ready to Merge hour 2 | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_ready_to_merge_hour_2
DoD-11 | AP11: Ready to Merge hour 4 | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_ready_to_merge_hour_4
DoD-12 | AP12: Ready to Merge hour 6 | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_ready_to_merge_hour_6
DoD-13 | AP13: Rework hour 2 | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_rework_hour_2
DoD-14 | AP14: Rework hour 4 | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_rework_hour_4
DoD-15 | AP15: Merged hour 0 | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_merged_hour_0_done_check
DoD-16 | AP16: Merged hour 1 on, once | engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_merged_hour_1_on_not_in_a_cut_is_once
DoD-17 | AP17: the text form, a missing owner kept | engine/tests/test_g11_v1_sweep_flags.py::Text::test_text_is_built_by_the_notifier_form_cleaned_and_a_missing_owner_is_kept
DoD-18 | AP18: bad shapes are NOT CHECKED lines | engine/tests/test_g11_v1_sweep_flags.py::Hostile::test_bad_shapes_are_not_checked_lines_never_a_traceback

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: one pure module and its table, so the 14 per-flag tests share one fixture (the real sweep.json and the real runner); the sender wiring is row NEW-N11b and the red marker order is row NEW-N11c. The tests are many and short; the module is about 120 lines.
Risk: data
Test cases:
1. every failing rung of sweep.json has one flag and no other | test: engine/tests/test_g11_v1_sweep_flags.py::Table::test_every_failing_rung_of_sweep_json_has_one_flag_and_no_other
2. a pass, a not checked, a waiting and a log-only rung give no message | test: engine/tests/test_g11_v1_sweep_flags.py::Table::test_pass_not_checked_waiting_and_log_only_rungs_give_no_message
3. intake flag a is one message to the owner (b and c have their own tests) | test: engine/tests/test_g11_v1_sweep_flags.py::Intake::test_flag_a_is_one_message_to_the_owner
4. Build hour 1 branch is one message to the owner | test: engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_build_hour_1_branch_is_one_message_to_the_owner
5. Build hour 5 BUILD_STOPPED goes to each escalate name | test: engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_build_hour_5_build_stopped_goes_to_each_escalate_name
6. QA hour 2 is one message per recipient (QA_TIMEOUT has its own test) | test: engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_qa_hour_2_is_one_message_per_recipient
7. Ready to Merge hour 2 (hours 4 and 6, Rework 2 and 4 have their own tests) | test: engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_ready_to_merge_hour_2
8. Merged hour 1 on is once, with the real hour in the text (hour 0 has its own test) | test: engine/tests/test_g11_v1_sweep_flags.py::Rungs::test_merged_hour_1_on_not_in_a_cut_is_once
9. the text form and a missing owner is kept | test: engine/tests/test_g11_v1_sweep_flags.py::Text::test_text_is_built_by_the_notifier_form_cleaned_and_a_missing_owner_is_kept
10. bad shapes are NOT CHECKED lines, never a traceback | test: engine/tests/test_g11_v1_sweep_flags.py::Hostile::test_bad_shapes_are_not_checked_lines_never_a_traceback
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
