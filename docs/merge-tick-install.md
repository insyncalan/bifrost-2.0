# Merge tick: install and operate (G11 R1, row 1886)

`tools/merge_tick_run.py` is the 5-minute entry (row 2314; it was hourly) that records merges that already happened. It does not decide which PR merges (the queue label and the merge queue do that).

## What one run does

1. Takes a lock (`merge-tick.lock`). A held lock: one line, exit 0, nothing done.
2. Polls the events of the CODE repo given by `--repo` (required, no default; the repo whose PRs merge, for example `insyncalan/bifrost-2.0`) through `tools/poll_events.py`, its state in `poll.json`. `--plan-repo` (default `insyncalan/clark-plan`) only names the repo whose new issues are tickets; it is not polled. Each event goes into `merge-events.json` the moment it is printed.
3. Runs `tools/merge_tick.py --kv --events merge-events.json`: every MERGED event is written to the KV (KV 7 = Merged, merge facts), one compare-and-set write per ticket. A merge already on the KV writes 0. A merge the KV refuses is listed NOT CHECKED and offered again next run.
4. After the tick the runner reads the KV rows once more and DROPS from `merge-events.json` every MERGED event whose (ticket, merge sha) the KV shows as merged (recorded now, or recorded earlier), and every MERGED event whose ticket row is merged now (KV 7/8) even when that row carries no merge sha (an older merge). So a row later sent back for rework is never written Merged again by an old event. The marker: the tick writes ONE new top-level KV row field `merge_event` = {"pr": number or null, "merged_at": ISO Z text or null, "sha": evidence text or null} in the SAME guarded write as the move to Merged. It is never cleared (a send-back to stage 2 keeps it). An event counts as already recorded, at ANY stage of the row, when its identity (ticket, pr, merged_at) equals the marker's, and the sha too when both carry one; then nothing is written ("already recorded: no change") and the runner drops the event. An event with a different identity (a rework merge: new PR, merged_at or sha) is not recorded: it is written and replaces the marker. A row merged before this field existed has no marker and behaves as before (merge sha and merged-row rules above). Kept: a MERGED event the KV did not take, and CI_RESULT events (they can arrive before their MERGED; one is dropped only when its merge was dropped). Other event names are dropped. If the KV cannot be read after the tick, nothing is dropped. File limit: `merge-events.json` keeps the newest 500 events that are not MERGED; the limit of 500 does not count or drop MERGED events (normally one per merge, removed by this step once the KV shows the merge; a refused MERGED event waits however many other events come in).
5. Board sweep (see below), then one run line:
   `merge-tick-run <date time Dubai> poll=<status> events=<n> written=<n> sweep_orders=<n> sent=<n> exit=<code>`

A part that fails is NOT CHECKED for that part only; the others still run. A run without `--send` still writes merges to the KV; only the board sweep is dry.

## State folder (`--state-dir`, must exist)

| File | What |
| --- | --- |
| `items.json` | the board items list (see shape below); made by `tools/board_read.py --write` (or by hand, read the same way), never by this tool |
| `board-options.json` | `{"status": {"5 Merged": "<option id>"}}`; needed for `--send` only |
| `merge-events.json` | the pending events, a json list (pruned as in step 4) |
| `poll.json` | the poller's state (etag, last event id) |
| `merge-tick.lock` | the run's own lock |
| `merge-tick.cron.lock` | the lock `flock` takes in the cron line |
| `logs/` | made by the runner when `--logs-dir` is not given; the cron line writes `logs/merge-tick.out` |

A `merge-events.json` that exists and is not a json list is never overwritten: the run prints NOT CHECKED, polls nothing, exit 2.

## Board items file shape

`items.json` is a json list read by `shadow_daily.board_from_items`. Only items with `"type": "Issue"` and `content.repository` equal to `insyncalan/clark-plan` count; each such item needs:

    {"id": "<project item id>", "type": "Issue", "status": "<board Status text>", "release": "<text or null>", "content": {"repository": "insyncalan/clark-plan", "number": <int>}}

