# Ready tick: install and operate (G11, row 1912)

`tools/ready_tick_run.py` is the scheduled caller of `tools/ready_fix_tick.py` (one sweep of the ready driver, dry by default). It decides nothing about which ticket is fixed.

## State folder (`--state-dir`, must exist)

| File | What |
| --- | --- |
| `ready-tick.lock` | the run's own non-blocking lock (a held lock: one line, exit 0, nothing done) |
| `ready-tick.cron.lock` | the lock `flock` takes in the cron line (a different file, so the two never clash) |
| `ready-tick.stop` | the kill switch file: present (any content) = nothing runs |
| `ready-fix-state.json` | the state `ready_fix_tick` keeps between live sweeps (made by it, never by this tool) |
| `ready-tick-runs.jsonl` | the run log: one json line per run `{ts, mode, rc, summary}`; mode is `dry`, `apply` or `stopped` |
| `logs/ready-tick.out` | what the cron line appends (the run lines) |

## Print the cron line

    python3 tools/ready_tick_run.py --print-cron --state-dir STATE [--python PATH] [--checkout DIR] [--logs-dir DIR]

It prints two lines and installs nothing (there is no `--apply` here; with it the tool refuses): a comment with `mkdir -p <LOGS>` (run that once by hand; default `STATE/logs`) and the cron line (every 5 minutes, ruled 02-12):

    */5 * * * * flock -n STATE/ready-tick.cron.lock timeout -k 10 1000 PYTHON CHECKOUT/tools/ready_tick_run.py --state-dir STATE >> LOGS/ready-tick.out 2>&1 || echo "NOT CHECKED: ready-tick did not run or did not finish (lock held, timeout or error)" >> LOGS/ready-tick.out

The line never carries `--apply`. A person installs it by hand (Jarvis, after the 3 clean dry runs). The cadence is every 5 minutes (`*/5`; a 5-minute Done-when cannot be met hourly). `--print-cron` prints the same `*/5` line. The move to Ready needs `--board-json`, `--status-field` and `--options` on the `ready_fix_tick` command (next to the state file: `items.json`, `board-options.json`).

## Dry run by hand, and the 3 clean dry runs rule

    python3 tools/ready_tick_run.py --state-dir STATE

It runs `tools/ready_fix_tick.py --kv` (from the checkout folder) and prints, and logs, one line:

    ready-tick-run <date time Dubai> mode=dry rc=<code> <the last ready_fix_tick line>

A clean dry run = mode dry and rc 0 (a NOT CHECKED ticket keeps rc 1, so it is not clean: intended). `--apply` is REFUSED (exit 2) unless the last 3 lines of `ready-tick-runs.jsonl` are 3 clean dry runs in a row; a `stopped` line, an apply line, a bad line or an unreadable log breaks the run of three.

## The one live command

    python3 tools/ready_tick_run.py --state-dir STATE --apply --requester ID --status-field N

The requester is jarvis (ruled 01-12 21:17). It runs `tools/ready_fix_tick.py --kv --apply --state STATE/ready-fix-state.json --requester ID`. Without a requester (or a blank one), or without the 3 clean dry runs: REFUSED, nothing runs. Its run line (`mode=apply`) is the log of the live command. The cron line stays dry; going live on a schedule is typed into the crontab by a person.

## Kill switch and rollback

- `touch STATE/ready-tick.stop` stops every run (one line `ready-tick-run stopped: ... nothing run`, one `stopped` json line, exit 0); `rm STATE/ready-tick.stop` starts them.
- The env `BIFROST_READY_FIX_LIVE=stop` turns only the fix off inside `ready_fix_tick`; it is not read here.
- Rollback: remove the crontab line and `touch STATE/ready-tick.stop`. The state file stays, so no escalation is repeated.

## Exit codes

- 0: clean, or stopped, or the lock was held.
- 1: `ready_fix_tick` returned 1 (something NOT CHECKED or a fix not written).
- 2: refused (`--state-dir` not a folder, no requester, fewer than 3 clean dry runs), usage, or `ready_fix_tick` returned 2, crashed, timed out, gave another code or no `ready_fix_tick ` summary line (`NOT CHECKED: ready_fix_tick did not run (...)`, never "no change").

## NOT CHECKED

Not run against the live KV, Dum-E or `wo.py`. The tower crontab, its timezone and its python (`~/wo/venv/bin/python`) are not checked. The move to Ready (row 1969) is one Dum-E `project.field.set` per ticket and is not run live here; without the board inputs it is NOT CHECKED and nothing moves.
