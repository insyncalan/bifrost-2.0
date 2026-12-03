# Event writers tick: install and operate (G11, row 2025)

`tools/event_writers_tick.py` is the scheduled caller of `engine/bifrost/event_writers.tick`. It decides nothing: which event is due is `event_writers`' rule.

## What one run does

1. Opens the sqlite ledger `--db LEDGER.db` (required). Dry opens it read-only (`mode=ro`) and the file is not changed.
2. Runs `tick` over every ticket. Two events can be due, each written once per source id:
   - `BUILD_ROUND_LIMIT_HIT`: a ticket at Build with 3 failed rounds.
   - `QA_TIMEOUT`: a ticket at QA whose wait since its latest `BUILD_EXIT_CHECKED` reached the hours of the stage 3 rung of `rules/sweep.json`.
3. Prints one `would write <EVENT> <ticket>` line per due event (`wrote ...` with `--apply`), a `NOT CHECKED: <ticket>: <event>: <why>` line per entry that could not be written, then ONE summary line:
   `event_writers_tick live=<0|1> round_limit=<n> qa_timeout=<n> not_written=<n>`

Exit 0 = done or nothing due. Exit 2 = any `not_written` entry, a `--db` that is missing, a FIFO, a folder, a symlink or not a sqlite ledger (`NOT CHECKED: --db <path>: <why>`), a REFUSED line or a usage error. Never a traceback.

## Dry is the default; the switch file

Going live is a person typing `--apply` after making the switch file: `--apply --live-file FILE`, where FILE is a regular file made by hand (not a symlink, FIFO or folder). Without it: `REFUSED: --apply needs --live-file FILE and that file must exist`, exit 2, nothing opened for writing. With it the ledger (it must already exist) is opened with `db.migrate`, each event is written once through `ledger.submit`, and a second run writes 0 (`duplicate`). This row makes no switch file and writes no live ledger.

There is no `--kv` flag: `--kv` is `REFUSED: this tool has no --kv mode: the events are written to the sqlite ledger (--db)`.

## The one ledger limit

The KV is the only ledger (ruling 30-11). This tool works on the sqlite ledger, so an `--apply` run writes events that no KV row shows, and `QA_TIMEOUT` does not move a KV row. Whether the sqlite file is still fed on the tower is NOT CHECKED. Until the KV move exists (row NEW-N1a) the tool is a DRY report of what is overdue, and NO crontab `--apply` line may be installed (R2, WO-M42342). `--print-cron` never takes `--apply` (REFUSED).

## The cron line

    python3 tools/event_writers_tick.py --print-cron --db LEDGER --checkout CHECKOUT --python PYTHON --logs-dir LOGS

prints two lines and installs nothing: the `mkdir -p LOGS` comment (do it once by hand) and

    49 * * * * timeout -k 10 600 flock -n LEDGER_FOLDER/event-writers-tick.cron.lock PYTHON CHECKOUT/tools/event_writers_tick.py --db LEDGER >> LOGS/event-writers-tick.out 2>&1

It runs at minute 49 (the used minutes are 7, 11, 14, 17, 20, 31, 37, 43), matching `heartbeat.JOBS["event_writers_tick"]` ("hourly at minute 49"). The tool beats under that name through `heartbeat.run` (set `BIFROST_HEARTBEATS` in the cron environment; unset writes nothing, NOT CHECKED).

NOT CHECKED: the tower python (the tool needs no nats, so any python 3 is expected to do) and the tower ledger path; the tower owner gives both at install.
