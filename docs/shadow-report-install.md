# Shadow report (row 1994, N16a; every live job: row 2030)

`tools/shadow_report.py` is a read-only report. For each of the 22 live jobs (the 9 ticks and board_read, build_results, sweep_events, event_writers_tick, release_exec, and the 8 of row 2066: merge_tick_run, pickup_queue_run, qa_tick, read_tick, reentry_tick, rework_notify_run, board_tick, drift_hourly) it prints how many runs its log shows, how many clean runs in a row, the NOT CHECKED count, the last run time and the last heartbeat, and says `ready for the owner switch: yes` or `no`. It is evidence, not the owner's go: it turns nothing on, writes nothing (except the evidence file below, only when asked), and calls nothing (no network, no KV, no Dum-E, no subprocess, no crontab).

## The command

    python3 tools/shadow_report.py --state-dir STATE [--logs-dir LOGS] [--beats FILE] [--window N] [--tick NAME ...] [--evidence-dir DIR]

`--logs-dir` defaults to `STATE/logs`, `--beats` to the env `BIFROST_HEARTBEATS`, `--window` to the last 50 runs. `--tick` limits the report to the named ticks; an unknown name is `REFUSED: unknown tick <name>`, exit 2.

There is no cron line: a person runs it before an owner switch, reads it, and decides. A scheduled run would only produce reading nobody asked for.

## What it prints

    shadow-report <tick> runs=<n> clean_in_a_row=<n> not_checked=<n> last_run=<ts or none> beat=<ok(<m>m)|fail(<m>m)|none|NOT CHECKED> switch=<on|off|typed in crontab: not read> ready for the owner switch: <yes|no>
    shadow-report ticks=<n> ready=<n> not_ready=<n> not_checked=<n>

A run is the lines of the log up to and including a run line of the tick. A run is clean by the tick's rule below AND its block has no line that starts `NOT CHECKED`, `REFUSED` or `Traceback`. `clean_in_a_row` counts the newest clean runs back to the first run that is not clean. A `busy` line (lock held) is no run and breaks nothing; a `stopped` line is a run that is not clean. `yes` needs `clean_in_a_row` of 3 or more, a last run that is a shadow run, and a log that was read. A log that is missing, unreadable or empty is `no` with `runs=0`; a log that cannot be read adds ONE line `NOT CHECKED: <tick>: <reason>`. A last run in a live mode is `no; already live: the last run is not a shadow run`.

## The 22 profiles

Run line fields are read as `key=value`; `live` means the last run is not a shadow run.

- `queue-tick`: log `queue-tick.out`, line `queue-tick-run <ts> exit=<code> mode=<dry|send>[ not run]`; clean = `exit=0`, `mode=dry`, no `not run`; live = `mode=send`; switch file `STATE/queue-tick.send`; beat `queue_tick`.
- `merge-failed`: log `merge-failed-tick.out`, line `merge-failed-run <ts> poll=<s> events=<n> mode=<dry|apply> exit=<code>[ not run clean]`; clean = `exit=0` and `mode=dry`; live = `mode=apply`; switch file `STATE/merge-failed.apply`; beat `merge_failed_run` (the key tools/merge_failed_run.py writes; the `merge_failed_tick` key is read by nobody here). NOT CHECKED: whether the tower cron wrapper writes that key; the tower owner supplies it at install.
- `release-tick`: log `release-tick.out`, line `release-tick-run <ts> mode=<dry|apply> exit=<code> writes=<n> kv_not_checked=<n> clean=<yes|no|->`; clean = `clean=yes` with `mode=dry`, and the 3 clean runs on 3 different hours of the run line time; live = `mode=apply`; switch file `STATE/release-tick.apply`; beat `release_tick`.
- `cut`: log `cut.out`, line `CUT RUN dry|apply: <cmd>; state=<s>; cut_file=<f>; alert=<no|...>` (no ts, no exit code); clean = `CUT RUN dry` with `alert=no`; live = `CUT RUN apply`; `CUT RUN held` is no run; switch file `STATE/cut.apply` (the Dum-E `daily_cut` switch is a second switch and is NOT read); beat `cut_run`. NOT CHECKED: the `alert=` values other than `no`, and whether `cut.apply` alone turns the cut live.
- `exit-tick`: log `exit-tick.out`, line `exit-tick-run <ts> tickets=<n> checked=<n> jobs=<n> written=<n> not_checked=<n> exit=<code>` (no mode field); clean = `exit=0`, `not_checked=0`, `written=0`; live = `written` above 0; the switch is `--apply` typed in the crontab: `typed in crontab: not read`; beat `exit_tick_run`.
- `rework-tick`: log `rework-tick.out`, line `rework-tick-run <ts> mode=dry tickets=<n> jobs=<n> not_checked=<n> exit=<code>`; clean = `mode=dry`, `exit=0`, `not_checked=0`; live = `mode=apply`; switch typed by hand: `typed in crontab: not read`; beat `rework_tick`.
- `ready-tick`: log `ready-tick.out`, line `ready-tick-run <ts> mode=<dry|apply> rc=<n> <summary>`; clean = `mode=dry` and `rc=0`; live = `mode=apply`; switch typed in the crontab: `typed in crontab: not read`; beat `ready_fix_tick`.
- `pickup-tick`: log `pickup-tick.out`, line `pickup-tick-run <ts> mode=<dry|live> tickets=<n> picked=<n> skipped=<n> exit=<code>`; clean = `mode=dry` and `exit=0`; live = `mode=live`; switch typed in the crontab: `typed in crontab: not read`; beat `pickup_tick_run`.
- `sweep-tick`: log `sweep-tick.out`, line `sweep tick visits=<n> waiting=<n> pass=<n> fail=<n> not_checked=<n> would_write=<n> shadow=<True|False>` (no ts, no exit); clean = `not_checked=0` and `shadow=True`; live = `shadow=False`; switch typed by a person: `typed in crontab: not read`; beat `sweep_tick`. The sweep install doc says exit 2 is the expected shadow result today, so the report says `no` for it until the gather readers exist.

