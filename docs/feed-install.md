# Event feed: install and operate (W9-4e, W9-4c)

The feed keeps the ledger current without Keeper: once a minute it polls the plan repo's events, turns them into ledger events and appends them. It is the ledger's one writer (Dum-E identity).

## What runs

    cd <bifrost checkout> && python3 tools/feed_events.py \
      --repo insyncalan/clark-plan \
      --db <LEDGER.db> \
      --state-file <STATE_DIR>/feed.json \
      --lock-file <STATE_DIR>/feed.lock \
      --run-log <STATE_DIR>/feed-runs.jsonl

Optional: `--plan-repo` (default insyncalan/clark-plan: the repo whose new issues are tickets), `--requester` (default `poller`).

Cron, once a minute (the lock is taken inside the tool, so a slow run never overlaps the next):

    * * * * * cd <bifrost checkout> && python3 tools/feed_events.py <the arguments above> >> <STATE_DIR>/feed.out 2>&1

## Live ticket intake cron (`--kv --apply`, row 1972)

The live intake creates the stage 0 KV row of each new plan ticket (see the module docstring of `tools/feed_events.py`). It has its own cron line, once a minute, the cadence of the heartbeat job `feed_events` (`engine/bifrost/heartbeat.py` JOBS, interval 60), so the heartbeat never sees a gap that raises a false stop:

    * * * * * cd <bifrost checkout> && flock -n <STATE_DIR>/feed-intake.cron.lock timeout -k 10 50 python3 tools/feed_events.py --kv --apply --state-file <STATE_DIR>/intake.json --repo insyncalan/clark-plan --plan-repo insyncalan/clark-plan >> <STATE_DIR>/intake.out 2>&1

This cron line does nothing live until the tower owner sets BIFROST_FEED_INTAKE_LIVE=1 on purpose (after Wanda's go): with the variable unset, or any other text, every run prints `intake: live switch not set, dry`, exits 0 and polls, reads and writes nothing. The line never sets the variable and this doc does not install the line: the tower owner adds it to the crontab.

- The `flock` file `feed-intake.cron.lock` is NOT the tool's own lock (`intake.json.lock`, taken inside the tool): a second `flock` on that file would always find it held and no run would start.
- `timeout -k 10 50` stops a hung run at 50 s (SIGKILL 10 s later), under the 60 s interval, so runs never pile up.
- No `--db` (`--kv` with `--db` is REFUSED). `--max-creates` (default 20) caps the rows created per run.
- `--run-log FILE` (row 2302, optional, `--kv --apply` and `--kv --apply --live-flag`): the feed run log the exit tick reads. Put it on the cron line of the feed that polls the CODE repo, next to `--state-file`, for example `--run-log <STATE_DIR>/feed-runs.jsonl`. A poll that saw a READY_FOR_QA or PICKUP_REQUESTED event appends ONE json line `{ts, poll, trigger, trigger_log}` (the shape of the `--db` run log; `tools/exit_tick.py` and `tools/exit_facts_run.py --run-log` read it unchanged). A poll with no such event writes no line, a dry run (live switch unset, or no `--apply`) writes nothing. The file is created 0600; an existing file that is a link or not a regular file is NOT CHECKED (rc 2, nothing polled), and so is a write to a file that is not 0600 or any other failed write (rc 2, the cursor does not move, the events are read again). The state file now also keeps `pr_row` ({PR number: ticket}) so a READY_FOR_QA whose PR_OPENED came in an earlier poll still has its ticket. Add `--run-log <STATE_DIR>/feed-runs.jsonl` to the arguments of the `--kv --apply` line of the feed that polls the CODE repo (its own `--state-file`, `--repo insyncalan/bifrost-2.0`). This doc does not install it: the tower owner does.
- To stop the intake: remove the line, or unset the variable (every run is then dry).

NOT CHECKED here: the tower crontab, a live run of `--apply`.

## Paths (decide once, keep as arguments)

- `<LEDGER.db>`: the live Bifrost ledger file. NOT KNOWN yet (no live Bifrost 2.0 ledger existed on 28-11); the owner of the tower decides. The file must already exist and be migrated; the feed never creates it.
- `<STATE_DIR>`: a folder the cron user can write, for example `~/wo/state/feed` next to `~/wo/state/shadow` (the tower dir permissions are the tower lead's).
- Files there: `feed.json` (etag, last event id, the Collector's PR-to-row map), `feed.lock`, `feed-runs.jsonl` (one JSON line per run), `feed.out`, `closed-by-hand.jsonl` (one line per plan issue closed by hand: ticket, actor, time, event_id, seen_ts; once each; `--closed-log` moves it; the drift check and the sweep read it daily; ruling B 28-11: no ledger state for it).

## Dum-E allow rules needed (requester `poller`)

- `events.list` (READ, team-wide: allowed 28-11).
- `issue.get` on the plan repo (refreshes the ISSUEBODY copy of a ticket when its five-item section changes): asked of the tower lead 28-11.
- Request keys are `prefix:<sha1 16>[:ts]`: Dum-E refuses `/`, quotes and anything outside letters, digits, `- _ . :`.

## First run

1. Dry look: `python3 tools/poll_events.py --repo insyncalan/clark-plan --dry-run` prints what a poll would hand on and saves nothing.
2. The first real run with no state file only PRIMES: it records the newest event id and hands nothing on (no history is replayed). To start from an older id, write `{"last_id": N}` into `feed.json` first.
3. Then the cron line above.

## Reading a run

The last line of each run (also one JSON line in `feed-runs.jsonl`, with `ts`):

    feed poll=<ok|unchanged|primed|gap|not_checked> new= mapped= other_repo= events= inbox= accepted= duplicate= rejected= fact=<name:n> trigger=<name:n> not_in_list=<name:n> ticket_less=<name:n> body_same= body_ignored= refresh=<ok:n,failed:n> dropped=<kind:n> engine_error=

- `poll=gap`: more pages existed than the 10-page window (300 events); events may be missed, the daily drift check shows them. Exit 1.
- `poll=not_checked` or `engine_error>0`: a read or the engine failed; nothing was lost (state moves only after the inbox holds the envelopes; the rest stays pending and is drained next run). Exit 2.
- `fact` (CI_RESULT, TAG_CREATED) and `trigger` (READY_FOR_QA, PICKUP_REQUESTED) are counted and kept out of the ledger by ruling (ISSUE_CLOSED and ISSUE_REOPENED are not counted here: the feed submits them as a github_fact, recorded, state unchanged, and they feed the closed-by-hand list); `not_in_list` is any other name the engine list lacks; `ticket_less` is an event with no ticket (a release or tag); `dropped` is labels, assignments, review decisions, mergeable_state.
- `rejected>0`: the engine refused an event; the reason is in the ledger's `rejected` table. Never silent.
- `refresh=failed:n`: the ISSUEBODY refresh was not queued; the next new hash of that issue tries again.

## Crash and restart

Order of one run: drain what a crashed run left pending, poll, put each envelope in the inbox, save the state (atomic), append to the ledger. A crash before the save re-reads the same events; a crash in the append leaves the rest pending. Both end in the same ledger, because an event id seen twice with the same content is a duplicate and changes nothing. To stop the feed, remove the cron line: nothing else needs undoing.

NOT CHECKED against the tower: the live ledger path, the `issue.get` allow rule, that `issue.get` rewrites the ISSUEBODY copy, the real shape of an "edited" IssuesEvent.
