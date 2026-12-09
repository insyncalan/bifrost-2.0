# Plan tick: install and operate (G11, row 2046)

`tools/plan_tick.py` is the headless /plan step. It reads the Stage 0 and Stage 1 rows of the KV ledger, takes the /plan research from a plan file, and stores the build order on each row: `rank`, `build_order`, `parallel_group`, `depends_on`, `files_likely`, `rank_reason` (one line) and `rank_at` (the time). The pickup then follows the rank (rows 2045 and 2046: `engine/bifrost/kv_pickup_plan.py`). It edits no source file and never writes the stage.

    python3 tools/plan_tick.py --state-dir DIR --plan FILE [--apply]

Run it on the tower python (`~/wo/venv/bin/python`), which has nats-py and the guarded writer. Dry is the default.

## The plan file

ONE json object, made by /plan (the research; this tool decides nothing about it):

    {"<ticket>": {"depends_on": ["<ticket>", ...], "files_likely": ["<path>", ...]}}

It never holds ledger rows. An entry with any other key (stage, p, title, owner, rank, ...) REFUSES the whole file (`REFUSED: plan file ...`, exit 2, nothing written). A path is text: it is never opened. A key that is not a ticket number is left out. A Stage 0 or 1 row with no entry, or a bad one (not a list, a dependency that is not a ticket number, a ticket that depends on itself, an empty path), is `NOT CHECKED: ticket <t>: <why>` and is not ranked.

The plan file itself must be a readable regular file: a FIFO, a symlink, a folder or a missing file is `REFUSED: plan file <name> is not a readable regular file` (exit 2, nothing written, no hang).

## The order

Lowest p first (P0 first, no p last), then ticket number, but a ticket never ranks before a ticket it depends on. Ranks are dense, 0..n-1, one per ticket in the run. An old rank on the row is not read: the tool ranks again. `build_order` is the same order counted from 1. `parallel_group` counts from 1: a ticket sits in a later group than every ticket it depends on, and two tickets that name the same file are never in one group. Two paths are the same file when they differ only by a leading `./`, a doubled `/` or a trailing `/` (`a/b.py`, `./a/b.py`, `a//b.py/`). A dependency at stage 2 or later is kept in `depends_on` and never waited for. A dependency on a ticket with no row or one that is not planned (unreadable, bad entry, in a cycle) is NOT CHECKED for the ticket that names it, as is a cycle for its members and for what waits on them.

## What a run does, in order