- `board-read`: log `board-read.out`, line `board-read items=<n> cards=<n> options=<n> written=<files|-> not_checked=<n>` (no ts, no exit, no mode field: the line is the summary tools/board_read.py prints); clean = `not_checked=0` and `written=-` (a dry run); live = `written` is a file list; switch is `--write` typed in the crontab: `typed in crontab: not read`; beat `board_read`. NOT CHECKED: the exit code (not in the line).
- `build-results`: log `build-results.out`, line `build_results tickets=<n> entries=<n> not_checked=<n> written=<file|->`; clean = `not_checked=0` and `written=-`; live = `written` is a file name; the no-count line (`tickets=- entries=- not_checked=- written=-`) is never clean; switch `--write` typed in the crontab; beat `build_results`. NOT CHECKED: the exit code.
- `sweep-events`: log `sweep-events.out`, line `sweep_events tickets=<n> entries=<n> not_checked=<n> written=<file|->`; clean = `not_checked=0` and `written=-`; live = `written` is a file name; switch `--write` typed in the crontab; beat `sweep_events`. NOT CHECKED: the exit code.
- `event-writers-tick`: log `event-writers-tick.out`, line `event_writers_tick live=<0|1> round_limit=<n> qa_timeout=<n> not_written=<n>`; clean = `live=0` and `not_written=0`; live = `live=1`; switch `--apply` typed in the crontab; beat `event_writers_tick`. NOT CHECKED: the exit code.
- `release-exec`: log `release-exec.out`, line `release-exec run requests=<n> steps=<n> ok=<n> fail=<n> not_checked=<n> held=<n> bad=<n> mode=<dry|apply>`; clean = `mode=dry`, `fail=0`, `not_checked=0`, `bad=0`; live = `mode=apply`; the lines `release-exec: no send file, nothing to do` and `release-exec busy` are no run; switch file `release-exec.apply` is in the tool's own state folder and is NOT read here (`typed in crontab: not read`); beat `release_exec`. NOT CHECKED: the exit code, and a run with no send file prints no summary line, so it is not a run.

Row 2066 added eight more profiles; each has a wrapper that prints one run line, and the switch is typed in the crontab (`typed in crontab: not read`) for all eight. A profile function may find the line is another job's: that line is no run.

