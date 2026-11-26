**Tech Debt P0, parent row 1371 (delivered, PARTIAL; the parent stays delivered). Missing piece: the six status words that are in indexNote.js but not wired into the page (parent points AP10 to AP15). Classic only (Cards frozen), widths 1400 and 900. The ledger shows an FDE as owner. Priority P0 and the Tech Debt label are on the ticket.**

Code read on origin/main 1015effd (`git -C ... show|grep`, nothing run).

## Scope in and out

In: wire six states into the status line under each source folder in Settings, ask clark (AskSettings.jsx, All projects tab and project tab), as the parent's AP10 to AP15: waiting, updating, paused, failed, cleared, and the All projects line "Indexed for N of N projects". Source of the missing piece: the Human 23-11 ~23:24 order (via the AI lead, WO-M16642): the missing piece is a Tech Debt ticket and the parent row stays delivered; and the Product Manager's Partial Delivery comment 7098228504 on row 1371 (23-11 14:37 Dubai, the ledger created_at 2026-11-23T10:37:04Z), which lists as NOT delivered: "Waiting to index, Updating N files changed, Indexing paused, Could not index this folder, Not indexed. Index again, and the All-projects line "Indexed for N of N projects" (the strings exist only in indexNote.js, unwired; the server reports only reading/done, AskSettings.jsx phaseOf L65-69)", and rules the scope: "the server reports waiting/updating/paused/failed/cleared; the All-projects tab shows projectsNote". Done-check text: ledger comment 7051856582 (21-11 02:12, older) said every line was not built; the 23-11 Partial Delivery comment above is the current statement of what is left.
Out: everything the parent already delivered ("Indexing... N%", "100% indexed", "N files could not be read", "No files to index", the live region at 0, 25, 50, 75 and 100, the "(why)" link); Cards; any new words beyond the ones under Words.
Facts on main: `src/clark/page/src/edit/indexNote.js:7-11` holds WAITING, NO_FILES, PAUSED, FAILED, CLEARED; `:13` holds LINKS (why, retry, reindex); `:28` projectsNote; `:31-38` note() returns the text and link for the phases waiting, reading, updating, paused, failed, cleared. `src/clark/page/src/edit/AskSettings.jsx:19` imports only `announce` and `LINKS`; `:65-70` phaseOf knows only "Indexing... N%" and "100% indexed"; `:89-99` FolderLine prints the server's `line.line` text. `src/clark/ask_index.py:603-622` folder_status returns only the states "reading" and "done". `src/clark/ask_folders.py:195` `reindex(codes)` starts the background read; it is called after add, choose, remove and undo (`:127`, `:225`). The second PR of the parent, named in the parent as st-1371-b2 51e6eb36, is not a known object in this repo copy (`git cat-file -e` fails); the branch `origin/team-stark-1371-index-note` is at 508c2d02 with 3 commits not on main (the words module only, per its commit titles; not read). Size: the FDE counts the diff before the PR; if it is over 5 test files or about 400 lines it is split by the Head, not by the FDE.
Mutation sweep: not run (UI, the Human 19-11, time not checked); none of the files the row touches (`AskSettings.jsx`, `indexNote.js`, `ask_index.py`, `ask_folders.py`) is guarded by CODEOWNERS.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | A folder just added and not started shows its waiting line in the page (parent AP10). | the line reads "Waiting to index" | 1400 and 900 | light and dark | `indexNote.js:7`, `:33`; `AskSettings.jsx:89-99`; `ask_index.py:603-622` | NEW (to write): tests/test_ask_index_page_1366.py::test_a_folder_not_started_says_waiting_to_index |
| AP2 | A change found shows the updating line, and a folder read again says Indexing and not the finished line of its last read (parent AP11). | the line reads "Updating… 1 file changed" for 1 file and "3 files changed" for 3 files | 1400 and 900 | light and dark | `indexNote.js:35`; `AskSettings.jsx:65-70`; `ask_index.py:603-622` | NEW (to write): tests/test_ask_index_page_1366.py::test_a_change_found_says_updating_n_files_changed |
| AP3 | When clark was closed or the computer is busy the note says paused (parent AP12). | the line reads "Indexing paused. It carries on when clark is open" | 1400 and 900 | light and dark | `indexNote.js:9`, `:36` | NEW (to write): tests/test_ask_index_page_1366.py::test_a_paused_folder_says_it_carries_on_when_clark_is_open |
| AP4 | A failed folder says it could not be indexed, and the link starts the read again; the link is a real control with that name (parent AP13). | the line reads "Could not index this folder." and the link is named "Try again"; one press calls reindex (`ask_folders.py:195`) once | 1400 and 900 | light and dark | `indexNote.js:10`, `:13`, `:37`; `ask_folders.py:195` | NEW (to write): tests/test_ask_index_page_1366.py::test_failed_says_could_not_index_and_try_again_starts_the_read |
| AP5 | A folder whose index was cleared says it is not indexed, and the link starts the read again (parent AP14). | the line reads "Not indexed." and the link is named "Index again"; one press calls reindex (`ask_folders.py:195`) once | 1400 and 900 | light and dark | `indexNote.js:11`, `:13`, `:38`; `ask_folders.py:195` | NEW (to write): tests/test_ask_index_page_1366.py::test_cleared_says_not_indexed_and_index_again_starts_the_read |
| AP6 | On a project tab a folder for all projects shows the state for the open project; on the All projects tab it says how many projects are indexed (parent AP15). | on the All projects tab the line reads "Indexed for 3 of 3 projects" when 3 of 3 projects that use the folder are indexed; on a project tab it shows the open project's own state | 1400 and 900 | light and dark | `indexNote.js:28`; `AskSettings.jsx:140`, `:339` | NEW (to write): tests/test_ask_index_page_1366.py::test_the_all_projects_tab_says_indexed_for_n_of_n_projects |
| AP7 | The server reports the five states the page shows, so the page reads them and does not invent them (Product Manager ruling in comment 7098228504). | `folder_status` returns the states "waiting", "updating", "paused", "failed" and "cleared" besides "reading" and "done"; 0 states of the 7 are missing | no layout | no layout | `ask_index.py:603-622`; comment 7098228504 | NEW (to write): tests/test_ask_index_status_1366.py::test_folder_status_reports_the_five_new_states |

