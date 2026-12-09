# Drift tools: install and operate (G11, row N12)

Two read-only checks that compare the board Status and Release with the ledger (the KV): `tools/drift_hourly.py` (every hour) and `tools/drift_daily.py` (once a day). Neither installs anything; the cron lines below are printed or copied by hand.

## Hourly: tools/drift_hourly.py

What one run does: reads the board items file or the live board, opens the KV read only (`kv_ledger.cli_open("drift-hourly")`; `--db` is REFUSED with `--kv`), reads every row once and prints ONE summary line plus one `ALERT` line per board difference. It orders nothing: never `--apply` (the tool has no write flag).

Exit codes:

- Exit 0: everything that can be checked was read and is clean. In `--kv` this needs `--stale-declared-not-read`.
- Exit 1: checked, at least one ALERT line (a board Status or Release differs from the ledger).
- Exit 2: NOT CHECKED (no board, a failed key read, a stage outside 0..8, a board entry with no status, a ticket with no readable release, a KV that cannot be reached) or refused. Exit 2 wins over exit 1.

The KV holds no outbox, so the stale BOARD_SET and pending BOARD_ALERT checks are NOT CHECKED in `--kv`. Without the flag that line keeps every clean run at exit 2 (`stale=not_checked`). A person who accepts that part as not read types `--stale-declared-not-read`: the summary then says `stale=declared_not_read`, one line says so, and a clean run is exit 0. The flag never hides an alert or another NOT CHECKED, and it is refused without `--kv`.

`--board-json FILE` is read through the safe reader (a regular file of at most 8 MB; a FIFO, a symlink, a folder, bad UTF-8, NaN or json nested too deep is NOT CHECKED, exit 2).

### Install (by hand)

    python3 tools/drift_hourly.py --print-cron --state-dir /var/lib/bifrost/state --heartbeats /var/lib/bifrost/state/heartbeats.jsonl --python /usr/bin/python3 --checkout /opt/bifrost-2.0 --logs-dir /var/lib/bifrost/state/logs

It prints a comment with `mkdir -p <LOGS>` (run it once) and one line, and writes nothing (`--state-dir` and `--heartbeats` are required, else REFUSED, exit 2):

# once, by hand, before installing the line below: mkdir -p /var/lib/bifrost/state/logs
25 * * * * BIFROST_HEARTBEATS=/var/lib/bifrost/state/heartbeats.jsonl flock -n /var/lib/bifrost/state/drift-hourly.cron.lock timeout -k 10 120 /usr/bin/python3 /opt/bifrost-2.0/tools/drift_hourly.py --kv --stale-declared-not-read >> /var/lib/bifrost/state/logs/drift-hourly.out 2>&1

The beat file: `BIFROST_HEARTBEATS` names it. Without it the tool prints nothing to the beat file and writes no beat. The run writes a beat as job `drift_hourly` (ok for exit 0, fail for any other code; exit 1 stays a fail beat, a fail beat is still a beat). The line never carries `--db`, `--board-json` or any write flag. Minute 25 is not one of the minutes in use on main (7, 11, 14, 17, 20, 31, 37, 43).

### NOT CHECKED

- The tower crontab: whether minute 25 and the 120 s timeout fit it is NOT CHECKED here.
- The tower python (`kv_ledger` needs it) and the live board read (`shadow_daily.read_board_live`) are NOT CHECKED here; the tests use fixtures.
- The stale BOARD_SET and BOARD_ALERT orders: never read in `--kv`; declared, not guessed.

## Daily: tools/drift_daily.py

One run = one day: the same comparison over the KV (`--kv`, read only: nothing is written, no outbox order) plus two checks that need files made by the caller: `--closed-log FILE` (the feed's closed-by-hand log) and `--old-merged FILE` (a json list of tickets whose PR GitHub shows merged). The tool never calls GitHub.

Exit 0 only when the closed log was read, `--old-merged` was read and no NOT CHECKED line exists. Without `--old-merged` the line is `NOT CHECKED: old_merged not given` and the exit is 2; a `--closed-log` that cannot be read is exit 2 too. The run writes a beat as job `drift_daily` (daily).

Cron line (the time of day is NOT CHECKED: set `MIN HOUR` by hand; the line has no `--apply`, the daily `--apply` stays out of this install):

MIN HOUR * * * BIFROST_HEARTBEATS=/var/lib/bifrost/state/heartbeats.jsonl flock -n /var/lib/bifrost/state/drift-daily.cron.lock timeout -k 10 300 /usr/bin/python3 /opt/bifrost-2.0/tools/drift_daily.py --kv --closed-log /var/lib/bifrost/state/closed-by-hand.jsonl --old-merged /var/lib/bifrost/state/old-merged.json >> /var/lib/bifrost/state/logs/drift-daily.out 2>&1

NOT CHECKED: who produces the `--closed-log` and `--old-merged` files (no producer found on main), the cron time of day, and the live board read. `python3 tools/drift_daily.py --print-cron [--python P] [--checkout C]` (row 2033) prints the one schedule line with the tool and no argument; the arguments above are added by hand.
