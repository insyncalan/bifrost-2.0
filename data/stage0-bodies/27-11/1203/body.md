**Feature, UI, Classic only (Cards frozen), widths 1400 and 900. No label on the ticket; the ledger owner is empty and the ledger release field is set by the Head, not by this draft. Marked for the Human's review (comment 6943365649, 17-11-2026). Large row: see Open questions 1 (split).**

Code read on origin/main 8e5b753d (the line numbers below were not re-checked on a newer head; on 27-11 `UseCasesPage.jsx` still has the Commitment cell dash and labelled Group by and Sort by buttons, but lines have moved) (`git -C ... show|grep`, nothing run).

## Scope in and out

In (the approved mock-up, the Human 15-11-2026: "use case mockup approved include mockups in ticket and include in 109"; the 7 findings of the done-check, comments 6943270984 and 6943337797; the Product Manager ruling 23-11 10:41, comment 7093582829): the tile, the Commitment column kept at 900, icon-only Group by and Sort by, the + button at the heading's right, small-capital column heads, the first column and the next-steps text, the milestone shown once, the chips, the saved-view tab menu, right click Archive and Delete, Add use case opening the peek.
Out: the State list (Forecast, On track, At risk, Slipped, Achieved with icon and colour) replacing On track, Flag, High risk, Done: the Product Manager ruling 23-11 makes it "Own child row B: data migration + NEW-WORDS approval" (the old four are still in `useCasesList.js:9`, `changes.py:282`, `UseCaseDetail.jsx:29`; not touched here); the peek rules (below the banner, drag width, Esc, the ⋯ dropdown) are row 1202; the Cards theme; any data change.
Status of the row's words: the Head approved the five state words (comment 7093582829); they are not in this box's NEW-WORDS copy; they belong to the child row.
Facts on main (origin/main 8e5b753d, UseCasesPage.jsx): the project name sits above the h1 "Use cases" (`:331-335`), so the heading's eyebrow is built; with rows, the Add use case tile sits in the tab line (`:340`, `:303-309`), not at the heading; Group by and Sort by are labelled menus in Classic (`:318-319`, `chevron={false}`, class "btn sm"); the Commitment cell exists (`:89`) and the grey line repeats the commitment when the window is 900 or narrower (`:77`, `:81`; the comment at `:70` and `narrowHeader.js:5` set 900 as the cut; where the column itself is dropped at 900 is not located: `useColumns("uc")` at `:210` was not read); `StepsBadge` is imported at `:11`; the next steps draw a progress bar (`:87`); the saved-view tabs, "+ New view" and a delete with Undo exist (`:253`, `:336-340`). A search of `src/clark/page` for `D9E0EF` found no hit, so the tile border value is not in the page code (shell.css `:2695` makes `.frame.ucl` transparent with no border).
The mock-up file (`mockups/use-cases/uc-mockup.html` on branch team-friday-mockups of the plan repo) is not on this box: its numbers are read only from the ticket and its comments. The ruling's note on the first child: ruling line cites `UseCasesPage.jsx:70` for the 900 hide and `:305-306` for Group by and Sort by; on 8e5b753d `:70` is the comment of the row and the Classic buttons are at `:318-319` (`:305-306` is the non-Classic tools).
Mutation sweep: not run (UI).

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The use cases are on a tile on the default list, not only when grouped (finding 1, comment 6943337797). | the tile has a rounded corner and a 1px border #D9E0EF with its column header row; the ungrouped list has 1 tile and a grouped list has 1 tile per group | 1400 and 900 | light and dark | comments 6943270984, 6943337797; `UseCasesPage.jsx:323` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_ungrouped_list_is_on_a_tile |
| AP2 | The Commitment column stays visible at 900 (ruling 1, comment 7093582829). | the "Commitment" column sits between "Status" and "Next steps" at 1400 and at 900; the grey line under the title does not repeat the commitment at 900 | 1400 and 900 | light and dark | comment 7093582829; `UseCasesPage.jsx:77`, `:81`, `:89` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_commitment_column_is_drawn_at_900 |
| AP3 | A use case with no commitment shows a dash, also as the group's head (finding 2). | the cell and the group head for no commitment read "\u2014" (the group head today reads "None") | 1400 and 900 | light and dark | comment 6943337797; `UseCasesPage.jsx:89`; `useCasesList.js:100` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_no_commitment_shows_a_dash_in_the_cell_and_the_group_head |
| AP4 | Group by and Sort by are icon-only buttons beside the filter bar at its right (ruling 2; finding 4). | each button is 34x32 with title "Group by" or "Sort by" and the same text as aria-label | 1400 and 900 | light and dark | comment 7093582829; comment 6943337797; `UseCasesPage.jsx:318-319` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_group_by_and_sort_by_are_icon_only_34x32 |
| AP5 | The + button is at the right of the heading, not in the tab line (finding 5). | the "Add use case" button is a child of the heading row, on the same line as the h1 "Use cases" | 1400 and 900 | light and dark | comment 6943337797; `UseCasesPage.jsx:331-340` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_add_button_is_in_the_heading_row |
| AP6 | The column heads are small capitals with letter spacing (finding 6). | the heads "Use case", "Where it stands", "Status", "Commitment", "Next steps" are in small capitals; the letter-spacing number comes from the mock-up (open question 2) | 1400 and 900 | light and dark | comment 6943337797; `UseCasesPage.jsx:71` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_column_heads_are_small_capitals |
| AP7 | The first column shows the title with the id and reference line under it, and the next steps are plain text (finding 7). | the line under the title carries the id and reference; no boxed "UC 1"; the next steps read "1 next step" and "3 next steps" with no dark circle | 1400 and 900 | light and dark | comment 6943337797; `UseCasesPage.jsx:80-81`, `:87` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_first_column_and_next_steps_are_plain_text |
| AP8 | One milestone is shown per use case, the first one named, as a link and a dropdown; no data change (ruling 4). | the cell shows 1 milestone name; a use case linked to 3 milestones shows the first and the data keeps all 3 | 1400 and 900 | light and dark | comment 7093582829 | NEW (to write): tests/test_use_cases_redesign_1203.py::test_one_milestone_is_shown_and_the_data_keeps_all |
| AP9 | The chips Status, Commitment and On the dashboard are as the mock-up draws them (ruling 4). | the peek head shows 3 chips: "Status", "Commitment", "On the dashboard" | 1400 and 900 | light and dark | comment 7093582829; ticket body | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_peek_head_shows_three_chips |
| AP10 | Rows have no ⋯ button; right click gives Archive and Delete. | 0 ⋯ buttons per row; the right-click menu has 2 items: "Archive" and "Delete" | 1400 and 900 | light and dark | ticket body; `UseCasesPage.jsx:97` (the row's eye is its only button after the title) | NEW (to write): tests/test_use_cases_redesign_1203.py::test_a_row_has_no_more_button_and_right_click_has_archive_and_delete |
| AP11 | The saved-view tabs have the Work items tab menu: Save as new, Rename, Move, Duplicate, Delete with Undo, and + New view. | the menu has 5 items: "Save as new", "Rename", "Move", "Duplicate", "Delete"; Delete shows an Undo | 1400 and 900 | light and dark | ticket body; `UseCasesPage.jsx:253`, `:336-340` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_view_tab_menu_has_the_five_actions |
| AP12 | Add use case creates the record and opens its peek at once; a work item ID in Details opens that work item's peek. | 1 press of "Add use case" makes 1 record and opens 1 peek; an ID press opens the work item peek | 1400 and 900 | light and dark | ticket body; peek rules are row 1202 | NEW (to write): tests/test_use_cases_redesign_1203.py::test_add_use_case_opens_the_peek_at_once |

## Five items

Size: L
Split: AP1 to AP12 are one page and one design, but the row is large; proposed split in Open questions 1 (tile and columns: AP1, AP2, AP3, AP6, AP7; controls: AP4, AP5, AP10, AP11; milestone, chips and peek links: AP8, AP9, AP12), awaiting the Head's ruling. The State list is the separate child row B (Scope out); its issue number is NOT CHECKED (a search of the plan repo found no such issue).
Risk: visible UI
Test cases:
1. the ungrouped list is on a tile (AP1) | test: tests/test_use_cases_redesign_1203.py::test_the_ungrouped_list_is_on_a_tile
2. the Commitment column is drawn at 900 (AP2) | test: tests/test_use_cases_redesign_1203.py::test_the_commitment_column_is_drawn_at_900
3. no commitment shows a dash in the cell and the group head (AP3) | test: tests/test_use_cases_redesign_1203.py::test_no_commitment_shows_a_dash_in_the_cell_and_the_group_head
4. Group by and Sort by are icon-only 34x32 (AP4) | test: tests/test_use_cases_redesign_1203.py::test_group_by_and_sort_by_are_icon_only_34x32
5. the Add use case button is in the heading row (AP5) | test: tests/test_use_cases_redesign_1203.py::test_the_add_button_is_in_the_heading_row
6. the column heads are small capitals (AP6) | test: tests/test_use_cases_redesign_1203.py::test_column_heads_are_small_capitals
7. the first column and next steps are plain text (AP7) | test: tests/test_use_cases_redesign_1203.py::test_the_first_column_and_next_steps_are_plain_text
8. one milestone is shown, the data keeps all (AP8) | test: tests/test_use_cases_redesign_1203.py::test_one_milestone_is_shown_and_the_data_keeps_all
9. the peek head shows three chips (AP9) | test: tests/test_use_cases_redesign_1203.py::test_the_peek_head_shows_three_chips
10. a row has no more button, right click has Archive and Delete (AP10) | test: tests/test_use_cases_redesign_1203.py::test_a_row_has_no_more_button_and_right_click_has_archive_and_delete
11. the view tab menu has five actions (AP11) | test: tests/test_use_cases_redesign_1203.py::test_the_view_tab_menu_has_the_five_actions
12. Add use case opens the peek at once (AP12) | test: tests/test_use_cases_redesign_1203.py::test_add_use_case_opens_the_peek_at_once

## Words

All strings below are already in the page code; those not found in this box's NEW-WORDS copy are marked:
- "Use cases" (in NEW-WORDS line 2324)
- "Group by" and "Sort by" (in NEW-WORDS line 1752)
- "Status" (in NEW-WORDS)
- "Archive" and "Delete" (in NEW-WORDS)
- "Commitment" NEEDS HEAD (in the page code at `UseCasesPage.jsx:71`; not in this box's copy)
- "Where it stands" NEEDS HEAD (page code `:71`)
- "Next steps" (in NEW-WORDS)
- "Use case" NEEDS HEAD (page code `:71`)
- "Add use case" NEEDS HEAD (page code `:309`)
- "On the dashboard" (in NEW-WORDS)
- "Save as new" NEEDS HEAD, "Rename" NEEDS HEAD, "Move" NEEDS HEAD (the ticket's tab menu; not in this box's copy)
- "1 next step" NEEDS HEAD and "3 next steps" NEEDS HEAD (the plain text in the mock-up)
- "Duplicate" (in NEW-WORDS)
The words need the Head's approval before the build where marked.

## Source of truth

- The ticket body, with the Human's approval of 15-11-2026 and the mock-up named in it (not on this box).
- Comments 6943270984, 6943337797, 6943365649 (the Human 17-11-2026, with the review findings 1 to 7) and 7093582829 (the Product Manager ruling 23-11 10:41, posted by the Head).
- Code on origin/main 8e5b753d: `src/clark/page/src/edit/UseCasesPage.jsx:70-97`, `:210`, `:253`, `:303-340`; `src/clark/page/src/logic/useCasesList.js:9`, `:15`, `:94-100`; `src/clark/page/shell.css:2695`.
- Not checked: the mock-up numbers, the Work items tab menu code, the peek (row 1202), 900 and dark by eye, every test below (proposals, nothing was run).

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main 8e5b753d lists `/.github/`, scan and publish tools, update and signing files and some tests; `UseCasesPage.jsx`, `useCasesList.js` and `shell.css` are not on it.

## Open questions

1. The row has 12 points over one page: more than 5 test files or 400 lines? owner: Head; ruling: open. Recommended: split into the tile and columns (AP1, AP2, AP3, AP6, AP7), the controls (AP4, AP5, AP10, AP11), and the milestone, chips and peek links (AP8, AP9, AP12).
2. The mock-up's letter-spacing and small-capital values for the column heads (AP6) and the tile's radius (AP1) are not on this box. owner: FDE; ruling: open. Recommended: the FDE reads them from the mock-up file and writes the numbers into AP1 and AP6 before the build.
3. The Product Manager ruling made the State list a child row B. Is the child row filed and linked? owner: Head; ruling: open. Recommended: file it and link it here before the build; the repo cannot say.
4. Items the ticket marks "to confirm at build": Sort by is new, and one milestone per use case. owner: Product Manager; ruling: Product Manager 23-11 10:41, comment 7093582829, item 4: "Sort by new is kept; one milestone shown per use case, first one named".

## Definition of done

DoD-1 | AP1: the ungrouped list is on a tile at 1400 and 900 | tests/test_use_cases_redesign_1203.py::test_the_ungrouped_list_is_on_a_tile (NEW)
DoD-2 | AP2: the Commitment column is drawn at 900 | tests/test_use_cases_redesign_1203.py::test_the_commitment_column_is_drawn_at_900 (NEW)
DoD-3 | AP3: no commitment shows a dash in the cell and the group head | tests/test_use_cases_redesign_1203.py::test_no_commitment_shows_a_dash_in_the_cell_and_the_group_head (NEW)
DoD-4 | AP4: Group by and Sort by are icon-only 34x32 | tests/test_use_cases_redesign_1203.py::test_group_by_and_sort_by_are_icon_only_34x32 (NEW)
DoD-5 | AP5: the Add use case button is in the heading row | tests/test_use_cases_redesign_1203.py::test_the_add_button_is_in_the_heading_row (NEW)
DoD-6 | AP6: the column heads are small capitals | tests/test_use_cases_redesign_1203.py::test_column_heads_are_small_capitals (NEW)
DoD-7 | AP7: the first column and next steps are plain text | tests/test_use_cases_redesign_1203.py::test_the_first_column_and_next_steps_are_plain_text (NEW)
DoD-8 | AP8: one milestone shown, data keeps all | tests/test_use_cases_redesign_1203.py::test_one_milestone_is_shown_and_the_data_keeps_all (NEW)
DoD-9 | AP9: the peek head shows three chips | tests/test_use_cases_redesign_1203.py::test_the_peek_head_shows_three_chips (NEW)
DoD-10 | AP10: no row button, right click Archive and Delete | tests/test_use_cases_redesign_1203.py::test_a_row_has_no_more_button_and_right_click_has_archive_and_delete (NEW)
DoD-11 | AP11: the view tab menu has the five actions | tests/test_use_cases_redesign_1203.py::test_the_view_tab_menu_has_the_five_actions (NEW)
DoD-12 | AP12: Add use case opens the peek at once | tests/test_use_cases_redesign_1203.py::test_add_use_case_opens_the_peek_at_once (NEW)

The page matches the mock-up at 1400 and 900, checked by eye against the live Work items page (the ticket's own done check), and the Product Manager writes APPROVE-DONECHECK naming the merged head. Each test fails when its change is reverted. Tests passed and Scan are green on the merged head.

Signed: the AI lead

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> **Approved by the Human 15-11-2026:** "use case mockup approved include mockups in ticket and include in 109".
>
> Mock-up (dummy data, not clark's code): [`mockups/use-cases/uc-mockup.html`](https://github.com/insyncalan/clark-plan/blob/team-friday-mockups/mockups/use-cases/uc-mockup.html), read the README beside it. Download it and open it in Chrome.
>
> **What the approved design changes on the Use cases page** (built from the Human's 15-11 orders, checked against the live Work items page):
> - Heading like Work items and Milestones: eyebrow "Tulip Records Migration" over the h1 "Use cases", + button at the right.
> - Saved-view tabs with the same full functionality as the Work items tabs (⌄ menu: Save as new, Rename, Move, Duplicate, Delete with Undo; + New view).
> - Filter bar like Work items (chips, field suggestions, count, clear) with Group by and Sort by icon buttons beside it. The "Every use case of this project..." line and the summary card are removed.
> - Use cases on tiles (rounded, 1px #D9E0EF border), with column headers: Use case, Where it stands, Status, Commitment, Next steps, then the eye (on the dashboard). **No ⋯ button on rows**; right-click gives Archive and Delete.
> - Status uses the State list with icons: Forecast, On track, At risk, Slipped, Achieved (old Flag, High risk, Done are removed).
> - **Peek:** the approved peek design (status, commitment, on the dashboard chips; Where it stands with Draft with AI; Details; All/Activity/Updates/Source; ask clark). Milestone is a link and a dropdown. Work item IDs in Details open the work item's peek. Add use case creates the record and opens the peek at once. Peek rules are in #1202 (below the banner, drag width, Esc, ⋯ dropdown).
>
> **Open in the mock-up, to confirm at build:** the use case chips (Status, Commitment, On the dashboard) are a reading of the live fields; Sort by is new (live Work items sorts by column header); one milestone per use case (live links several, see #1107); the work item IDs and titles are dummy.
>
> **Done when:** the Use cases page matches the mock-up at 1400 and 900; the peek follows #1202; checked by eye against the live Work items page.
