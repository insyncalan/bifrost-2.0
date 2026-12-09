# Sweep tick: install and operate (G11, row 1915)

`tools/sweep_tick.py` is the hourly caller of `engine/bifrost/sweep_runner.py`. The runner and `engine/rules/sweep.json` are unchanged: what a rung does lives in sweep.json.

## What one run does

1. Takes a non-blocking lock (`sweep-tick.lock`). A held lock: one line, exit 0, the KV is not opened.
2. Opens the KV ledger with `kv_ledger.cli_open("sweep-tick")`. Not reachable: its one NOT CHECKED line, exit 2, no other store.
3. Reads the rows and makes the tickets: the engine stage, `"4R"` for a row whose `sub_state` is `rework`, `entered` from the row field of that name when it is a whole number, `closed_by_hand` when the row field is exactly `true` or the ticket is listed in `STATE/closed-by-hand.jsonl` (row 2166; any other non-empty value is a NOT CHECKED line). A row key that is not a whole number without a leading zero (`12.5`, `row-12`, `012`, ` 12`) is listed `NOT CHECKED: row key ... is not a ticket number` and is not swept (row 2190). A row outside the stage rules is listed NOT CHECKED and the others still run.
4. Calls `sweep_runner.run` once, dry (`live=False`, no writer). Prints one line per ticket and a last line:
   `sweep tick visits=N waiting=N pass=N fail=N not_checked=N would_write=N shadow=True`
5. A gather or verify that raises is listed `NOT CHECKED: ticket T: ... raised ...`; that ticket is skipped, the next is still swept.

**Stage clocks come from `--events FILE`.** The KV row has no event log, so `tools/sweep_events.py` (row 1996, see "The events file" below) or the caller makes a json list of `{"ticket": "<n>", "event": "<NAME>", "ts": <whole seconds>}` (the events of the stage clocks in `sweep.json`: for example `BUILD_ENTRY_CHECKED` for stage 2). The file is read only, at most 8 MB. With it, a ticket with a clock event for its stage has an hour and meets its rung. Without `--events`, or when the file is missing, too big, too deeply nested, not a json list, or has bad entries (each is listed `NOT CHECKED: --events ...`, exit 2), the tickets with no clock event are `no stage clock start`, NOT CHECKED. Stage 0 counts from the row field `entered` (a whole number of 0 or more) when a tool has written it; no tool does today, so stage 0 is NOT CHECKED. With no gather or verify passed, the tool reads the KV rows only (no GitHub): `intake_check` (flags and not-checked facts of the ticket; with no bodies or board file it is never clean, so NOT CHECKED) and `branch_exists` (row 2129: the branch `row-<ticket>` in the stored Dum-E copy of the repo refs, `--refs FILE`, default `STATE/branch-refs.json`, a json object whose keys are branch names (PROPOSED shape, not ruled); the branch is there = true; not there = NOT CHECKED, never fail (ticket AP3, PM ruling Q2), with or without a PR number; no copy (the tick prints `no refs copy at <path>`), an empty copy `{}`, a copy that is not a json object or a bad file = not read, NOT CHECKED; a branch in the copy shows it existed when the copy was taken, not that it exists now (the copy can be stale); no gh call). The PR number of the row is read to catch a contradictory row: `pr`, `gh_state.pr` or `live_gates.pr`, each a whole number above 0; two different numbers = not read, NOT CHECKED even when the branch is there; a malformed value (a string, a bool, 0, a negative or a fraction) is a conflict, not ignored. Every other gather (`build_progress`, `checks`, `merge_queue`, `cut`) and verify returns "not read" (each reader is its own row), so that ticket is NOT CHECKED, never a pass. The `sweep gather T <name> ...` lines print only with `--verbose`; without it the shadow output lists the rest (the first 50 lines of each kind, then a count and the reasons).

Even a dry run creates `sweep-tick.lock` in the state dir (a local file made by flock). A state dir the run cannot write is `NOT CHECKED: cannot take the lock ...`, exit 2.

