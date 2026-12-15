# Ledger recompute daily: install and operate (G11, row 2034)

`tools/ledger_recompute_daily.py` reads the live KV and checks each row's stage and (stage, sub_state) pair. The SQLite path (`--db`, `ledger.recompute` over the event log) is retired (row 2336): `--db` is refused, exit 2. It decides nothing and changes nothing.

## Usage

    python3 tools/ledger_recompute_daily.py --kv [--day YYYY-MM-DD]

Prints ONE line: `recompute <day> tickets=N differences=N ok|ALERT`. With differences the first 5 follow (one per line) and `N more not shown` says how many were cut. Exit 0 = it ran (ok or ALERT). Exit 2 = NOT CHECKED (no ledger, not a ledger, recompute raised, `--kv` with `--db`, a KV that cannot be reached): never a pass.

`--kv` (tower python only) reads the live KV (bucket ITEMS). The KV has no event log to replay, so the recompute is NOT CHECKED there: the line says so and the exit is 2. What it does check is each row's stage (an int in 0..8) and its (stage, sub_state) pair against the rules; rows outside are listed.

## Files read and written

- reads: the KV rows of bucket ITEMS, read only (`--kv`).
- writes: nothing. No outbox order, no message, no ledger change. The only file written by the job's run is the heartbeat line, in the file named by `BIFROST_HEARTBEATS` (unset writes nothing).

## The apply switch and its owner

There is no apply switch: the tool is read only and has no `--apply`, so it is dry by nature and nothing to turn live. The switch owner in `docs/bifrost-go-live.md` is "owner to confirm": the tower owner is named at install by the head of the pipeline. A person installs the cron line below; this row installs nothing.

## The cron line

Box time is UTC. The job beats under `ledger_recompute_daily` (`heartbeat.JOBS`: daily at `57 23`). The line, with CHECKOUT the cron checkout and LEDGER the tower ledger:

    57 23 * * * python3 CHECKOUT/tools/ledger_recompute_daily.py --kv

The tool prints its own line: `python3 tools/ledger_recompute_daily.py --print-cron [--python P] [--checkout C]` (row 2033). It prints the time and the tool path only; it takes no tool argument, so the one required argument `--kv` is added to the line above by hand. The test runs the real `--print-cron` and compares: the printed line plus the arguments is the line above.

## NOT CHECKED

NOT CHECKED: the live ledger path, the tower python, the tower crontab and the cron line on the tower; the live KV (no NATS here); the heartbeat file path on the tower. The tests use fixtures. `docs/bifrost-go-live.md` lists the same line without `--db`, which the tool requires: that file is not changed by this row.
