# P9b: shadow inbox replay into stages, design note (27-11)
file:line cites measured on main 80abb8ac


Status: DESIGN ONLY. Nothing is wired, no test skeleton (see "Why no skeleton"). Nothing here was run against a real box, board or GitHub: live behaviour is NOT CHECKED.
Read: docs/p9b-plan-drift-check-and-keeper-switch.md (section 3 step 2), docs/p9b-shadow-sink-and-drift-27-11.md (Row 1 "Missing"), engine/bifrost/dume.py, drift_job.py, hourly.py, seed.py, engine_gate.py, github_lines.py.

## Facts
- hourly.py:321 opens the shadow ledger with `dume.Gateway(a.ledger, now=..., alert=emit)`: no `decide`, so the default stand-in `dume.fold` (dume.py:137) is the decider. `drift_job.run_hour` (hourly.py:323) never calls `replay`.
- drift_job.py:95-96: a GitHub fact the ledger lacks goes in via `gw.take_in(env)` -> inbox row, status pending (dume.py:360, `_queue` dume.py:214). It stays pending forever in the shadow run: nothing calls `Gateway.replay` (dume.py:374). Only tick.py:6 names replay (the live tick, not the hourly shadow).
- `drift_job.held_ids` (drift_job.py:28) counts event_log plus inbox, so a fact queued once is not queued again: the inbox grows, the event_log does not.
- `drift_job.ledger_rows` (drift_job.py:19) reads `ticket_state`: with no replay that is the SEEDED stage only (seed.py writes one `oldledger` event per old-ledger row, via Gateway.append, seed.py:163). So board-vs-ledger compares the board with the seed, not with an engine result.
- `Gateway.replay` (dume.py:374-423): takes inbox first, then outbox; each item in one transaction with its mark; writes `event_log` + `ticket_state` (`_write`, dume.py:303); sets inbox status done/rejected; a conflict (seq not next) is listed in `rejected`; a fact dated ahead waits; after each accepted event it appends to the backup file `<ledger>.backup.jsonl` (`_backup_safely`, dume.py:482, file at dume.py:262). With a writer other than Dum-E it touches nothing (dume.py:381).
- Replay also drains the OUTBOX (engine orders). In the shadow run the outbox should be empty or must not be applied.
- `dume.fold` sets a stage only if the envelope names one; `github_lines.py:14` says no envelope made there names a stage. So with fold, replaying GitHub facts changes NO stage (it records events, MERGE_FAILED and PR_REVERTED "move nothing"). A real "state the engine computes" needs `engine_gate.decide` (engine_gate.py header: moves per rules/transitions.json; a record event leaves the stage; needs Node, pinned version; unavailable -> `Unavailable`, items stay pending).
- drift.py:133 `shadow_compare(shadow, keeper, known)` and drift_job.py `compare_hour` (pure, data in/out, tested) exist; nothing supplies their two maps. Plan: shadow map = stage per ticket computed from the shadow events.

## What replay would write (if run on the live shadow ledger)
event_log rows, ticket_state rows (stage, since, sub_state), inbox marks, rejected rows, backup file lines. Each is permanent (the backup chain is append-only).

## Risks to the shadow ledger
1. The seed is the Keeper baseline. Replaying onto it overwrites `ticket_state` with engine results; the next seed run ("a row whose stage and release are already in the shadow ledger adds nothing", seed.py header) then compares against a moved row and writes a correcting `oldledger` event. Baseline and result get mixed, and the Keeper-vs-engine diff the plan wants is lost.
2. Drift check reads `ledger_rows`: after a live replay the board fixes (BOARD_SET orders, drift.py:110) would follow the engine, not Keeper, in the shadow's own orders. Orders are only logged to the shadow file, but the 7-day count would change meaning.
3. Rejected/conflict items: a fact that conflicts or is refused is listed once in `rejected` and its inbox row is marked rejected; it is not retried. Under `fold` vs `engine_gate` the same fact is accepted or refused differently: switching decider on a live shadow ledger rewrites history inconsistently.
4. Backup file: replay appends, so a wrong run cannot be undone by deleting rows; only by restore from an older backup.
5. Outbox drain: replay would send queued engine orders; in shadow nothing should be sent.
6. Time: "dated ahead" facts wait; the seeded `ts` is the old row's own time (older than facts), so `since` can go backwards (seed.py LIMITS).
7. Two writers: hourly cron holds flock (install step 4), but a manual replay run beside it is not covered here: NOT CHECKED.

