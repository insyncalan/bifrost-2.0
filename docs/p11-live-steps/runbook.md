# P11 live steps B1 to B7: runbook (draft, local; nothing here is run by this file)

Source: `docs/p11-cutover/steps.md` sections B and C. Script: `engine/tools/cutover_day.py` (three subcommands, dry by default). Every command is run from the repo root.

## What the script does and does not do
- Dry by default: without `--run` a subcommand prints what it would do and writes nothing.
- With `--run` it writes only under `--work`, a scratch folder the caller names. It refuses a `--work` that is the ledger's own folder or inside it.
- The ledger named is only read (copied). Every dume command runs on a copy inside `--work`. There is no `--apply`: the import (B4) is not in this script.
- Each check prints `OK`, `FAIL` or `NOT CHECKED`, then the command and its exit code. A command that errors is `NOT CHECKED`, never `OK`.
- Exit, the same for `b3-copy`, `b5-check` and `rollback-put-back`: 0 all OK; 1 a FAIL; 2 anything NOT CHECKED, a refusal, a bad argument.
- Every dume call runs with `--no-catch-up` (read-only: a copy is not repaired from its backup before it is judged; except `rebuild`, which takes no flag: cutover_day runs `dume LEDGER rebuild` flag-free (dry), and `rebuild --no-catch-up` is REFUSED, exit 2, because it would rewrite ticket_state from the plain fold). A dume exit 1 is a FAIL only when dume printed its report on stdout; a `Traceback` or `No module named` on stderr, or exit 1 with nothing on stdout, is NOT CHECKED.
- `b3-copy` copies the ledger and its backup only (never `-wal` or `-shm`), runs selfcheck, verify-backup and checksum on the copy, and removes the `kept/` it made if any of them is not OK (FAIL exit 1, cannot run exit 2). `b5-check` refuses when `work/b5` is there already (it never removes a folder) or holds the ledger.

