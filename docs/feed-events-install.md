# Live ticket intake with an allow-list (row 2209)

`tools/feed_events.py --kv --apply --live-flag FILE` is the live intake with an explicit allow-list. Dry is the default. This doc does not install anything: the cron line and the flag file are Wanda's.

    cd <bifrost checkout> && python3 tools/feed_events.py --kv --apply --state-file <STATE_DIR>/intake.json --live-flag <STATE_DIR>/feed-intake.live --floor <N> [--repo insyncalan/bifrost-2.0 --merge-events <STATE_DIR>/merge-events.json]

## The flag file

- Live only when `--live-flag` names a regular file that is not empty. A missing file, a symlink, a directory or an empty file = dry: `intake: live flag not set, dry`, exit 0, nothing polled, read or written.
- It is checked at every run (lstat): removing the file stops the writes at the next tick.
- With `--live-flag` the env switch `BIFROST_FEED_INTAKE_LIVE` of the older `--apply` line is not read. Without `--live-flag` the older line behaves as before (see docs/feed-install.md).

## The allow-list (in code, `tools/feed_events.py`)

- FLOOR: a plan issue number, 2196 in code (Jarvis 07-12 07:15: the first row filed in this run; lowering it needs a stamped decision). An issue below it is never written (skipped and named: `ticket N below floor F`). `--floor N` sets it for a run. If FLOOR were None the run would print `NOT CHECKED: the allow-list is empty ...`, exit 2, and poll and write nothing.
- Source set: a new issue of `--plan-repo` (default insyncalan/clark-plan) whose labels include `Bifrost 2.0` is created at stage 0 through the guarded write (mode create only; a key that is there is `exists`, so a second run writes 0). Any other label set is skipped and named. A ticket whose labels cannot be read (see below) is NOT CHECKED (nothing written, read again next run).
- Merged PRs: with `--repo insyncalan/bifrost-2.0` and `--merge-events FILE`, each MERGED event is added once (by event_id) to the json list FILE that merge_tick reads. No KV row is moved by this tool. A MERGED event of any other repo, or without `--merge-events`, is skipped and named. Run the plan repo and the code repo as two cron lines (two state files).

## Where the labels come from

The real Dum-E consumer POPS `_data` from the issue.get reply and keeps the issue in the ISSUEBODY store (JSON with `row`, `repo`, `title`, `state`, `labels`, `body`, `comments`, `fetched_at`, `body_sha`). After a successful issue.get the intake therefore reads the labels from the stored copy (`python3 ~/wo/dume_store.py get N`, run with the same python, timeout 120 s, output cap 8 MiB; or `$BIFROST_WO/dume_store.py`). The copy counts only if it is a JSON object, its `row` equals the ticket (ASCII digits), its `labels` are a list of strings or `{name}` objects, and, when it has `fetched_at`, that is a number not before the time the request was sent (1 s slack, as in tools/ready_fix_tick.py). A failed, non-zero, non-text, too big or hostile read is "no copy". If there is no usable copy, the labels of the reply's `_data` are used when it has them (older Dum-E). Neither = NOT CHECKED for that ticket, exit 2, nothing written. The label match is the exact text `Bifrost 2.0`. The title still comes from the reply's summary row.

The tower python needs the `nats` module for `dume_store.py`; the dev box has none, so the live label read is NOT CHECKED here (tests stub the reader).

## Reading the run

One line per run: `feed live events=<seen> writes=<n> skipped=<n> (<reasons>) floor=<F>`. NOT CHECKED lines follow it, exit 2, with nothing written for that part:

- an events.list read that failed, a short page that names a next page, a `count` that is not the number of items;
- items in the poll but none readable as an event (events=0 from a non-empty source);
- an events.list gap, an unreadable KV row, a failed issue.get.

The poll state moves only when nothing was transient, so a NOT CHECKED ticket is read again next run.

NOT CHECKED here: the live `dume_store.py get` (no nats module on this box), the real issue.get reply shape, the live KV, the crontab.
