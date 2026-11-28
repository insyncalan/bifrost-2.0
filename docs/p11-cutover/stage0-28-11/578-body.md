**Tech Debt, Severity: Low (the labels on the ticket). Release and owner are set on the board/ledger, not in this body. Tests only, no UI, no layout. The repo already holds a decision and a restore test for this (see "Maybe done"). Code read on clark origin/main ece39f7b9 (read only, nothing run).**

## Maybe done

CLOSE CANDIDATE (no Ready body needed): the Ready lint of the case count (4, needs 10 to 15) does not apply to a row that is closed as shipped by row 1380; if the Product Manager rules keep, six more cases are written then, not before.

Both asks of the ticket are answered on main by row 1380. Proposed: the Head closes this row as shipped/superseded by row 1380, with the reason stated. If the Head does not close it, no build is owed beyond the Product Manager's done-check naming the merged head.

## Scope in and out

In: the two asks of the ticket: "Decide whether Backups carry the copies folder, and add a test for restore plus a reused number."
Out: pruning of kept copies (the title says "never pruned" but the body asks nothing about it: see open question 2); the words on the Backups card and Help; any UI; `dev/tools/publish_public.py` (the ticket does not touch it).
Facts on main (ece39f7b9, checked by reading):
- Decision recorded: `docs/handoff/decision-1380-kept-copies-and-backups.md` ("decided by the Head (ruling of 20-11, Dubai)"): the local backup does not carry the folder `published-copies`; a kept copy is copied out only when 'Copy my backups to' is set; a restore never removes or changes a kept copy; kept copies are never pruned. Same in `src/clark/backup.py:19-21` (DECISION row 1380) and `src/clark/published_copies.py:7` ("Nothing is ever pruned").
- Test for restore plus a reused number: `tests/test_past_reports.py:323` `test_a_real_restore_that_reuses_a_number_for_another_page_is_refused_on_the_visit`; also `:308` `test_a_restored_database_that_reuses_a_number_for_another_page_is_refused_not_shown` and `tests/test_backup_copy.py:708` `test_a_restore_never_removes_a_kept_publication` (names read at those lines; bodies and results NOT CHECKED, nothing run).
Mutation sweep: not applicable (tests only).

## Five items

Size: S
Split: one piece
Risk: data
Test cases:
1. The decision on whether Backups carry the copies folder is recorded: the local backup carries 0 kept copies | test: test_decision_record_1380_present_on_main
2. After a restore, a reused publication number meeting another page's kept copy is refused: the visit gets status 409 code copy_changed and 0 pages are made ready | test: test_a_real_restore_that_reuses_a_number_for_another_page_is_refused_on_the_visit
3. A restored database that reuses a number is refused, not shown | test: test_a_restored_database_that_reuses_a_number_for_another_page_is_refused_not_shown
4. A restore removes 0 kept publications | test: test_a_restore_never_removes_a_kept_publication

Cases 2-4 exist on main (names read, not run). Case 1 is a ruling: the record is `docs/handoff/decision-1380-kept-copies-and-backups.md`; the test name is NEW only if the Head wants a pin (no repo test reads the file today, NOT CHECKED).

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The decision on whether Backups carry the copies folder is written by the person who rules | local backup carries 0 kept copies; kept copies go out only with 'Copy my backups to' (Head ruling of 20-11, as recorded) | no layout | no layout | decision-1380 record; `backup.py:19-21` | NOT CHECKABLE HERE (a ruling): the record file exists on main |
| AP2 | After a restore, a reused publication number meeting another page's kept copy is refused and shown as nothing | status 409 code "copy_changed", 0 pages made ready, first page's kept copy unchanged byte for byte | no layout | no layout | `tests/test_past_reports.py:323`, `:308`; `tests/test_backup_copy.py:708` | BUILT: tests/test_past_reports.py::test_a_real_restore_that_reuses_a_number_for_another_page_is_refused_on_the_visit (read, not run) |

## Words

No visible string is added. None to approve. (Backups card and Help words are pending under row 1380 part a.)

## Source of truth

- The ticket text (original block below) and PR 344 as the ticket cites it (not read).
- Code read on origin/main ece39f7b9: decision record; `src/clark/backup.py:19-21`; `src/clark/published_copies.py:7`; test names at `tests/test_past_reports.py:308`, `:323`, `tests/test_backup_copy.py:708`.
- NOT CHECKED: that the tests pass; PR 344; the comments' reader claims.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main ece39f7b9 lists `dev/tools/publish_public.py`, `tests/test_publish_public.py`, `tests/test_publish_public_slow.py` (guarded) but not `src/clark/backup.py`, `src/clark/published_copies.py`, `tests/test_past_reports.py` or `tests/test_backup_copy.py`. This row touches none of the guarded files.

## Open questions

1. Is this row already done by row 1380? owner: Head; ruling: open (the repo shows AP1 by the record and AP2 by `tests/test_past_reports.py:323`). Recommended: close as shipped/superseded by row 1380.
2. The title says "never pruned": is pruning wanted? owner: owner; ruling: open (the body asks nothing about it; code and record say kept copies are never pruned on purpose). Recommended: no; drop the word from the title.

## Definition of done

DoD-1 | AP1: the decision is recorded by the Head | `git show origin/main:docs/handoff/decision-1380-kept-copies-and-backups.md` exists (a ruling; NOT CHECKABLE HERE beyond the file)
DoD-2 | AP2: restore plus a reused number is refused as copy_changed | tests/test_past_reports.py::test_a_real_restore_that_reuses_a_number_for_another_page_is_refused_on_the_visit passes on the merged head
DoD-3 | no code diff from this row | `git diff origin/main --stat` for the row is empty

## Original ticket text

Names neutralised; the one-line body, verbatim:

> PR 344 read (7bbfc8c7): after a restore, a reused publication number can give 409 copy_changed (untested). Decide whether Backups carry the copies folder, and add a test for restore plus a reused number.

Title: published copies are never pruned and are not covered by Backups and Restore. Comment 24-11: a stage-0 reader APPROVE of an earlier body hash (mechanical check, limited scope; not a full read).
