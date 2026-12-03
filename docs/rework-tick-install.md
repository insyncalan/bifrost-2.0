# Rework tick: install and operate (row 1971, piece b)

`tools/rework_tick_run.py` is the scheduled caller of the rework chain. It runs `tools/rework_prs.py` (writes the prs json) and then `tools/rework_tick.py --kv --prs` (reads it), under a lock, prints ONE summary line and logs the run. It changes neither of the two tools nor the KV. The tick opens the KV (tower python only), so a GitHub workflow cannot run it: the caller is the tower cron.

## What one run does

1. Takes the lock `rework-tick.lock` in `--state-dir`. A held lock: `rework-tick-run busy: another run holds the lock, nothing done`, exit 0, nothing started, no log line.
2. The stop file `STATE/rework-tick.stop`: when anything exists at that path the run prints `rework-tick-run stopped: <path> is present, nothing run`, logs one line with mode `stopped`, exits 0 and starts nothing. Create it to stop the schedule, delete it to go on.
3. Removes the old `STATE/rework-prs.json` (a stale file is never read as this run's), then runs ONE command each, timeout 280 s:
   `PYTHON CHECKOUT/tools/rework_prs.py --out STATE/rework-prs.json [--extra FILE]` and
   `PYTHON CHECKOUT/tools/rework_tick.py --kv --prs STATE/rework-prs.json` (plus `--apply --outbox STATE/rework-outbox.sqlite` only when the apply file exists, see below).
   The producer may exit 0 or 2 (2 = some ticket is NOT CHECKED in the file; the tick lists it). Any other exit, a missing file after exit 2, a raise or a timeout: the tick is not started.
4. Prints one line: `rework-tick-run <date time Dubai> mode=<dry|apply> tickets=<n> jobs=<n> not_checked=<n> exit=<code>` (counts of the json the tick prints; `-` where it cannot be read), and appends one JSON line to `STATE/rework-tick-runs.jsonl`.

A command that raises, times out, exits with another code or prints nothing adds the line `NOT CHECKED: rework run did not complete (<reason>)` before the summary, exit 2. It is never reported as no change. A log that cannot be written: `NOT CHECKED: run log <path> not written`, exit 2. Exit: the tick's own exit (0 or 2), else 2.

## Dry is the default; the apply switch is a file a person creates

The tool takes no `--apply` argument of its own. Every run is dry (the tick writes nothing) unless the file `STATE/rework-tick.apply` exists as a regular file. The decision to create it is a person's, taken after 3 clean dry runs in a row (run line `exit=0`, no `NOT CHECKED` line, `"clean": true` in the log). No code here creates it, and the doc steps do not either.

- What the file does: while it exists the tick command gets `--apply --outbox STATE/rework-outbox.sqlite`, the run line says `mode=apply` and the log says `"mode": "apply"`. A passing ticket is moved 4R to 4 in the KV; a failed one writes its job row to the outbox file `STATE/rework-outbox.sqlite` only. The producer `rework_prs.py` never gets `--apply`.
- Create it (a person): `touch STATE/rework-tick.apply`.
- Remove it: `rm STATE/rework-tick.apply`; the next run is dry again.
- A symlink, a folder or a FIFO at that path is never opened: the run is dry and prints `NOT CHECKED: rework-tick.apply is not a regular file, run is dry` before the summary.
- The stop file `STATE/rework-tick.stop` wins over the apply file: nothing runs.

## Install (by hand; the tool installs nothing)

    python3 tools/rework_tick_run.py --print-cron --state-dir STATE --python PYTHON --checkout CHECKOUT [--extra EXTRA.json] [--logs-dir LOGS]

It prints a comment with `mkdir -p LOGS` (run it once by hand; the default is `STATE/logs`) and ONE crontab line, every 5 minutes:

    */5 * * * * flock -n STATE/rework-tick.cron.lock timeout -k 10 600 PYTHON CHECKOUT/tools/rework_tick_run.py --state-dir STATE --checkout CHECKOUT ... >> LOGS/rework-tick.out 2>&1

The printed line never carries `--apply` or `--outbox`. Read the log with `tail -n 5 STATE/rework-tick-runs.jsonl`.

## The extra file

`--auto-extra` (a person's choice in the crontab line; give it to `--print-cron`, it is printed after `--checkout`) makes the `--extra` file in each run, read only. `--auto-extra` together with `--extra FILE` is `REFUSED: --auto-extra and --extra are two sources, give one`, exit 2, nothing run. Without `--auto-extra` the run is the two commands above.

1. Removes the old `STATE/rework-jobs.json` and `STATE/rework-extra.json`.
2. `PYTHON CHECKOUT/tools/rework_jobs.py --out STATE/rework-jobs.json` reads the KV once and writes `{ticket: {pr, failed_head, fixed_head}}` for each ticket at 4R (pr = `gh_state.pr`, failed head = `rework_job.head`, fixed head = `gh_state.head_sha`). A ticket with a fact that cannot be read is left out and printed `NOT CHECKED: ticket <t>: <reason>`.
3. `PYTHON CHECKOUT/tools/rework_extra.py --jobs STATE/rework-jobs.json --out STATE/rework-extra.json`.
4. The producer `rework_prs.py` gets `--extra STATE/rework-extra.json`, then the tick runs.

Each step has the 280 s limit and may exit 0 or 2 when its file exists. Any other exit, a raise, a timeout or a missing file removes the extra file, the producer runs without `--extra` (every ticket NOT CHECKED), the run adds `NOT CHECKED: rework extra did not complete (<reason>)`, exits 2, and the tick still starts.

The body reader and the tower mirror that `rework_extra.py` needs are the tower's and are NOT CHECKED off the tower (not run against live data). Until they work every ticket stays NOT CHECKED and no pass can come from the chain.

## NOT CHECKED

- The `--extra` file ({ticket: {pr_files, fix_files, proofs}}) is made by `--auto-extra` (section The extra file) or by a person. Without it every ticket at 4R is listed NOT CHECKED by the tick, never a pass.
- Not run against the live KV. The tower crontab, its timezone and its python are not checked. The job `rework_tick_run` is in `heartbeat.JOBS` (every 5 minutes); a missing beat of two intervals (600 s) is listed by the heartbeat tick.
