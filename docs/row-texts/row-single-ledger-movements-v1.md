**Main fix (Bifrost 2.0, Pipeline, release none): replace the feed's own movements.jsonl (plus prev.json and snapshots) with an ENGINE EVENT LOG, so the NATS KV bucket ITEMS stays the one ledger and the feed keeps no ticket state (Row ROW?; Alan 30-11, Wanda 12:19 01-12 SINGLE LEDGER). Part A (notifier.db) is a Jarvis check on the tower and a DROP only if empty.**

## Scope in and out

In: (A) notifier.db on the tower (~/wo/state/notifier.db, written by engine/tower/daily_cut.py:258 through notifier.notify): confirm it holds an outbox only, and drop the empty ticket tables. (B) tower-ref/bifrost_feed.py lines 173, 235-238, 255-272: the feed writes ST/movements.jsonl (append, one line per stage move of a row), OUT/movements.jsonl (copy of the last 3000), ST/prev.json (stage + since per row) and ST/snapshots/*.json (stage per row, last 400). Plan: the moves come from an engine event log (stage events written by the engine path, one per move, with the old and new stage, actor, time, basis), and the feed READS them; the feed keeps no state file. Old lines of movements.jsonl are imported once.
Out: any code in this row text (plan only; the code rows come after the open questions are answered); the web board page code (NOT CHECKED, not on this box); the sqlite ledger.sqlite (event_log, ticket_state, inbox, outbox, rejected, pins: also a second copy of ticket state, its removal is a separate row; bifrost_feed.py lines 321 and 349 still read it); KV stage rules.
Facts (proven from files on this box): (1) the KV row holds NO event log (engine/bifrost/kv_ledger.py:4); the row has an optional `fix_log` list (tower-ref/ledger.py:12) read by stage_hist.build (bifrost_feed.py:253). (2) ledger_guard.write appends ONE text line per write to state/ledger-fixes.log (ledger_guard.py:243-250); KV history is 10 per key (ledger.py:28, ledger_guard.py:11): too short to be an event log. (3) the only structured stage-event store today is ledger.sqlite event_log (engine/migrations/0008_ledger_gateway.sql; written by Dum-E through engine/bifrost/ledger.py submit and engine/bifrost/feed.py); bifrost_feed.py:349-356 already builds a SECOND list of moves (`_mv`, basis "ledger event <kind>") from it, release "2.0" only. (4) stage_hist.py is imported by the feed (line 23) but is NOT in this repo: NOT CHECKED.

## Numbered points

| AP1 | Part A: Jarvis reads notifier.db read-only on the tower and reports each table and its row count; the result is written in the PR or the ticket as a table (no number from memory) | table list + counts | no layout | no layout | tests | NOT-CHECKABLE-HERE-tower-read-only-commands |
| AP2 | Part A: every table of notifier.db except `outbox` (and schema_migrations) holding 0 rows is dropped with the exact statements of the plan; a table with rows is NOT dropped and is reported to Alan | 0 ticket tables left, outbox untouched | no layout | no layout | tests | NOT-CHECKABLE-HERE-tower-read-only-commands |
| AP3 | Part A (code, if Alan wants the cause removed): daily_cut.py:258 opens notifier.db through db.migrate, which applies ALL 8 migrations (events, tickets, rejected, outbox, rulesets, pins, gh_facts, event_log, ticket_state, inbox, watch_state), so the empty ticket tables come back on the next migrate; notifier gets its own one-table schema (outbox + schema_migrations only) | a fresh notifier.db has only outbox | no layout | no layout | tests | engine/tests/test_p0_notifier.py::TheOutboxOnlySchema::test_a_new_notifier_db_has_only_the_outbox |
| AP4 | the engine writes one stage event per stage move of a ticket to the engine event log: {ticket, from, to, ts, actor, role, basis, pr, source_rev (the KV revision of the write)}; one event per KV revision, never two (idempotent on ticket + source_rev) | 1 event per move | no layout | no layout | tests | engine/tests/test_stage_events.py::TheWriter::test_one_move_one_event |
| AP5 | the feed builds the moves list from the engine event log only (read); bifrost_feed.py no longer opens movements.jsonl, prev.json or snapshots/; a feed run with those files deleted gives the same feed.json | feed.json equal | no layout | no layout | tests | engine/tests/test_stage_events.py::TheFeed::test_feed_with_no_state_files_is_the_same |
| AP6 | the OUT movements.jsonl served to the web board keeps its line shape ({t, hm, dt, row, title, release, from, to, basis, pr}) and its last-3000 rule, now built from the event log | same keys, same count | no layout | no layout | tests | engine/tests/test_stage_events.py::TheFeed::test_out_copy_keeps_its_shape |
| AP7 | import once: every line of the tower's ST/movements.jsonl becomes an event of the log with basis "imported movements.jsonl" and the original t, from, to, row; a second import adds 0 | N lines in = N events, 2nd run 0 | no layout | no layout | tests | engine/tests/test_stage_events.py::TheImport::test_import_once_and_never_twice |
| AP8 | dual-write then compare: for at least 7 days the feed writes movements.jsonl AND reads the event log; a compare job lists every move that is in one and not the other (by row, to, minute); cut only at 0 differences for 3 days running | 0 differences | no layout | no layout | tests | engine/tests/test_stage_events.py::TheCompare::test_a_move_in_one_only_is_listed |
| AP9 | a stage event log that cannot be read gives NOT CHECKED on the feed ("stage moves not checked") and an unchanged last good OUT copy; never an empty list | not_checked text | no layout | no layout | tests | engine/tests/test_stage_events.py::TheFeed::test_unreadable_log_is_not_checked_not_empty |
| AP10 | rollback: setting one flag (feed reads movements.jsonl again) restores the old path; ST/movements.jsonl, prev.json and snapshots are NOT deleted until 14 days after the cut | flag works | no layout | no layout | tests | engine/tests/test_stage_events.py::TheCut::test_flag_back_reads_the_old_file |

## Words

None. No user-facing text changes except the NOT CHECKED line of AP9 (feed text, not a board label).

## Source of truth

tower-ref/bifrost_feed.py (lines 23, 173, 235-238, 253, 255-272, 321, 349-356), tower-ref/ledger_guard.py (write, log line, KV history 10), tower-ref/ledger.py (fix_log field, KV bucket ITEMS history=10), engine/bifrost/kv_ledger.py (line 4: no event log in the row), engine/bifrost/notifier.py (outbox only: SELECT/UPDATE on outbox, ledger.outbox_put), engine/bifrost/db.py (migrate applies every migration), engine/migrations/0002 (outbox) and 0008 (event_log, ticket_state, inbox, watch_state), engine/tower/daily_cut.py:25,258, engine/bifrost/feed.py, replay.py, rederive.py, drift.py (all read/write the sqlite ledger, not KV). Readers of movements.jsonl found by grep of /tmp/claude-1000/qa-four (code, docs, rules, tower-ref, tower-patch): ONLY bifrost_feed.py. The web board page that fetches OUT/movements.jsonl is NOT on this box: NOT CHECKED. Wanda's SINGLE-LEDGER-AUDIT-01-12.md: NOT CHECKED (find / found none).

Tower read-only commands for Part A (Jarvis; nothing here was run):
  sqlite3 'file:/home/<user>/wo/state/notifier.db?mode=ro' '.tables'
  sqlite3 'file:/home/<user>/wo/state/notifier.db?mode=ro' 'select count(*) from outbox;'
  and the same for each table listed: events, tickets, rejected, rulesets, pins, gh_facts, event_log, ticket_state, inbox, watch_state, schema_migrations (use 'select name from sqlite_master where type="table";' for the real list).
  (The path is ~/wo/state/notifier.db by daily_cut.py:25 + 258; the brief says ~/wo/notifier.db: Jarvis checks both with `ls -l ~/wo/notifier.db ~/wo/state/notifier.db`.)
Drop statements, run ONLY for a table whose count is 0 (a table with rows: stop and tell Alan), after `cp notifier.db notifier.db.bak-01-12`; drop order (triggers go with their table):
  DROP TABLE ticket_state; DROP TABLE event_log; DROP TABLE inbox; DROP TABLE watch_state; DROP TABLE tickets; DROP TABLE events; DROP TABLE gh_facts; DROP TABLE pins; DROP TABLE rulesets; DROP TABLE rejected;
Keep: outbox, schema_migrations. Caveat: schema_migrations will still list 0001-0008, so the next db.migrate sees them as applied and will not recreate the tables, but a fresh file would: AP3 fixes that.

ADDED 12:5x (single ledger audit, Wanda 12:2x): movements.jsonl has a SECOND writer: the tower's ledger_stage_log.py (source 'snapshot-diff'; it also writes state/ledger-stage-changes.jsonl, last line 01-12 01:29 Dubai: STOPPED); the live file has 3162 lines. Not in this repo: NOT CHECKED whether it is scheduled (Jarvis confirms). The engine event log replaces BOTH writers; the one-time import (AP4) reads both files; ledger_stage_log.py is retired with the cut. orders.db (pipeline) keeps a stage column: whether stage is read from KV or stored is NOT CHECKED (Jarvis).

## Guarded

GUARDED: no for the plan text (engine and feed files; the tower files tower-ref/* are reference copies; the live feed and notifier.db are tower files, not checked against CODEOWNERS here).

## Open questions

1. Where the engine event log lives (Alan): (a) a NATS JetStream stream (e.g. ENGINE_EVENTS, same server as ITEMS; one subject per ticket; not state, a log), (b) a second KV bucket EVENTS (key ticket.seq), (c) keep sqlite event_log (rejected by the single-ledger rule: ticket_state is a second copy of state). The plan assumes (a) or (b); KV history of ITEMS (10 per key) and fix_log (a list inside the row, grows the row) are too small.
2. Who writes the stage event: the one write path ledger_guard.write (after a successful update, same function, one more publish with the new revision) is the only place that sees every stage change; a failed publish must not fail the write (as the log line today) but must be flagged (the audit in ledger_guard.audit already finds revisions with no log line: reuse it).
3. What DECISION_RECORDED / MERGED events mean on this box: NOT CHECKED (not found by grep in qa-four; the KV row holds no events). Only stage events are planned.
4. stage_hist.py (reads fix_log, makes the row's `hist`) is not on this box: is `hist` also moved to the event log, or kept on fix_log? NOT CHECKED.
5. The path of notifier.db (~/wo/notifier.db in the brief, ~/wo/state/notifier.db in daily_cut.py): Jarvis says which file exists.
6. Whether anything else on the tower (a cron, the web page, a Slack job) reads ST/movements.jsonl or prev.json: grep on the tower (`grep -rn 'movements.jsonl\|prev.json' ~/wo ~/www`): NOT CHECKED here.

## Definition of done

DoD-1 | AP1/AP2: Jarvis table of notifier.db and the DROP result, 0 ticket tables left | NOT CHECKABLE HERE (tower)
DoD-2 | AP3: a new notifier.db has only outbox | engine/tests/test_p0_notifier.py::TheOutboxOnlySchema::test_a_new_notifier_db_has_only_the_outbox
DoD-3 | AP4: one move, one event | engine/tests/test_stage_events.py::TheWriter::test_one_move_one_event
DoD-4 | AP5: feed with no state files is the same | engine/tests/test_stage_events.py::TheFeed::test_feed_with_no_state_files_is_the_same
DoD-5 | AP6: OUT copy keeps its shape | engine/tests/test_stage_events.py::TheFeed::test_out_copy_keeps_its_shape
DoD-6 | AP7: import once | engine/tests/test_stage_events.py::TheImport::test_import_once_and_never_twice
DoD-7 | AP8: compare lists a one-sided move; 3 days of 0 differences before the cut | engine/tests/test_stage_events.py::TheCompare::test_a_move_in_one_only_is_listed
DoD-8 | AP9: unreadable log is NOT CHECKED | engine/tests/test_stage_events.py::TheFeed::test_unreadable_log_is_not_checked_not_empty
DoD-9 | AP10: flag back restores the old read | engine/tests/test_stage_events.py::TheCut::test_flag_back_reads_the_old_file

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head. Migration order: (1) AP1/AP2 Jarvis check + drop; (2) AP4 write the events (dual-write, feed unchanged); (3) AP7 import once; (4) AP8 feed writes both, compare job runs 7 days; (5) cut: feed reads the log, stops writing movements.jsonl, prev.json, snapshots (AP5, AP6); (6) 14 days later delete the old state files. Risks: history loss (movements.jsonl lines not imported: AP7 first, old file kept 14 days); a move written twice or missed (AP4 idempotent key, AP8 compare); the web board needs the OUT shape unchanged (AP6; page code NOT CHECKED); the first feed run with no prev.json used to be a "baseline" that records no moves (bifrost_feed.py:173,238): with the log there is no baseline, so a first run must not invent "first seen" moves; log store down means NOT CHECKED (AP9). Rollback: AP10 flag.

## Five items

Size: M
Split: three pieces (1: Part A tower check + drop + AP3; 2: stage event writer + import + dual-write; 3: compare, cut, cleanup)
Risk: medium (the board's movement list; history import)
Test cases:
1. a new notifier.db has only outbox | test: engine/tests/test_p0_notifier.py::TheOutboxOnlySchema::test_a_new_notifier_db_has_only_the_outbox
2. one move, one event | test: engine/tests/test_stage_events.py::TheWriter::test_one_move_one_event
3. feed with no state files is the same | test: engine/tests/test_stage_events.py::TheFeed::test_feed_with_no_state_files_is_the_same
4. import once and never twice | test: engine/tests/test_stage_events.py::TheImport::test_import_once_and_never_twice
5. a move in one list only is listed | test: engine/tests/test_stage_events.py::TheCompare::test_a_move_in_one_only_is_listed
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
