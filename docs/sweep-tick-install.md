# Sweep tick: install and operate (G11, row 1915)

`tools/sweep_tick.py` is the hourly caller of `engine/bifrost/sweep_runner.py`. The runner and `engine/rules/sweep.json` are unchanged: what a rung does lives in sweep.json.

## What one run does

1. Takes a non-blocking lock (`sweep-tick.lock`). A held lock: one line, exit 0, the KV is not opened.
2. Opens the KV ledger with `kv_ledger.cli_open("sweep-tick")`. Not reachable: its one NOT CHECKED line, exit 2, no other store.
3. Reads the rows and makes the tickets: the engine stage, `"4R"` for a row whose `sub_state` is `rework`, `entered` from the row field of that name when it is a whole number, `closed_by_hand` from the row. A row outside the stage rules is listed NOT CHECKED and the others still run.
4. Calls `sweep_runner.run` once, dry (`live=False`, no writer). Prints one line per ticket and a last line:
   `sweep tick visits=N waiting=N pass=N fail=N not_checked=N would_write=N shadow=True`
5. A gather or verify that raises is listed `NOT CHECKED: ticket T: ... raised ...`; that ticket is skipped, the next is still swept.

**Stage clocks come from `--events FILE`.** The KV row has no event log, so the caller makes a json list of `{"ticket": "<n>", "event": "<NAME>", "ts": <whole seconds>}` (the events of the stage clocks in `sweep.json`: for example `BUILD_ENTRY_CHECKED` for stage 2). The file is read only, at most 8 MB. With it, a ticket with a clock event for its stage has an hour and meets its rung. Without `--events`, or when the file is missing, too big, too deeply nested, not a json list, or has bad entries (each is listed `NOT CHECKED: --events ...`, exit 2), the tickets with no clock event are `no stage clock start`, NOT CHECKED. Stage 0 counts from the row field `entered` (a whole number of 0 or more) when a tool has written it; no tool does today, so stage 0 is NOT CHECKED. With no gather or verify passed, the tool reads the KV rows only (no GitHub): `intake_check` (flags and not-checked facts of the ticket; with no bodies or board file it is never clean, so NOT CHECKED) and `branch_exists` (true when the row holds a PR number in `pr`, `gh_state.pr` or `live_gates.pr`, each a whole number above 0; none = not read; two different numbers = not read; a malformed value (a string, a bool, 0, a negative or a fraction) is a conflict, not ignored: not read). Every other gather (`build_progress`, `checks`, `merge_queue`, `cut`) and verify returns "not read" (each reader is its own row), so that ticket is NOT CHECKED, never a pass. The `sweep gather T <name> ...` lines print only with `--verbose`; without it the shadow output lists the rest (the first 50 lines of each kind, then a count and the reasons).

Even a dry run creates `sweep-tick.lock` in the state dir (a local file made by flock). A state dir the run cannot write is `NOT CHECKED: cannot take the lock ...`, exit 2.

## State folder (`--state-dir`, must exist)

| File | What |
| --- | --- |
| `sweep-tick.lock` | the run's own lock |
| `sweep-tick.cron.lock` | the lock `flock` takes in the cron line |
| `sweep-tick.off` | the kill switch: when it exists the run is dry even with `--apply` |
| `sweep-events.json` | (read only) the stage clock events, `--events FILE`; made by the caller, never by this tool |
| `sweep-state.json` | (live only, any path given by `--state`) the keys already written, `ticket:hour:kind:value` |
| `logs/` | the cron line writes `logs/sweep-tick.out`; the tool never creates it |

The env `BIFROST_SWEEP_OFF=1` is the same switch.

## Install (by hand; the tool installs nothing)

    python3 tools/sweep_tick.py --print-cron --state-dir STATE [--events FILE] [--python PATH] [--checkout DIR] [--logs-dir DIR]