## The order
| # | step | who | scripted? | what it prints |
|---|---|---|---|---|
| B1 | A1 to A4 read on the day's files; the Active Sprint export row count written down | builder, reader checks | partly: A1, A3 and A4 have their own commands in `steps.md`; the export count is read by `b5-check --count-file` later | A1 one JSON line a day; A3 `Ran 1 test, OK`; A4 three exit codes |
| B2 | Writers stopped: Keeper cron and the old ledger's writers off | head of delivery | LIVE, not scripted | nothing from here |
| B3 | Copy kept: ledger file AND `.backup.jsonl`, dume checksum written down | head of delivery / lead | `b3-copy` | the copy folder, the dume checksum, `OK b3-copy ...` |
| B4 | Import `cd engine && python3 -m bifrost.cutover LEDGER.db active-sprint.json --apply`, target LEDGER.db = a NEW EMPTY Bifrost ledger file (never the snapshot copy, never the tower's live ledger) | builder, on the lead's word | LIVE, not scripted (`bifrost/cutover.py` is on main, PR #321) | the importer's own lines |
| B5 | `b5-check` runs on a COPY of B4's LEDGER.db (the ledger and its backup copied to work/b5 under `--work`, never `-wal` or `-shm`; the live LEDGER.db is only read for the copy, never opened for write; B4's file is the NEW EMPTY ledger); its row count must equal the list count; rebuild, selfcheck, verify-backup exit 0 | reader | `b5-check` | four lines: row count, rebuild, selfcheck, verify-backup |
| B6 | Tower dashboards and pipeline view read the new ledger, each looked at once | head of delivery names the runner, lead verifies | LIVE by eye; the count compare `b6-count-check` exists (dry, read-only) | by eye at the live pages: NOT CHECKED by any script; the count per `views_build.py` file against the ledger: `OK` or `FAIL page: shows N, dume M` |
| B7 | The owner signs the cutover record | owner | LIVE, not scripted | nothing |
| C2-C3 | Rollback (before B7): put back both kept files, checksum equals B3, checks exit 0 | head of delivery | `rollback-put-back` on a scratch ledger only | four lines: checksum, selfcheck, verify-backup, rebuild |

Rollback order, as in steps.md section C: C1 stop the clock; C2 put back both kept files; C3 checksum equal to B3 and the checks exit 0; C4 old ledger writable and Keeper cron back. C1 and C4 are LIVE and belong to the owners of those boxes; C2 and C3 are the scripted drill. Dry read checks only, on a crontab saved as text: `cutover_day.py c1-check` (tick and hourly stopped) and `cutover_day.py c4-check` (old ledger writable, Keeper cron line active); they change nothing.

## Commands (copy and paste; replace the capitals)
```
# B3, dry first, then for real into a scratch folder
python3 engine/tools/cutover_day.py b3-copy LEDGER.db --work SCRATCH
python3 engine/tools/cutover_day.py b3-copy LEDGER.db --work SCRATCH --run
# write down the checksum it prints (also in SCRATCH/kept/MANIFEST.json)

# B5, after the import (B4, live)
python3 engine/tools/cutover_day.py b5-check LEDGER.db --count-file active-sprint.json --work SCRATCH --run

# C2-C3, drilled on a scratch copy of the ledger inside SCRATCH (never the live file)
python3 engine/tools/cutover_day.py rollback-put-back --kept SCRATCH/kept --target SCRATCH/scratch/ledger.db --work SCRATCH --run
```
`--count-file` is the Active Sprint export (a JSON list, its length is the count) or a file holding just the number. `rollback-put-back` refuses a target outside `--work`: on the day, the real put back (C2) is done by hand by the head of delivery with the two kept files, then `dume checksum`, `selfcheck`, `verify-backup`, `rebuild` are read as in B5.

A2 (steps.md section A, the dry import) is run on an EMPTY scratch ledger: a new path with no file yet, `cd engine && python3 -m bifrost.cutover SCRATCH.db active-sprint.json`, exit 0 with "dry run: N rows, 0 refused". A2 is run on an EMPTY scratch ledger ONLY: a seeded copy is not A2 (a dry run on the seeded shadow ledger refuses every ticket that already has events, exit 1, nothing written, and is not expected to exit 0; PM ruling).

## LIMIT
- Tested only on scratch ledgers made with the repo's Gateway in a temp folder. Not run on a real box, the real ledger or the real Active Sprint list.
- A copy of a ledger file while a writer has it open was NOT tested; B2 exists for that. The `-wal` is not copied: a ledger whose last writes are only in its `-wal` is copied behind its backup and `b3-copy` refuses it (verify-backup FAIL); stop the writer cleanly first (B2).
- `b5-check`: the count is the WHOLE ledger's ticket count, so it fits only an empty-then-imported ledger; on a ledger with tickets from before the import it reports FAIL on the row count.
- `rollback-put-back` without `--ledger` cannot know which file is live: it only checks the target is inside `--work`. Pass `--ledger LIVE.db` and it also refuses that file or any file in its folder as the target.
- `b5-check` checks a copy of the ledger, taken at that moment: a write after the copy is not seen.
- The live steps B2, B4, B6, B7 and C1, C4 are named, not written out.

## LIMIT added 27-11 (S3 dry import on PR 8 merged with main, scratch ledgers)
- The import (`bifrost.cutover`) was run on an EMPTY rebuilt ledger; run with `--apply` on a copy of the seeded shadow db, it refused every ticket that was already there ("seq 1 is not the next one"). That the target is an empty ledger is an operating rule of B4, not a check the tool makes: the code (`run` and `_taken` in `engine/bifrost/cutover.py`) skips a ticket that already has a cutover TICKET_CREATED event (counted as duplicate) and refuses, writing nothing, a ticket that has events in the ledger that are not the cutover's. The real import is therefore not a step on the seeded shadow db.
- The dry run (no `--apply`) writes nothing: it opens the ledger read-only (`_taken`), and only when the file exists; on a missing ledger it creates no file. It shows the list file is well formed and no ticket clashes ("dry run: N rows, 0 refused, nothing written"). The count check is `--apply` on an empty scratch ledger: with the Active Sprint export of 27-11 (33 rows) it gave "33 created, rebuild equals live: yes", and a second run created 0 (the 33 tickets were skipped as duplicates, not refused).
- The import writes TICKET_CREATED only, from `row` and `title`; the Active Sprint list is a board export (B1).
