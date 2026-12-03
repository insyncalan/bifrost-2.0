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

The KV is the one ledger (ruling 30-11), so there is no sqlite write any more (row 2031): `--db LEDGER` stays a DRY reader of a sqlite file, `--db --apply` is `REFUSED: --db --apply writes no sqlite ledger; use --kv`, and `--kv` with `--db` is `REFUSED: --kv and --db together`.

## The `--kv` mode (row 2031)

    python3 tools/event_writers_tick.py --kv [--apply --live-file FILE]

Reads the KV rows (stage, `sub_state`) and the stage moves of the stream `ENGINE_EVENTS`, and writes each due event as a typed record on `ENGINE_EVENTS.event.<ticket>` (message id `event-writers:<source id>`, basis `event_writers_tick`, one event per move). A rerun is a duplicate and writes nothing; dry (no `--apply`) writes nothing and prints `would write <EVENT> <ticket>`; `--apply` needs the switch file as above. A stream or KV that cannot be read is `NOT CHECKED`, exit 2.

The readers of the stage log (`stage_events.read_events`, so `sweep_events` and the stage event import) skip the typed records on `ENGINE_EVENTS.event.*`; any other bad line is still NOT CHECKED.

LIMIT (Romanoff PM 03-12): with `--kv` the round limit counts `QA_FAILED` moves (stage 3 to 2) of the current build cycle only. Build-exit fails are not in `ENGINE_EVENTS` and the exit run log is not read here. `QA_TIMEOUT` counts from the latest move into stage 3. NOT CHECKED: the live KV and stream have never been read by this tool (no NATS here); the feed's own copy of the reader (tower-patch, not in this repo) is NOT CHECKED against typed records.

## The cron line

    python3 tools/event_writers_tick.py --print-cron --db LEDGER --checkout CHECKOUT --python PYTHON --logs-dir LOGS

prints two lines and installs nothing: the `mkdir -p LOGS` comment (do it once by hand) and

    49 * * * * timeout -k 10 600 flock -n LEDGER_FOLDER/event-writers-tick.cron.lock PYTHON CHECKOUT/tools/event_writers_tick.py --db LEDGER >> LOGS/event-writers-tick.out 2>&1

It runs at minute 49 (the used minutes are 7, 11, 14, 17, 20, 31, 37, 43), matching `heartbeat.JOBS["event_writers_tick"]` ("hourly at minute 49"). The tool beats under that name through `heartbeat.run` (set `BIFROST_HEARTBEATS` in the cron environment; unset writes nothing, NOT CHECKED).

NOT CHECKED: the tower python (the tool needs no nats, so any python 3 is expected to do) and the tower ledger path; the tower owner gives both at install.