## State folder (`--state-dir`, must exist)

| File | What |
| --- | --- |
| `sweep-tick.lock` | the run's own lock |
| `sweep-tick.cron.lock` | the lock `flock` takes in the cron line |
| `sweep-tick.off` | the kill switch: when it exists the run is dry even with `--apply` |
| `sweep-events.json` | (read only) the stage clock events, `--events FILE`; made hourly by `tools/sweep_events.py --write`, never by this tool |
| `sweep-state.json` | (live only, any path given by `--state`) the keys already written, `ticket:hour:kind:value` |
| `logs/` | the cron line writes `logs/sweep-tick.out`; the tool never creates it |

The env `BIFROST_SWEEP_OFF=1` is the same switch.

## Install (by hand; the tool installs nothing)

    python3 tools/sweep_tick.py --print-cron --state-dir STATE [--events FILE] [--cut FILE] [--repo DIR] [--python PATH] [--checkout DIR] [--logs-dir DIR]

It prints two lines and writes nothing: a comment with `mkdir -p LOGS` (run it once) and the hourly line:

    17 * * * * flock -n STATE/sweep-tick.cron.lock python3 CHECKOUT/tools/sweep_tick.py --state-dir STATE --events STATE/sweep-events.json >> LOGS/sweep-tick.out 2>&1

With `--cut FILE --repo DIR` the line carries both after `--events` (the stage 5 cut reader, row 2135):

    17 * * * * flock -n STATE/sweep-tick.cron.lock python3 CHECKOUT/tools/sweep_tick.py --state-dir STATE --events STATE/sweep-events.json --cut CUT.json --repo REPO >> LOGS/sweep-tick.out 2>&1

The line carries `--events` (default `STATE/sweep-events.json`, made by whoever has the events) and never `--apply` or `--state`. Minute 17 is off the feed's minutes (3, 8, 13) and the merge tick's (7). The tower crontab, python and timezone are NOT CHECKED here. If the tower already has a job that does the same hourly sweep, the two lines must never both run.

## Build and QA readers (row 2015)

`--build-results FILE` (default `STATE/build-results.json`): the named-test results of the Build tickets, the file `tools/build_progress_tick.py` reads (`{"<ticket>": {"named": [...], "results": {...}, "hour": n, "history": [...]}}`), read once per run, regular file only, at most 8 MiB. It is made by `tools/build_results.py` (row N3a, `docs/build-results-install.md`) from the stage clock events, the ticket bodies and the junit.xml of the QA run folder; the file is written only with `--write`, typed by a person, and its cron line has no `--write`. A missing file, a bad file or a ticket with no entry leaves the Build rungs NOT CHECKED. The cron line carries `--build-results` only when you give it.

- Build: the rungs at hours 0, 2 and 4 pass when the ticket has an entry; hour 5 (`movement`) is a fail when the count did not rise and no verdict at a baseline.
- QA: the head is `gh_state.head_sha` of the row and the results are the newest line of each check in the row field `qa` on that head. Hours 2 and 3 are a fail when `test_honesty`, `scope` or `ci` has no result (or `not checked`); when all three have one there is no verdict, because whether `read` or `by_eye` is also owed is not on the row (NOT CHECKED). A ticket whose `qa` field is not written yet (no `qa_tick --apply`) reads as no results, so hours 2 and 3 fail. Whether live rows carry `gh_state.head_sha` is NOT CHECKED.
- Still read only: nothing is written, `ALLOWED` stays empty. With `--verbose`: `sweep gather T build_progress count=N last=M` and `sweep gather T checks head=HEAD8 results=N`.

## Ready to Merge, Rework and Merged readers (row 2016)

