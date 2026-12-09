# QA tick, read tick, reentry tick: install and operate (G11, row 1989, N7a)

`tools/qa_tick.py`, `tools/read_tick.py` and `tools/reentry_tick.py` are the three callers of the QA, read and reentry drivers. `tools/qa_tick_run.py` is the ONE scheduled wrapper for all three (built like the exit tick, see `docs/exit-tick-install.md`). The wrapper decides nothing: it builds the one command of a job, runs it, and logs one run line.

## What each tool does and which input it reads

| Job | Tool | Reads | Exit |
| --- | --- | --- | --- |
| `qa_tick` | `tools/qa_tick.py --kv --facts FILE [--gh-facts DIR] [--apply --state FILE]` | `qa-facts.json` (made by NEW-N7b, the producer row) and optionally a gh-facts folder made by `tools/gh_facts_collect.py` | 0, 1, 2 |
| `read_tick` | `tools/read_tick.py --kv [--facts-dir DIR] [--apply]` | the gh-facts folder (`--facts-dir`; the tool's own default is `~/wo/state/gh-facts`) | 0, 1, 2 |
| `reentry_tick` | `tools/reentry_tick.py --kv [--queue F] [--facts F] [--lead L --have N --limit N]` | `reentry-queue.json` and `reentry-facts.json` (each passed only when given or when it exists in the state folder). `--apply` adds `--apply` (see `docs/reentry-tick-install.md`) | 0, 2 |

Until `qa-facts.json` exists, the `qa_tick` job prints `not checked: ...` and exits 2 (an honest NOT CHECKED).

## Heartbeat

The wrapper writes NO beat. Each tool beats under its own name when started as a script (`qa_tick`, `read_tick`, `reentry_tick`, all keys of `heartbeat.JOBS`), and the wrapper starts the tool with the environment as it is (`BIFROST_HEARTBEATS` passes through). A run that is stopped or finds the lock held starts no tool and beats nothing: `heartbeat_tick` then escalates after two intervals, which is the wanted signal.

## The wrapper

    python3 tools/qa_tick_run.py --job qa_tick|read_tick|reentry_tick --state-dir STATE [--facts FILE] [--gh-facts DIR] [--facts-dir DIR] [--queue FILE] [--lead L --have N --limit N] [--apply] [--python PATH] [--checkout DIR] [--timeout SECONDS]

State folder `STATE` (`--state-dir`, must exist; a relative path is made absolute against the working folder of the wrapper before the tool starts; a folder that does not exist is REFUSED, exit 2). `<job>` is one of the three job names.

| File | What |
| --- | --- |
| `qa-facts.json`, `reentry-queue.json`, `reentry-facts.json` | the inputs above; made by someone else |
| `qa-tick-state.json` | the qa_tick state file, passed as `--state` with `--apply` only |
| `qa_tick.stop`, `read_tick.stop`, `reentry_tick.stop` | the kill switch of that job: present (any content) = nothing runs |
| `qa_tick-runs.jsonl`, `read_tick-runs.jsonl`, `reentry_tick-runs.jsonl` | the run log, one json line `{ts, job, mode, rc}` per run |
| `qa_tick.lock`, `qa_tick.cron.lock` (and the same for `read_tick`, `reentry_tick`) | the run's own lock, the lock `flock` takes in the cron line |
| `logs/` | where the cron line writes `<job>.out` (you make it: `--print-cron` prints the `mkdir -p`) |

Order of a run: (1) stop file: `qa-tick-run stopped: <path> is present, nothing run`, logged as mode `stopped`, exit 0; (2) `--apply`: for every job, without 3 clean dry runs at the end of the log (trailing apply lines with rc 0 are set aside first) `REFUSED: --apply needs 3 clean dry runs in a row`, exit 2; (3) lock held: `qa-tick-run busy: another run holds the lock, nothing done`, exit 0; (4) the tool; (5) the tool's own REFUSED and NOT CHECKED lines, then
`qa-tick-run <date time Dubai> job=<job> mode=<dry|apply> exit=<code> lines=<n>`
A crash, a timeout or an exit code other than 0, 1, 2: `NOT CHECKED: <job> did not run (<reason>)`, `exit=2 lines=-`. A clean dry run = mode dry and rc 0; the 3 must be the last 3 lines of that job's log, after trailing apply lines with rc 0 are set aside.

Hostile files: the lock, the stop file and the log are opened with `lstat` + `O_NONBLOCK|O_NOFOLLOW` + `fstat`; a FIFO cannot hang a run, a symlink or folder is refused (`NOT CHECKED: <job> did not run (lock file cannot be opened)`, exit 2; a log that cannot be written is `NOT CHECKED: run log <path> not written`, exit 2). Bad UTF-8 in the tool output is replaced and a control character in a printed line is escaped.

## Install (by hand; the tool installs nothing)

    python3 tools/qa_tick_run.py --print-cron --job qa_tick --state-dir STATE [--python ~/wo/venv/bin/python] [--checkout DIR] [--logs-dir DIR]

It prints two lines per job and writes nothing: the `mkdir -p LOGS` comment (run it once) and the hourly line. Minutes: `qa_tick` 31, `read_tick` 37, `reentry_tick` 43 (the minutes of the `heartbeat.JOBS` schedule texts; not 7, 11, 14, 17, 20). The line runs under `timeout -k 10 600`, so a hung run cannot pile up (the tool's own timeout is 540 s):

    31 * * * * timeout -k 10 600 flock -n STATE/qa_tick.cron.lock PYTHON CHECKOUT/tools/qa_tick_run.py --job qa_tick --state-dir STATE >> LOGS/qa_tick.out 2>&1

The KV tools need the tower python that has nats-py: pass `--python ~/wo/venv/bin/python`.

The line never carries `--apply` (`--print-cron --apply` is REFUSED). Going live = a person types `--apply` after 3 clean dry runs, into the crontab. The row turns nothing live.

## Live proof

Proof that `qa_tick` works live (tick 27): after a run with `--apply` on a stage 3 row, read the stored row from the wo folder on the tower:

    cd ~/wo && python3 dume_store.py get N

Expected, one of two outcomes for the row N: stage 4 with QA_PASSED, or stage 2 with QA_FAILED. The words QA_PASSED and QA_FAILED are the tick plan's wording (row 27), not read from the `get` output; the fields `get` prints for them are NOT CHECKED. The proof run waits for a stage 3 row and for `qa-facts.json` to hold real facts. If the run does the wrong thing, stop it:

    touch STATE/qa_tick.stop

and to go on again:

    rm STATE/qa_tick.stop

## Stop

`touch STATE/qa_tick.stop` stops that job (one line, nothing run); `rm` it to go on. Same for `read_tick.stop` and `reentry_tick.stop`.

## NOT CHECKED

Not run against the live KV, GitHub or wo.py; the tower crontab is not read or changed; the tower python path (`~/wo/venv/bin/python`), the timezone of the tower crontab, whether `qa-facts.json` and the gh-facts folder (`~/wo/state/gh-facts`) exist there, and whether qa_tick exit 1 (a rule REFUSED a write) should be a fail beat are not checked.
