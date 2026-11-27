**Feature / Spike (storage), no priority label on the ticket, row 1429, follow-up of row 1366 item 22. Keep the ask index folder out of Time Machine. Not a UI row (no page change): widths and themes do not apply. The ledger shows no owner and no labels: the owner is not set. Stage 0.**

Code read on origin/main 1e167e32 (`git -C ... show|grep`, nothing run).

## Scope in and out

In: (1) decide how the index folder `ask-index` in the data folder is kept out of Time Machine backups, which the ticket says "Needs a Mac check on how"; (2) implement that decision; (3) record the result on the row 1366 ticket. The ticket's own words for the state until then: "Until then the index is backed up like the data folder and is only a copy that clark rebuilds if deleted."
Source: the ticket body; the Head's ruling it quotes ("Jarvis ruling 03:29, 20-11", clock time of the day as written, not checked); row 1366 body ("should be left out of Time Machine (to check how)") and its comment 7025174584 ("Follow-up row: #1429 (ask index out of Time Machine)"). The 1366 scope text lists "Time Machine exclusion (ticket 1429)" as OUT of that row.
Out: the app's own `.db` backup copies of `clark.db` (the 1366 body says the index is not in them: not checked here beyond that quote); any word shown to the person (none is named by the ticket); mail files; everything else in row 1366.
Facts on main: `src/clark/ask_index.py:77` `path_for` builds `<data folder>/ask-index/<code>.db`; `:80-88` `remove_all` deletes the `.db`, `-wal`, `-shm` and `-journal` files in that folder; `:3` says one file per project, 0600 in a 0700 folder, never inside a source folder. `git grep -i "time machine|tmutil|timemachine"` over `src`, `dev` and `README.md` finds nothing that excludes anything from a backup (the only `xattr` hit is `dev/RELEASING.md:28`, the quarantine mark, unrelated). So nothing is built. How to exclude a folder on macOS: not checked (no Mac on this box).
Size: small if the method is one call at the point where the folder is made; the FDE counts the diff before the PR (5 test files or about 400 lines at most).
Mutation sweep: undecided, see open question 3. The row adds non-UI storage logic, but none of the files it would touch is on CODEOWNERS.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The method is chosen after a check on a Mac, and the choice is written down on the row. | none, because the method needs a Mac check | no layout | no layout | ticket body "Needs a Mac check on how" | NOT CHECKABLE HERE (a ruling and a Mac check, no test) |
| AP2 | After the index folder is made, macOS is told to leave it out of Time Machine, once per folder, and nothing else in the data folder is excluded. | the folder `ask-index` is excluded; 0 other folders of the data folder are excluded; the call is made 1 time per make of the folder | no layout | no layout | `ask_index.py:77-88`; ticket body "keeping the index folder (ask-index in the data folder) out of Time Machine" | NEW (to write): tests/test_ask_index_backup_1429.py::test_the_ask_index_folder_is_marked_out_of_backups_once (with the macOS call replaced by a recorder, because Time Machine is not checkable on this box) |
| AP3 | If the exclusion fails or the system is not a Mac, asking and indexing still work and the person sees no new error. | 0 new error messages; the index builds as before | no layout | no layout | ticket body "is only a copy that clark rebuilds if deleted" | NEW (to write): tests/test_ask_index_backup_1429.py::test_a_failed_exclusion_does_not_stop_the_index |
| AP4 | The result is recorded on the row 1366 ticket as a comment. | 1 comment on row 1366 that says the chosen method and the Mac check | no layout | no layout | ticket body "Record the result on the Row 1366 ticket" | NOT CHECKABLE HERE (a ledger act by the Head, no test) |

Standing note: To add or change anything in build, post an amendment on this ticket and get it approved by the dev lead; the builder never changes scope silently.

## Words

No visible string is named by the ticket and none is proposed here. If the build shows the person a note about the exclusion, the words go to the Head first; nothing is built until then.

## Source of truth

- The ticket body (below) and row 1366 body and comment 7025174584.
- Code on origin/main 1e167e32: `src/clark/ask_index.py:3`, `:77`, `:80-88`.
- Not checked: the Mac method itself, whether the exclusion survives the folder being deleted and made again, any test run.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main 1e167e32 (read in full) lists `/.github/`, the scan and publishing tools, the update and signing files, `src/clark/__main__.py`, `src/clark/updates.py`, `update_helper.py`, `same_version_heal.py` and some tests; `src/clark/ask_index.py` is not on it. If the build touches `src/clark/__main__.py` it becomes guarded: two reads and the mutation line are owed then.

## Open questions

1. How is the folder excluded on a Mac? owner: Product Manager; ruling: no method is chosen by PM now; the FDE or the Human checks on a Mac how to exclude the folder and writes the result on this row before any build; the candidates (xattr com.apple.metadata:com_apple_backup_excludeItem, tmutil addexclusion) are unchecked general knowledge (source: Romanoff PM comment 7128567614, 24-11). Recommended: the FDE or the Human checks on a Mac, and the result is written on this row before any build. Candidates seen only from general knowledge, not checked: the extended attribute `com.apple.metadata:com_apple_backup_excludeItem` on the folder, or the command `tmutil addexclusion`.
2. Is a folder that is excluded still excluded when clark deletes and re-makes it (`ask_index.py:80-88` removes files, not the folder)? owner: FDE; ruling: open (Romanoff PM comment 7128567614: not PM's, owner FDE; needs the Mac check). Recommended: the build marks the folder every time it makes it.
3. Is a mutation sweep owed? owner: Head; ruling: sweeps only on critical/guarded files and new logic: if the PR touches neither, none, same PR line (mutation sweep: not run (wording, Alan 19-11)); if it does, owed (source: Head Jarvis 27-11 16:34, from Alan 19-11 ~15:20 mutation rule). Recommended: one hostile test (the call is skipped when the folder is made) and no full sweep.

## Definition of done

DoD-1 | AP1: the method is chosen after a Mac check and written on the row | NOT CHECKABLE HERE (a ruling and a Mac check; the Product Manager rules)
DoD-2 | AP2: the index folder is marked out of backups once and nothing else is | tests/test_ask_index_backup_1429.py::test_the_ask_index_folder_is_marked_out_of_backups_once (NEW)
DoD-3 | AP3: a failed exclusion does not stop the index | tests/test_ask_index_backup_1429.py::test_a_failed_exclusion_does_not_stop_the_index (NEW)
DoD-4 | AP4: the result is a comment on row 1366 | NOT CHECKABLE HERE (a ledger act by the Head, no test)

Each test fails when its change is reverted. Tests passed and Scan are green on the merged head; the Product Manager writes the done-check naming the merged head.

Signed: Wanda (AI lead)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> Row 1366 item 22 shipped without the ask index excluded from Time Machine backups (Jarvis ruling 03:29, 20-11).
>
> To do:
> - Decide and implement keeping the index folder (ask-index in the data folder) out of Time Machine. Needs a Mac check on how.
> - Record the result on the Row 1366 ticket.
>
> Until then the index is backed up like the data folder and is only a copy that clark rebuilds if deleted.
