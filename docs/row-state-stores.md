# Row state stores (row 1930, V7)

NATS KV ITEMS is the only ledger. Every other store of row state (stage, sub_state, owner, open/closed, PR, release, hold of a ticket) is listed here, and is a read-only view rebuilt from the KV or GitHub, or is retired or converted. A message queue, a heartbeat or a history row is not row state.
Check it: `python3 tools/row_state_stores.py` (read-only; exit 0 clean, 1 REFUSED, 2 NOT CHECKED). A cell never stays empty: a fact not read says NOT CHECKED. Files that exist only on the tower are marked NOT CHECKED: tower file.
This inventory is the draft text of row 1930; the filed ticket may differ in small review edits (NOT CHECKED).

## Stores

| store | kind | state held | writer | reader | rebuild source | verdict | owner | trigger | reason | file:line |
|---|---|---|---|---|---|---|---|---|---|---|
| dead copies: p10run/shadow-copy.db, import-1.3.db x3, ledger-copy-24-11.json, ledger-audit-gh/s3-25-11-*.json, backup-live-21-11 ledger.json, comms/tools/board-state.json | dead copy | stage, owner | nobody (frozen copies) | NOT CHECKED: tower and Mac files | none | retire | tower follow-up | archive them, row 1930 follow-up | an old ledger copy is a second source of row state | NOT CHECKED: tower file |
| state/ledger-stage-changes.jsonl | derived | stage | ledger_stage_log.py (NOT CHECKED: tower file) | NOT CHECKED | KV ITEMS | retire | tower follow-up | confirm the writer is not scheduled, row 1930 follow-up | derived log, stopped 01-12 01:29 | NOT CHECKED: tower file |
| state/notifier.db ticket tables | primary | stage | none now (tables empty, outbox 1 row) | NOT CHECKED | none | retire | row 1879 | drop the ticket tables, row 1879 part A | primary schema of an old ledger, all empty | engine/bifrost/notifier.py:34 |
| pipeline/orders.db | NOT CHECKED | stage, state, row | NOT CHECKED | NOT CHECKED | NOT CHECKED | NOT CHECKED | tower follow-up | NOT CHECKED | 51 orders with a stage column, source of the stage NOT CHECKED (Q5) | NOT CHECKED: tower file |
| state/bifrost/movements.jsonl and prev.json | derived | stage (history) | bifrost_feed.py, ledger_stage_log.py (NOT CHECKED: tower file) | NOT CHECKED | KV history, 10 revisions | retire | row 1879 | replace by the engine event log, row 1879 | derived history cache, the KV keeps only 10 revisions | tower-patch/fixtures/bifrost_feed.live-01-12.py:258 |
| release.json, gate_results.json, views_check.json, pr_open.json, pr_merged.json, prs.json | derived | release, PR, gates | tower jobs (NOT CHECKED: tower file) | NOT CHECKED | KV or GitHub, every 3-15 min | keep read-only | tower follow-up | none | rebuilt only, read-only views | NOT CHECKED: tower file |
| rows.json (state and www/live) | derived | stage, open/closed, PR, release | rows_truth.py:14,43 (NOT CHECKED: tower file) | feed, gates | KV ITEMS, every 3-15 min | keep read-only | tower follow-up | none | rebuilt only, read-only view | NOT CHECKED: tower file |
| rows_owner.json | NOT CHECKED | owner | rows_truth.py:61 (NOT CHECKED: tower file) | NOT CHECKED | NOT CHECKED: where the owner comes from (Q2) | convert | tower follow-up | NOT CHECKED: needs rows_truth.py:14-61 | second owner store, the KV owner is the truth, default convert, not decided here | NOT CHECKED: tower file |
| ISSUEBODY bucket copy of each issue | read-only copy of GitHub | open/closed, body | Dum-E issue.get refresh; guarded history.* and wrote.* keys | gates_push.py:27 and :42 (NOT CHECKED: tower file) | GitHub, Dum-E issue.get | keep read-only | tower follow-up | none | acceptable as a read-only copy of GitHub (Q1 ruled yes); the tower consumer is NOT CHECKED | tools/feed_events.py:56 |
| ISSUEBODY history.* and wrote.* keys | not row state | none | engine/bifrost/ready_fix_live.py through the guard, mode create | ready_fix_live.py | none | not row state | this repo | none | create-once history of an old body and proof of a write | engine/bifrost/ready_fix_live.py:112 |
| state/board-releases.json | derived | release, board status | tower cache job from Dum-E project.items.list (NOT CHECKED: tower file) | bifrost_feed.py | Dum-E project.items.list | keep read-only | tower follow-up | none | read-only view, the board Release stays a secondary column (Q3 ruled keep) | tower-patch/fixtures/bifrost_feed.live-01-12.py:280 |
| keeper-state.json fallback of the board cache | derived | release, board status | keeper.py (NOT CHECKED: tower file) | bifrost_feed.py only if board-releases.json is missing | GitHub project board | retire | cutover row 1825 | Keeper-off cutover, row 1825 | the Keeper goes away | tower-patch/fixtures/bifrost_feed.live-01-12.py:283 |
| KV keys _keeper_reads, _keeper_prs, _keeper_meta and the keeper.py state file | primary | PR, reads | keeper.py (NOT CHECKED: tower file) | NOT CHECKED | none | retire | cutover row 1825 | Keeper-off cutover, row 1825 | Keeper state outside the ITEMS rows | tools/keeper_off_env.py:44 |
| ledger path of backfill_gates.py (--db) | primary | stage | none: --db is refused, --kv only | NOT CHECKED | KV ITEMS | retire | this repo | remove the --db flag in a later builder PR | the old sqlite path of the ledger | tools/backfill_gates.py:200 |
| tick state files (release_tick done and moved, feed_events refresh_pending, and the files the scanner lists) | process state, keyed by ticket | done, tried or pending sets | the tick tools (scanner lists them) | the same tools | none | NOT CHECKED | row 1930 reader (Q6) | a reader reads one file | whether any holds a stage or an owner is NOT CHECKED | tools/release_tick.py:788 |
| DIR/release-exec-log.jsonl | not row state | none | tools/release_exec.py (one json line per step it ran) | nobody reads it as state | none | not row state | row NEW-N10a | none | a step log, 0 row state held | tools/release_exec.py |
| DIR/release-exec.json | not row state | none | tools/release_exec.py --apply (the tag and draft it wrote, by tag) | the tool's own next run, so it writes a step once | none | not row state | row NEW-N10b | none | write bookkeeping of the tool, 0 row state held | tools/release_exec.py |
| state/notifier.db outbox table | not row state | none | engine/tower/daily_cut.py | notifier | none | not row state | this repo | none | a message queue | engine/tower/daily_cut.py:258 |

## Follow-ups

| follow-up | owner | status | file:line |
|---|---|---|---|
| gates_push.py:27 returns NOT_CHECKED when the stored state is not open, so it reads a copy: either read GitHub through Dum-E issue.get for the state, or keep the copy and add its fetched_at age to the line | tower follow-up | NOT CHECKED | NOT CHECKED: tower file |
