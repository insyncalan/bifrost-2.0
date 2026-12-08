# Board apply: install and operate (G11, row 2034; the marker field: row NEW-N11c)

`tools/board_apply.py` sends the pending `BOARD_SET` orders to the board through Dum-E `project.field.set`.

## Usage

    python3 tools/board_apply.py --db LEDGER --board-json ITEMS.json --status-field ID --release-field ID [--team-field ID] [--marker-field ID] [--options OPTIONS.json] [--apply]
    python3 tools/board_apply.py --kv --board-json ITEMS.json [--options OPTIONS.json]

Prints ONE line: `board_apply <day> sent=N failed=N pending=N not_checked=N dry-run|applied`. Exit 0 = ran clean. Exit 2 = something NOT CHECKED or a failed row (no ledger, board file unreadable, a rejected order, `--apply` with a missing `--options` file: nothing sent). `--kv` (tower python only) is the plan only: `board_apply <day> kv would_set=N same=N not_on_board=N not_checked=N dry-run`, one `would set` line per card whose board value differs, no `--apply` (NOT CHECKED: `--apply` is not built for `--kv`).

## Files read and written

- reads: the ledger file `--db`, the board items `--board-json`, the `--options` file; with `--kv` the KV rows of bucket ITEMS.
- writes: dry (no `--apply`): nothing, the run reads a COPY of the ledger and calls Dum-E not at all. With `--apply`: the `sent`, `failed` and `pending` state of the outbox rows in the ledger file, and one Dum-E `project.field.set` call per pending order. `--kv` writes nothing. The heartbeat line goes to the file named by `BIFROST_HEARTBEATS` (unset writes nothing).

## The apply switch and its owner

Dry is the default. The switch is the flag `--apply`, typed by a person (no switch file). The owner of the switch is the one named for this job in `docs/bifrost-go-live.md`. The builder never flips it: this row sets no switch and the cron line below carries no `--apply`.

## The cron line

Box time is UTC. The job beats under `board_apply` (`heartbeat.JOBS`: daily at `15 0`). The dry line, with CHECKOUT the cron checkout:

    15 0 * * * python3 CHECKOUT/tools/board_apply.py --kv --board-json ITEMS.json

The tool prints its own line: `python3 tools/board_apply.py --print-cron [--python P] [--checkout C]` (row 2033). It prints the time and the tool path only; it takes no tool argument, so the arguments `--kv` needs is added to the line above by hand. The test runs the real `--print-cron` and compares: the printed line plus the arguments is the line above.

## NOT CHECKED

NOT CHECKED: the live Dum-E, the live board and the real field ids (none is hard-coded and they may be stale), the tower python and crontab, the ITEMS.json producer on the tower, and the live KV (no NATS here).

## The red marker (row NEW-N11c)

`tools/board_apply.py` sends the pending `BOARD_SET` orders of an outbox file to the board through Dum-E `project.field.set`. This note covers the red marker only.

    python3 tools/board_apply.py --db FILE --board-json ITEMS.json --status-field ID --release-field ID --marker-field ID --options OPTIONS.json [--apply]

- `--marker-field N` (a whole number) gives the Board marker field id; none is hard-coded. Without it a marker order is refused with `no field id for marker` and counted failed, and no call is made.
- The `marker` option map in the `--options` file is `{"marker": {"red": "<option id>", "clear": "<option id>"}}`. Dum-E takes the option id, never the text; a value with no option id is a failed row with `no option id for marker red` and no call.
- Without `--apply` nothing is called and the file is not touched (the run reads a copy). With `--apply` one `project.field.set` call is made per pending order; a sent row is not sent again.
- `FILE` may be the file made by `tools/sweep_tick.py --board-outbox` (a file made only by `notifier.open_outbox`): it is read and updated as it is, nothing is migrated.

NOT CHECKED: the board field that holds the marker (the board owner adds it if none fits), its option ids, the Dum-E allow rule for `project.field.set` on that field, and the live Dum-E and board. Until the owner does these, marker orders stay pending or failed with their reason.
