# Exit tick: install and operate (G11, row 1926)

`tools/exit_tick.py` is the caller of `engine/bifrost/exit_driver.drive_exit`. `tools/exit_tick_run.py` is the scheduled wrapper (built like the merge tick and the ready tick). Neither decides anything: the checks are `exit_check`'s, the event and the job are the driver's.

## What one tool run does

1. Reads the tickets file (`--tickets`): `{"<ticket>": {"stage": 2, "ready_for_qa": {head, pr, ticket, actor, time}, "builder": "<lead>"}}`. Only a ticket at stage 2 with a Ready for QA signal is driven; any other is not looked at (0 facts read, 0 events).
2. Reads the facts file (`--facts`): `{"<ticket>": <exit_check facts>}`. A ticket with no facts, or facts whose `head` is not a full 40-hex sha, is NOT CHECKED, never a pass.
3. Reads the done file (`--done`): a json list of `[ticket, head]` pairs. A pair in it is not checked again.
4. Runs the driver. Dry is the default: nothing is written, the done file is not changed.
5. Prints a `NOT CHECKED: ticket <t>: <why>` line per ticket not checked, one line per event and job, and ONE summary line (the wrapper sees only stdout):
   `exit_tick tickets=<n> checked=<n> jobs=<n> written=<n> not_checked=<n>`

A failed check gives the builder ONE job of kind `exit_check_failed`. A fail with no builder named still gives the BUILD_EXIT_CHECKED event, no job, and the ticket is listed NOT CHECKED ("no builder named"). Exit 0 = ok or nothing to do, 2 = anything NOT CHECKED, REFUSED or a bad argument.

## The writer and the dry default

The writer is named: `tools/exit_tick.py --runlog FEED_RUN_LOG --db LEDGER` (row 1968; `--db` alone is a usage error, exit 2, and `--apply` also needs `--done`). `ledger_writer` writes the BUILD_EXIT_CHECKED event through `ledger.submit` and the builder job through `outbox_job_writer` (ONE ledger outbox row per ticket and head, nothing sent, never wo.py). An `--apply` run that names it (`--runlog FEED_RUN_LOG --db LEDGER`, plus `--done`) prints `exit_tick writer=ledger-event+outbox-job` before the summary; a dry run prints only the summary line.

Dry is still the default. With no writer named (no `--db`, none injected) `--apply` writes nothing and exits 2 with
`REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named`.

The run log file must exist first: a missing --runlog stops exit_facts with the named line 'NOT CHECKED: the run log file <path> does not exist, nothing written' (exit 2); any other unreadable source keeps the generic 'a source could not be read (<error name>)' line. A dry run needs DIR/exit-bodies.json from an earlier --apply run (or --bodies FILE): without it the run says 'NOT CHECKED: <path> does not exist: a dry run never writes it, make it once with --apply (typed by a person) or give --bodies FILE'. A ticket body that cannot be read says why when the reader's own ValueError text is the reason (dume_store exit N, no body in the stored document, blank body).

The wrapper `exit_tick_run.py` passes no `--db` and no `--runlog` unless you give the mode flags (see Three modes below), and the line it builds never carries `--apply`, so a wrapper `--apply` is still REFUSED, exit 2.

The delivery of the job to the lead is NOT CHECKED: no sender is read here.

## Three modes

| Mode | Wrapper flags | Command the wrapper builds | Writer |
| --- | --- | --- | --- |
| `--tickets` (old) | none, or `--tickets FILE` | `exit_tick.py --tickets T --facts F --done D` | none: an allowed `--apply` ends `REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named`, exit 2 |
| `--db` | `--runlog FILE --db FILE` | `exit_tick.py --runlog R --db B --facts F --done D` | the sqlite ledger file |
| `--kv` (the live mode, `docs/row-state-stores.md`) | `--runlog FILE --kv [--outbox FILE]` | `exit_tick.py --kv --runlog R --facts F --done D --outbox O` | the live KV ledger and the outbox file (default `STATE/exit-outbox.db`) |

With `--runlog` the tool makes its own tickets from the feed run log, so no `exit-tickets.json` file is needed and none is built (a second producer would be a second copy of the stage and signal rules). `--runlog` replaces `--tickets`. Bad mixes are REFUSED, exit 2, nothing run and nothing logged: `--kv` with `--db`; `--runlog` without `--kv` or `--db`; `--kv` or `--db` without `--runlog`; `--runlog` with `--tickets`; `--outbox` without `--kv`. The dry and the apply command differ only by `--apply`. The 3 clean dry runs gate, the stop file and the lock are the same in every mode.

`--kv` needs the tower python (`~/wo/venv/bin/python`, which has nats-py): give it with `--python`. The path of the feed run log on the tower is NOT CHECKED: the tower owner names it at install.