It prints two lines and writes nothing: a comment with `mkdir -p LOGS` (run it once) and the hourly line:

    17 * * * * flock -n STATE/sweep-tick.cron.lock python3 CHECKOUT/tools/sweep_tick.py --state-dir STATE --events STATE/sweep-events.json >> LOGS/sweep-tick.out 2>&1

The line carries `--events` (default `STATE/sweep-events.json`, made by whoever has the events) and never `--apply` or `--state`. Minute 17 is off the feed's minutes (3, 8, 13) and the merge tick's (7). The tower crontab, python and timezone are NOT CHECKED here. If the tower already has a job that does the same hourly sweep, the two lines must never both run.

## Build and QA readers (row 2015)

`--build-results FILE` (default `STATE/build-results.json`): the named-test results of the Build tickets, the file `tools/build_progress_tick.py` reads (`{"<ticket>": {"named": [...], "results": {...}, "hour": n, "history": [...]}}`), read once per run, regular file only, at most 8 MiB. Who makes it is NOT CHECKED (another row). A missing file, a bad file or a ticket with no entry leaves the Build rungs NOT CHECKED. The cron line carries `--build-results` only when you give it.

- Build: the rungs at hours 0, 2 and 4 pass when the ticket has an entry; hour 5 (`movement`) is a fail when the count did not rise and no verdict at a baseline.
- QA: the head is `gh_state.head_sha` of the row and the results are the newest line of each check in the row field `qa` on that head. Hours 2 and 3 are a fail when `test_honesty`, `scope` or `ci` has no result (or `not checked`); when all three have one there is no verdict, because whether `read` or `by_eye` is also owed is not on the row (NOT CHECKED). A ticket whose `qa` field is not written yet (no `qa_tick --apply`) reads as no results, so hours 2 and 3 fail. Whether live rows carry `gh_state.head_sha` is NOT CHECKED.
- Still read only: nothing is written, `ALLOWED` stays empty. `merge_queue` and `cut` stay NOT CHECKED (another row). With `--verbose`: `sweep gather T build_progress count=N last=M` and `sweep gather T checks head=HEAD8 results=N`.

## Shadow phase

Install the line above, with no `--apply`. While no gather reader exists, exit 2 is the EXPECTED shadow result for any ticket that meets a rung (and for a ticket with no clock event). Read `sweep-tick.out` for 3 runs in a row that match that: no traceback, no NOT CHECKED line the code could have read, and the `would_write` items (none today) match what a person expects at that hour. Shadow is the whole of release 1: a person rules the switch to live.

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
| 2 | anything NOT CHECKED: KV not reachable, an unread gather, a missing clock, an events file that is not read, a row outside the rules, a failed write, anything that raises (the KV, the rows, the runner), `--apply` without `--state` |

## NOT CHECKED

The live KV, the tower crontab and timezone, a tower sweep already doing the job, who makes the events file and what feeds it, the row field that holds the stage 0 entry time (`entered` is assumed and nothing writes it), and every gather and verify reader.

## Flag messages

Row NEW-N11b. A rung that fails becomes one message per recipient (`engine/bifrost/sweep_flags.py`). The recipients of a rung are the names in its `escalate` list in `engine/rules/sweep.json`; the job rungs (the branch rung) go to the row `owner`; a stage 0 or 1 intake failure goes to the row owner, one message per intake flag a, b or c. The text is the reason, the ticket and `before the next sweep`.

**Dry (the default).** When the report has a fail, the run prints, BEFORE the summary line, one line per message and one count line, and sends nothing:

    sweep flag would send to <to>: <text>
    sweep flags messages=N sent=0 shadow=True

The summary line `sweep tick visits=...` is unchanged and still the last line. A run with no fail prints neither line.

**Live.** A person types both flags into the crontab line, never printed by `--print-cron`:

    python3 tools/sweep_tick.py --state-dir STATE --events STATE/sweep-events.json --send-outbox FILE --requester ID >> LOGS/sweep-tick.out 2>&1

