# Bifrost 2.0 go-live checklist (G11, row 2028)

Which jobs go in the tower crontab, in what order, which switch flips, who owns each switch. The switch is set by the owner named below, never by the builder of the job.

Sources: `engine/bifrost/heartbeat.py` JOBS (36 jobs) plus one tool outside JOBS (`live_gates_run`); the tools' docstrings; the tower crontab read at 13:40 Dubai on 03-12. NOT CHECKED: any install doc beyond its name; the owner column is a first mapping (Jarvis: release, cut, merge, exit, queue, sweep; Wanda: heartbeat, auto_stamp, board, drift, shadow; Parker: pickup) and "owner to confirm" means no owner is named yet. The "now" column marks the jobs installed on the tower; the old shadow lines (bifrost-shadow-v2) are #STOPPED-SQLITE-01-12.

## Update 05-12 (Wanda 12:40, refreshed by Jarvis 17:20 Dubai; NOT CHECKED = not read)

Alan's rulings that change this file:
- 05-12 ~11:15: "I don't want the 3-clean-dry-runs rule slowing my go live, we can do in production if required". This replaces Install order step 2: the owner flips a job once it ticks clean ONCE or has nothing to run dry. Order of jobs (step 4) is unchanged: read-only ticks and `heartbeat_tick`, daily jobs, writers, then `cut_run` and `release_exec` last.
- 05-12 ~11:50: no cut until Alan says (the noon cut was paused).
- 05-12: "Run the logging for days" for 1879 is a post-live event on production data, not a go-live step. `stage_events.mode` is `log` since 12:09.

Tower state at 17:20 Dubai (read by Jarvis; the 12:35 read said 26 bifrost lines):
- Crontab: 25 `bifrost-ticks*` lines (plus the feed and shadow lines Wanda counts, 30 jobs in her count). Most are installed dry on the venv python, state folder `~/wo/state/bifrost-ticks-main` (cron checkout `~/bifrost-ticks-main`, main 83c20a60). Still not installed, no producer file: `release_tick_run` input `cut.json` (only `cut_run --apply`), `drift_daily`, `auto_stamp_tick`, `ledger_recompute_daily`, `event_writers_tick`, `build_progress_tick`, `cut_run`, `release_exec`.
- `ledger-verify-retired.txt`: written 17:01 (I18 and I21 retired). The verifier then runs with 7 FAIL (I2, I3, I4, I10, I13, I15, I22) and 2 not checked (I19, I20): see row 2056.
- Row 2056 keeper_off A to D and observe A to I pasted on clark-plan #2056 (E to I are hand steps, not run by the tool; G and H not met).
- #928 (row 2078) merged 16:56, row 2078 at stage 5. Row 2066 at stage 5 (merge_tick fix #958 live). #959, #960, #961 merged.
- Heartbeat: 22 jobs not checked at 16:50; feed log not re-read.