- `merge-tick`: log `merge-tick.out`, line `merge-tick-run <ts> poll=<s> events=<n> written=<n> sweep_orders=<n> sent=<n> exit=<code>`; clean = `exit=0` and `written=0` and `sent=0` (the line has no mode field and the tick writes the KV live, so a run with `written` or `sent` above 0 is not clean and shows `already live`; a missing or unreadable counter is not clean); beat `merge_tick_run`.
- `pickup-queue`: log `pickup-queue.out`, line `pickup-queue-run <ts> exit=<code> mode=<dry|write>`; clean = `exit=0` and `mode=dry`; live = `mode=write`; beat `pickup_queue_run`.
- `qa-tick`: log `qa-tick.out`, line `qa-tick-run <ts> job=qa_tick mode=<dry|apply> exit=<code> lines=<n>`; clean = `mode=dry` and `exit=0`; live = `mode=apply`; a line with another `job=` is no run; beat `qa_tick`.
- `read-tick`: log `read-tick.out`, same `qa-tick-run` line with `job=read_tick`; clean = `mode=dry` and `exit=0`; live = `mode=apply`; beat `read_tick`.
- `reentry-tick`: log `reentry-tick.out`, same `qa-tick-run` line with `job=reentry_tick`; clean = `mode=dry` and `exit=0`; live = `mode=apply`; beat `reentry_tick`.
- `rework-notify`: log `rework-notify.out`, line `rework-notify-run <ts> mode=<dry|apply> would=<n> not_checked=<n> exit=<code>`; clean = `mode=dry`, `exit=0`, `not_checked=0`; live = `mode=apply`; beat `rework_notify_run`.
- `board-tick`: log `board-tick.out`, line `board-tick <ts> orders=<n> sent=<n> same=<n> ahead=<n> not_checked=<n> deferred=<n> exit=<code>`; clean = `exit=0`, `not_checked=0`, `sent=0`; live = `sent` above 0; beat `board_tick`.
- `drift-hourly`: log `drift-hourly.out`, line `drift_hourly <ts> board=<b> diffs=<n> stale=<n> alerts=<n> not_checked=<n>` (or `drift_hourly <ts> not_checked (<reason>)`, never clean); clean = `alerts=0` and `not_checked=0` (the tool exits 1 when it prints ALERT lines; the summary line has no exit field, an `exit=` field if present must be 0); live is never read from the line; beat `drift_hourly`.

The five new profiles read the whole run line from its start (the line has no time stamp), so `last_run=none` for them and the release-tick rule of 3 different hours does not apply.

Only the four switch FILES (`queue-tick.send`, `merge-failed.apply`, `release-tick.apply`, `cut.apply`) are read, with `lstat`: `on` = a regular file exists, `off` = it does not. The other eighteen show `typed in crontab: not read`; the last run mode is then the only sign that one is already on.

## The beat

`beat=` is the newest heartbeat of the tick's key from `bifrost.heartbeat.last`: `ok(<m>m)` or `fail(<m>m)` with its age in minutes, `none` when the key has no beat, `NOT CHECKED` when no `--beats` and no env are given, the file is missing, is not a regular file, or the shared reader refuses it. A beat never changes `ready`; the log decides.

## The evidence file

`--evidence-dir DIR` writes, for each tick that is `yes`, ONE new file `DIR/<tick>-evidence.txt`: the last 3 clean run lines and the report line (the file `python3 tools/controls.py switch <job> live --evidence FILE` reads: at least 3 lines that are not blank). It is written to a temporary file in DIR, then linked under its name; an existing file (or symlink) is never overwritten: `NOT CHECKED: <file> exists, not overwritten`, exit 2. A tick that is `no` writes no file.

## Hostile files

Each log and the beat file is checked with `lstat`, opened with `O_NONBLOCK|O_NOFOLLOW` and checked with `fstat`: a FIFO, a folder or a symlink is not read. Only the last 1 MiB of a log is read. Bad UTF-8 is NOT CHECKED. Every printed line is escaped, so a log line cannot forge a report line. The tick is `runs=0 ... no` with ONE `NOT CHECKED: <tick>: <reason>` line, never a traceback.

## Exit codes

0 = the report was printed (also when every tick is `no`). 2 = a bad argument, a `--state-dir` or `--evidence-dir` that is not a folder, an unknown `--tick`, or an evidence file that exists. Never 1.

## What stays off

Evidence, not the go: the owner switch stays off. This report makes no switch file, no crontab line, no `--apply` anywhere, and changes none of the 22 jobs. The owner decides each switch in its own row, with this report as evidence and not as the go. NOT CHECKED: the tower logs, the tower crontab and the real heartbeat file; a first run on the tower must be read by eye.
