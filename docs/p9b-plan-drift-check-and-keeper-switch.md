# P9b plan (draft): drift check, shadow beside Keeper, Keeper off

Draft 26-11 night, for Cap's read. Builder Wanda, reader Cap. Needs P9a (collector core, this repo), P1 (store) and P10 (board views). Plan source: docs/implementation-plan.md P9b; design: "The ledger" and "Dum-E" sections. Alan 26-11 23:44: "build and fix switch from keeper asap".
Source read for the Keeper duties: the tower keeper.py copy at comms/wanda-scratch-26-11/keeper.py (526 lines; read 26-11) and engine/tower/dume_keeper_poll.py. NOT CHECKED: the live tower keeper_reads.py, keeper_snap.py, keeper_router.py (not in this repo; only named by keeper.py).

## 1. What Keeper does today, and what covers it

| # | Keeper duty (keeper.py) | Bifrost 2.0 owner | Note |
|---|---|---|---|
| 1 | Poll the Events API per repo (clark, clark-plan) with ETag; 304 is free; dedupe by seen-id set and created_at window | P9a `EtagPoller` + `Collector` (id = source + source id) | done in P9a core; wiring of the real transport waits on P1 gateway |
| 2 | Read affected PRs in full (pulls/N, check runs by name, statuses, review decision); re-poll open PRs whose checks are pending; mergeable_state read again while "unknown" | P9a collector (check_run events, newest run per head wins) + hourly catch-up | review decision and mergeable_state are NOT in P9a; design says Mergify decides the merge. Decide: drop, or add as facts |
| 3 | Heal merged/closed PRs of unfinished rows (merge sha, final checks, cap 10 per run) | P9a MERGED event + catch-up | replaced by event keyed on merge sha |
| 4 | Backfill merged PR for stage 7+ rows with no PR in gh_state (search "Row N") | P9b drift check: "GitHub holds an event the ledger never took in" | alert, then take in as a new event |
| 5 | Issue list: new plan issue with no ledger row gets a stage 0 row; refresh ISSUEBODY copy via Dum-E issue.get | NOT in the P9a/P9b scope text. Owner needed (P4 ready check or P3 sweep). Decide before the switch | gap |
| 6 | Project #3 read (GraphQL first, REST failover): Status, Release, Holds per issue | P9b drift check reads the board | the same read path, via Dum-E transport |
| 7 | rescue_merged: closed issue + merged PR, stage 1-6 -> 7 | Engine MERGED event (design: MERGED from any of 1-4 outside pipeline) | rule lives in the engine, not in Dum-E |
| 8 | mirror_merged_prs: row pr field = merged PR | Engine event carries `pr`; board mirror | |
| 9 | stage8_pass and tags: rows get their tag from `_keeper_rel` (tags + releases) | P9a TAG_CREATED; release check in P8 | RELEASE_PUBLISHED (release published event) is NOT in P9a: add in P8 or a P9a follow-up |
| 10 | reads_stages: stages 4-6 from READ lines in clark-plan comments (switch file KEEPER-READS-ON) | Dropped by design (QA, Ready to Merge are engine states) | confirm Keeper READS-ON is off at switch time |
| 11 | keeper_snap snapshots for board_poller, daily_cut, board_cleanup (not written after a call error) | P10 board and panel views; daily_cut is the cut script (P8) | consumers must be moved before Keeper off, or they read stale data |
| 12 | One Dum-E audit line per cycle (requester keeper, gh_calls); rate-limit buckets log | Dum-E audit (P1) and dume_watch | |
| 13 | State file `state/keeper-state.json` (etags, pending lists), locks `keeper.lock`, `keeper-inside.lock`, switch `dume-keeper-inside.json` | P9a `state()` / `load_state()` handed to the store | no file locks: one writer |
| 14 | Never touches team-owned fields (stage, release, hold, owner...) | By design: ledger decides, GitHub follows | |

Duties 5, 9 (release event) and 11 are the open gaps. Everything else is covered by P9a once P1 is in.

## 2. Drift check (the new hourly job)
- Board vs ledger: read project #3 Status and Release per ticket (one GraphQL read, REST failover); compare with the ledger state; on a difference fix the BOARD (ledger decides), write one drift-log line with a unique key (a retry never doubles).
- GitHub vs ledger: list PRs merged, tags, and check runs since the last good read; any fact whose event id (source + source id) is not in the ledger is taken in as a new event (never overwriting) and alerted to Wanda.
- A failed read is "not checked", logged as such, never "no change". After any outage the same audit runs once.
- Output: a drift log (one line per diff: ticket, board value, ledger value, action, explained yes/no) and a daily count.

## 3. Shadow beside Keeper, 7 days
1. Dum-E collector runs read-only: events go to a shadow sink (a file or a shadow table), NOT the live ledger. Keeper keeps writing as today.
2. Each hour the shadow compares: for every row, the state the new engine computes from the shadow events vs the state Keeper left in the live ledger and board. Each difference gets a reason code (Keeper gap, known duty 5/9/11, collector bug, GitHub lag) or stays "unexplained".
3. Pass: 7 consecutive days with 0 unexplained diffs, including one release cut (00:00 or 12:00 Dubai), one force-push, one revert, one hand merge or tag (a drill if none occurs).
4. Any unexplained diff: fix, restart the 7-day count. Wanda reviews the drift log each morning with housekeeping; Cap reads the day-7 log.
5. Rate budget: shadow reads use ETag; one process only (Dum-E). NOT CHECKED: the real call count against GitHub limits while both run (measure on day 1).

## 4. Switch steps (P11 coordinates; Keeper cron removal is Jarvis housekeeping)
1. Break protocol first (Alan 19-11): fresh break note, BREAK-READY, branches and bundles listed, safe point.
2. Final shadow diff = 0 unexplained; gaps 5, 9, 11 closed or consumers moved.
3. Freeze: stop Keeper cron (`keeper.py once`), keep the files; set switch `dume-keeper-inside.json` to false so nothing polls twice.
4. Run the post-outage audit once (ledger vs GitHub), then promote the shadow sink to the live store (P1 gateway).
5. Start the Dum-E collector live; verify one full cycle: events in, board mirrored, drift log empty.
6. Watch 24 hours at hourly drift checks; rollback = stop Dum-E collector, re-enable Keeper cron (files kept), replay events since the freeze.
7. After 7 clean days live: Jarvis removes the Keeper cron entries and the keeper*.py files (design: Keeper is removed), one line to Alan.
Needs Alan only if a hook-file, token or secret change is involved (none planned); none of the steps above spends money or edits a deny rule.
