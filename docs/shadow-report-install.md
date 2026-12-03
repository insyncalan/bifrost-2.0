# Shadow report (row 1994, N16a)

`tools/shadow_report.py` is a read-only report. For each of the 9 live ticks it prints how many runs its log shows, how many clean runs in a row, the NOT CHECKED count, the last run time and the last heartbeat, and says `ready for the owner switch: yes` or `no`. It is evidence, not the owner's go: it turns nothing on, writes nothing (except the evidence file below, only when asked), and calls nothing (no network, no KV, no Dum-E, no subprocess, no crontab).

## The command

    python3 tools/shadow_report.py --state-dir STATE [--logs-dir LOGS] [--beats FILE] [--window N] [--tick NAME ...] [--evidence-dir DIR]

`--logs-dir` defaults to `STATE/logs`, `--beats` to the env `BIFROST_HEARTBEATS`, `--window` to the last 50 runs. `--tick` limits the report to the named ticks; an unknown name is `REFUSED: unknown tick <name>`, exit 2.

There is no cron line: a person runs it before an owner switch, reads it, and decides. A scheduled run would only produce reading nobody asked for.

## What it prints

    shadow-report <tick> runs=<n> clean_in_a_row=<n> not_checked=<n> last_run=<ts or none> beat=<ok(<m>m)|fail(<m>m)|none|NOT CHECKED> switch=<on|off|typed in crontab: not read> ready for the owner switch: <yes|no>
    shadow-report ticks=<n> ready=<n> not_ready=<n> not_checked=<n>

A run is the lines of the log up to and including a run line of the tick. A run is clean by the tick's rule below AND its block has no line that starts `NOT CHECKED`, `REFUSED` or `Traceback`. `clean_in_a_row` counts the newest clean runs back to the first run that is not clean. A `busy` line (lock held) is no run and breaks nothing; a `stopped` line is a run that is not clean. `yes` needs `clean_in_a_row` of 3 or more, a last run that is a shadow run, and a log that was read. A log that is missing, unreadable or empty is `no` with `runs=0`; a log that cannot be read adds ONE line `NOT CHECKED: <tick>: <reason>`. A last run in a live mode is `no; already live: the last run is not a shadow run`.

## The 9 profiles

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

Only the four switch FILES (`queue-tick.send`, `merge-failed.apply`, `release-tick.apply`, `cut.apply`) are read, with `lstat`: `on` = a regular file exists, `off` = it does not. The other five show `typed in crontab: not read`; the last run mode is then the only sign that one is already on.

## The beat

`beat=` is the newest heartbeat of the tick's key from `bifrost.heartbeat.last`: `ok(<m>m)` or `fail(<m>m)` with its age in minutes, `none` when the key has no beat, `NOT CHECKED` when no `--beats` and no env are given, the file is missing, is not a regular file, or the shared reader refuses it. A beat never changes `ready`; the log decides.

## The evidence file

`--evidence-dir DIR` writes, for each tick that is `yes`, ONE new file `DIR/<tick>-evidence.txt`: the last 3 clean run lines and the report line (the file `python3 tools/controls.py switch <job> live --evidence FILE` reads: at least 3 lines that are not blank). It is written to a temporary file in DIR, then linked under its name; an existing file (or symlink) is never overwritten: `NOT CHECKED: <file> exists, not overwritten`, exit 2. A tick that is `no` writes no file.

## Hostile files

Each log and the beat file is checked with `lstat`, opened with `O_NONBLOCK|O_NOFOLLOW` and checked with `fstat`: a FIFO, a folder or a symlink is not read. Only the last 1 MiB of a log is read. Bad UTF-8 is NOT CHECKED. Every printed line is escaped, so a log line cannot forge a report line. The tick is `runs=0 ... no` with ONE `NOT CHECKED: <tick>: <reason>` line, never a traceback.

## Exit codes

0 = the report was printed (also when every tick is `no`). 2 = a bad argument, a `--state-dir` or `--evidence-dir` that is not a folder, an unknown `--tick`, or an evidence file that exists. Never 1.

## What stays off

Evidence, not the go: the owner switch stays off. This report makes no switch file, no crontab line, no `--apply` anywhere, and changes none of the 9 ticks. The owner decides each switch in its own row, with this report as evidence and not as the go. NOT CHECKED: the tower logs, the tower crontab and the real heartbeat file; a first run on the tower must be read by eye.
