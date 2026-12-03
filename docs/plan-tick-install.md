# Plan tick: install and operate (G11, row 2046)

`tools/plan_tick.py` is the headless /plan step. It reads the Stage 0 and Stage 1 rows of the KV ledger, takes the /plan research from a plan file, and stores the build order on each row: `rank`, `build_order`, `parallel_group`, `depends_on`, `files_likely`, `rank_reason` (one line) and `rank_at` (the time). The pickup then follows the rank (rows 2045 and 2046: `engine/bifrost/kv_pickup_plan.py`). It edits no source file and never writes the stage.

    python3 tools/plan_tick.py --state-dir DIR --plan FILE [--apply]

Run it on the tower python (`~/wo/venv/bin/python`), which has nats-py and the guarded writer. Dry is the default.

## The plan file

ONE json object, made by /plan (the research; this tool decides nothing about it):

    {"<ticket>": {"depends_on": ["<ticket>", ...], "files_likely": ["<path>", ...]}}

It never holds ledger rows. An entry with any other key (stage, p, title, owner, rank, ...) REFUSES the whole file (`REFUSED: plan file ...`, exit 2, nothing written). A path is text: it is never opened. A key that is not a ticket number is left out. A Stage 0 or 1 row with no entry, or a bad one (not a list, a dependency that is not a ticket number, a ticket that depends on itself, an empty path), is `NOT CHECKED: ticket <t>: <why>` and is not ranked.

## The order

Lowest p first (P0 first, no p last), then ticket number, but a ticket never ranks before a ticket it depends on. Ranks are dense, 0..n-1, one per ticket in the run. An old rank on the row is not read: the tool ranks again. `build_order` is the same order counted from 1. `parallel_group` counts from 1: a ticket sits in a later group than every ticket it depends on, and two tickets that name the same file are never in one group.

A dependency on a ticket at stage 2 or later is kept in `depends_on` and never waited for. A dependency on a ticket with no row, or on one that is not planned (unreadable, bad entry, in a cycle), is NOT CHECKED for the ticket that names it. A dependency cycle is NOT CHECKED for its members and for what waits on them.

## What a run does, in order

1. `DIR/plan-tick.stop` present (any content): one line, one run log line with mode `stopped`, exit 0, nothing run.
2. `--apply` without 3 clean dry runs at the end of `DIR/plan-tick-runs.jsonl` (clean = mode dry and rc 0): `REFUSED: --apply needs 3 clean dry runs in a row`, exit 2, the log untouched. A stopped, apply or failed run breaks the streak.
3. With `--apply`: non-blocking lock `DIR/plan-tick.lock` (held: one line, exit 0). A dry run takes no lock.
4. The plan file is read (a bad one is REFUSED, exit 2), then the KV rows.
5. Dry: nothing is written. `--apply`: per ranked row ONE `guard.write(cmd="plan_tick", mode="update", last=<revision read>)` with every other field of the row kept. A write that fails is `NOT CHECKED: ticket <t>: not written (<class>)` and the next row still runs.
6. NOT CHECKED lines, then the last line
   `plan-tick <date time Dubai> mode=<dry|apply> rows=<n> planned=<n> written=<n> not_checked=<n>`
   and one run log line `{ts, mode, rc, summary}`.

`rows` = readable rows at stage 0 and 1; `planned` = rows given a rank. Rows at any other stage are left alone with no line (a row whose stage is not a number 0..8 is NOT CHECKED). Printed lines and the run log hold ticket numbers and plan fields only, never a ledger row. Exit 0 = clean, stopped or lock held; 2 = REFUSED or anything NOT CHECKED (never "no change"). A dry run that exits 2 is not a clean dry run.

Every file opened (plan file, lock, run log) is `lstat` + `O_NONBLOCK|O_NOFOLLOW` + `fstat` regular: a FIFO cannot hang a run, a symlink is refused. The plan file is read up to 8 MiB.

## State folder

| File | What |
| --- | --- |
| `plan-tick.stop` | the kill switch: `touch DIR/plan-tick.stop` stops every run; `rm` it to go on |
| `plan-tick-runs.jsonl` | the run log |
| `plan-tick.lock` | the apply run's own lock |

## Install

Not part of this row: how Jarvis runs the tool and any schedule are a separate row. The tool adds no heartbeat job (`heartbeat.JOBS` is unchanged). Going live (typing `--apply`) is a person's decision, after 3 clean dry runs.

## NOT CHECKED

- A rank command in the guarded writer (Dum-E) is not built: the writes are proved against a fake guard only. Whether the tower guard accepts the new row fields is not checked (a refusal there is a NOT CHECKED line per ticket; the schema grant is a Wanda WO id).
- Jarvis's permission mode for running /plan.
- Not run against the live KV, Dum-E, wo.py or the tower crontab.