The chain: `exit_facts` writes `STATE/exit-facts.json` (hourly at minute 9, see `docs/exit-facts-install.md`), then `exit_tick_run` reads it (hourly at minute 14). `tools/exit_facts_run.py` (row 2139) makes the bodies file `STATE/exit-bodies.json` for `exit_facts --bodies`, and the feed run log with the READY_FOR_QA lines is written by `tools/feed_events.py --run-log FILE`. A ticket with no signal, no body or no actor and time stays NOT CHECKED and no pass is possible.

The `--apply` rule: the wrapper never turns anything live. `--apply` is REFUSED until the run log ends with 3 clean dry runs, only a person types `--apply` into a crontab, and `--print-cron` never prints it.

The KV field that holds the Ready for QA signal is NOT CHECKED: no row field of that name is read or written in `engine/` or `tools/`. In the old mode the ticket list is a file made by whoever reads the board and GitHub (the PR facts collector is `tools/gh_facts_collect.py`).

## The KV move (`--kv`, row NEW-N1a)

`exit_tick.py --kv --runlog FEED_RUN_LOG [--facts FILE] [--done FILE]` reads the live KV (bucket ITEMS) instead of the sqlite ledger: the tickets at engine stage 2 and their builder (the row field `builder`) come from the KV rows, the Ready for QA signal stays the feed run log. It takes neither `--db` nor `--tickets` (`REFUSED: --kv needs --runlog and takes neither --db nor --tickets`, exit 2, the KV is not opened). Run it on the tower python.

Dry (the default) reads the KV and writes nothing: no move, no outbox file, no done file; the lines say `would write`.

With `--apply` (it needs `--outbox FILE` and `--done FILE`, else REFUSED, exit 2): a passed check is ONE guarded KV move 2 -> 3 (the row is at stage 3 with sub_state qa), taken at the revision that was read; the pair (ticket, head) goes to the done file only after the move was applied. A move that did not happen (not applied, the row changed, the guard refuses) is `NOT CHECKED: ticket <t>: ...`, exit 2, and the head is taken again next run. A failed check moves nothing (the row stays at 2) and writes ONE job row `EXIT_CHECK_JOB` per ticket and head into the `--outbox` file.

Not checked: whether the tower guard allows the move 2 -> 3 for this tool, whether the stage event of the move is published, and the path of the outbox-only file on the tower. The wrapper and the cron chain for `--kv` are a later row.

## The wrapper (`exit_tick_run.py`)

State folder `DIR` (`--state-dir`, must exist). A relative `--state-dir`, `--tickets`, `--facts` or `--logs-dir` is made absolute against the working folder of the wrapper itself (`os.path.abspath`) before anything is done, because the tool is started with its working folder set to the checkout and would otherwise read another folder; the run line, the log, the lock and the printed cron line all use the absolute path. A folder that does not exist is REFUSED (exit 2). Cron should still be given an absolute path.

| File | What |
| --- | --- |
| `exit-tickets.json`, `exit-facts.json` | the inputs above (`--tickets`, `--facts` move them); made by someone else |
| `exit-done.json` | the done pairs |
| `exit-tick.stop` | the kill switch: present (any content) = nothing runs |
| `exit-tick-runs.jsonl` | the run log, one json line `{ts, mode, rc, summary}` per run |
| `exit-tick.lock`, `exit-tick.cron.lock` | the run's own lock, the lock `flock` takes in the cron line |
| `logs/` | where the cron line writes `exit-tick.out` (you make it: `--print-cron` prints the `mkdir -p`) |

Order of a run: (1) stop file: `exit-tick-run stopped: <stop file path> is present, nothing run`, logged as mode `stopped`, exit 0; (2) `--apply` without 3 clean dry runs at the end of the log: `REFUSED: --apply needs 3 clean dry runs in a row`, exit 2; (3) lock held: `exit-tick-run busy: another run holds the lock, nothing done`, exit 0; (4) the tool; (5) the tool's REFUSED and NOT CHECKED lines, then
`exit-tick-run <date time Dubai> tickets=<n> checked=<n> jobs=<n> written=<n> not_checked=<n> exit=<code>`
A crash, a timeout, an exit code other than 0 or 2, or no summary line: `NOT CHECKED: exit_tick did not run (<reason>)`, counts `-`, exit 2. A clean dry run = mode dry and rc 0; the 3 must be the last 3 lines of the log (a stopped, apply or failed run breaks the streak).

## Hostile files

