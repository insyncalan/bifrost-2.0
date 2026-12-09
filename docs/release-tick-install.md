# Release tick run: install and operate (row 1921)

`tools/release_tick_run.py` is the scheduled entry of `tools/release_tick.py --kv --cut`. It changes neither the tick nor the cut runner (`tools/cut_run.py` writes the cut file this tick reads). It never publishes: the tick only appends a publish request, a macOS filing and an alert to a send file.

## What one run does

1. Takes the lock `release-tick-run.lock` in `--state-dir` (must exist). A held lock: one line, exit 0, nothing started.
2. The cut file `STATE/cut.json` must be readable. If not (no cut written yet): `not run: the cut file is not readable`, exit 2. That is "not run", never a clean run.
3. Runs ONE fixed command (timeout 600 s), shadow mode:

        PYTHON REPO/tools/release_tick.py --kv --cut STATE/cut.json --state STATE/release-tick.json --repo REPO --lock-file STATE/release-tick.lock

   No `--apply`, no `--send`: dry, the KV is read once and 0 rows are written. Every line the tick prints is printed unchanged (`WOULD event/request/publish/filing/alert`, then `release_cut kv dry-run tag=... writes=0 ...`). A call that raises or times out: `NOT CHECKED: release tick did not finish: <reason>`, exit 2.
4. Prints one run line:
   `release-tick-run <date time Dubai> mode=<dry|apply> exit=<code> writes=<n> kv_not_checked=<n> clean=<yes|no|->`

Exit codes: the tick's own exit (0, 1, 2); 2 for anything else or a call that did not finish; 1 for a `--state-dir` that is not a folder or bad arguments; 0 also for a held lock.

## A clean shadow run

A shadow run is clean only when ALL hold: exit 0, `writes=0`, `kv_not_checked=0`, `not_checked=0` on the tick's last line and no `NOT CHECKED` line. The run line says `clean=yes`. Read it with `tail -n 3 LOGS/release-tick.out`.

Before the live step: 3 clean runs in a row on 3 different hours (the same rule as the merge tick). A `not run` or exit 2 run is not clean and does not count.

## Install (by hand; the tool installs nothing)

Print the line once:

    python3 tools/release_tick_run.py --print-cron --state-dir STATE --repo-dir CHECKOUT --python PYTHON

It prints a comment with `mkdir -p LOGS` (run it once by hand; the default is `STATE/logs`) and the line:

    20 * * * * flock -n STATE/release-tick-run.cron.lock timeout -k 10 900 PYTHON CHECKOUT/tools/release_tick_run.py --state-dir STATE --repo-dir CHECKOUT >> LOGS/release-tick.out 2>&1 || echo "NOT CHECKED: release-tick did not run or did not finish (lock held, timeout or error)" >> LOGS/release-tick.out

- Minute 20 of every hour. The cut starts at 00:00 and 12:00 Dubai and takes as long as it takes; each hourly run reads the cut file as it is then.
- PYTHON is `wo/venv/bin/python` on the tower (the python that opens the KV). The line has no `CRON_TZ`; check the tower zone once with `env -u TZ date +%z`.
- CHECKOUT is a checkout kept on `origin/main`. The cut runner writes `STATE/cut.json` into the same `STATE`.
- The line never carries an apply flag. Removal is by deleting the line from the crontab.

## Go-live: dry first, one switch, one owner (row 2032)

The crontab line above is the whole install, and it is dry first: with no switch file every run is the shadow run (no `--apply`, no `--send`, 0 rows written), so installing the line changes nothing live. The shadow run is the first caller the G13 release trigger has; the minute is the one the tool prints (20).

- One switch: the file `STATE/release-tick.apply`. While it does not exist, every run is dry.
- One owner: the release owner (Jarvis) creates and removes that file (Alan 21-11 ~17:10: releases on our own gates); the crontab line stays the same. The switch is not the builder's to flip.
- Order: install the line, read 3 clean shadow runs on 3 different hours in `LOGS/release-tick.out`, then the release owner touches the switch (the live step below).

## Live step (second, one logged command)

Only after 3 clean shadow runs are in `LOGS/release-tick.out`, and after the release owner says go (the release gate is not the builder's to switch alone):

    touch STATE/release-tick.apply

The runner then adds `--apply --send STATE/release-send.jsonl` to the command above; the next run line says `mode=apply`. Remove the file to go back to dry: `rm STATE/release-tick.apply`. Log the command, its time and the 3 shadow run lines in one comms entry.

In apply mode the tick moves rows, keeps its done pairs in `STATE/release-tick.json` (a rerun on the same cut writes `writes=0`), and appends the publish request, the macOS filing and the alert to `STATE/release-send.jsonl` for the release owner. Nothing is published by it. A macOS failure or a macOS shard that did not run is filed with board Release "Tech Debt - Priority", ledger release none, and never blocks. A tick that refuses to start apply prints its own `NOT CHECKED` text and exits 2; the runner prints it unchanged.

## State folder

| File | What |
| --- | --- |
| `cut.json` | written by `tools/cut_run.py`; read here |
| `release-tick.json` | the tick's done pairs, saved only with apply |
| `release-send.jsonl` | requests and alerts, apply only |
| `release-tick.apply` | on/off file for the live step |
| `release-tick-run.lock`, `release-tick.lock`, `release-tick-run.cron.lock` | the runner's, the tick's and the cron `flock` locks |

## NOT CHECKED

Not run against the live KV. The tower crontab, its timezone, its python path and whether a release-tick line already exists are not checked. Whether rows reach engine 5 with a merge sha on the live KV is not checked (rows without it are `NOT CHECKED: no merge sha`, exit 2).
