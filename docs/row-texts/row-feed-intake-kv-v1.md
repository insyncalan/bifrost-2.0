**Feature (Bifrost 2.0, Pipeline, release none, G11, Row ROW? number from Jarvis): live ticket intake into the ledger: `feed_events --kv --apply` creates the KV row (stage 0 Backlog) of a NEW plan-repo ticket through the guarded write only, from GitHub evidence, with no human message.**

## Scope in and out

In: tools/feed_events.py (`main_kv`, `kv_plan`, `run_kv`), a new pure module engine/bifrost/kv_intake.py (the plan of a new row and the guarded create, adapters injected), new tests engine/tests/test_g11_feed_intake.py. The input stays the Collector's TICKET_CREATED events (collector.py:82) read from GitHub by the GET-only Dum-E ops (events.list in tools/poll_events.py `dume_fetch`; issue.get for the fields the event lacks).
Facts (read on main 6bd7485, 01-12-2026): `--kv` is DRY ONLY today. `--kv --apply` prints "NOT CHECKED: --apply is not built for --kv" and returns 2 (feed_events.py:146, flag help :187). `kv_plan` meets a TICKET_CREATED with no KV row, finds the matching rule T01 (`none` -> `0`, rules/transitions.json) and says "NOT CHECKED: ticket N: TICKET_CREATED would create the KV row, there is no create path" (feed_events.py:114). `--kv` takes `--events FILE` made by the caller and never polls (feed_events.py:8); the sqlite path (`feed.run_once`, `--db`) polls with `poll_events.dume_fetch` and calls `dume_refresh` = Dum-E `issue.get` with the reason "refresh ISSUEBODY" (feed_events.py:41-47), and that path is the old second ledger. The Collector's TICKET_CREATED carries ticket, actor (the sender), time, evidence (html_url) and body_hash, and only for an opened issue of the plan repo that is not a PR (collector.py:78-82); it carries NO title, label or assignee, and label and assign events are dropped by ruling (collector.py, feed.py docstring). The KV row key is the plan issue number as text; a row has stage, release, title, owner, pr, hold, src, by, ts and optional fields (kv_ledger.py:3). The one write door is `guard.write(bucket, key, new, by=, cmd=, mode=, reason=, log_path=)`; `mode="create"` stores only if the key is absent (tower-ref/ledger_guard.py:239) and is already used for create-once records (ready_fix_live.py:98, check_moves.py:118). A stage 0 row is not gated by the stage 0 or stage 7 gates (they act on stage >= 1, ledger_guard.py:224). A row with no `stage_numbering` is read by the OLD numbers (kv_ledger.py `numbering_of`); stage 0 is 0 in both numberings. seed_stage `plan_kv` reports a board ticket with no KV row as `no_kv_row` / NOT CHECKED and never creates it (seed_stage.py:164-168, 183). The tower says new rows were created by Keeper (`new_issue_rows`, tower-ref/ledger.py:89), a tower file not in this repo: NOT CHECKED.
Out: moving a stage of an existing row (kv_ledger.plan_move, unchanged); the sqlite path; the ISSUEBODY copy and the REVIEW stamp (not touched); BODY_CHANGED, ISSUE_CLOSED and the other events (unchanged: dry plan as today); the tower files (ledger.py, ledger_guard.py, keeper) and the cron wiring: Jarvis; any GitHub write; the owner or lead of the row if the ticket does not name one.
Rule used: a fact the ticket does not hold is NOT CHECKED and the field stays absent, never made up; a GitHub read that failed is NOT CHECKED, never "no new tickets"; only `guard.write` writes; dry unless `--apply` is given with a state file; one bad ticket skips that ticket, not the run.

## Numbered points

