# P11 cutover: the done list and the steps that need no live change (draft)

Ordered 27-11 12:3x: "draft the P11 done list + cutover rehearsal steps that need no live change and no PR 8 delete (shadow clock, 7 clean days check, rollback)". Reader: Parker.

Nothing in this file changes a live box, a cron, the board, a token or the old ledger. Every command below runs on files the caller names. Steps marked LIVE are listed so the order is whole; they are not run from this file and each names who runs it.

## Read this first: two points that are not mine to settle
1. The plan (P11) and the design ("Not in Bifrost 2.0") cut the cutover rehearsal and the engine shadow run. What is kept is the Dum-E switch from Keeper in shadow (P9b). The steps here are therefore checks on files and one drill on a scratch ledger, not a rehearsal of the live cutover. If a full rehearsal is wanted, that reverses the design line and is not decided here. One exception is ruled (27-11, relayed by the head 19:41 and 19:55): the release-cut rehearsal of P8 D8 with a non-v tag, which never publishes (it writes a real `rehearsal-<n>` ref and a real draft release, only publish is blocked, no done.json tick by the builder); it is not a rehearsal of this cutover.
2. The 7 days are P9b's done line ("7 days of shadow with 0 unexplained diffs"). P11 needs P9b, so the cutover waits for it; this file gives the check, not the days.

## A. Before the day (no live change)
| # | step | command (from the repo root unless said) | passes when |
|---|---|---|---|
| A1 | The shadow clock ran every hour for 7 Dubai days, with no unexplained difference and no failed read | `python3 engine/tools/clean_days_check.py --drift-log DRIFT.jsonl --runs RUNS.jsonl --until YYYY-MM-DD` | exit 0, seven lines, each `"clean": true` |
| A2 | The import (`bifrost/cutover.py`, on main) on the Active Sprint list, dry | `cd engine && python3 -m bifrost.cutover SCRATCH.db active-sprint.json` | exit 0 and "dry run: N rows, 0 refused", N equal to the list (`--expect N` exit 0, another number exit 2). A2 is run on an EMPTY scratch ledger (a new path, no file yet) ONLY: a seeded copy is not A2 and is not expected to exit 0 (it refuses every ticket that already has events, exit 1, nothing written; PM ruling) |
| A3 | The rollback drill on a scratch ledger | `cd engine && python3 -m unittest tests.test_p11_clean_days -k test_the_copy_put_back` | Ran 1 test, OK |
| A4 | The new ledger file agrees with itself | `cd engine && python3 -m bifrost.dume LEDGER.db selfcheck && python3 -m bifrost.dume LEDGER.db verify-backup && python3 -m bifrost.dume LEDGER.db rebuild` | each exit 0 |

A1, the files: DRIFT.jsonl is the drift log of the hourly script (`docs/p9b-hourly-install.md`, `~/bifrost-shadow/drift.jsonl`). RUNS.jsonl is one JSON line a run with `now` (seconds) and `exit`; `bifrost.tick` prints such a line, `bifrost.hourly` prints none, so the hourly job has to write one. In a wrapper script, not in the crontab line (cron ends a command at a bare `%`), with the exit kept before anything else runs: `python3 -m bifrost.hourly ...; rc=$?; printf '{"now": %s, "exit": %s}\n' "$(date +%s)" "$rc" >> runs.jsonl`. Measured: `false; echo "... $(date +%s) ... $?"` records exit 0, because `$?` is then the exit of `date`. That wrapper is a live change and is NOT made here. An hour with a failed run is not clean even when a second run of the hour passed; a line that cannot be counted (an hour or a time that is not a whole number) is exit 2, never skipped. Without `--runs` no day is clean: a clean hour writes no drift line, and neither does a clock that is off.