## Recommended minimal design (never the live shadow ledger)
Per hourly run, after `run_hour` has queued facts:
1. Copy the shadow ledger to a scratch file (sqlite backup API, `Connection.backup`, or a copy made while no writer runs; the cron flock covers it). Scratch name per hour; delete after the compare. Pass `backup=False` so no backup file is written for the copy.
2. Open `Gateway(copy, decide=engine_gate.decide, backup=False, catch_up=False, now=...)`, call `replay()`. Outbox on the copy is cleared first (`DELETE FROM outbox`) so no order is applied.
3. `computed = drift_job.ledger_rows(copy_gw)` -> `{ticket: stage}`; `keeper = ` the seeded stages from the LIVE shadow ledger (`ledger_rows(live_gw)`, which holds the Keeper baseline untouched).
4. `drift_job.compare_hour(computed, keeper, log_path, now, known)`; a failure at any step passes `None` (NOT CHECKED line, never a clean hour). Unavailable engine -> `None`, not "no diff".
5. Put the replay result counts (`applied`, `rejected`, `conflict`, `waiting`) in the shadow run record (one line per run, shadow_sink) so a day with all-rejected is visible.
The live shadow ledger stays: seed baseline + inbox queue. The copy is rebuilt each hour from it, so a fix to the decider shows up next hour with no history to repair. Cost: one file copy per hour (size NOT CHECKED against the real db).
Limit of this design: the copy has the inbox facts queued since the start of the shadow, replayed from the seed each hour, so cost grows with inbox size; if too slow, mark inbox rows older than the last clean day done IN THE COPY only (never the live one).

## Tests it needs (failing first, when built)
- replay on a copy leaves the live ledger file byte-identical (event_log, ticket_state, inbox, backup) while the copy's ticket_state moved (a mutation: pass the live path instead of the copy must turn this red).
- a queued MERGED/READY fact moves the copy's stage under `engine_gate.decide` and the compare logs one diff against the seeded stage; with `fold` it logs none (shows why the decider matters).
- outbox rows are not sent by the copy replay.
- engine Unavailable -> compare logs the NOT CHECKED line, no diff lines, counted as not_checked by `daily_count`.
- a retry of the same hour logs nothing twice (keys, already true for `compare_hour`).
- a second hour with no new inbox facts gives the same computed map (replay from a fresh copy is deterministic).

## Why no test skeleton
The design is not unambiguous: the decider for the copy (see open question 1) decides whether the first test can be red for the right reason, and `shadow_compare` has no defined "known reasons" source. A skeleton now would pin a guess.

## Open questions for the owner (recommendation first)
1. Decider for the replay copy: `engine_gate.decide` or `dume.fold`? Recommend `engine_gate.decide` (only it computes a stage from GitHub facts; fold changes nothing, github_lines.py:14). Needs Node on the hourly box: is it there (NOT CHECKED)?
2. Where does the Keeper side of the compare come from: the seeded stages in the live shadow ledger (recommended, no new read), or a live Keeper read each hour (plan section 3)? The seed is only as fresh as the last seed run (install step 2b): who reseeds, and how often?
3. May the hourly run write a scratch copy next to the ledger (disk, permissions)? Recommend a directory under the shadow dir, deleted after each run.
4. `known` reasons table (duty 5, 9, 11, collector bug, GitHub lag): who owns it? Until it exists every diff counts unexplained (drift_job.py header).
5. Inbox growth: is "replay everything from the seed each hour" acceptable, or is a cut-off wanted?
6. Should this be wired behind a flag in `hourly.main` (recommend `--replay-compare`, default off) so the install can enable it after one dry hour?