| AP1 | dry by default: `--kv --events FILE` with a new ticket prints one `plan: create KV row <N> stage 0` line and writes nothing (0 guard calls, no state file, no log); `--kv` with `--db` is still REFUSED, exit 2 | 0 writes, 1 plan line | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Dry::test_new_ticket_is_planned_and_nothing_written |
| AP2 | `--kv --apply --state-file FILE` writes the row through `guard.write(..., mode="create", by="feed-intake")` ONLY (a fake guard counts calls, a direct bucket write is refused); the row is `{stage: 0, title, src, by, ts, ...}` with no `stage_numbering` and no owner unless AP7 reads one; `--apply` without `--state-file` is NOT CHECKED, exit 2, 0 writes | 1 create call, stage 0 | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Apply::test_create_goes_through_guard_write_create_only |
| AP3 | idempotent: a second run over the same events writes 0 (key present = "exists", counted, not an error), and a create that loses a race (the key exists at write time) is counted as exists and never overwrites the row | 0 writes second run | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Idem::test_second_run_writes_nothing ; ::test_lost_race_never_overwrites |
| AP4 | a ticket that already has a KV row (any stage, tower rows, the 'import-1.3' rows) is never created again and its row is byte-identical after the run | 0 changes to existing rows | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Idem::test_existing_row_is_not_touched |
| AP5 | a failing ticket skips, not blocks: a guard refusal, a failed `issue.get` or a failed write for ticket A is listed as NOT CHECKED for A, ticket B of the same run is still created, exit 2 at the end | B created, A listed | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Skip::test_failing_ticket_does_not_block_the_next |
| AP6 | malformed = NOT CHECKED, never a row: an event with no ticket, a non-numeric ticket, a ticket of another repo, a pull request, a missing time or a missing title writes nothing for that event and says why | 0 rows for each bad input | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Malformed::test_bad_events_write_nothing_and_say_why |
| AP7 | owner and lead: the row gets an `owner` only from a fact the ticket holds (the rule is Open question 1); with no such fact the row has no `owner` field and the line says "owner NOT CHECKED"; the field is never filled from the actor who opened the issue by default | no invented owner | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Owner::test_owner_absent_when_the_ticket_names_none |
| AP8 | evidence is GET-only: the run calls only the Dum-E read ops (events.list, issue.get); a fake client records every op and any op outside that set fails the test; a failed or partial read (events.list page cut, `gap`) gives NOT CHECKED and exit 1 or 2, never "no new tickets" | 0 non-read ops | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Reads::test_only_get_ops_and_a_cut_page_is_not_checked |
| AP9 | one ledger only: `--kv` with `--db` stays REFUSED; no sqlite file is opened or created; the module has no FakeKV import outside tests; an unreachable bucket (`cli_open` None) is NOT CHECKED, exit 2, with no fallback store | 0 sqlite opens | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::OneLedger::test_no_sqlite_and_no_fallback |
| AP10 | the other events stay as they are: with `--apply` a BODY_CHANGED, a move event and ISSUE_CLOSED still only print the dry plan and write nothing (the existing 25 tests of engine/tests/test_kv_feed_events.py pass unchanged); only TICKET_CREATED creates | 0 writes for other events | no layout | no layout | tests | engine/tests/test_g11_feed_intake.py::Scope::test_only_ticket_created_writes ; engine/tests/test_kv_feed_events.py (all existing) |

## Words

None new. The lines are engine text: `plan: create KV row <N> stage 0 (not written)`, `created KV row <N> stage 0 (rev <R>)`, `exists: KV row <N>, not touched`, `NOT CHECKED: ticket <N>: <reason>`, `NOT CHECKED: --apply needs --state-file`.

## Source of truth

tools/feed_events.py, engine/bifrost/feed.py, engine/bifrost/collector.py (`_issue`), tools/poll_events.py, engine/bifrost/poller.py, engine/bifrost/kv_ledger.py (row fields, `numbering_of`, `open_live`, `cli_open`), engine/bifrost/seed_stage.py (`plan_kv`, stage 0 start), tools/gh_state_write.py (the dry/apply pattern), engine/bifrost/ready_fix_live.py (`_create`, create-once), tower-ref/ledger_guard.py (`write`, mode create), rules/transitions.json (T01), docs/plan-v2.0.md (W9-4c), Alan's ruling 30-11 (the ledger is the KV only).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The write path is `ledger_guard.write` (tower, not in this repo); the PR itself writes nothing live, Jarvis runs the first live `--apply`.

## Open questions

