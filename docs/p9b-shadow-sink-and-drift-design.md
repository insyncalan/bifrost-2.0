# P9b: shadow sink and hourly drift check, design note (28-11)

Checked on origin/main 77ceb79 (after fetch). Supersedes the 27-11 note docs/p9b-shadow-sink-and-drift-27-11.md, which still lists as missing what main now has. Nothing here ran against a real box, board or GitHub: every statement about live behaviour is NOT CHECKED.
Branches on the remote that are not merged into main (checked 28-11 with git merge-base against 77ceb79): team-cap-a1-alias-27-11 (10 commits ahead), team-cap-a1-feed-28-11 (2) and team-cap-a1-follow-28-11 (1). What they hold is NOT CHECKED here; this note claims nothing about them.

## Row "shadow sink": covered
- engine/bifrost/shadow_sink.py:8-29 `Sink`: append-only JSON lines (sorted keys), torn last line closed with a newline (:13-19), `run_record` one `{kind RUN, now, exit}` line per finished run (:28-29).
- hourly.py:337-338 opens the sink; every order and alert goes to `emit` (hourly.py:338-339); `sh.run_record` at hourly.py:353; own ledger file via `dume.Gateway` (hourly.py:339), never the live ledger; board never written.
- drift_job.py:95-96 missing GitHub facts go to the shadow inbox (`gw.take_in`); feed.py:53 `run` replays the Keeper rows into the shadow ledger (take_in + replay), so the shadow stage is an engine result, not a copy.
- Tests: engine/tests/test_p9b_shadow_sink.py (5), test_p9b_hourly.py, test_p9b_feed.py. Run 28-11 on this branch (cd engine; python3 -B -m unittest tests.test_p9b_shadow_sink tests.test_p9b_drift_job tests.test_p9b_drift tests.test_p9b_hourly tests.test_p9b_feed): Ran 96 tests, OK.
Missing: nothing the plan row asks for. Result: no new sink tests written (no red to show).

## Row "hourly drift check (board vs ledger, fix the board; alert on events never taken in)": covered in code, live part open
- drift.py:67 `board_vs_ledger`: ledger decides, BOARD_SET fix orders with unique keys, "no ledger row" alert (drift.py:115-116).
- drift.py:120 `missing_events`: facts not held are taken in and alerted; a failed read is NOT CHECKED.
- drift_job.py:67 `run_hour` (log, dedupe by key, orders and alerts once), :102 `compare_hour` (shadow vs Keeper lines), :115 `daily_count`; drift.py:145 `shadow_verdict` (7 clean days).
- hourly.py:53 `Transport` (board GraphQL :64, REST failover :80, issue states :100, facts :240); hourly.py:258 `read_keeper_rows` (older than 2 hours = NOT CHECKED); hourly.py:298 `keeper_known` (explained gaps).
- Tests: test_p9b_drift.py, test_p9b_drift_job.py, test_p9b_hourly.py.
Missing in code: none for the plan row. Missing live: the board is fixed only in the shadow file (orders are listed, nothing applies them); the 7 days of shadow with 0 unexplained diffs; Keeper cron removal.

## LIMITS
- Shadow file and drift log have no size cap. The shadow_sink.py header (line 4) still says the design note names a cap; no plan row or note found asks for one, and the header is not changed in this docs-only note. No plan row asks for one; not built.
- Run record is written only for a run that finished (exit 0); a run that stopped on an error leaves none.
- Shadow stage compare still shows unexplained diffs for Keeper rows the shadow never held (real-release gaps by design, hourly.py:298-302).
- Prerelease gives RELEASE_PUBLISHED with prerelease True; closed, reopened, transferred and label-only issue changes are not collected (plan P9b status line).
- Board GraphQL query not run against project #3; REST failover reads one page (a full page is NOT CHECKED); Events read covers 300 per repo.
- `--keeper-rows` file is refreshed hourly by the owner of the old ledger; not built here.

## Needs the owner's token (install, not done)
- `BIFROST_GH_TOKEN`: fine-grained read (Contents, Pull requests, Issues, Actions) for clark and clark-plan.
- `BIFROST_PROJECT_TOKEN`: classic (repo, project) for the project #3 board read only; without it the board read and drift check are NOT CHECKED.
- Both placed in ~/.config/bifrost/env (chmod 600) before the cron in docs/p9b-hourly-install.md step 4. Token creation is the owner's alone.
