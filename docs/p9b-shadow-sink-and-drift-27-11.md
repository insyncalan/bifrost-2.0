# P9b: shadow sink and hourly drift check, what exists and what is missing (27-11)

Read: implementation-plan.md P9b (lines 115-120), p9b-plan-drift-check-and-keeper-switch.md sections 2-3, p9b-hourly-install.md, engine/bifrost/hourly.py, drift.py, drift_job.py and their tests. Nothing here was run against a real box, board or GitHub: every statement about live behaviour is NOT CHECKED. Row 1 refreshed: read 28-11 on origin/main 28c5a246 (shadow_sink.py, hourly.py:338-354, tests/test_p9b_shadow_sink).

## Row 1: shadow sink (collector events go to a shadow store, not the live ledger)
Exists on main:
- shadow_sink.py:8-29 `Sink`: append-only, sorted-key JSON lines, one `{"kind": "RUN", "now", "exit"}` record per finished run (hourly.py:354); a torn last line stays on its own line and the next run parses (shadow_sink.py:14-18). Pinned by tests/test_p9b_shadow_sink test_1, test_2, test_3, test_5.
- hourly.py:307-360 `main`: `--ledger` is a separate shadow ledger db (`dume.Gateway`), `--shadow` a JSON-lines file opened append, every order and alert goes there (`emit`, hourly.py:338-340); the board is never written (hourly.py:1-3, test_p9b_hourly test_1).
- drift_job.py:95-98: missing GitHub facts go to the shadow ledger's inbox via `gw.take_in`.
- hourly.py:355-359: ETag state saved atomically (tmp + os.replace).
- p9b-hourly-install.md step 2b (seed) and step 4 (cron with flock).
Missing:
- The shadow file and drift log are unbounded appends: no size cap (shadow_sink.py:4 LIMIT; drift_job.py:46).
- Nothing replays the shadow inbox into engine state, so "the state the new engine computes from the shadow events" (plan section 3 step 2) is not produced by any code I read. NOT CHECKED whether the box does it by hand.
- Nothing reads the Keeper ledger hourly except the one-off seed file (install 2b): the Keeper side of the compare is a live read.
Smallest next slice: a size cap for the shadow file (helps the install, no plan row asks for it, so NOT picked); the plan-relevant one is the replay of the shadow inbox into per-ticket stages (needs the engine, larger).

## Row 2: hourly drift check (board vs ledger, fix the board, alert on events never taken in)
Exists on main:
- drift.py:67-119 `board_vs_ledger`: ledger decides; BOARD_SET orders with unique keys; "no ledger row" alert (skips cards with no real release).
- drift.py:122-132 `missing_events`: facts not held are taken in and alerted to the owner; a failed read is NOT CHECKED.
- drift_job.py:67-99 `run_hour` (log, dedupe by key, orders and alerts once), drift_job.py `daily_count`, drift.py:147 `shadow_verdict` (7 clean days plus drills), tools/clean_days_check.py uses daily_count.
- drift.py:135 `shadow_compare` (engine stage vs Keeper stage, reason or unexplained).
Missing:
- `shadow_compare` was called by nothing but its own test: no hourly compare line reached the drift log, so the 7-day count (unexplained diffs) could not include engine-vs-Keeper differences.
- Real transport for the shadow stage maps (the two inputs), reasons table (`known`): run_hour sets explained False always (drift_job.py header).
- The orders in the shadow file are never applied to a board in shadow (by design); the live board write is P9b live, needs a token (the owner): NOT CHECKED.
- Ruled 28-11 (option B): for a card missing from the board, Dum-E adds the card; this is not built; run_hour emits no BOARD_SET for it on purpose (a BOARD_SET on a card that does not exist cannot succeed); the add-card duty is a later row.
Smallest pure slice (DONE here): `drift_job.compare_hour(shadow, keeper, log_path, now, known)`: one drift-log line per difference with an hourly unique key, a NOT CHECKED line when either map is None, counted by `daily_count` as diffs/unexplained. Chosen because the plan's Done line counts "unexplained diffs (drift log)" and this was the only plan-asked piece that is pure data in/out. Wired into `hourly.main` (hourly.py:346-348, note SHADOW_NOTE at hourly.py:29): the Keeper map is read from `--keeper-rows` (hourly.py:343), the shadow map is the seeded ledger rows via `drift_job.ledger_rows` (hourly.py:346), not a replay of the events; pinned by test_p9b_hourly test_7, test_8, test_9.
Still not done: no replay of the shadow events into per-ticket stages (the shadow file holds only order, alert and RUN lines, no stage), so the shadow map is the seed, not what the engine computes from the events; the replay is the next row.

## Tests
engine/tests/test_p9b_drift_job.py class ShadowCompareHour (4 tests; red on base, then green with the code). Suite p9b_drift_job + p9b_drift + p9b_hourly: 28 OK.