## Words

All strings are already in the module `indexNote.js` and are approved: NEW-WORDS lines 2099 and 2110 (the Head, 21-11, items 4 to 12 of the Product Manager's answers file); no string is new, none needs the Head again:
- "Waiting to index" (in NEW-WORDS)
- "Updating… 1 file changed" and "3 files changed" (in NEW-WORDS)
- "Indexing paused. It carries on when clark is open" (in NEW-WORDS)
- "Could not index this folder." with the link "Try again" (in NEW-WORDS)
- "Not indexed." with the link "Index again" (in NEW-WORDS)
- "Indexed for 3 of 3 projects" (in NEW-WORDS)

## Source of truth

- The parent row 1371 body (points AP10 to AP15) and its Partial Delivery comment 7098228504 (Product Manager, 23-11 14:37 Dubai).
- Code on origin/main 1015effd: the files and lines named in Scope.
- NEW-WORDS lines 2099 and 2110 for the strings.
- Old-word tests (read on origin/main 1015effd, nothing run). Stay as they are, because they read a folder with no run in progress (still "done") or a run at a percent (still "reading"), and AP2 and AP7 add words without removing these two: tests/test_ask_index_status_1366.py lines 80 and 82 (done, "100% indexed. 1 file could not be read"), 123 (reading "Indexing\u2026 25%" with a live run; the same test's `{}` check shows done), 145 (reading "Indexing\u2026 0%" during a run), 210 (done after an add; the route body); tests/test_ask_index_names_1366.py lines 582, 597 and 880 (the done line text only), 707 (done) and 709 (reading "Indexing\u2026 25%"). Probably must change: tests/test_ask_index_page_1366.py lines 127, 130, 131, 139, 147 and 148 assert the All projects tab folder line `#ask-all-folder-list .ask-folder-line` is "Indexing\u2026 0%" or "100% indexed"; AP6 (the All projects tab shows projectsNote) may replace that text; whether the line stays beside the projects note is not checked until the build, so the FDE changes these lines if they fail and says so in the PR. Other test files: tests/test_ask_index_page_1366.py lines 89 to 109 (project tab, "100% indexed" and "(why)") stay; tests/test_ask_index_pictures_1366.py line 106 (starts with "100% indexed") stays; tests/test_index_note.py lines 32 to 96 test `note()` for reading and done, and `indexNote.js` is not changed by this row, so they stay. `git grep` for `folder_status` in other tests found no state assert beyond these files (test_ask_index_review_1366.py:98 asserts `{}`; stays). Not checked: whether any of the stay lines fails once AP2 and AP7 are built, since nothing was run.
- Not checked: by eye at 1400 and 900, light and dark; the second PR's contents (its sha is not in this repo copy); every test below is a proposal, nothing was run.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main 1015effd (read in full, 17 lines of rules) lists `/.github/`, ci_scan.py, publish_public.py, the update and signing files and some tests; `src/clark/page/src/edit/AskSettings.jsx`, `src/clark/page/src/edit/indexNote.js`, `src/clark/ask_index.py`, `src/clark/ask_folders.py` and `tests/test_ask_index_page_1366.py` and `tests/test_ask_index_status_1366.py` are not on it.

## Open questions

1. Does the server report the five states, and does the All projects tab show projectsNote? owner: Product Manager; ruling: Product Manager 23-11, comment 7098228504: "the server reports waiting/updating/paused/failed/cleared; the All-projects tab shows projectsNote" (answered; AP7 and AP6).
2. Does the page already show these states today? owner: FDE; ruling: answered by fact: no; `AskSettings.jsx:65-70` phaseOf knows only reading and done, and `ask_index.py:603-622` returns only "reading" and "done" (origin/main 1015effd).

## Definition of done

DoD-1 | AP1: a folder not started shows "Waiting to index" at 1400 and 900, light and dark | tests/test_ask_index_page_1366.py::test_a_folder_not_started_says_waiting_to_index (NEW)
DoD-2 | AP2: a change found shows "Updating… 1 file changed" and "3 files changed" | tests/test_ask_index_page_1366.py::test_a_change_found_says_updating_n_files_changed (NEW)
DoD-3 | AP3: a paused folder shows "Indexing paused. It carries on when clark is open" | tests/test_ask_index_page_1366.py::test_a_paused_folder_says_it_carries_on_when_clark_is_open (NEW)
DoD-4 | AP4: a failed folder shows "Could not index this folder." and "Try again" starts the read | tests/test_ask_index_page_1366.py::test_failed_says_could_not_index_and_try_again_starts_the_read (NEW)
DoD-5 | AP5: a cleared folder shows "Not indexed." and "Index again" starts the read | tests/test_ask_index_page_1366.py::test_cleared_says_not_indexed_and_index_again_starts_the_read (NEW)
DoD-6 | AP6: the All projects tab shows "Indexed for 3 of 3 projects"; a project tab shows the open project's state | tests/test_ask_index_page_1366.py::test_the_all_projects_tab_says_indexed_for_n_of_n_projects (NEW)
DoD-7 | AP7: the server reports the five new states | tests/test_ask_index_status_1366.py::test_folder_status_reports_the_five_new_states (NEW)

Each test fails when its change is reverted. Tests passed and Scan are green on the merged head; the Product Manager writes APPROVE-DONECHECK naming the merged head. The parent row 1371 stays delivered.

Signed: Wanda (AI lead)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> **Source:** Romanoff done-check of row 1371 (23-11, PARTIAL); Alan 23-11 ~23:24 via Wanda WO-M16642: the missing piece is a Tech Debt ticket and the parent row stays delivered. File: ~/wo/state/donechecks-23-11/1371.md. Filed by Jarvis.
>
> ## What is missing
> Row 1371 (ask clark index settings): the second PR is not on main (branch team-stark-1371-index-note, 51e6eb36); rows AP10 to AP15 are not built: the Waiting, Updating, Paused, Failed, Not indexed and Indexed-for-N words are not wired in AskSettings.jsx.
>
> ## Acceptance points
> AP1 to AP6 (row AP10 to AP15): each status shows its approved words in AskSettings.jsx at 1400 and 900, light and dark, with a test each. The exact strings are listed by Stark and approved by Jarvis in NEW-WORDS first.
>
> ## Definition of done
> Each acceptance point above is built and has a named test that fails when the change is reverted; Tests passed and Scan are green on the merged head; Romanoff writes APPROVE-DONECHECK naming the merged head. Not checked until the build: anything not named here.
>
>
> <!-- dume:td-partial-1371 -->
