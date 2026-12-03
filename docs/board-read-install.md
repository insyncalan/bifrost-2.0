# Board read: install and operate (G11, row 1995)

`tools/board_read.py` makes the two files the Ready move (`tools/ready_fix_tick.py`), the board tick and the merge tick read: `items.json` and `board-options.json`. It is the only writer of both. It never writes to the board and sends no Dum-E write op.

## What one run does

1. Sends ONE Dum-E READ, `project.items.list {"project": 3}` (requester `board-read`, key `board-read:items:<epoch seconds>`, ok only on `done`; `noop`, queued, error or a raise is NOT CHECKED).
2. Reads the store copy with `dume_store.py get project.items.3`. The copy must carry a number `fetched_at` not before the read was sent (minus 1 s) and not in the future; no `fetched_at`, an old or a future one is `NOT CHECKED: the store copy of project.items.3 is not shown fresh`. No other proof is used.
3. Checks the list with the readers' own rules (`shadow_daily.board_from_items`, `board_apply.item_ids`, no ticket with two cards). The list is kept whole.
4. Reads `--fields FILE` (a person gives it) and makes the options map from it only. No `--fields`, or a file that is missing, malformed or over 1 MB: `NOT CHECKED: board options: <why>`; items are still made.
5. Dry (default): prints. With `--write`: temp file, read back by the reader, `os.replace`, mode 0600, items first. A run that is NOT CHECKED keeps the old file and its mtime.

## State folder (`--state-dir`, must exist)

| File | What |
| --- | --- |
| `items.json` | the board items list as the store copy had it (made by this tool; board tick, merge tick and Ready tick read it) |
| `board-options.json` | `{"status": {"<option name>": "<option id>"}}` made from the fields file |
| fields file (any path, `--fields`) | `{"field_id": <int>, "options": {"<name>": "<option id>"}}`; the Status field id and option ids copied once by a person (Jarvis) from the board; it changes rarely. Not in the state folder by default and never written by this tool |
| `board-read.cron.lock` | the lock `flock` takes in the cron line |
| `logs/` | the cron line writes `logs/board-read.out` |

## Shapes

- items: `[{"id": "<project item id>", "type": "Issue", "status": "<Status text>", "release": null, "content": {"repository": "insyncalan/clark-plan", "number": <int>}}, ...]`
- fields file: `field_id` a positive int; `options` holds `"1 Ready for Build"`; every name and option id is text (an id at most 64 characters). The field id is printed as `board-read status-field <id>` and is typed by a person as `--status-field` to the ticks; it is not written to any file.

## Install (by hand; the tool installs nothing)

    python3 tools/board_read.py --print-cron --state-dir STATE [--fields FILE] [--python PATH] [--checkout DIR] [--logs-dir DIR]

It prints a comment with `mkdir -p <LOGS>` (run it once) and ONE line:

```
2-57/5 * * * * flock -n STATE/board-read.cron.lock timeout -k 10 300 python3 CHECKOUT/tools/board_read.py --state-dir STATE [--fields FILE] >> LOGS/board-read.out 2>&1
```

Offset 2 minutes: the items file is fresh when the :00 and :05 Ready tick runs. The line never carries `--write`.

## Dry first

1. `--print-cron` and read the lines.
2. Run by hand without `--write` and read the lines.
3. Only after 3 clean dry runs (exit 0, no NOT CHECKED line, no REFUSED) type `--write` into the crontab line. The Head rules the switch.

## Exit codes

- 0: both files good (made with `--write`, or good in a dry run).
- 2: anything NOT CHECKED, REFUSED (a target that is not a regular file, `--state-dir` not a folder) or a bad argument.

The last line is `board-read items=<n> cards=<n> options=<n> written=<path,path or -> not_checked=<n>`.

## NOT CHECKED

Not run against the live Dum-E, the store or the tower crontab. The Dum-E allow rule for the requester `board-read` is a tower step and is not checked: until it exists the read is refused and this tool says NOT CHECKED. Whether the store copy `project.items.3` carries `fetched_at` is not checked (without it every run is NOT CHECKED, by design). The layout of the fields file is not checked against a real file. The tower board cache job writes `state/board-releases.json`, a different file. The Release and Team option maps are not made here.
