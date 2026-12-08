# G11 V3 acceptance run (clark-plan #2027)

## What #2027 is

clark-plan #2027 is the final acceptance ticket of goal G11, point V3: a harmless, docs-only ticket that must travel Backlog to Released by the pipeline alone, with no person message between the moves. This file is the one docs line the pipeline picks up, builds, QA-reads, merges and releases on its own. No code changes with it.

## Acceptance points (as the ticket states them)

| # | What must be true | Exact value | Source | Test |
|---|---|---|---|---|
| AP1 | the ledger event trail shows every move of this row from stage 0 to stage 6 | moves 0 to 1, 1 to 2, 2 to 3, 3 to 4, 4 to 5, 5 to 6 | KV ITEMS events for this row | the shadow report plus the ledger event list for this row, read by the QA reader |
| AP2 | no move has a person-sent message as its cause | 0 person messages | event `basis` of each move names a tick, never a person | same event list |
| AP3 | the issue is closed and the board Release is set by the engine | closed 1, Release set 1 | release step (G13) | board read after stage 6 |

## What check() judges

`engine/bifrost/v3_acceptance.py` `check(ticket, ledger_events, board_rows, notifier_events, messages, read_at=None)` (line 65) is a pure judge. It returns a verdict of PASS, FAIL or NOT CHECKED.

- AP1: the first ledger event must be stage 0, then each stage 0..6 must be entered from the stage before (lines 90-117); a missing or skipped move is FAIL. Each move also needs its board order (`_board_has`, line 52; lines 118-123).
- AP2: a ledger event whose source is a hand move (`HAND_SOURCES`, line 15) or whose role is one of the person roles (`PERSON_ROLES`, line 16), or any row in `messages`, counts as a person message or hand move and gives FAIL (lines 125-134).
- Failures: a failure event must have exactly one sent notifier event to a lead (lines 136-154).
- A fact not read gives NOT CHECKED and never PASS (lines 160-165).
- AP3 (issue closed, board Release set) is not judged by check(); the QA reader reads it from the board after stage 6.

Tests of the judge: `engine/tests/test_v3_acceptance.py`.

## What is not yet live

The ticket stays at Backlog until the cron lines and switches for pickup, queue, qa, merge, release and cut are installed live. Then the lead moves it to Ready and starts the run. `docs/bifrost-go-live.md` lines 48-54 set the install order (dry first, 3 clean dry runs, owner flips the switch, `cut_run` and `release_exec` last); line 54 records that, at 13:40 Dubai 03-12, only merge_failed_run, exit_tick_run, merge_tick_run and live_gates_run had crontab lines and that no other bifrost-2.0 tick had one.

## Not checked

- Not checked: the live KV event trail for #2027 (no run has started).
- Not checked: the live board and the crontab now; the cron facts above are as the go-live doc states them.
- Not checked: that the go-live doc line numbers stay the same after later edits.

## Export files of tools/v3_acceptance_run.py (row 2232)

`--board-orders`, `--notifier` and `--messages` each take an export object `{"written_at": int epoch seconds, "rows": [...]}` (a bare list is the old form and is no longer read). The written_at is the exporter's own clock, inside the json, never the file mtime. A file whose written_at is missing, not an int (a string, a float, a bool, null, a negative), more than 5 minutes ahead of now or older than 2 hours is NOT CHECKED (exit 2), never a PASS, so a stale empty export cannot pass AP2. `--items` keeps its own rule (6 hours by the fetched_at inside). No exporter is edited by this row: a file that does not carry written_at is NOT CHECKED until the exporter writes it.
