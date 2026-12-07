# Live ticket intake with an allow-list (row 2209)

`tools/feed_events.py --kv --apply --live-flag FILE` is the live intake with an explicit allow-list. Dry is the default. This doc does not install anything: the cron line and the flag file are Wanda's.

    cd <bifrost checkout> && python3 tools/feed_events.py --kv --apply --state-file <STATE_DIR>/intake.json --live-flag <STATE_DIR>/feed-intake.live --floor <N> [--repo insyncalan/bifrost-2.0 --merge-events <STATE_DIR>/merge-events.json]

## The flag file

- Live only when `--live-flag` names a regular file that is not empty. A missing file, a symlink, a directory or an empty file = dry: `intake: live flag not set, dry`, exit 0, nothing polled, read or written.
- It is checked at every run (lstat): removing the file stops the writes at the next tick.
- With `--live-flag` the env switch `BIFROST_FEED_INTAKE_LIVE` of the older `--apply` line is not read. Without `--live-flag` the older line behaves as before (see docs/feed-install.md).

## The allow-list (in code, `tools/feed_events.py`)

- FLOOR: a plan issue number. An issue below it is never written (skipped and named: `ticket N below floor F`). FLOOR ships as None and `--floor N` sets it for a run: with neither, the run prints `NOT CHECKED: the allow-list is empty ...`, exit 2, and polls and writes nothing. The number is Jarvis's to name; it is not named here.
- Source set: a new issue of `--plan-repo` (default insyncalan/clark-plan) whose labels include `Bifrost 2.0` is created at stage 0 through the guarded write (mode create only; a key that is there is `exists`, so a second run writes 0). Any other label set is skipped and named. A reply with no readable labels is NOT CHECKED for that ticket (nothing written, read again next run).
- Merged PRs: with `--repo insyncalan/bifrost-2.0` and `--merge-events FILE`, each MERGED event is added once (by event_id) to the json list FILE that merge_tick reads. No KV row is moved by this tool. A MERGED event of any other repo, or without `--merge-events`, is skipped and named. Run the plan repo and the code repo as two cron lines (two state files).

## Reading the run

One line per run: `feed live events=<seen> writes=<n> skipped=<n> (<reasons>) floor=<F>`. NOT CHECKED lines follow it, exit 2, with nothing written for that part:

- an events.list read that failed, a short page that names a next page, a `count` that is not the number of items;
- items in the poll but none readable as an event (events=0 from a non-empty source);
- an events.list gap, an unreadable KV row, a failed issue.get.

The poll state moves only when nothing was transient, so a NOT CHECKED ticket is read again next run.

NOT CHECKED here: the real issue.get reply (that it carries `labels`), the live KV, the crontab.
