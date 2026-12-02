# Merge failed tick on a schedule: install and operate (G11, row 1923)

`tools/merge_failed_run.py` polls the CODE repo, keeps the MERGE_FAILED events and runs `tools/merge_failed_tick.py` on them (a stage-4 row moves to 4R and the rework job opens). It decides nothing itself.

## What one run does

1. Takes the lock `merge-failed.lock`. A held lock: one line, exit 0, nothing polled.
2. One poll of `--repo` through `tools/poll_events.py` with its OWN state file `merge-failed-poll.json`. It never uses `poll.json`, so the merge tick keeps every event it needs. Only events named MERGE_FAILED go into `merge-failed-events.json` (json list, deduped on event id, newest 500, atomic write).
3. Runs `tools/merge_failed_tick.py --kv --events merge-failed-events.json`. It adds `--apply` ONLY when the file `merge-failed.apply` exists in the state folder.
4. One run line: `merge-failed-run <date time Dubai> poll=<status> events=<n> mode=<dry|apply> exit=<code>`. Every run with an exit other than 0 ends with `not run clean`.

An events file that exists and is not a json list is never overwritten: NOT CHECKED, nothing polled, exit 2. An event with no ticket stays NOT CHECKED in the tick (exit 2, no move); no PR-to-row map exists. A failed poll is NOT CHECKED (exit 2); the kept events still go to the tick.

## State folder (`--state-dir`, must exist)

| File | What |
| --- | --- |
| `merge-failed-poll.json` | this tool's poller state (etag, last event id) |
| `merge-failed-events.json` | the kept MERGE_FAILED events |
| `merge-failed.apply` | the live switch; present = `--apply` |
| `merge-failed.lock` | the run's own lock |
| `merge-failed.cron.lock` | the lock `flock` takes in the cron line |

## Install (by hand; the tool installs nothing)

    python3 tools/merge_failed_run.py --print-cron --repo OWNER/NAME --state-dir STATE [--python PATH] [--repo-dir CHECKOUT] [--logs-dir DIR]

It prints a comment with `mkdir -p LOGS` (run that once; the default is `STATE/logs`) and one line:

    */10 * * * * flock -n STATE/merge-failed.cron.lock python3 CHECKOUT/tools/merge_failed_run.py --repo OWNER/NAME --state-dir STATE >> LOGS/merge-failed-tick.out 2>&1

The line never carries `--apply`. Use the python that opens the KV.

## Shadow first (dry)

Without `merge-failed.apply` the tick is dry: it prints `would move <ticket> 4 -> 4R (job to <lead>, head <8>)` and writes nothing. Read it with `tail -n 10 LOGS/merge-failed-tick.out`: the line `merge failed tick moves=N applied=0 ... dry-run`, the `would move` lines and the `merge-failed-run` line. A clean run: exit 0, `not_checked=0`, `failed=0`. A clean run with `moves=0` means "no failure seen", not proof the path works; when a real failure happens in shadow, compare its `would move` line with the board by hand. Live only after 3 clean runs in a row and the release owner's go.

## Live switch and back

    touch STATE/merge-failed.apply      # the next run line says mode=apply
    rm STATE/merge-failed.apply         # dry again

Log the command, the time and the shadow lines in comms. The same event twice writes 0 (the row is 4R after the first).

## Exit codes

- 0: ok, or the lock was held.
- 1: REFUSED before anything ran (bad arguments, `--state-dir` not a folder).
- 2: anything NOT CHECKED: poll failed, events file unreadable, ticket-less event, KV not reachable, a row the tick would not move.

## NOT CHECKED

Not run against the live KV or the live poll. The tower crontab, timezone and python are not checked. The real Mergify queue check name and a real MERGE_FAILED payload are not checked. Whether the poller gives a ticket to a failed check polled without its PR event is not checked (read from the Collector only). Whether the tower guard accepts the `rework_job` field is not checked. A ticket-less event stays in the events file until 500 newer ones push it out, so each run reports it until then.