`status` must be a text, `number` a whole number, `release` text or null. Any item that breaks this makes the whole file unreadable (NOT CHECKED, sweep skipped, merges still recorded). The list is what the board read `project.items.3` returns.

## Install (by hand; the tool installs nothing)

Once, by hand:

    python3 tools/merge_tick_run.py --print-cron --repo OWNER/NAME --state-dir STATE [--python PATH] [--checkout DIR] [--logs-dir DIR]

It prints two lines and writes nothing: a comment with `mkdir -p <LOGS>` (run that once; the default is `STATE/logs`) and the 5-minute line:

    2-57/5 * * * * flock -n STATE/merge-tick.cron.lock timeout -k 10 600 python3 CHECKOUT/tools/merge_tick_run.py --repo OWNER/NAME --state-dir STATE >> LOGS/merge-tick.out 2>&1 || echo "NOT CHECKED: merge-tick did not run or did not finish (lock held, timeout or error)" >> LOGS/merge-tick.out

The line never carries `--send`. Every 5 minutes (minutes 2, 7, 12 ... 57; `*/5` is `ready_fix_tick`'s and both name `items.json`, so the clash test of `heartbeat.writes()` would fail), the same as `heartbeat.JOBS["merge_tick_run"]` (`at "2-57/5 *"`); a hand merge reaches stage 5 within 5 minutes plus the run time. The `flock -n` lock keeps a slow run from overlapping the next.

## The board sweep and `--send`

Default is a dry sweep: it lists the '5 Merged' orders it would send and sends nothing. Sending needs ALL of:

- `--send`
- `--status-field ID` (the Status field id; it is in no file of this repo)
- a readable, non-empty `board-options.json` (`--options FILE` moves it)
- a fresh items file: its mtime no older than `--max-board-age-min` minutes (default 90)

Missing field or options: `REFUSED: sweep not sent ...`, exit 2. Old items file: `NOT CHECKED: board items file is <n> min old (max <m>): sweep skipped, merges still recorded`, exit 2. In both cases the merges are still recorded. A dry sweep reads an old file too and prints `board items file is <n> min old (dry sweep, no max applied)`. Sending goes through Dum-E `project.field.set`; Dum-E removes a repeated key.

## Dry-run first

1. `--print-cron` and read the lines.
2. Run once by hand without `--send` (it records merges, sweep dry) and read the output: `merge tick written=...` and `board sweep dry-run orders=...`.
3. Only then add `--send --status-field ID` by typing it into the crontab line. Ruled rule: 3 clean dry runs before `--send` goes live, and the Head rules the switch. Clean dry run = rc 0, no NOT CHECKED/REFUSED line, planned writes match the board; 3 in a row (ruled; the run line to read is `merge-tick-run ... exit=<code>`).

For a read that writes nothing at all, use `python3 tools/poll_events.py --repo OWNER/NAME --dry-run` (poll only).

## Exit codes

- 0: ok, or the lock was held.
- 1: REFUSED before anything was polled or written (bad arguments, `--state-dir` not a folder, `--max-board-age-min` below 1).
- 2: anything NOT CHECKED: poll failed or gap, board items not read or too old, send not allowed, the KV not reachable, a merge refused.

## NOT CHECKED

Not run against the live KV, the live poll or the live board. The tower crontab, its timezone and its python (the one that opens the KV) are not checked. The Dum-E allow rule for `project.field.set` is not checked. The first run after an upgrade can write once an old event that an earlier version kept in `merge-events.json` for a row since sent back for rework. Also NOT CHECKED, still true for every row merged BEFORE the `merge_event` marker existed: such a row carries no marker, so a row merged without a sha and sent back (a hand merge sent back to 2, or an old row sent back to KV 6) is written Merged again when its event is offered again; only merges written after this change are protected.