- `merge_queue` (stage 4 and "4R"): the run reads the row AGAIN (`kv.get`) and gathers `{stage, pr}` (stage = the engine stage, "4R" for `sub_state` rework; pr = the one PR number of the row or none). A failed or missing read, or a row outside the stage rules, is not read. `left_stage` is False while the fresh stage is 4 or "4R" (so the rungs at hours 2, 4 and 6 and the rework rungs at 2 and 4 report `fail` for a ticket still not merged, as the design says; dry: the escalation is only listed) and True when the row has moved on. The Mergify queue state is NOT read (GitHub): the verbose line says `queue: not read`.
- `cut` (stage 5, hour 1 and later): `--cut FILE` is the cut file of `tools/cut_run.py` (a stage 5 ticket is read against it) and `--repo DIR` is the git checkout that holds the cut tag. Both are made absolute, both default to none (the rung stays NOT CHECKED until a person adds them to the cron line; where `cut.json` and the checkout live on the tower is NOT CHECKED). The cut counts only when `ubuntu` is `pass`, it is not skipped and its tag is `vN.N.N`. The merge sha is the row's `gh_state.merge_sha` (40 hex; whether live rows carry it is NOT CHECKED; none = not read). Git runs only through `in_tag.check_tag`, once per ticket per run, timeout 60 seconds; a git error, a missing sha or a not-checked answer is not read. `not_left_out_of_a_cut` is False when the sha is in the cut tag and the row is still Merged (left out) and True when it is not in this cut yet.
- Row 2208: `issue-comments.json` carries a top-level integer `written` (epoch seconds, written by `tools/sweep_comments.py`); a file with no marker, a hostile marker (not a positive int, in the future) or older than 180 minutes (`COMMENTS_MAX_AGE`, 3 times the hourly writer) is NOT CHECKED with one line naming the file and its age, rc 2, and the rung is not read from it. The age is the marker, never the file's mtime.
- The stage 5 hour 0 rung (`done_check_passes`, gather `donecheck`, row 2134): `--comments FILE` is a json object `{ticket: [comment body, ...]}` (oldest first), a stored copy of the issue comments (default `STATE/issue-comments.json`, a regular file of at most 8 MiB, read once per run; a bad file is one `NOT CHECKED: --comments PATH: <reason>` line, exit 2; a missing file is one `NOT CHECKED: --comments PATH: missing` line, exit 2 when the path was named with `--comments`, and exit unchanged when only the default path missing (nothing writes it yet, so the hourly dry run is not an error); no crash; never in the cron line; no gh call). The newest done-check line of the ticket decides: a line starting `APPROVE-DONECHECK` that has the bare ticket id as the first token after it is `pass`, one starting `NOT-COMPLETE-DONECHECK` is `fail`; no such line, another ticket's id, a sha-first line or no stored copy is NOT CHECKED. Nobody writes `STATE/issue-comments.json` today (tower read 06-12 22:3x by Jarvis: no such file in state/bifrost-ticks-main, no crontab line with `issue-comments`, no tool in the tower tools dir mentions it), so live the rung is NOT CHECKED until a producer exists (a separate row).
- With `--verbose`: `sweep gather T merge_queue stage=S pr=N queue: not read` and `sweep gather T cut tag=TAG in_tag=yes|no`. The cron line carries `--cut` and `--repo` only when you give them.

## The events file (`tools/sweep_events.py`)

    python3 tools/sweep_events.py --out STATE/sweep-events.json [--write]
    python3 tools/sweep_events.py --print-cron --state-dir STATE [--python PATH] [--checkout DIR] [--logs-dir DIR]