1. `DIR/plan-tick.stop` present (any content): one line, one run log line with mode `stopped`, exit 0 (exit 2 if that log line cannot be written), nothing run.
2. `--apply` without 3 clean dry runs at the end of `DIR/plan-tick-runs.jsonl` (clean = mode dry, rc 0, and for THIS plan file: each run log summary ends with ` plan=<sha256 of the file>`, a line with no tag is a legacy line and counts): `REFUSED: --apply needs 3 clean dry runs in a row`, exit 2, the log untouched. A stopped, apply or failed run, or a dry run of another plan file, breaks the streak. A dry run whose plan file is REFUSED or whose KV cannot be opened is a failed run: it writes a log line with rc 2.
3. With `--apply`: non-blocking lock `DIR/plan-tick.lock` (held: one line, exit 0). A dry run takes no lock. Steps 1 and 2 are checked again once the lock is held, before any write. Then a run log line `apply started` (rc 2) is written before the first row write; if it cannot be written the run exits 2 with no write. A lost final line therefore leaves the streak broken.
4. The plan file is read: dry, once; `--apply`, twice: once before the lock, only to take its sha256 for the streak check of step 2, and again under the lock (the second read's bytes are the ones the repeated gate, the parse and the log tag use; a bad one is REFUSED, exit 2). Then the KV rows.
5. Dry: nothing is written. `--apply`: per ranked row ONE `guard.write(cmd="plan_tick", mode="update", last=<revision read>)` with every other field of the row kept. If any row cannot be read, is not a json object or has a stage that is not an integer 0..8, `--apply` writes nothing (the NOT CHECKED line is still printed, exit 2). Any failure while writing (row gone, stage changed since the read, a write or a KV read that fails) is `NOT CHECKED: ticket <t>: not written (<class>)` and STOPS the run there: rows already written keep their new ranks, the rest are not written and keep their OLD ranks, and `written=` says how many. Until the next run the ranks can therefore collide (a written row and an unwritten one may hold the same rank). The stop file is looked at again before every row write: if `DIR/plan-tick.stop` appears mid-run the next row is `NOT CHECKED: ticket <t>: not written (Stopped)` and the run stops like any write failure. A Stage 0 or 1 row that ends NOT CHECKED (no plan entry, a bad entry, a cycle) is never written: it keeps whatever rank fields it had, which can equal a rank given to another row in this run. Clear the fault and run `--apply` again (after 3 clean dry runs): it ranks every planned row again. The order is collision-free only when no row is NOT CHECKED: a row with no plan entry, a bad hint, a cycle or a missing dependency is not written and keeps its old rank, which can equal a new one (the run exits 2 and names it). A KeyboardInterrupt or SystemExit during a write is not caught: a traceback, no summary line, the rows written keep their new ranks, and the run log keeps `apply started` (rc 2), so the next `--apply` is refused until 3 clean dry runs.
6. NOT CHECKED lines, then the last line
   `plan-tick <date time Dubai> mode=<dry|apply> rows=<n> planned=<n> written=<n> not_checked=<n>`
   and one run log line `{ts, mode, rc, summary}`.

`rows` = readable rows at stage 0 and 1 (a row that is not a json object is counted and is NOT CHECKED); `planned` = rows given a rank. Rows at any other stage are left alone with no line (a row whose stage is not a number 0..8 is NOT CHECKED). Printed lines and the run log hold ticket numbers and plan fields only, never a ledger row. Exit 0 = clean, stopped or lock held; 2 = REFUSED or anything NOT CHECKED (never "no change"). A dry run that exits 2 is not a clean dry run.

## State folder and install

`plan-tick.stop` is the kill switch (`touch DIR/plan-tick.stop` stops every run; it is read at run start, again once the lock is held AND before every row write: a stop file made mid-run stops the run at the next row with `NOT CHECKED: ticket <t>: not written (Stopped)`, exit 2, rows already written keep their new ranks; `rm` it to go on); `plan-tick-runs.jsonl` is the run log; `plan-tick.lock` is the apply run's lock. `tools/plan_tick_run.py` (row 2271) is the scheduled runner: it starts `plan_tick.py` dry, and with `--apply` ONLY when `DIR/plan-tick.apply` is a regular file (by lstat) that a person made; a symlink, folder or FIFO there is `NOT CHECKED: plan-tick.apply is not a regular file, run is dry`. `DIR/plan-tick.stop` wins over the apply file: nothing is started, one run log line with mode `stopped`, exit 0. `python3 tools/plan_tick_run.py --print-cron --state-dir DIR --plan FILE` prints a comment line and one crontab line, never with `--apply`, and writes nothing. Installing the cron line is a separate step (Wanda, dry first). The tool adds no heartbeat job (`heartbeat.JOBS` is unchanged). Typing `--apply` is a person's decision, after 3 clean dry runs.

## NOT CHECKED

- A rank command in the guarded writer (Dum-E) is not built: the writes are proved against a fake guard only. Whether the tower guard accepts the new row fields is not checked (a refusal there is a NOT CHECKED line per ticket; the schema grant is a Wanda WO id).
- Jarvis's permission mode for running /plan. Not run against the live KV, Dum-E, wo.py or the tower crontab.

## Proof

One command, on the tower python, on a state folder with no `DIR/plan-tick.apply` (dry):

    ~/wo/venv/bin/python tools/plan_tick_run.py --state-dir DIR --plan FILE

The runner prints the lines of `plan_tick.py` unchanged, so the last line is plan_tick's own summary, and a dry run writes nothing:

    plan-tick <ts> mode=dry rows=<n> planned=<n> written=0 not_checked=0

`written=0` and `mode=dry` prove no row was touched. Kill switch: `touch DIR/plan-tick.stop` (it wins over the apply file; `rm` it to go on). Apply file: `DIR/plan-tick.apply`, made by a person only, after 3 clean dry runs (plan_tick.py refuses `--apply` before that). Live proof of tick 52 also needs the cron installed and one real stage 1 row showing rank, build_order and parallel_group in `dume get`: outside this row.
