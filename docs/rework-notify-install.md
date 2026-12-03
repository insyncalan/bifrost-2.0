# Rework notify: install and operate (row NEW-N8a)

`tools/rework_notify_run.py` is the scheduled caller of `tools/rework_notify.py`. That tool reads the outbox file `STATE/rework-outbox.sqlite` (read only) and tells the lead of each open rework job once per ticket and head. The wrapper runs it in the same process under a lock, prints ONE summary line and logs the run. It changes neither the tool nor the outbox. The tower cron is the caller.

No sender exists in the repo. The wrapper only sends through a sender passed to `main(..., sender=)` by code; the command line passes none. So from the shell every run is dry, and the send file alone sends nothing.

## What one run does

1. Takes the lock `rework-notify.lock` in `--state-dir`. A held lock: `rework-notify-run busy: another run holds the lock, nothing done`, exit 0, nothing called.
2. The stop file `STATE/rework-notify.stop`: when anything exists at that path the run prints `rework-notify-run stopped: <path> is present, nothing run`, logs one line with mode `stopped`, exits 0 and calls nothing. Create it to stop the schedule, delete it to go on.
3. The outbox `STATE/rework-outbox.sqlite` is written only by the tick's apply run (`docs/rework-tick-install.md`: the tick writes the outbox only when its own apply file exists). Until it exists the run prints `rework-notify-run <date time Dubai> mode=dry outbox=absent would=0 not_checked=0 exit=0` and calls nothing. That is not an error.
4. Runs `rework_notify.main(["--outbox", OUTBOX])` and prints each `would send to <lead>: <text>` line unchanged, then `rework-notify-run <date time Dubai> mode=<dry|send> would=<n> not_checked=<n> exit=<code>`, and appends one JSON line to `STATE/rework-notify-runs.jsonl`.

A tool that raises or exits with another code prints `NOT CHECKED: rework notify did not complete (<reason>)`, exit 2. A FIFO, folder or link at the outbox path is never opened; a file over 64 MB is not read. Exit: the tool's own exit (0 or 2), else 2.

## The two state files

- `STATE/rework-notify.stop`: stops the run (see above).
- `STATE/rework-notify.send`: a regular file a person creates. No code and no step here creates it. With it AND a sender injected into `main`, the run opens the outbox, calls the tool in its send mode and closes the connection; the line says `mode=send`. With it and no sender (always the case from the shell) the run prints `NOT CHECKED: rework-notify.send is set but no sender is wired, dry`, stays dry and exits 2. Remove it and the run is dry again. A symlink, folder or FIFO at that path counts as not set.

A sent NOTIFY row for the ticket, lead and head is the record, so a later run tells nobody twice; a send that failed is tried again next run.

## Install (by hand; the tool installs nothing)

    python3 tools/rework_notify_run.py --print-cron --state-dir STATE --python PYTHON --checkout CHECKOUT [--logs-dir LOGS]

It prints a comment with `mkdir -p LOGS` (once, by hand; default `STATE/logs`) and ONE crontab line, every 10 minutes:

    */10 * * * * flock -n STATE/rework-notify.cron.lock timeout -k 10 540 PYTHON CHECKOUT/tools/rework_notify_run.py --state-dir STATE >> LOGS/rework-notify.out 2>&1

The line never names the send file. Read the log with `tail -n 5 STATE/rework-notify-runs.jsonl`.

## NOT CHECKED

- Who writes the real sender and where it is loaded: NOT CHECKED, no sender code exists.
- Not run against the live outbox. The tower crontab, its timezone and its python are not checked. The job `rework_notify_run` is in `heartbeat.JOBS` (every 10 minutes); a missing beat of two intervals (1200 s) is listed by the heartbeat tick.