It reads the KV rows and the engine stage event log (the stream `ENGINE_EVENTS`) and makes the list `sweep_tick` reads: one `{ticket, event, ts}` per ticket at stage 1 to 5, `event` the first name of the stage's `clocks` in `engine/rules/sweep.json`, `ts` the move into the engine stage (a move inside a stage, such as KV 3 to 4 to 5, does not restart it; events of the actor `stage-renumber` are never a clock). The stage 4R clock is `merge_failed_seen.at` of the row (iso text with an offset); a row moved with a `rework_job` has none and is NOT CHECKED. A clock it cannot read is `NOT CHECKED: ticket T: ...` and no entry, never a guessed time. Stage 0 counts from `entered`, which no tool writes: NOT CHECKED. It is read only; dry is the default, `--write` replaces the file whole (temp file, `os.replace`, mode 0600); an `--out` that is a link, folder, FIFO or device is REFUSED. An unreadable log or KV is one NOT CHECKED line, exit 2, and the old file is kept. `--print-cron` prints the `mkdir -p` comment and `12 * * * * timeout -k 10 300 flock -n STATE/sweep-events.cron.lock python3 CHECKOUT/tools/sweep_events.py --out STATE/sweep-events.json --write >> LOGS/sweep-events.out 2>&1` (minute 12, before the sweep at 17); it installs nothing. The heartbeat job is `sweep_events` (3600 s). NOT CHECKED here: whether the stream `ENGINE_EVENTS` exists on the tower and `ledger_guard` publishes to it (without it every ticket is NOT CHECKED and the sweep stays as it is today), the tower python with nats-py, how many rows have no event, the crontab.

## Shadow phase

Install the line above, with no `--apply`. While no gather reader exists, exit 2 is the EXPECTED shadow result for any ticket that meets a rung (and for a ticket with no clock event). Read `sweep-tick.out` for 3 runs in a row that match that: no traceback, no NOT CHECKED line the code could have read, and the `would_write` items (none today) match what a person expects at that hour. Shadow is the whole of release 1: a person rules the switch to live.

## The single live command

Typed by a person into the crontab, never printed by the tool:

    python3 tools/sweep_tick.py --state-dir STATE --apply --state STATE/sweep-state.json >> LOGS/sweep-tick.out 2>&1

The kill switch is read first, and the state file is read or created only after the lock is held: with the switch set no state file is read or created and no write happens (the lock file is still created). `--apply` without `--state` prints `NOT CHECKED: --apply needs --state`, exit 2, nothing written. **FIELD NOT RULED (invented default; ALLOWED ships EMPTY so nothing is written): needs a ruling and an owner.** The row field `sweep` that an allowed write would set has no other user and holds one marker per ticket.

Every write goes through `guard.write` of the one opened ledger, once per key. The set of writes allowed is `ALLOWED` in the tool and ships EMPTY: any item it does not cover (and every `fail` item) is listed NOT CHECKED and not written. Filling it is a decision for a person, with the row field the write sets. Roll back: create `STATE/sweep-tick.off`, or remove the line.

## Step 2 proof (tick 23, row 2267)

Step 2 of the flip (plan step F-10, "add BUILD_STOPPED to ALLOWED") is a list given on the live line, never an edit of `ALLOWED` in the tool (it ships EMPTY, and a live run with no list is `NOT CHECKED: --apply needs an explicit ALLOWED list`, exit 2, nothing written). The names are pending a ruling (the `sweep` field is NOT RULED, see above); Wanda owns the cron line.

The exact step-2 `--allowed` text:

    --allowed act:baseline,act:measure,log:BUILD_PROGRESS_MEASURED,log:BUILD_STOPPED,log:QA_TIMEOUT

A `fail` item is never written, even when named: BUILD_STOPPED and QA_TIMEOUT are fail events, so naming them writes nothing (0 guard calls); the red marker and the escalation messages go by `--board-outbox` and `--send-outbox`. Only `act:` and `log:` items can be written.

Proof command (by hand, on the tower; `kv-read` is `~/bin/kv-read`, not in this repo): list the stage 2 rows and check that each row has open work, none wrongly stopped.

    kv-read list 2

Kill switch, read first, forces dry even with `--apply` and the step-2 list:

    touch STATE/sweep-tick.off

The env `BIFROST_SWEEP_OFF=1` is the same switch. The pin is `python3 -m unittest engine.tests.test_tick23_sweep_step2_pin -v`.

## Exit 0 with a NOT CHECKED line (a LIMIT, row 2190)

