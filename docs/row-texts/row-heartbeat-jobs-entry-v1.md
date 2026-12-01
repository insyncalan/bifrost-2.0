**Feature (Bifrost 2.0, Pipeline, release none, G11, follow-up of Row 1916): add `heartbeat_tick` to the JOBS table of engine/bifrost/heartbeat.py so the pipeline panel shows the tick's own beat and a tick that stops beating becomes visible.**

## Scope in and out

In: engine/bifrost/heartbeat.py (ONE new JOBS entry), engine/tests/test_g11_heartbeat_jobs.py (new tests, and the edit of the existing pins named below).
Facts (read on main f047d56, 01-12-2026, and on PR #713 head 0d04aad5; the PR is in flight, so this row starts after #713 is merged): JOBS holds 8 entries after piece 1 #706 (heartbeat.py:12-21): feed_events, shadow_daily, drift_daily, ledger_recompute_daily, board_apply, merge_tick_run, cut_run, rework_tick. Every cron-tick entry has the same shape `dict(interval=N, at=None, tz="UTC", schedule="<text>")`; the tick entries are feed_events 60 "every minute" (:13), merge_tick_run 3600 "hourly at minute 7" (:18), cut_run 43200 "08:00 and 20:00 UTC" (:19), rework_tick 600 "every 10 minutes" (:20). The limit of a job is not a field: `LATE_AFTER = 2` of the job's own interval (heartbeat.py:10, Q1 ruling; used in heartbeat_notify.py:23), so a job is missed when its newest beat is older than 2 x interval. The tool tools/heartbeat_tick.py (PR #713) ends with `sys.exit(heartbeat.run("heartbeat_tick", main, os.environ.get("BIFROST_HEARTBEATS")))` (heartbeat_tick.py:105), so it writes a beat for job `heartbeat_tick` after each run when BIFROST_HEARTBEATS is set, but heartbeat.py has no `heartbeat_tick` entry (grep on #713 head: 0 hits). Its cron line is `*/10 * * * *` (heartbeat_tick.py:34, `--print-cron`), so the entry is interval 600, schedule "every 10 minutes", the same as rework_tick (:20); limit 2 x 600 = 1200 s by the LATE_AFTER rule, the same rule as every other entry. The pipeline panel reads the table: `jobs = heartbeat.JOBS if jobs is None else jobs` (panel.py:90, in pipeline_rows :87), one row per job {job, last_ran, last_result, scheduled_dubai}; a job with no beat shows "not checked". tools/heartbeat_check.py also reads the table (heartbeat_check.py:29-30).
What the tool does with its OWN beat once the entry exists (read in the code, NOT run): `missed()` (heartbeat_notify.py:10-26) lists a job only when it HAS a beat older than 1200 s, so the first run, with no beat yet, is not missed; the tool's `not_checked` lists `NOT CHECKED: heartbeat_tick: no beat ever` for it on the first run (exit 2, as for any job with no beat); the beat is written after the run, so the next run finds it and the line is gone. If the cron stops for more than 1200 s and then runs again, the run reads its OWN previous beat as older than 1200 s and reports `missed: heartbeat_tick ...` (one note per Dubai day through the notifier). If the cron never runs again nobody is left to send a note: only the panel shows the stale `last_ran` (the panel shows the time, it has no late flag: NOT CHECKED whether another panel part colours it).
Out: any change to tools/heartbeat_tick.py, heartbeat_notify.py, panel.py or heartbeat_check.py; any change to the other 8 entries; a second watcher for the tick (who watches the watcher: Open question 1); the crontab of the tower (Jarvis).
Test pins that this change moves (both read on main): `self.assertEqual(len(heartbeat.JOBS), 8)` (engine/tests/test_g11_heartbeat_jobs.py:23, in Jobs::test_scheduled_ticks_are_in_the_table_unscheduled_are_listed) must become 9; and `self.assertEqual(len(names), 10)` (test_g11_heartbeat_jobs.py:32, in Jobs::test_every_watched_tool_is_wrapped_in_heartbeat_run), where `names` is JOBS minus the 4 daily jobs plus UNSCHEDULED, becomes 11 with the new entry. (On the #713 head the same lines sit at :29 and :38.) These are EDITS of existing test lines: the builder needs Wanda's edit permission with a WO id before the edit (standing rule); with no WO id the builder stops and does not edit. The second test also asserts the string `from bifrost import heartbeat` in the tail after `if __name__ == "__main__":`; heartbeat_tick.py imports it at the top (:19), not in the tail, so that assert would fail for the new name: NOT CHECKED by a run, see Open question 2.

## Numbered points

| AP1 | JOBS gets ONE entry `"heartbeat_tick": dict(interval=600, at=None, tz="UTC", schedule="every 10 minutes")`, the same four keys as the other tick entries; the 8 old entries are unchanged | 9 entries, interval 600 | no layout | no layout | tests | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_heartbeat_tick_entry_is_600_s_every_10_minutes_and_the_table_has_nine |
| AP2 | the limit is the existing rule, no new field: a heartbeat_tick beat 1200 s old (2 x 600) is NOT missed, 1201 s old is missed (`missed` with the default JOBS) | limit 1200 s | no layout | no layout | tests | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_heartbeat_tick_is_missed_after_1200_s_not_at_1200_s |
| AP3 | the pipeline panel shows the tick's own beat: `panel.pipeline_rows(path)` with the default table has a row for `heartbeat_tick` with last_ran (Dubai time of its newest beat) and last_result, and "not checked" for both when it has no beat | 1 new panel row | no layout | no layout | tests | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_panel_row_shows_the_tick_beat_or_not_checked |
| AP4 | the tick missing its own beat is visible: a run of the tool (`heartbeat_tick.main`, dry, injected clock) over a file whose newest heartbeat_tick beat is 1300 s old prints `missed: heartbeat_tick last ts ... limit 1200 s`, exit 1 | 1 missed line, limit 1200 s | no layout | no layout | tests | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_tool_reports_its_own_old_beat_as_missed |
| AP5 | the first run does not report itself missed: a beat file with the other jobs fresh and NO heartbeat_tick beat gives `missed` = 0 for heartbeat_tick, `NOT CHECKED: heartbeat_tick: no beat ever` listed once, exit 2, and after one wrapper beat the same call lists 0 lines for it | 0 missed, 1 NOT CHECKED line then 0 | no layout | no layout | tests | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_first_run_without_a_beat_is_not_checked_never_missed |
| AP6 | the two existing pins move with the entry and nothing else of those tests changes: `len(heartbeat.JOBS)` 8 -> 9 (:23) and `len(names)` 10 -> 11 (:32); the edit is made only with Wanda's WO id | 2 lines edited | no layout | no layout | tests | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_scheduled_ticks_are_in_the_table_unscheduled_are_listed ; ::Jobs::test_every_watched_tool_is_wrapped_in_heartbeat_run |

## Words

None new. The lines are the engine text of the tool already on #713: `missed: <job> last ts <ts> age <s> s limit <s> s`, `NOT CHECKED: <job>: no beat ever`.

## Source of truth

engine/bifrost/heartbeat.py:12-21 (JOBS), engine/bifrost/heartbeat.py:10 (LATE_AFTER), engine/bifrost/heartbeat.py:20 (rework_tick, the 600 s entry to copy), engine/bifrost/heartbeat_notify.py:10-26 (missed), engine/bifrost/panel.py:87-90 (pipeline_rows reads JOBS), tools/heartbeat_check.py:29-30 (reads JOBS), tools/heartbeat_tick.py:34 and :105 (PR #713 head 0d04aad5: cron `*/10`, the wrapper line), engine/tests/test_g11_heartbeat_jobs.py:23 and :32 (the pins), the Q1 ruling (late after two intervals).

## Guarded

GUARDED: not checked (no CODEOWNERS read here). The change is one table entry and test lines; no write to the ledger, GitHub or the board; no live send.

## Open questions

1. Who watches the watcher when the cron never runs again? Default: nobody pages (the tick cannot send when it does not run); the panel row shows the stale last_ran, and the old tools/heartbeat_check.py (manual) would list it. Owner: Jarvis; default: accept, no second watcher in this row.
2. The wrapper test asserts `from bifrost import heartbeat` in the tail after `__main__` (test_g11_heartbeat_jobs.py:38 on #713, :38 pattern read on main); heartbeat_tick.py has the import at the top (:19). NOT CHECKED by a run. Owner: Wanda; default: the builder runs the test, and if the assert fails for heartbeat_tick the builder reports it and asks for a ruling (edit the test to accept a top import, or move the import in the tool) instead of choosing.
3. First run exit 2: the tool exits 2 until its own first beat exists, and for ever when BIFROST_HEARTBEATS is not set in the cron line (no beat is written). Owner: Jarvis; default: accept, the first run is `NOT CHECKED: heartbeat_tick: no beat ever`; whether the tower sets BIFROST_HEARTBEATS is NOT CHECKED here (no tower access).
4. The edit permission for the 2 test lines (:23, :32). Owner: Wanda; default: no edit until Wanda gives a WO id in a message; the builder cites that id in the PR body.
5. Order with #713: this row builds on main after #713 is merged (the tool and its tests are not on main). Owner: Jarvis; default: hold the build until #713 is merged; line numbers of the pins are then :29 and :38.

## Definition of done

DoD-1 | AP1: the entry is in JOBS, the table has 9 entries | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_heartbeat_tick_entry_is_600_s_every_10_minutes_and_the_table_has_nine
DoD-2 | AP2: missed after 1200 s, not at 1200 s | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_heartbeat_tick_is_missed_after_1200_s_not_at_1200_s
DoD-3 | AP3: the panel shows the tick beat or not checked | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_panel_row_shows_the_tick_beat_or_not_checked
DoD-4 | AP4: the tool reports its own old beat as missed | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_tool_reports_its_own_old_beat_as_missed
DoD-5 | AP5: the first run is NOT CHECKED, never missed | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_first_run_without_a_beat_is_not_checked_never_missed
DoD-6 | AP6: the two pins read 9 and 11 | engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_scheduled_ticks_are_in_the_table_unscheduled_are_listed

Bifrost CI green on the merged head; a non-author READ APPROVE on the exact head; the PR body names the head sha and the per-AP test results from one command.

## Five items

Size: S
Split: none; one entry plus the new tests and the two pin edits, one PR after #713 is merged. Risk is none by the lint's own words: one table entry, no send, no write outside the tests
Risk: none
Test cases:
1. the table has the heartbeat_tick entry with interval 600 and 9 entries in all | test: engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_heartbeat_tick_entry_is_600_s_every_10_minutes_and_the_table_has_nine
2. a heartbeat_tick beat of 1200 s is not missed and of 1201 s is | test: engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_heartbeat_tick_is_missed_after_1200_s_not_at_1200_s
3. the panel row shows the last beat, or not checked when there is none | test: engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_panel_row_shows_the_tick_beat_or_not_checked
4. the tool run over its own 1300 s old beat prints the missed line and exits 1 | test: engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_tool_reports_its_own_old_beat_as_missed
5. no beat yet is NOT CHECKED with exit 2, never missed, and clears after one beat | test: engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_first_run_without_a_beat_is_not_checked_never_missed
6. the existing table-size pin reads 9 after the edit | test: engine/tests/test_g11_heartbeat_jobs.py::Jobs::test_scheduled_ticks_are_in_the_table_unscheduled_are_listed
Checked by: Ready lint plus the Ready assessment (recorded as comments, not in the body).
