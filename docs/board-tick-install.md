# Board tick: install and operate (G11, row 1917)

`tools/board_tick.py` makes the board Status (project 3) follow the ledger (the KV), forward only. It does not read the board itself and never writes the KV.

## What one run does

1. Takes a lock (`board-tick.lock`). A held lock: one line, exit 0, nothing done.
2. Reads the board items file (see shape below). Missing or unreadable: NOT CHECKED, exit 2, nothing planned. With `--send` a file older than `--max-board-age-min` (default 90) is NOT CHECKED too, nothing sent.
3. Opens the KV read only (`kv_ledger.cli_open("board-tick")`; `--db` is REFUSED, exit 2; no KV = one line, exit 2, no fallback) and reads every row once. Rows that could not be read are listed first.
4. Per ticket: the ledger Status is `drift.STATUS` of the engine stage (`4 Rework` for a rework row). The card's rank comes from ONE name table (`seed_stage.DIRECT` old and live names, `drift.STATUS` inverted, `1 Not started`, `0 Ticket review`). A card whose rank is LOWER gets one order. Same rank: counted `same`. A card AHEAD: `NOT CHECKED: ticket N: the board card is ahead of <Status> (<card status>); never moved`. An unknown text, a row with no card, a card with no row (never created), a card with no item id, a ticket with more than one card, a KV row that is not an object: NOT CHECKED, no order.
5. Dry (default): prints `would send ticket N status '<from>' -> '<to>' key K`, calls Dum-E 0 times. With `--send`: one `project.field.set` per order (value = the option id of the new Status), at most `--max-orders` (default 20); the rest are `deferred` to the next run. A card that fails is listed and the next is still sent.
6. One run line: `board-tick <date time Dubai> orders=<n> sent=<n> same=<n> ahead=<n> not_checked=<n> deferred=<n> exit=<code>`.

Key: `BOARD_SET:<ticket>:status:<word>:<marker>`. Word `merged` for stage 5 (the same key as the merge sweep, so one move is one Dum-E request), `released` for 6, `backlog`, `ready`, `build`, `qa`, `ready_to_merge`, `rework` below. Marker: the merge sha8 for 5 and 6, the row's ledger revision (`get(ticket)` of the opened KV, a whole number) for the others: a stage move does not rewrite `ts`, so a ticket that revisits a stage has a new revision and a new key, while a lost order keeps its key. A row whose revision cannot be read is NOT CHECKED, no order. Dum-E removes a repeated key; a lost order is derived again with the same key.

## State folder (`--state-dir`, must exist)

| File | What |
| --- | --- |
| `items.json` | the board items list; made by `tools/board_read.py --write` (or by hand, read the same way), never by this tool (`--board-json` moves it) |
| `board-options.json` | `{"status": {"<Status text>": "<option id>"}}`; needed for `--send` only (`--options` moves it); the same file the merge tick reads |
| `board-tick.lock` | the run's own lock |
| `board-tick.cron.lock` | the lock `flock` takes in the cron line |
| `logs/` | the cron line writes `logs/board-tick.out` |

## Items file shape

The same list as the merge tick: `{"id": "<project item id>", "type": "Issue", "status": "<Status text>", "release": null, "content": {"repository": "insyncalan/clark-plan", "number": <int>}}`. Any item that breaks the shape makes the whole file unreadable.

## Install (by hand; the tool installs nothing)

    python3 tools/board_tick.py --print-cron --state-dir STATE [--python PATH] [--checkout DIR] [--logs-dir DIR]

It prints two lines and writes nothing: a comment with `mkdir -p <LOGS>` (run it once) and

    11 * * * * flock -n STATE/board-tick.cron.lock timeout -k 10 600 python3 CHECKOUT/tools/board_tick.py --state-dir STATE >> LOGS/board-tick.out 2>&1 || echo "NOT CHECKED: board-tick did not run or did not finish (lock held, timeout or error)" >> LOGS/board-tick.out

The line never carries `--send`. Minute 11 is not the merge tick minute (7) and not a feed minute (3, 8, 13, ...).

## Dry-run first

1. `--print-cron` and read the lines.
2. Run by hand without `--send` and read the plan.
3. Only then add `--send --status-field ID` by typing it into the crontab line. Ruled rule: 3 clean dry runs before `--send` goes live, and the Head rules the switch. Clean dry run = exit 0, no NOT CHECKED line, planned orders match the board.

## Exit codes

- 0: ran with nothing NOT CHECKED, or the lock was held.
- 1: REFUSED before anything ran (bad arguments, `--state-dir` not a folder).
- 2: anything NOT CHECKED (including a card ahead, a failed order, `--db`, no KV, a missing or old items file, `--send` without a status field or options).

## NOT CHECKED

Not run against the live KV or the live board. The live Status option names (old `7 Merged` or live `5 Merged`), the Status field id and the option ids are not checked; an option name missing from the options file is no call. The Dum-E allow rule for `project.field.set` is not checked. Whether the tower board_sync (or any other writer) also writes the Status is not checked: two writers could move a card back and forth. Whether every stage move on the real KV bumps the row revision is not checked (the KV bumps it on every write). The Release and Team fields are not written here. A card is never moved backwards.