Exit 0 can come with a `NOT CHECKED:` line, and it stays so by ruling (Romanoff PM 07-12): when no stage 5 ticket needs the comments file, a missing default `STATE/issue-comments.json` prints `NOT CHECKED: --comments ...: missing` and the exit is 0 (a file named with `--comments` and missing is exit 2). A rung that fails is also exit 0: the tick ran; the failure is in the `sweep ... fail` line, the flags and the markers. The heartbeat counts exit 0 and 1 as ok. Read the lines, not only the exit code.

## Stale inputs (row 2190)

- The events file: an entry older than the ticket's stage entry, or with no `entered` and `written`, is NOT CHECKED for that ticket (rows 2168, 2233).
- The comments file: a comment made before the row's `entered` (the ticket moved into Merged after it) does not count; with no other counted line the done-check verdict is none, NOT CHECKED. A comment with no readable `created_at` or by an author outside `engine/rules/donecheck.json` never counted.
- The cut file: a cut with no readable `when` (ISO text with an offset, or whole seconds), or made before the row's `entered`, is NOT CHECKED for that ticket, never a pass.
- A QA result written as `NOT CHECKED` or `Not checked` is the same as `not checked`: the blocking checks rung fails on it.
- `engine/rules/sweep.json` is checked on load: rungs a non-empty list; each rung with text `gather`, `verify` and `act`, a whole-number or `4R` stage and a whole-number or `{every, from}` hour; no two rungs with the same stage and hour; `clocks` an object of lists of event names; `skip` a non-empty list of known names. Anything else is `NOT CHECKED: sweep.json: <why>`, exit 2, nothing swept.
- The kill switch (`BIFROST_SWEEP_OFF`) fails closed: unset, empty or `0` is off, any other value (`1`, `true`, `yes`, ` 1`) is on.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | swept, or the lock was held, or nothing in scope |
| 1 | REFUSED before anything ran: bad arguments, `--state-dir` not a folder, `--state` not a json object file (too big, too deeply nested or not a regular file is the same) |
| 2 | anything NOT CHECKED: KV not reachable, an unread gather, a missing clock, an events file that is not read, a row outside the rules, a failed write, anything that raises (the KV, the rows, the runner), `--apply` without `--state` |

## NOT CHECKED

The live KV, the tower crontab and timezone, a tower sweep already doing the job, whether the events file maker (`tools/sweep_events.py`) has its stream and is installed, the row field that holds the stage 0 entry time (`entered` is assumed and nothing writes it), and every gather and verify reader.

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

- Without the flag, or with the flag and no `--apply` (row 2190, ruled: a dry run makes no file but the lock): one line `sweep marker would queue red <ticket>` per order, before the summary line; no file is opened or made (with the flag and no `--apply` the summary line says `queued=0`). A `clear` needs the file, so a dry run lists red orders only.
- With the flag, `--apply` and no kill switch (`STATE/sweep-tick.off` or `BIFROST_SWEEP_OFF=1`, read first): the orders are queued into FILE only (a sqlite file made by `notifier.open_outbox`), then `sweep markers orders=N queued=N shadow=True`. The KV is not written, nothing is sent and the board is not called. With the kill switch the lines say `would queue` and `queued=0`.
- Order keys: `BOARD_SET:<ticket>:marker:red:<ts of the stage clock>` and `BOARD_SET:<ticket>:marker:clear:<id of the red row>`. The key makes a rerun of the same hour the same row (`queued=0`).
- The clear rule: a ticket whose newest marker order in FILE is `red` and whose engine stage is no longer 2 (it left Build) gets ONE `clear`. The KV has no event log, so this is read from the stage, not from a passing entry check.
- A file that is a directory, a FIFO, a symlink, not sqlite, in a folder that does not exist, over 64 MB or locked: `NOT CHECKED: --board-outbox <reason>`, exit 2, nothing queued. A failed queue: `NOT CHECKED: ticket T: marker order not queued (<reason>)`, exit 2, the other orders still queued. A stage clock that is not read: `NOT CHECKED: ticket T: no stage clock for the marker order`.
- Sending is `tools/board_apply.py --marker-field ID` (see `docs/board-apply-install.md`). NOT CHECKED: the real board field.
