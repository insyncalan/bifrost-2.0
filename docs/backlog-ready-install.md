# Backlog to Ready in 5 minutes: one chained tick (row 2317)

`tools/backlog_ready_tick.py` runs the three hops of a ticket going Backlog to Ready in order, on ONE cron line every minute: `tools/feed_events.py`, then `tools/board_read.py`, then `tools/ready_fix_tick.py`. It changes none of them. The three old jobs stay on their own lines for their other work.

Worst case Backlog to Ready = the run interval (60 s) + the run times of the three hops, not the sum of three waits (the old lines: 660 s of cron waits). `engine/tests/test_g11_v1_backlog_ready_5min.py` computes it from `heartbeat.JOBS` and the hop order. The hop run times on the tower are NOT CHECKED (Jarvis reads them, read only); the test holds a declared figure.

## Run it

    python3 tools/backlog_ready_tick.py --state-dir STATE [--fields FILE]                                   # dry: prints each hop it would run, runs and writes nothing
    python3 tools/backlog_ready_tick.py --state-dir STATE --requester ID --feed-state FILE --fix-state FILE [--fields FILE] --write            # live: each hop with its own live flag

- A hop that exits not ok (feed_events 0, board_read 0, ready_fix_tick 0 or 1), times out (240 s) or cannot start stops the chain: later hops are not run, one `NOT CHECKED: backlog_ready_tick: hop <name> failed (<why>)` line, exit 2. The reason is in the cron log (`LOGS/backlog-ready.out`) as that NOT CHECKED line, and the run writes a fail heartbeat; no state file holds it. The next minute starts again at `feed_events`; no hop is ever skipped.
- `--write` needs `--requester`, `--feed-state` (the hop's `--state-file`) and `--fix-state` (ready_fix_tick's `--state`): the hops have no default for them and the tool names no state file of another job. The hops keep their own switches (`BIFROST_FEED_INTAKE_LIVE`, `BIFROST_READY_FIX_LIVE`); this tool sets none. No new key or token.
- Dry until a tower dry run is shown and Jarvis says go.

## Install (by hand; the tool installs nothing)

    python3 tools/backlog_ready_tick.py --print-cron [--python P] [--checkout C]

prints ONE line (first two fields = `JOBS["backlog_ready_tick"]["at"]`, `* *`):

```
* * * * * flock -n STATE/backlog-ready.cron.lock timeout -k 10 240 python3 CHECKOUT/tools/backlog_ready_tick.py --state-dir STATE >> LOGS/backlog-ready.out 2>&1
```

- `flock -n`: a run that starts while the one before still runs is skipped by flock (exit 1, nothing run), never run twice at once. The tool takes no lock of its own: a second flock on the same file would always find it held.
- `timeout -k 10 240` keeps a hung chain under 4 minutes.
- The three old lines (`feed_events`, `board_read`, `ready_fix_tick`) stay; the chain runs the same tools as well, so the tower owner decides at install which old lines are dropped (owner to confirm).
- The line is dry (no `--write`) until Jarvis says go.

## NOT CHECKED

The live crontab, the hop run times on the tower, how often a run is skipped by the lock (the dry run on the tower counts it).