FILE is any outbox file (its own file by default; whether it is shared with the ready-fix and rework notes is a ruling for a person). ID is the requester that signs the messages: NOT CHECKED which id exists on the tower, no default. Each message is one `notifier.notify` with the sender `ready_fix_tick.wo_sender(ID)`; one message per flag, recipient and Dubai day, and a `once` flag once ever. The line is `sweep flags messages=N sent=N duplicate=N failed=N no_lead=N invalid=N shadow=False`. One flag without the other is `NOT CHECKED: --send-outbox needs --requester` (or the reverse), exit 2; a bad `--requester` is `REFUSED`, exit 1. `--apply` and `--send-outbox` are independent; the send writes nothing to the KV and `ALLOWED` stays empty.

**Kill switch.** `STATE/sweep-tick.off` or `BIFROST_SWEEP_OFF=1` covers the send even without `--apply`: `sweep tick: kill switch set, flags not sent`, no file opened, no sender called, the would-send lines still print.

**The 3 dry runs to read first.** Before a person adds the live flags, read `sweep-tick.out` for 3 dry runs in a row: every `would send to` line has the recipient and text a person expects, none has a recipient that is wrong, and no `NOT CHECKED` line is one the code could have read.

**What NOT CHECKED says.** `NOT CHECKED: --send-outbox <reason>` = the file is a folder, a FIFO, a symlink, a blank path, `:memory:`, a `file:` name, not sqlite, in a folder that is missing or cannot be written, or locked: nothing sent. `ticket T: flag K not sent to <to>` = the sender failed, the note stays pending and the same Dubai day's next run sends it again; Jarvis and Wanda get a `send failed` copy. `flag K has no recipient` = no `to` (a job rung whose row has no owner), never dropped. `<n> sweep notes of an earlier day are still pending` = counted, not resent. Each of these is exit 2.

**Reachability limit.** Only the intake and branch rungs can be read today (the KV rows hold their facts); every other rung has no reader, so it gives NOT CHECKED and no message. The live `wo.py send` on the tower is NOT CHECKED here; the tests use a fake sender.

## Red marker orders (`--board-outbox FILE`, row NEW-N11c)

A person gives the flag by hand; `--print-cron` never carries it. The Build hour 5 rung (`verify` movement, fail event `BUILD_STOPPED`) is the only rung that makes a ticket red; any other failed rung, a pass, a not checked and a log-only rung give no order.

- Without the flag (dry): one line `sweep marker would queue red <ticket>` per order, before the summary line; no file is opened or made. A `clear` needs the file, so a dry run lists red orders only.
- With the flag, and no kill switch (`STATE/sweep-tick.off` or `BIFROST_SWEEP_OFF=1`, read first, with or without `--apply`): the orders are queued into FILE only (a sqlite file made by `notifier.open_outbox`), then `sweep markers orders=N queued=N shadow=True`. The KV is not written, nothing is sent and the board is not called. With the kill switch the lines say `would queue` and `queued=0`.
- Order keys: `BOARD_SET:<ticket>:marker:red:<ts of the stage clock>` and `BOARD_SET:<ticket>:marker:clear:<id of the red row>`. The key makes a rerun of the same hour the same row (`queued=0`).
- The clear rule: a ticket whose newest marker order in FILE is `red` and whose engine stage is no longer 2 (it left Build) gets ONE `clear`. The KV has no event log, so this is read from the stage, not from a passing entry check.
- A file that is a directory, a FIFO, a symlink, not sqlite, in a folder that does not exist, over 64 MB or locked: `NOT CHECKED: --board-outbox <reason>`, exit 2, nothing queued. A failed queue: `NOT CHECKED: ticket T: marker order not queued (<reason>)`, exit 2, the other orders still queued. A stage clock that is not read: `NOT CHECKED: ticket T: no stage clock for the marker order`.
- Sending is `tools/board_apply.py --marker-field ID` (see `docs/board-apply-install.md`). NOT CHECKED: the real board field.
