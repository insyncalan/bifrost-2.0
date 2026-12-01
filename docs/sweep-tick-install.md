# Sweep tick: install and operate (G11, row 1915)

`tools/sweep_tick.py` is the hourly caller of `engine/bifrost/sweep_runner.py`. The runner and `engine/rules/sweep.json` are unchanged: what a rung does lives in sweep.json.

## What one run does

1. Takes a non-blocking lock (`sweep-tick.lock`). A held lock: one line, exit 0, the KV is not opened.
2. Opens the KV ledger with `kv_ledger.cli_open("sweep-tick")`. Not reachable: its one NOT CHECKED line, exit 2, no other store.
3. Reads the rows and makes the tickets: the engine stage, `"4R"` for a row whose `sub_state` is `rework`, `entered` from the row field of that name when it is a whole number, `closed_by_hand` from the row. A row outside the stage rules is listed NOT CHECKED and the others still run.
4. Calls `sweep_runner.run` once, dry (`live=False`, no writer). Prints one line per ticket and a last line:
   `sweep tick visits=N waiting=N pass=N fail=N not_checked=N would_write=N shadow=True`
5. A gather or verify that raises is listed `NOT CHECKED: ticket T: ... raised ...`; that ticket is skipped, the next is still swept.

**In this piece every stage is NOT CHECKED.** The KV row has no event log and this tool has no events source yet (a later piece adds `--events FILE`), so the stage clocks of stages 1 to 5 are missing: those tickets are `no stage clock start`, NOT CHECKED. Stage 0 would count from the row field `entered` (a whole number of 0 or more), but no tool writes it, so stage 0 is NOT CHECKED too. Every gather and every verify also returns "not read" today (each reader is its own row). The shadow output lists them (the first 50 lines of each kind, then a count and the reasons; `--verbose` prints every ticket); nothing is ever a pass.

Even a dry run creates `sweep-tick.lock` in the state dir (a local file made by flock). A state dir the run cannot write is `NOT CHECKED: cannot take the lock ...`, exit 2.

## State folder (`--state-dir`, must exist)

| File | What |
| --- | --- |
| `sweep-tick.lock` | the run's own lock |
| `sweep-tick.cron.lock` | the lock `flock` takes in the cron line |
| `sweep-tick.off` | the kill switch: when it exists the run is dry even with `--apply` |
| `sweep-state.json` | (live only, any path given by `--state`) the keys already written, `ticket:hour:kind:value` |
| `logs/` | the cron line writes `logs/sweep-tick.out`; the tool never creates it |

The env `BIFROST_SWEEP_OFF=1` is the same switch.

## Install (by hand; the tool installs nothing)

    python3 tools/sweep_tick.py --print-cron --state-dir STATE [--python PATH] [--checkout DIR] [--logs-dir DIR]

It prints two lines and writes nothing: a comment with `mkdir -p LOGS` (run it once) and the hourly line:

    17 * * * * flock -n STATE/sweep-tick.cron.lock python3 CHECKOUT/tools/sweep_tick.py --state-dir STATE >> LOGS/sweep-tick.out 2>&1

The line never carries `--apply` or `--state`. Minute 17 is off the feed's minutes (3, 8, 13) and the merge tick's (7). The tower crontab, python and timezone are NOT CHECKED here. If the tower already has a job that does the same hourly sweep, the two lines must never both run.

## Shadow phase

Install the line above, with no `--apply`. Exit 2 is the EXPECTED shadow result while every stage is NOT CHECKED and no gather reader exists. Read `sweep-tick.out` for 3 runs in a row that match that: no traceback, no NOT CHECKED line the code could have read, and the `would_write` items (none today) match what a person expects at that hour. Shadow is the whole of release 1: a person rules the switch to live.

## The single live command

Typed by a person into the crontab, never printed by the tool:

    python3 tools/sweep_tick.py --state-dir STATE --apply --state STATE/sweep-state.json >> LOGS/sweep-tick.out 2>&1

The kill switch is read first, and the state file is read or created only after the lock is held: with the switch set no state file is read or created and no write happens (the lock file is still created). `--apply` without `--state` prints `NOT CHECKED: --apply needs --state`, exit 2, nothing written. **FIELD NOT RULED (invented default; ALLOWED ships EMPTY so nothing is written): needs a ruling and an owner.** The row field `sweep` that an allowed write would set has no other user and holds one marker per ticket.

Every write goes through `guard.write` of the one opened ledger, once per key. The set of writes allowed is `ALLOWED` in the tool and ships EMPTY: any item it does not cover (and every `fail` item) is listed NOT CHECKED and not written. Filling it is a decision for a person, with the row field the write sets. Roll back: create `STATE/sweep-tick.off`, or remove the line.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | swept, or the lock was held, or nothing in scope |
| 1 | REFUSED before anything ran: bad arguments, `--state-dir` not a folder, `--state` not a json object file (too big, too deeply nested or not a regular file is the same) |
| 2 | anything NOT CHECKED: KV not reachable, an unread gather, a missing clock, a row outside the rules, a failed write, anything that raises (the KV, the rows, the runner), `--apply` without `--state` |

## NOT CHECKED

The live KV, the tower crontab and timezone, a tower sweep already doing the job, the event source for the stage clocks (what feeds an events file is NOT CHECKED), the row field that holds the stage 0 entry time (`entered` is assumed and nothing writes it), and every gather and verify reader.