1. Who is the owner of a new row? The Collector event holds only the sender (the opener), and assign and label events are dropped by ruling, so the code can answer nothing. Options: none (owner absent, the lead sets it); the `Built by:` line of the issue body (gh_facts.py reads it for PRs only); the first assignee from an `issue.get`. Default in this row: absent, NOT CHECKED (AP7). Needs Jarvis.
2. Is the ticket number the KV key? Default yes (kv_ledger.py:3: key = plan issue number, text), and an issue number never collides with a PR number in the plan repo, but a PR event is already excluded by the Collector (collector.py:78).
3. Tickets that already have rows (tower rows, 'import-1.3'): default never touched (AP4). Is that right for a row at a stage other than 0?
4. Closed issues: an issue opened and closed between two polls gives TICKET_CREATED and ISSUE_CLOSED. Default: the row is created at stage 0 and the close stays the existing closed-by-hand fact. Alan or Jarvis to confirm.
5. Where does the title come from: the event has none. Default: one `issue.get` per new ticket (a GET-only read). Whether the real `issue.get` reply holds the title and whether it is a read that runs without a queue (`wait=0` queues today, feed_events.py:47) is NOT CHECKED here (no tower access).
6. Poll cost and window: events.list gives 30 events a page, 10 pages at most (poller.py MAX_PAGES); a `gap` run may have missed a ticket. Default: a gap is NOT CHECKED and the daily drift check covers it; a full list read (all open issues) as the safety net is a separate row.
7. The ISSUEBODY copy and the REVIEW stamp are not touched by this row; the refresh of the copy stays on the sqlite path today. Who refreshes it for KV tickets?
8. `stage_numbering` of a NEW row: default absent (= the old numbers, as kv_ledger and seed_stage write today). Stage 0 is 0 in both numberings, so the value changes nothing now; per row 1878 Jarvis decides whether new rows carry `stage_numbering: 2`. Asked, not assumed.
9. Tower side NOT CHECKED: whether Keeper still creates rows (the new_issue_rows text), which would race this writer (AP3 makes a lost race harmless), the live bucket, and the real events.list reply.

## Definition of done

DoD-1 | AP1: dry by default, 0 writes | engine/tests/test_g11_feed_intake.py::Dry::test_new_ticket_is_planned_and_nothing_written
DoD-2 | AP2: the create goes through guard.write create only | engine/tests/test_g11_feed_intake.py::Apply::test_create_goes_through_guard_write_create_only
DoD-3 | AP3: a second run writes 0 | engine/tests/test_g11_feed_intake.py::Idem::test_second_run_writes_nothing
DoD-4 | AP4: an existing row is not touched | engine/tests/test_g11_feed_intake.py::Idem::test_existing_row_is_not_touched
DoD-5 | AP5: a failing ticket does not block the next | engine/tests/test_g11_feed_intake.py::Skip::test_failing_ticket_does_not_block_the_next
DoD-6 | AP6: a malformed event writes nothing | engine/tests/test_g11_feed_intake.py::Malformed::test_bad_events_write_nothing_and_say_why
DoD-7 | AP7: no invented owner | engine/tests/test_g11_feed_intake.py::Owner::test_owner_absent_when_the_ticket_names_none
DoD-8 | AP8: GET-only reads, a cut page is NOT CHECKED | engine/tests/test_g11_feed_intake.py::Reads::test_only_get_ops_and_a_cut_page_is_not_checked
DoD-9 | AP9: one ledger, no sqlite, no fallback | engine/tests/test_g11_feed_intake.py::OneLedger::test_no_sqlite_and_no_fallback
DoD-10 | AP10: only TICKET_CREATED writes | engine/tests/test_g11_feed_intake.py::Scope::test_only_ticket_created_writes

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head.

## Five items

Size: M
Split: two pieces if needed: (1) the pure plan and the guarded create in kv_intake.py with the fake-guard tests, (2) the feed_events `--apply` wiring with the GET-only reads; the first piece changes no tool behaviour
Risk: data
Test cases:
1. a new ticket in dry mode prints one plan line and writes nothing | test: engine/tests/test_g11_feed_intake.py::Dry::test_new_ticket_is_planned_and_nothing_written
2. --apply with a state file creates the row only through guard.write in create mode | test: engine/tests/test_g11_feed_intake.py::Apply::test_create_goes_through_guard_write_create_only
3. a second run over the same events writes nothing | test: engine/tests/test_g11_feed_intake.py::Idem::test_second_run_writes_nothing
4. a create that loses a race never overwrites the row | test: engine/tests/test_g11_feed_intake.py::Idem::test_lost_race_never_overwrites
5. an existing row is byte-identical after the run | test: engine/tests/test_g11_feed_intake.py::Idem::test_existing_row_is_not_touched
6. a failing ticket is listed and the next ticket is still created | test: engine/tests/test_g11_feed_intake.py::Skip::test_failing_ticket_does_not_block_the_next
7. a malformed event writes nothing and says why | test: engine/tests/test_g11_feed_intake.py::Malformed::test_bad_events_write_nothing_and_say_why
8. a ticket that names no owner gets no owner field | test: engine/tests/test_g11_feed_intake.py::Owner::test_owner_absent_when_the_ticket_names_none
9. only GET ops are called and a cut page is NOT CHECKED | test: engine/tests/test_g11_feed_intake.py::Reads::test_only_get_ops_and_a_cut_page_is_not_checked
10. no sqlite and no fallback store when the bucket is unreachable | test: engine/tests/test_g11_feed_intake.py::OneLedger::test_no_sqlite_and_no_fallback
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