Every file either tool opens (`--tickets`, `--facts`, `--done`, the lock, the run log) is checked with `lstat`, opened with `O_NONBLOCK|O_NOFOLLOW` and checked again with `fstat`: only a regular file is used. A FIFO cannot hang a run, a symlink or a folder is refused (an input: `NOT CHECKED: ... not read`, exit 2; the lock: `NOT CHECKED: exit_tick did not run (lock file cannot be opened)`, exit 2, the run line; the log: not clean for the 3-run gate, and a write that fails is `NOT CHECKED: run log <path> not written`, exit 2). An input file is read up to 8 MiB; bigger, bad UTF-8, or json nested too deep is NOT CHECKED, never a traceback. The 3-clean-runs check reads only the last 1 MiB of the log (bad bytes or nested json in the last 3 lines = not clean). A `--done` path that does not exist is empty; one that exists and is a folder, a FIFO, a symlink (dangling or not) or a device such as `/dev/null` is NOT CHECKED, nothing driven (so a head is never written twice). The driver is called once per ticket: a ticket whose data makes it raise (malformed facts) is `NOT CHECKED: ticket <t>: ...`, exit 2, and the other tickets still run. Every printed line is escaped (a lone surrogate or a control character cannot raise or forge a summary line). A read-only state folder, or any crash the code does not name, ends `NOT CHECKED: exit_tick did not run (<reason>)`, the run line with `-` counts, exit 2.

## Install (by hand; the tool installs nothing)

    python3 tools/exit_tick_run.py --print-cron --state-dir STATE [--python PATH] [--checkout DIR] [--logs-dir DIR] [--runlog FILE --kv|--db FILE] [--outbox FILE]

It prints two lines and writes nothing: the `mkdir -p LOGS` comment (run it once) and the hourly line (minute 14, off the feed's minutes and the other ticks). The line starts the run under `timeout -k 10 600` (SIGTERM at 600 s, SIGKILL 10 s later), so a hung run cannot pile up; the wrapper's own `--timeout` for the tool defaults to 540 s, inside that:

    14 * * * * timeout -k 10 600 flock -n STATE/exit-tick.cron.lock python3 CHECKOUT/tools/exit_tick_run.py --state-dir STATE >> LOGS/exit-tick.out 2>&1

The live line (row 2139 part 2): the venv python, the one state folder `bifrost-ticks-main` (never the old `bifrost-ticks`), `--kv --runlog`, dry. It is what `exit_tick_run.py --print-cron --state-dir /home/x/wo/state/bifrost-ticks-main --python /home/x/venv/bin/python --checkout /home/x/bifrost-ticks-main --kv --runlog /home/x/wo/state/bifrost-ticks-main/feed-runlog.jsonl` prints (`/home/x` stands for the tower home; the feed run log path is the tower owner's, NOT CHECKED here):

    14 * * * * timeout -k 10 600 flock -n /home/x/wo/state/bifrost-ticks-main/exit-tick.cron.lock /home/x/venv/bin/python /home/x/bifrost-ticks-main/tools/exit_tick_run.py --state-dir /home/x/wo/state/bifrost-ticks-main --kv --runlog /home/x/wo/state/bifrost-ticks-main/feed-runlog.jsonl >> /home/x/wo/state/bifrost-ticks-main/logs/exit-tick.out 2>&1

Order to go live: the facts producer (`exit_facts_run`, `docs/exit-facts-install.md`), this line, 3 clean dry runs read back, then `--apply` only on Jarvis's word (typed by hand; no code path sets it).

## The cron pair for `--kv` (row 2341)

Two lines, in this order, on the tower. The facts line runs at minute 9 (`exit_facts_run`, `docs/exit-facts-install.md`), the exit tick at minute 14, so the facts file is 5 minutes old when the tick reads it, under the 30 minute limit (`MAX_AGE_MINUTES`) that locks `--apply`. The exit tick line, printed by `--print-cron` with `--kv --runlog` (`/home/x` stands for the tower paths):

    14 * * * * timeout -k 10 600 flock -n /home/x/wo/state/bifrost-ticks-main/exit-tick.cron.lock /home/x/venv/bin/python /home/x/bifrost-ticks-main/tools/exit_tick_run.py --state-dir /home/x/wo/state/bifrost-ticks-main --kv --runlog /home/x/wo/state/bifrost-ticks-main/feed-runlog.jsonl >> /home/x/wo/state/bifrost-ticks-main/logs/exit-tick.out 2>&1

It never carries `--apply`. If the facts file is older than 30 minutes at minute 14, fix the cron minutes here, never the 30 minute limit. The chain is pinned by `engine/tests/test_defect_2341_exit_chain.py` (a fresh pass moves a stage 2 row to 3 once; a facts file older than 30 minutes refuses `--apply`; a row with no READY_FOR_QA event or a head already in the done file is not moved). The crontab edit and the flip to `--apply` (after 3 clean dry runs) are Jarvis's, by hand. Not checked: the live crontab, the live KV and the age of the live facts file.

With the mode flags the line carries them after `--state-dir` (for example `--kv --runlog R`). The line never carries `--apply`. Going live (typing `--apply` into the crontab) is a person's decision, only after 3 clean dry runs and only with `--db` or `--kv` (a writer).

## Stop

`touch STATE/exit-tick.stop` stops every run (one line, nothing run); `rm` it to go on.

## NOT CHECKED

Not run against the live KV, Dum-E, wo.py, GitHub or the tower crontab; the tower python, timezone and crontab line are not checked. The wrapper writes a heartbeat (`heartbeat.JOBS` lists `exit_tick_run`, hourly at minute 14).
