**Feature, UI, Classic only (Cards frozen), widths 1400 and 900. No label on the ticket; the ledger owner is empty and the ledger release field is set by Jarvis, not by this draft. Marked for the Human's review (comment 6943365649, 17-11-2026). Large row: see Rulings 1 (split).**

Code read on origin/main d63dc24307 (28-11 Dubai, `git -C ~/dev.env/clark show origin/main:<path> | grep -n`, nothing run). The line numbers below were measured on d63dc24307; the earlier cites to `useCasesList.js:100`, `changes.py:282` and `UseCaseDetail.jsx:29` were wrong or moved (re-measured in the Facts paragraph).

## Scope in and out

In (the approved mock-up, the Human 15-11-2026: "use case mockup approved include mockups in ticket and include in 109"; the 7 findings of the done-check, comments 6943270984 and 6943337797; the Product Manager ruling 23-11 10:41, comment 7093582829): the tile, the Commitment column kept at 900, icon-only Group by and Sort by, the + button at the heading's right, small-capital column heads, the first column and the next-steps text, the milestone shown once, the chips, the saved-view tab menu, right click Archive and Delete, Add use case opening the peek.
Out: the State list (Forecast, On track, At risk, Slipped, Achieved with icon and colour) replacing On track, Flag, High risk, Done: the Product Manager ruling 23-11 makes it "Own child row B: data migration + NEW-WORDS approval", filed as clark-plan #1739 (Tech Debt, stage 0) (the old four are still in `src/clark/page/src/logic/useCasesList.js:9`, `src/clark/changes.py:287` (`UC_STATUS_WORDS`) and `src/clark/page/src/components/UseCaseDetail.jsx:29`; not touched here); the peek rules (below the banner, drag width, Esc, the ⋯ dropdown) are row 1202; the Cards theme; any data change.
Status of the row's words: Jarvis approved the five state words (comment 7093582829); they are not in this box's NEW-WORDS copy; they belong to the child row #1739.
Facts on main (origin/main d63dc24307, `src/clark/page/src/edit/UseCasesPage.jsx` unless named): the project name sits above the h1 "Use cases" (`:330`, `:329`), so the heading's eyebrow is built; with rows, the Add use case tile sits in the tab line (`:344` `tools`, `:303-309`), not at the heading (`:331-335`, the heading's `hacts` is drawn only with no rows, `:333`); Group by and Sort by are labelled menus in Classic (`:318-319`, `chevron={false}`, class "btn sm"; `:305-306` are the non-Classic tools); the Commitment cell exists (`:89`) and the grey line repeats the commitment when the window is 900 or narrower (`:77`, `:81`; the comment at `:70` and `narrowHeader.js:5` set 900 as the cut); the column itself is hidden at 900 by `src/clark/themes/prototype-2.0/rules.css:340-341` (`@media (max-width: 900px)` hides `.c-ms, .c-cm, .c-rel, .c-dash`); the Commitment column starts OFF: `src/clark/page/src/logic/tableColumns.js:18` ("Commitment, Release and On the dashboard start off") and `:26` (`{ id: "cm", label: "Commitment" }` with no `standard: true`); `StepsBadge` is imported at `:11`; the next steps draw a progress bar (`:87`); the saved-view tabs, "+ New view" and a delete with Undo exist (`:231` `tabAct`, `:340` tab menu, `:344` "+ New view"). The no-commitment group head is `NONE_LABEL = "None"` at `useCasesList.js:96` (used in `groupsOf`, `:97-102` area); the mock-up draws `r.cm||"None"` at `uc-mockup.html:129`. A search of `src/clark/page` for `D9E0EF` found no hit, so the tile border value is not in the page code (shell.css `:2695` makes `.frame.ucl` transparent with no border).
The mock-up file IS on this box: `~/dev.env/clark-plan/mockups/use-cases/uc-mockup.html`, branch `main` of the plan repo, last commit touching it f5f3fb2 (read 28-11). Its tile, column head and group values are in AP1 and AP6. The ruling's note on the first child: ruling line cites `UseCasesPage.jsx:70` for the 900 hide and `:305-306` for Group by and Sort by; on d63dc24307 `:70` is the comment of the row, the 900 hide is in `rules.css:341`, and the Classic buttons are at `:318-319`.
Where new CSS goes (rule from the rules-2.css block-order memory, Jarvis 24-11 20:06): new Classic CSS goes in `src/clark/themes/prototype-2.0/rules-2.css` BEFORE the `/* Row 1314` block (`rules-2.css:546` on d63dc24307); Classic CSS never goes in `shell.css` or `edit.css` (Cards byte pins); no `#hex-with-digits` in the 1336 scan range. Where the existing 900 hide in `rules.css:340-341` is removed or overridden is for the build to place under that rule.
Mutation sweep: not run (UI).

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The use cases are on a tile on the default list, not only when grouped (finding 1, comment 6943337797). | the tile has a 14px corner radius and a `1px solid #D9E0EF` border (mock-up `.list` and `.grp`, `uc-mockup.html:30-31`; the file writes the hex in lower case `#d9e0ef`, same colour) with its column header row; the ungrouped list has 1 tile and a grouped list has 1 tile per group | 1400 and 900 | light and dark | comments 6943270984, 6943337797; Product Manager 28-11 02:35 (Rulings 2); `uc-mockup.html:30-31`; `UseCasesPage.jsx:323` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_ungrouped_list_is_on_a_tile |
| AP2 | The Commitment column stays visible at 900 (ruling 1, comment 7093582829). | the "Commitment" column sits between "Status" and "Next steps" at 1400 and at 900; the grey line under the title does not repeat the commitment at 900; the column is on by default (`tableColumns.js:26` gets `standard: true`) and the 900 hide at `rules.css:341` no longer hides `.c-cm` | 1400 and 900 | light and dark | comment 7093582829; `UseCasesPage.jsx:77`, `:81`, `:89`; `rules.css:341`; `tableColumns.js:18`, `:26`; new CSS in `rules-2.css` before Row 1314 (Facts) | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_commitment_column_is_drawn_at_900 |
| AP3 | A use case with no commitment shows a dash, also as the group's head (finding 2). | the cell and the group head for no commitment read "\u2014" (the group head today reads "None"); KEPT as the dash by Alan's finding 2 although the mock-up draws "None" at `uc-mockup.html:129` (the key is `r.cm` or "None"); Product Manager 28-11 02:35 | 1400 and 900 | light and dark | comment 6943337797; `UseCasesPage.jsx:89`; `useCasesList.js:96` (`NONE_LABEL`); `uc-mockup.html:129` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_no_commitment_shows_a_dash_in_the_cell_and_the_group_head |
| AP4 | Group by and Sort by are icon-only buttons beside the filter bar at its right (ruling 2; finding 4). | each button is 34x32 with title "Group by" or "Sort by" and the same text as aria-label | 1400 and 900 | light and dark | comment 7093582829; comment 6943337797; `UseCasesPage.jsx:318-319` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_group_by_and_sort_by_are_icon_only_34x32 |
| AP5 | The + button is at the right of the heading, not in the tab line (finding 5). | the "Add use case" button is a child of the heading row, on the same line as the h1 "Use cases" | 1400 and 900 | light and dark | comment 6943337797; `UseCasesPage.jsx:329-344` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_add_button_is_in_the_heading_row |
| AP6 | The column heads are small capitals with letter spacing (finding 6). | the heads "Use case", "Where it stands", "Status", "Commitment", "Next steps" are in small capitals; uppercase, `letter-spacing: .08em`, `font-size: 14px`, `padding: 18px 16px` (mock-up `.colh`, `uc-mockup.html:33`; Product Manager 28-11 02:35, the same values as the file); head text in the mock-up `uc-mockup.html:112` | 1400 and 900 | light and dark | comment 6943337797; `uc-mockup.html:33`; `UseCasesPage.jsx:71`, `:107` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_column_heads_are_small_capitals |
| AP7 | The first column shows the title with the id and reference line under it, and the next steps are plain text (finding 7). | the line under the title carries the id and reference; no boxed "UC 1"; the next steps read "1 next step" and "3 next steps" with no dark circle | 1400 and 900 | light and dark | comment 6943337797; `UseCasesPage.jsx:80-81`, `:87` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_first_column_and_next_steps_are_plain_text |
| AP8 | One milestone is shown per use case, the first one named, as a link and a dropdown; no data change (ruling 4); Owner and Release stay as on main (Rulings 7). | at 1400 the Milestone column shows 1 name per use case, the first one; a use case linked to 3 milestones shows the first and the data keeps all 3; the Milestone column is hidden at 900 (`rules.css:341`, as on main); Owner and Release stay as on main. Mock-up difference: the mock-up list has NO Milestone, Owner or Release column (`uc-mockup.html:112`: Use case, Where it stands, Status, Commitment, Next steps, eye) and shows the milestone only in the peek (`:197`: first name as a link, `:187` dropdown); Alan approved a look, not removing columns. Facts on main: Milestone column (`COLS.ms`, `UseCasesPage.jsx:71`, cell `:88`: first name plus \" +N\" when more, title lists all), Owner column (`COLS.owner`, `:71`), Release column (`COLS.rel`, `:71`, cell `:90`); Milestone and Owner are on by default (`tableColumns.js:21`, `:23-24`, `standard: true`), Release is off (`:26`) | 1400 and 900 | light and dark | comment 7093582829; Product Manager 28-11 02:37 (Rulings 7); `UseCasesPage.jsx:71`, `:88`, `:90`; `tableColumns.js:19-27`; `rules.css:341`; `uc-mockup.html:112`, `:197` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_one_milestone_is_shown_and_the_data_keeps_all |
| AP9 | The chips Status, Commitment and On the dashboard are as the mock-up draws them (ruling 4). | the peek head shows 3 chips: "Status", "Commitment", "On the dashboard" | 1400 and 900 | light and dark | comment 7093582829; ticket body | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_peek_head_shows_three_chips |
| AP10 | Rows have no ⋯ button; right click gives Archive and Delete. | 0 ⋯ buttons per row; the right-click menu has 2 items: "Archive" and "Delete" | 1400 and 900 | light and dark | ticket body; `UseCasesPage.jsx:97` (the row's eye is its only button after the title) | NEW (to write): tests/test_use_cases_redesign_1203.py::test_a_row_has_no_more_button_and_right_click_has_archive_and_delete |
| AP11 | The saved-view tabs have the Work items tab menu: Save as new, Rename view, Move view, Duplicate view, Delete view with Undo, and + New view. | the menu has 5 items: "Save as new" (Words), "Rename view", "Move view", "Duplicate view", "Delete view" (the four in NEW-WORDS line 1032); Delete shows an Undo | 1400 and 900 | light and dark | ticket body; `UseCasesPage.jsx:231`, `:340`, `:344`; `~/wo/gates/NEW-WORDS.md:1032` | NEW (to write): tests/test_use_cases_redesign_1203.py::test_the_view_tab_menu_has_the_five_actions |
| AP12 | Add use case creates the record and opens its peek at once; a work item ID in Details opens that work item's peek. | 1 press of "Add use case" makes 1 record and opens 1 peek; an ID press opens the work item peek | 1400 and 900 | light and dark | ticket body; peek rules are row 1202 | NEW (to write): tests/test_use_cases_redesign_1203.py::test_add_use_case_opens_the_peek_at_once |

## Five items

Size: L
Split: AP1 to AP12 are one page and one design, but the row is large; proposed split in Rulings 1 (tile and columns: AP1, AP2, AP3, AP6, AP7; controls: AP4, AP5, AP10, AP11; milestone, chips and peek links: AP8, AP9, AP12), ruled by Jarvis 27-11 16:14 (Rulings 1). The State list is the separate child row B, #1739 (Scope out; Rulings 6).
Risk: visible UI
Old-word tests that MUST CHANGE with this row (found on origin/main d63dc24307, lines read):
- `tests/test_use_cases_redesign_1325.py`: `:12` (the doc line: "Group by / Sort by labelled buttons"), `:50` (the Group by and Sort by buttons selector), `:151-152` (asserts 2 buttons, "labelled since Row 1316 follow-up"), `:160-161` (asserts the id then the commitment in the grey line), `:167` (900: the Commitment column is hidden), `:256` and `:266-267` (900: "the Commitment column is not drawn", grey line keeps the commitment); `:256` read on d63dc24307: `assertEqual(p.js(grey), "UC 1.1 · Committed")` (the grey line keeps the commitment)
- `tests/test_use_cases_redesign_1325_b.py`: `:7` (the 900 doc line "Milestone / Commitment / Release / On the dashboard not drawn") and `:42` (asserts those four are gone at 900)
- `tests/test_classic_uc_1357_items.py`: `:33-34` (`test_item_2_group_and_sort_buttons_have_the_prototype_line`, widths 1400 and 900)
- `tests/test_uc_tab_menu_1203.py`: `:75` (asserts the menu ["Rename view", "Move view", "Duplicate view", "Delete view"]; stays correct only if AP11's fifth item "Save as new" is added to the list there)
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

All strings below are already in the page code. NEW-WORDS check (read 28-11, `~/wo/gates/NEW-WORDS.md`; `~/wo/comms/NEW-WORDS.md` does not exist on this box):
- "Use cases" (in NEW-WORDS line 2324)
- "Group by" and "Sort by" (in NEW-WORDS line 1752)
- "Status" (in NEW-WORDS)
- "Archive" (in NEW-WORDS)
- "Commitment": in NEW-WORDS line 1058 ("Ref | Use case | Status | Commitment | Next steps", the approved mockup uc-dash-mockup.html) and line 1054
- "Where it stands": in NEW-WORDS lines 646 and 667 (use case help text)
- "Use case": in NEW-WORDS line 1058 (table head)
- "Next steps" (in NEW-WORDS)
- `Add use case`: approved, ruling: Jarvis 28-11 02:41 (page code `UseCasesPage.jsx:303`, `:307`; no hit in the last 30 lines of NEW-WORDS, read 28-11: not checked further)
- "On the dashboard" (in NEW-WORDS)
- "Rename view", "Move view", "Duplicate view", "Delete view", "+ New view": in NEW-WORDS line 1032 (the tab menu words; the bare "Rename", "Move", "Duplicate" and "Delete" of the ticket are replaced by these)
- `Save as new`: approved, ruling: Jarvis 28-11 02:41
- `1 next step`, `3 next steps` (N next steps): approved, ruling: Jarvis 28-11 02:41
- `Where it stands`, `Commitment`, `Use case`, `Rename`, `Move`: approved, ruling: Jarvis 28-11 02:41
Jarvis 28-11 02:41 says these are in the last lines of NEW-WORDS; `tail -30 ~/wo/gates/NEW-WORDS.md` (read 28-11) shows no such lines on this box (its last entry is 02:31 25-11), so the source is the ruling only.
No word is marked NEEDS JARVIS.

## Source of truth

- The ticket body, with Alan's approval of 15-11-2026 (time not checked) and the mock-up named in it: `~/dev.env/clark-plan/mockups/use-cases/uc-mockup.html` (branch main, last commit f5f3fb2); values at `:30-33`.
- Comments 6943270984 (Alan 17-11-2026 12:49 Dubai, the first review), 6943337797 (Alan 17-11 12:53 Dubai, "get 1203 back open and into 1.3 .. put a note with review findings", findings 1 to 7), 6943365649 (Alan 17-11 12:54 Dubai, "put 1203 into 1.5 and mark it for my review") and 7093582829 (the Product Manager ruling 23-11 10:41 Dubai, posted by Jarvis). Times are the stored comment times (UTC +4).
- Product Manager 28-11 02:35 (relayed): Q2 values and the extra points in Rulings. Jarvis 28-11 02:41 (relayed): Rulings 6. Product Manager 28-11 02:37 (relayed): Rulings 7.
- Code on origin/main d63dc24307: `src/clark/page/src/edit/UseCasesPage.jsx:70-97`, `:231`, `:303-344`; `src/clark/page/src/logic/useCasesList.js:9`, `:96`; `src/clark/page/src/logic/tableColumns.js:18-27`; `src/clark/themes/prototype-2.0/rules.css:340-341`; `rules-2.css:546`; `src/clark/page/shell.css:2695`.
- Not checked: the Work items tab menu code, the peek (row 1202), 900 and dark by eye, every new test below (proposals, nothing was run).

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main d63dc24307 (21 lines, grep for usecase and shell.css: no hit) lists `/.github/`, scan and publish tools, update and signing files and some tests; `UseCasesPage.jsx`, `useCasesList.js`, `tableColumns.js`, `rules.css`, `rules-2.css` and `shell.css` are not on it.

## Rulings

1. Split. ruling: Jarvis 27-11 16:14: YES, 3 PRs: tile and columns (AP1, AP2, AP3, AP6, AP7), controls (AP4, AP5, AP10, AP11), milestone, chips and peek links (AP8, AP9, AP12).
2. Tile, column head and group values. ruling: Product Manager 28-11 02:35: the values come from the mock-up file on this box; heads uppercase, letter-spacing .08em, font 14px, padding 18px 16px; tile border 1px solid #D9E0EF, radius 14px. Verified in `uc-mockup.html:30-33` (branch main, f5f3fb2): same values.
3. The numbers asked in the new question 3 of the stage-0 list. ruling: Product Manager 28-11 02:35: same ruling as 2.
4. Items the ticket marks "to confirm at build". ruling: Product Manager 23-11 10:41, comment 7093582829, item 4: "Sort by new is kept; one milestone shown per use case, first one named".
5. Group head with no commitment. ruling: Product Manager 28-11 02:35: KEEP the em dash (Alan finding 2, comment 6943337797) although the mock-up draws "None" at `uc-mockup.html:129`.
6. Child row B and the words. ruling: Jarvis 28-11 02:41: child row B = clark-plan #1739 (filed, Tech Debt, stage 0). ruling: Jarvis 28-11 02:41: words approved: Add use case, Save as new, 1 next step, 3 next steps (N next steps), Where it stands, Commitment, Use case, Rename, Move.
7. AP8 columns. ruling: Product Manager 28-11 02:37 (Alan may change): the mock-up (:111-112) shows no Milestone/Owner/Release column, but Alan approved a look, not removing columns. Owner and Release stay as on main; Milestone stays as AP8: one name at 1400, hidden at 900 (rules.css:341).

## Open questions

None.

## Definition of done

DoD-1 | AP1: the ungrouped list is on a tile at 1400 and 900 | tests/test_use_cases_redesign_1203.py::test_the_ungrouped_list_is_on_a_tile (NEW)
DoD-2 | AP2: the Commitment column is drawn at 900 | tests/test_use_cases_redesign_1203.py::test_the_commitment_column_is_drawn_at_900 (NEW)
DoD-3 | AP3: no commitment shows a dash in the cell and the group head | tests/test_use_cases_redesign_1203.py::test_no_commitment_shows_a_dash_in_the_cell_and_the_group_head (NEW)
DoD-4 | AP4: Group by and Sort by are icon-only 34x32 | tests/test_use_cases_redesign_1203.py::test_group_by_and_sort_by_are_icon_only_34x32 (NEW)
DoD-5 | AP5: the Add use case button is in the heading row | tests/test_use_cases_redesign_1203.py::test_the_add_button_is_in_the_heading_row (NEW)
DoD-6 | AP6: the column heads are small capitals | tests/test_use_cases_redesign_1203.py::test_column_heads_are_small_capitals (NEW)
DoD-7 | AP7: the first column and next steps are plain text | tests/test_use_cases_redesign_1203.py::test_the_first_column_and_next_steps_are_plain_text (NEW)
DoD-8 | AP8: one milestone name at 1400 (hidden at 900), data keeps all, Owner and Release as on main | tests/test_use_cases_redesign_1203.py::test_one_milestone_is_shown_and_the_data_keeps_all (NEW)
DoD-9 | AP9: the peek head shows three chips | tests/test_use_cases_redesign_1203.py::test_the_peek_head_shows_three_chips (NEW)
DoD-10 | AP10: no row button, right click Archive and Delete | tests/test_use_cases_redesign_1203.py::test_a_row_has_no_more_button_and_right_click_has_archive_and_delete (NEW)
DoD-11 | AP11: the view tab menu has the five actions | tests/test_use_cases_redesign_1203.py::test_the_view_tab_menu_has_the_five_actions (NEW)
DoD-12 | AP12: Add use case opens the peek at once | tests/test_use_cases_redesign_1203.py::test_add_use_case_opens_the_peek_at_once (NEW)

The page matches the mock-up at 1400 and 900, checked by eye against the live Work items page (the ticket's own done check), and the Product Manager writes APPROVE-DONECHECK naming the merged head. Each test fails when its change is reverted. Tests passed and Scan are green on the merged head.

Signed: Cap (Cap)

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

