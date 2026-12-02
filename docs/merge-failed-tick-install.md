# Merge failed tick on a schedule (G11, row 1923)

`tools/merge_failed_run.py` polls the CODE repo, keeps the MERGE_FAILED events and runs `tools/merge_failed_tick.py` on them (a stage-4 row moves to 4R, the rework job opens). It decides nothing itself.

One run: (1) lock `merge-failed.lock` in `--state-dir` (must exist; held = one line, exit 0; not openable or not a regular file, e.g. a FIFO = NOT CHECKED, exit 2, nothing ran); (2) one poll of `--repo` with its OWN state file `merge-failed-poll.json`, only MERGE_FAILED events go into `merge-failed-events.json` (json list, dedup, newest 500, atomic write; a file that is not a readable json list in a regular file, e.g. a symlink, folder, FIFO or nested json, is never overwritten: NOT CHECKED, exit 2; a write that fails: `NOT CHECKED: events file cannot be written (<type>)`, exit 2, the tick does not run); (3) `merge_failed_tick.py --kv --events ...`, plus `--apply` ONLY when `merge-failed.apply` exists (a crashed tick: `NOT CHECKED: tick crashed (<type>)`, exit 2); (4) one run line `merge-failed-run <date time Dubai> poll=<status> events=<n> mode=<dry|apply> exit=<code>`, ending `not run clean` when the exit is not 0. Exit 0 = ok or lock held; 1 = REFUSED, before anything ran (bad arguments, `--state-dir` not a folder) or a refused tick write; 2 = anything NOT CHECKED.

## Install (by hand; the tool installs nothing)

    python3 tools/merge_failed_run.py --print-cron --repo OWNER/NAME --state-dir STATE [--python PATH] [--repo-dir CHECKOUT] [--logs-dir DIR]

It prints a `mkdir -p LOGS` comment (run once; default `STATE/logs`) and one line, with no `--apply`; `timeout -k 10 600` ends a stuck run so the lock is freed:

    */10 * * * * flock -n STATE/merge-failed.cron.lock timeout -k 10 600 python3 CHECKOUT/tools/merge_failed_run.py --repo OWNER/NAME --state-dir STATE >> LOGS/merge-failed-tick.out 2>&1

Limit: the cron runs only `merge_failed_run.py`, which calls `merge_failed_tick.main` in-process, so the `merge_failed_tick` beat (written only when `tools/merge_failed_tick.py` runs as a script) is never written under this cron. Its `heartbeat.JOBS` key stays `never_seen` (not a miss, no notes, exit code unchanged); liveness is shown by the `merge_failed_run` beat. No cron line is added for `merge_failed_tick` (Romanoff WO-M41827).

Shadow first: without `merge-failed.apply` the tick is dry (`would move <ticket> 4 -> 4R ...`); read `tail -n 10 LOGS/merge-failed-tick.out`, clean = exit 0, `not_checked=0`, `failed=0`. Live only after 3 clean runs in a row and the release owner's go: `touch STATE/merge-failed.apply` (next run says mode=apply), `rm` it for dry again. NOT CHECKED: live KV and poll, tower crontab, timezone, python, the real Mergify payload, the guard's `rework_job` field.
