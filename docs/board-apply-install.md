# Board apply: the marker field (row NEW-N11c)

`tools/board_apply.py` sends the pending `BOARD_SET` orders of an outbox file to the board through Dum-E `project.field.set`. This note covers the red marker only.

    python3 tools/board_apply.py --db FILE --board-json ITEMS.json --status-field ID --release-field ID --marker-field ID --options OPTIONS.json [--apply]

- `--marker-field N` (a whole number) gives the Board marker field id; none is hard-coded. Without it a marker order is refused with `no field id for marker` and counted failed, and no call is made.
- The `marker` option map in the `--options` file is `{"marker": {"red": "<option id>", "clear": "<option id>"}}`. Dum-E takes the option id, never the text; a value with no option id is a failed row with `no option id for marker red` and no call.
- Without `--apply` nothing is called and the file is not touched (the run reads a copy). With `--apply` one `project.field.set` call is made per pending order; a sent row is not sent again.
- `FILE` may be the file made by `tools/sweep_tick.py --board-outbox` (a file made only by `notifier.open_outbox`): it is read and updated as it is, nothing is migrated.

NOT CHECKED: the board field that holds the marker (the board owner adds it if none fits), its option ids, the Dum-E allow rule for `project.field.set` on that field, and the live Dum-E and board. Until the owner does these, marker orders stay pending or failed with their reason.
