# Exit tick: install and operate (G11, row 1926)

`tools/exit_tick.py` is the caller of `engine/bifrost/exit_driver.drive_exit`. `tools/exit_tick_run.py` is the scheduled wrapper (built like the merge tick and the ready tick). Neither decides anything: the checks are `exit_check`'s, the event and the job are the driver's.

## What one tool run does

1. Reads the tickets file (`--tickets`): `{"<ticket>": {"stage": 2, "ready_for_qa": {head, pr, ticket, actor, time}, "builder": "<lead>"}}`. Only a ticket at stage 2 with a Ready for QA signal is driven; any other is not looked at (0 facts read, 0 events).
2. Reads the facts file (`--facts`): `{"<ticket>": <exit_check facts>}`. A ticket with no facts, or facts whose `head` is not a full 40-hex sha, is NOT CHECKED, never a pass.
3. Reads the done file (`--done`): a json list of `[ticket, head]` pairs. A pair in it is not checked again.
4. Runs the driver. Dry is the default: nothing is written, the done file is not changed.
5. Prints a `NOT CHECKED: ticket <t>: <why>` line per ticket not checked, one line per event and job, and ONE summary line (the wrapper sees only stdout):
   `exit_tick tickets=<n> checked=<n> jobs=<n> written=<n> not_checked=<n>`

A failed check gives the builder ONE job of kind `exit_check_failed`. A fail with no builder named still gives the BUILD_EXIT_CHECKED event, no job, and the ticket is listed NOT CHECKED ("no builder named"). Exit 0 = ok or nothing to do, 2 = anything NOT CHECKED, REFUSED or a bad argument.

## First PR: dry only

No BUILD_EXIT_CHECKED writer is named yet. `--apply` writes nothing and exits 2 with
`REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named`. The write path is proved in tests with an injected writer. `outbox_job_writer` (the builder job as ONE ledger outbox row per ticket and head, nothing sent, never wo.py) exists but is not wired. A later row names the writer (a guarded KV event write) and the delivery of the job to the lead.

The KV field that holds the Ready for QA signal is NOT CHECKED: no row field of that name is read or written in `engine/` or `tools/`, and the feed counts READY_FOR_QA as a trigger with no row. So the ticket list is a file made by whoever reads the board and GitHub (the PR facts collector is `tools/gh_facts_collect.py`).

## The wrapper (`exit_tick_run.py`)

State folder `DIR` (`--state-dir`, must exist):

| File | What |
| --- | --- |
| `exit-tickets.json`, `exit-facts.json` | the inputs above (`--tickets`, `--facts` move them); made by someone else |
| `exit-done.json` | the done pairs |
| `exit-tick.stop` | the kill switch: present (any content) = nothing runs |
| `exit-tick-runs.jsonl` | the run log, one json line `{ts, mode, rc, summary}` per run |
| `exit-tick.lock`, `exit-tick.cron.lock` | the run's own lock, the lock `flock` takes in the cron line |
| `logs/` | where the cron line writes `exit-tick.out` (you make it: `--print-cron` prints the `mkdir -p`) |

Order of a run: (1) stop file: `exit-tick-run stopped: <stop file path> is present, nothing run`, logged as mode `stopped`, exit 0; (2) `--apply` without 3 clean dry runs at the end of the log: `REFUSED: --apply needs 3 clean dry runs in a row`, exit 2; (3) lock held: `exit-tick-run busy: another run holds the lock, nothing done`, exit 0; (4) the tool; (5) the tool's REFUSED and NOT CHECKED lines, then
`exit-tick-run <date time Dubai> tickets=<n> checked=<n> jobs=<n> written=<n> not_checked=<n> exit=<code>`
A crash, a timeout, an exit code other than 0 or 2, or no summary line: `NOT CHECKED: exit_tick did not run (<reason>)`, counts `-`, exit 2. A clean dry run = mode dry and rc 0; the 3 must be the last 3 lines of the log (a stopped, apply or failed run breaks the streak).

## Install (by hand; the tool installs nothing)

    python3 tools/exit_tick_run.py --print-cron --state-dir STATE [--python PATH] [--checkout DIR] [--logs-dir DIR]

It prints two lines and writes nothing: the `mkdir -p LOGS` comment (run it once) and the hourly line (minute 14, off the feed's minutes and the other ticks):

    14 * * * * flock -n STATE/exit-tick.cron.lock python3 CHECKOUT/tools/exit_tick_run.py --state-dir STATE >> LOGS/exit-tick.out 2>&1

The line never carries `--apply`. Going live (typing `--apply` into the crontab) is a person's decision, only after 3 clean dry runs and only once a writer is named.

## Stop

`touch STATE/exit-tick.stop` stops every run (one line, nothing run); `rm` it to go on.

## NOT CHECKED

Not run against the live KV, Dum-E, wo.py, GitHub or the tower crontab; the tower python, timezone and crontab line are not checked. The wrapper does not write a heartbeat (`heartbeat.JOBS` has no `exit_tick_run`).