## B. The day (LIVE; listed for the order only)
| # | step | who |
|---|---|---|
| B1 | A1 to A4 read on the day's files; the Active Sprint list exported and its row count written down | builder, reader checks |
| B2 | Writers stopped: Keeper cron and the old ledger's writers off (P9b: Keeper cron removal) | Jarvis |
| B3 | Copy kept: the new ledger file AND its `.backup.jsonl`, with `dume checksum` written down; the old NATS ledger set read-only | Jarvis / Wanda |
| B4 | Import: `cd engine && python3 -m bifrost.cutover LEDGER.db active-sprint.json --apply`, where LEDGER.db is a NEW EMPTY Bifrost ledger file (never the snapshot copy, never the tower's live ledger) | builder, on the word of Wanda |
| B5 | Checks, run on a COPY of B4's LEDGER.db (`b5-check`: `cutover_day.py b5-check` copies the ledger and its backup to work/b5 under `--work`, never the `-wal` or `-shm`, and runs dume on the copy; the live LEDGER.db is only read for the copy, never opened for write; B4's file is the NEW EMPTY ledger; count must equal the list count): row count equals the list (plan Done 1); `dume rebuild` exit 0 (plan Done 2); `selfcheck`, `verify-backup` exit 0 | reader |
| B6 | Alan's tower dashboards and the Bifrost pipeline view on the tower dashboard updated to read the new ledger (order of 27-11 15:2x, Wanda's relay of Alan); each looked at once and the count it shows checked against the ledger's own count (which page and which count: the one who names the runner writes them here before the day); the count compare exists: `python3 engine/tools/cutover_day.py b6-count-check LEDGER.db --panel panel.json --release release.json` (dry, read-only: what each file of `views_build.py` shows against the ledger's ticket count), the look by eye at the live pages stays | Jarvis names the runner, Wanda verifies |
| B7 | Alan signs the cutover record (plan Done 3) | Alan |

## C. Rollback (before B7; LIVE on the day, drilled in A3)
1. Stop the clock (`bifrost.tick`, `bifrost.hourly`) so nothing writes. Dry read check on a crontab saved as text and/or a pause flag file (never the real crontab): `python3 engine/tools/cutover_day.py c1-check --cron-text CRON.txt [--flag FLAG]`, exit 0 stopped, 1 still active, 2 bad argument or missing file.
2. Put back BOTH kept files: `LEDGER.db` and `LEDGER.db.backup.jsonl`. With the ledger file alone, `verify-backup` is exit 1 ("the ledger holds N event(s), the backup M"): measured in A3.
3. `dume checksum` equals the one written down in B3; `selfcheck`, `verify-backup`, `rebuild` exit 0.
4. The old ledger is made writable again and Keeper's cron restored: Jarvis. Dry read check: `python3 engine/tools/cutover_day.py c4-check LEDGER.db --cron-text CRON.txt --keeper-pattern TEXT` (the docs name no Keeper cron line, so the text is an argument), exit 0 writable and line active, 1 not, 2 bad argument or missing file.
After B7 there is no rollback in this file: the new ledger is the truth and a fault is fixed forward.

## LIMIT
- Not run on a real box, a real drift log or the real Active Sprint list. The drill copies files of a closed scratch ledger; a copy of a ledger file while a writer has it open was NOT tested (step C1 and B2 exist for that).
- `drift_job` sets no reasons: `explained` is false on every difference today, so any difference makes its day not clean until the shadow compare supplies reasons (P9b).
- A1 trusts the two files: a run line proves the clock was started that hour with exit 0, not that GitHub was read whole (failed reads are the NOT CHECKED lines, which also spoil the day).
- The steps of B and C that touch Keeper, the cron and the old ledger are named, not written out: their commands belong to the owners of those boxes.
- The tower dashboards and the pipeline view are LIVE changes on the tower: this file names the step (B6) and no command, because the views and their files belong to the tower's owners and are not in this repo; who runs it: Jarvis names the runner, Wanda verifies (Wanda 27-11 15:31, as relayed to this branch). The sheet check of B6 is by eye against `dume` counts: NOT CHECKED by any script here.
- A2 and B4 run `bifrost/cutover.py`, which is on main (PR #321). A2 is on an EMPTY scratch ledger only; a dry run on a seeded copy of the shadow ledger is not A2 (tests.test_p11_a2_empty_ledger, fixture ledgers and a 33-row fixture list).