Close order before go-live (owner Jarvis unless named):
1. Remaining jobs dry, then flip each once clean (read-only, daily, writers, then `cut_run` and `release_exec`).
2. Heartbeat causes and the feed `not_checked` line.
3. Row 2056 G/H: the 7 ledger faults, then one drift run and one `shadow_daily`; the test ticket (step H) comes after the step G verifier faults are closed. Step E (Keeper off) is a hand step: the keeper_off tool has no real adapter for E to I (`docs/keeper-off-run.md` step E to I) and step F (`cutover --apply`) is refused a second time (exit 2, already has events).
4. Row 2066 DoD-8: the 8 evidence files.
5. Row 1908: install record done (bifrost #702 comment); live gates in `feed.json` and the first real open-PR proof missing.
6. Row 1879: AP1/AP2 evidence and Cap's per-AP output in the PR body.
7. Row 2027 V3 last.
8. Flip `cut_run` and `release_exec`. The cut stays paused until Alan says.

Done-checks (Romanoff files read 17:00): 1879, 1908, 2027, 2056 NOT-COMPLETE; 2066 not re-read. Go-live needs all five to read APPROVE.

Switch owners still 'owner to confirm' (15 jobs): `feed_events`, `ledger_recompute_daily`, `rework_tick`, `qa_tick`, `read_tick`, `reentry_tick`, `byeye_tick`, `ready_fix_tick`, `build_results`, `event_writers_tick`, `rework_tick_run`, `rework_notify_run`, `build_progress_tick`, `live_gates_run`, `builder_assign_tick_run`. Jarvis names an owner for each at install.

## Jobs

Every row: the tool, its install doc (`none` if no docs/*-install.md matches the job name), whether the tool has `--print-cron`, the switch that takes it live, the owner of that switch, and dry or live now.

| job | tool | install doc | print-cron | switch | owner | now |
|---|---|---|---|---|---|---|
| `feed_events` | `tools/feed_events.py` | none | no | BIFROST_FEED_INTAKE_LIVE=1 with --kv --apply | owner to confirm | dry / not installed |
| `shadow_daily` | `tools/shadow_daily.py` | none | yes | none found (reads ledger, writes day file) | Wanda | dry / not installed |
| `drift_daily` | `tools/drift_daily.py` | docs/drift-install.md | yes | --apply (see install doc) | Wanda | dry / not installed |
| `ledger_recompute_daily` | `tools/ledger_recompute_daily.py` | none | yes | none (read-only) | owner to confirm | dry / not installed |
| `board_apply` | `tools/board_apply.py` | docs/board-apply-install.md | yes | --apply (see install doc) | Wanda | dry / not installed |
| `merge_tick_run` | `tools/merge_tick_run.py` | docs/merge-tick-install.md | yes | --send typed by a person | Jarvis | LIVE line: minute 7 until Jarvis installs the 5-minute line of row 2314 (2-57/5; the tower crontab is NOT CHECKED) |
| `pickup_tick_run` | `tools/pickup_tick_run.py` | docs/pickup-tick-install.md | yes | --apply (see install doc) | Parker | dry / not installed |
| `pickup_queue_run` | `tools/pickup_queue_run.py` | none | yes | none found | Parker | dry / not installed |
| `exit_tick_run` | `tools/exit_tick_run.py` | docs/exit-tick-install.md | yes | --apply (see install doc) | Jarvis | LIVE line: minute 14 (apply flag not checked) |
| `cut_run` | `tools/cut_run.py` | docs/cut-run-install.md | yes | file STATE/cut.apply (+ cut.version) | Jarvis | dry / not installed |
| `rework_tick` | `tools/rework_tick.py` | docs/rework-tick-install.md | no | --apply (see install doc) | owner to confirm | dry / not installed |
| `heartbeat_tick` | `tools/heartbeat_tick.py` | docs/heartbeat-tick-install.md | yes | kill file (.off); no apply | Wanda | dry / not installed |
| `queue_tick` | `tools/queue_tick.py` | docs/queue-tick-install.md | no | none found | Jarvis | dry / not installed |
| `merge_failed_tick` | `tools/merge_failed_tick.py` | docs/merge-failed-tick-install.md | no | --apply (see install doc) | Jarvis | dry / not installed |
| `merge_failed_run` | `tools/merge_failed_run.py` | none | yes | file merge-failed.apply | Jarvis | LIVE line: every 10 min (apply flag not checked) |
| `release_tick` | `tools/release_tick.py` | docs/release-tick-install.md | no | --apply (see install doc) | Jarvis | dry / not installed |
| `drift_hourly` | `tools/drift_hourly.py` | none | yes | none found | Wanda | dry / not installed |
| `qa_tick` | `tools/qa_tick.py` | docs/qa-tick-install.md | no | --apply (see install doc) | owner to confirm | dry / not installed |
| `read_tick` | `tools/read_tick.py` | none | no | --apply (the flag in the tool docstring; no install doc yet) | owner to confirm | dry / not installed |
| `reentry_tick` | `tools/reentry_tick.py` | none | no | --apply (row 2061; docstring: one compare-and-set write per stopped ticket; dry by default; no install doc yet) | owner to confirm | dry / not installed |
| `byeye_tick` | `tools/byeye_tick.py` | docs/byeye-tick-install.md | no | --run with --runner-cmd and --live-file (row 2061 JOBS key; docstring; dry by default) | owner to confirm | dry / not installed |
| `exit_facts_run` | `tools/exit_facts_run.py` | docs/exit-facts-install.md | no | --apply typed by a person (row 2315: print-cron through heartbeat.print_cron_if_asked, no literal in the source) | owner to confirm | dry / not installed |
| `sweep_comments` | `tools/sweep_comments.py` | none | yes | --write typed by a person | owner to confirm | dry / not installed |
| `backlog_ready_tick` | `tools/backlog_ready_tick.py` | docs/backlog-ready-install.md | yes | --write typed by a person (row 2317: runs feed_events, board_read, ready_fix_tick in order; each hop keeps its own switch; the cron line has flock -n) | owner to confirm | dry / not installed |
| `sweep_tick` | `tools/sweep_tick.py` | docs/sweep-tick-install.md | yes | --apply; kill BIFROST_SWEEP_OFF | Jarvis | dry / not installed |
| `sweep_events` | `tools/sweep_events.py` | none | yes | none found | Jarvis | dry / not installed |
| `board_tick` | `tools/board_tick.py` | docs/board-tick-install.md | yes | none found | Wanda | dry / not installed |
| `ready_fix_tick` | `tools/ready_fix_tick.py` | docs/ready-fix-install.md | no | BIFROST_READY_FIX_LIVE + --apply | owner to confirm | dry / not installed |
| `auto_stamp_tick` | `tools/auto_stamp_tick.py` | docs/auto-stamp-tick-install.md | yes | none found | Wanda | dry / not installed |
| `build_results` | `tools/build_results.py` | docs/build-results-install.md | yes | none found | owner to confirm | dry / not installed |
| `event_writers_tick` | `tools/event_writers_tick.py` | docs/event-writers-tick-install.md | yes | --apply --live-file FILE | owner to confirm | dry / not installed |
| `rework_tick_run` | `tools/rework_tick_run.py` | docs/rework-tick-install.md | yes | file rework-tick.apply | owner to confirm | dry / not installed |
| `release_exec` | `tools/release_exec.py` | docs/release-exec-install.md | yes | file DIR/release-exec.apply; kill: release-exec.off | Jarvis | dry / not installed |
| `board_read` | `tools/board_read.py` | docs/board-read-install.md | yes | none found | Wanda | dry / not installed |
| `rework_notify_run` | `tools/rework_notify_run.py` | docs/rework-notify-install.md | yes | none found | owner to confirm | dry / not installed |
| `build_progress_tick` | `tools/build_progress_tick.py` | docs/build-progress-install.md | no | none: --apply is refused (no writer named) | owner to confirm | dry / not installed |
| `live_gates_run` | `tools/live_gates_run.py` | docs/live-gates-run-install.md | yes | --apply (passed to each writer) | owner to confirm | LIVE line: minutes 5,20,35,50 with --apply |
| `builder_assign_tick_run` | `tools/builder_assign_tick_run.py` | docs/builder-assign-tick-install.md | no | file builder-assign.apply | owner to confirm | dry / not installed |

Row 2033: `tools/feed_events.py --print-cron [--python P] [--checkout C]` prints its one cron line too (through `heartbeat.print_cron_if_asked`; the tool names no such flag, so its cell stays `no`: `tests/test_g11_feed_intake_optin.py` pins that the tool source holds no `--print-cron`). The other four tools of the rows above print theirs the same way.

## Install order

1. Install every job dry first (no `--apply`, no switch file). Use the line from `--print-cron` where the table says yes; where it says no, write the line by hand from the install doc.
2. SUPERSEDED by the Update 05-12 block above (one clean run, or nothing to run dry). Old text: let each job run dry until 3 clean dry runs are shown. `tools/shadow_report.py` covers 22 ticks on current main (rows 2030 and 2066): `queue_tick`, `merge_failed_run`, `release_tick`, `cut_run`, `exit_tick_run`, `rework_tick`, `ready_fix_tick`, `pickup_tick_run`, `sweep_tick`, `board_read`, `build_results`, `sweep_events`, `event_writers_tick`, `release_exec`, `merge_tick_run`, `pickup_queue_run`, `qa_tick`, `read_tick`, `reentry_tick`, `rework_notify_run`, `board_tick`, `drift_hourly`. For these the report prints `ready for the owner switch: yes` only after 3 clean runs in a row (no failed beat, no NOT CHECKED line). The other jobs are not covered by the report: for them a person reads the job's own log and counts 3 clean dry runs by hand, then the owner flips the switch. Not covered: `feed_events`, `shadow_daily`, `drift_daily`, `ledger_recompute_daily`, `board_apply`, `heartbeat_tick`, `merge_failed_tick`, `byeye_tick`, `auto_stamp_tick`, `build_progress_tick`, `rework_tick_run`, `exit_facts_run`, `sweep_comments`, `backlog_ready_tick`.
3. Only then the owner of the switch (table, owner column) flips it: the apply file or flag named in the switch column. One job at a time, the writers of one state file never in the same step.
4. Order of the jobs: read-only ticks and `heartbeat_tick` first, then the daily jobs, then the writers (merge, exit, queue, sweep, release), then `cut_run` and `release_exec` last.
5. Live now (tower crontab, 13:40 Dubai 03-12): merge_failed_run every 10 minutes, exit_tick_run minute 14, merge_tick_run minute 7, live_gates_run minutes 5,20,35,50 with --apply. SUPERSEDED 05-12: 25 `bifrost-ticks*` lines are installed (see the Update 05-12 block above); this line is the 03-12 state.

release_tick: its cron line comes from `tools/release_tick_run.py --print-cron` (row 2032, `docs/release-tick-install.md`); the table row names `tools/release_tick.py`, which has no `--print-cron` itself.

## Crontab block (row 2029)

Box time is UTC. One line per job in `heartbeat.JOBS`; the first two fields are the job's `at` (minute, hour), so the minute is the job's `at` minute. Each line is the schedule and the tool only: the tool's own arguments (state dir, lock, log, `flock`) are in its install doc named in the table above or its `--print-cron`, and every job is installed dry first (no `--apply`). Minutes were chosen against the tower crontab read on 03-12 (quoted in the PR); two jobs whose tools name the same state file as a literal never share a minute (`heartbeat.writes()`, derived from the tools' source and checked by the test); jobs whose tools name no file literal are NOT CHECKED (listed by `heartbeat.unchecked_jobs()`: backlog_ready_tick, auto_stamp_tick, board_apply, build_progress_tick, byeye_tick, drift_daily, drift_hourly, event_writers_tick, heartbeat_tick, ledger_recompute_daily, merge_failed_tick, qa_tick, read_tick, reentry_tick, release_tick, rework_tick), and rework_tick and rework_tick_run are a known shared-minute pair (rework_tick takes --prs prs.json, which rework_tick_run writes as rework-prs.json); jobs that name no common file may share a minute, because 7 jobs run every 5 minutes and there are only 5 minute offsets. The live lines already on the tower (merge_tick_run 7, exit_tick_run 14, merge_failed_run */10) keep their minute.

<!-- crontab-block-start -->
```
* * * * * python3 CHECKOUT/tools/feed_events.py # feed_events
59 23 * * * python3 CHECKOUT/tools/shadow_daily.py # shadow_daily
58 23 * * * python3 CHECKOUT/tools/drift_daily.py # drift_daily
57 23 * * * python3 CHECKOUT/tools/ledger_recompute_daily.py # ledger_recompute_daily
15 0 * * * python3 CHECKOUT/tools/board_apply.py # board_apply
2-57/5 * * * * python3 CHECKOUT/tools/merge_tick_run.py # merge_tick_run
3-58/5 * * * * python3 CHECKOUT/tools/pickup_tick_run.py # pickup_tick_run
4-59/5 * * * * python3 CHECKOUT/tools/pickup_queue_run.py # pickup_queue_run
14 * * * * python3 CHECKOUT/tools/exit_tick_run.py # exit_tick_run
0 8,20 * * * python3 CHECKOUT/tools/cut_run.py # cut_run
1-51/10 * * * * python3 CHECKOUT/tools/rework_tick.py # rework_tick
2-52/10 * * * * python3 CHECKOUT/tools/heartbeat_tick.py # heartbeat_tick
4-54/10 * * * * python3 CHECKOUT/tools/queue_tick.py # queue_tick
3-53/10 * * * * python3 CHECKOUT/tools/merge_failed_tick.py # merge_failed_tick
*/10 * * * * python3 CHECKOUT/tools/merge_failed_run.py # merge_failed_run
20 * * * * python3 CHECKOUT/tools/release_tick.py # release_tick
53 * * * * python3 CHECKOUT/tools/drift_hourly.py # drift_hourly
31 * * * * python3 CHECKOUT/tools/qa_tick.py # qa_tick
33 * * * * python3 CHECKOUT/tools/read_tick.py # read_tick
43 * * * * python3 CHECKOUT/tools/reentry_tick.py # reentry_tick
17 * * * * python3 CHECKOUT/tools/sweep_tick.py # sweep_tick
12 * * * * python3 CHECKOUT/tools/sweep_events.py # sweep_events
11 * * * * python3 CHECKOUT/tools/board_tick.py # board_tick
*/5 * * * * python3 CHECKOUT/tools/ready_fix_tick.py # ready_fix_tick
6-56/10 * * * * python3 CHECKOUT/tools/auto_stamp_tick.py # auto_stamp_tick
2-57/5 * * * * python3 CHECKOUT/tools/build_progress_tick.py # build_progress_tick
1-56/5 * * * * python3 CHECKOUT/tools/build_results.py # build_results
49 * * * * python3 CHECKOUT/tools/event_writers_tick.py # event_writers_tick
1-56/5 * * * * python3 CHECKOUT/tools/rework_tick_run.py # rework_tick_run
25 * * * * python3 CHECKOUT/tools/release_exec.py # release_exec
4-59/5 * * * * python3 CHECKOUT/tools/board_read.py # board_read
8-58/10 * * * * python3 CHECKOUT/tools/rework_notify_run.py # rework_notify_run
40 * * * * python3 CHECKOUT/tools/byeye_tick.py # byeye_tick
9 * * * * python3 CHECKOUT/tools/exit_facts_run.py # exit_facts_run
41 * * * * python3 CHECKOUT/tools/sweep_comments.py # sweep_comments
* * * * * python3 CHECKOUT/tools/backlog_ready_tick.py # backlog_ready_tick
```
<!-- crontab-block-end -->
