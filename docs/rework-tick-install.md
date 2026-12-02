# Rework tick: install and operate (row 1971, piece b)

`tools/rework_tick_run.py` is the scheduled caller of the rework chain. It runs `tools/rework_prs.py` (writes the prs json) and then `tools/rework_tick.py --kv --prs` (reads it), under a lock, prints ONE summary line and logs the run. It changes neither of the two tools nor the KV. The tick opens the KV (tower python only), so a GitHub workflow cannot run it: the caller is the tower cron.

## What one run does

1. Takes the lock `rework-tick.lock` in `--state-dir`. A held lock: `rework-tick-run busy: another run holds the lock, nothing done`, exit 0, nothing started, no log line.
2. The stop file `STATE/rework-tick.stop`: when anything exists at that path the run prints `rework-tick-run stopped: <path> is present, nothing run`, logs one line with mode `stopped`, exits 0 and starts nothing. Create it to stop the schedule, delete it to go on.
3. Removes the old `STATE/rework-prs.json` (a stale file is never read as this run's), then runs ONE command each, timeout 280 s:
   `PYTHON CHECKOUT/tools/rework_prs.py --out STATE/rework-prs.json [--extra FILE]` and
   `PYTHON CHECKOUT/tools/rework_tick.py --kv --prs STATE/rework-prs.json`.
   The producer may exit 0 or 2 (2 = some ticket is NOT CHECKED in the file; the tick lists it). Any other exit, a missing file after exit 2, a raise or a timeout: the tick is not started.
4. Prints one line: `rework-tick-run <date time Dubai> mode=dry tickets=<n> jobs=<n> not_checked=<n> exit=<code>` (counts of the json the tick prints; `-` where it cannot be read), and appends one JSON line to `STATE/rework-tick-runs.jsonl`.

A command that raises, times out, exits with another code or prints nothing adds the line `NOT CHECKED: rework run did not complete (<reason>)` before the summary, exit 2. It is never reported as no change. A log that cannot be written: `NOT CHECKED: run log <path> not written`, exit 2. Exit: the tick's own exit (0 or 2), else 2.

## Dry is the default and the only mode of this tool

The tool has no `--apply` flag and never passes one: every run is dry (the tick writes nothing). `--apply` is a person's decision, taken after 3 clean dry runs in a row (run line `exit=0`, no `NOT CHECKED` line, `"clean": true` in the log): the person then adds `--apply --outbox FILE` to the tick by hand. No code here does it.

## Install (by hand; the tool installs nothing)

    python3 tools/rework_tick_run.py --print-cron --state-dir STATE --python PYTHON --checkout CHECKOUT [--extra EXTRA.json] [--logs-dir LOGS]

It prints a comment with `mkdir -p LOGS` (run it once by hand; the default is `STATE/logs`) and ONE crontab line, every 5 minutes:

    */5 * * * * flock -n STATE/rework-tick.cron.lock timeout -k 10 600 PYTHON CHECKOUT/tools/rework_tick_run.py --state-dir STATE --checkout CHECKOUT ... >> LOGS/rework-tick.out 2>&1

The printed line never carries `--apply`. Read the log with `tail -n 5 STATE/rework-tick-runs.jsonl`.

## NOT CHECKED

- Who makes the `--extra` file ({ticket: {pr_files, fix_files, proofs}}): NOT CHECKED here, another row. Without it every ticket at 4R is listed NOT CHECKED by the tick, never a pass.
- Not run against the live KV. The tower crontab, its timezone and its python are not checked. No heartbeat entry exists for this job (`engine/bifrost/heartbeat.py` is another file).
