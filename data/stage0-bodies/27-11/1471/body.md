**Tech Debt, no priority label (label: Tech Debt). Move the project title edit from the Gantt page to Settings, remove the Gantt title edit, and keep the Cover hidden in Edit as in View. Classic only (Cards frozen), widths 1400 and 900. The ledger shows no owner; the original text names one by name (owner: NOT CHECKED, to be set on the board). Stage 0 form written from the live body, the comments and the repo at origin/main 8e5b753d2.**

## Five items

Size: M
Split: one piece (one title moves; no part sections)
Risk: visible UI (needs a by-eye check at 1400 and 900, Classic)
Test cases:
1. The title is edited in one Settings field | test: tests/test_gantt_title_settings_1471.py::test_settings_has_one_title_field
2. After a change to "Plan A" in Settings the Gantt page title reads "Plan A" at 1400 and 900 | test: tests/test_gantt_title_settings_1471.py::test_the_title_is_edited_in_settings_and_shows_on_the_gantt_page
3. An empty Settings title falls back to the project name on the Gantt page | test: tests/test_gantt_title_settings_1471.py::test_empty_title_falls_back_to_the_project_name
4. The Settings title keeps the 120-character limit | test: tests/test_gantt_title_settings_1471.py::test_settings_title_keeps_120_limit
5. The Gantt page in Edit draws 0 elements matching `[data-gp-flat], [data-g-title]` | test: tests/test_gantt_toolbar_1197.py::test_view_has_no_cover_and_edit_has_the_title_box_on_one_flat_line
6. The Gantt page in View draws 0 elements matching `[data-gp-flat], [data-g-title]` | test: tests/test_gantt_toolbar_1197.py::test_view_has_no_cover_and_edit_has_the_title_box_on_one_flat_line
7. Classic View draws 0 elements matching `.cover, #cover` | test: tests/test_gantt_toolbar_1197.py::test_view_has_no_cover_and_edit_has_the_title_box_on_one_flat_line
8. Classic Edit draws 0 elements matching `.cover, #cover` | test: tests/test_gantt_title_settings_1471.py::test_no_cover_in_edit_either
9. Cards still draws 1 Cover band with the title in Edit | test: tests/test_gantt_title_settings_1471.py::test_cards_keeps_its_cover_band
10. Cards still draws 1 Cover band with the title in View | test: tests/test_gantt_title_settings_1471.py::test_cards_keeps_its_cover_band
11. A title saved before the change still shows on the Gantt page (stored `gantt_title` is not deleted) | test: tests/test_gantt_title_settings_1471.py::test_stored_gantt_title_still_shown

## Scope in and out

In: (a) the project title is edited in Settings; (b) the Gantt page's title edit is removed; (c) the Cover is hidden in Edit as well as in View. Source: the original text below ("Split from row 1197 (product ruling 20-11 14:17, relayed by the Head 14:18): Classic Edit keeps ONE flat title line until this is built", clock times as given).
Out: Cards (its Cover band stays); the View of the Gantt page; the published page; the data field `gantt_title` itself (not deleted by this row; question 2).
Facts on origin/main 8e5b753d2 (re-checked in this review, 27-11): `src/clark/page/src/gantt/components/GanttPage.jsx:163` already draws no Cover in Classic (`fromFile.value || classic ? null : <Cover ...>`), so (c) is already true in Classic for Edit and View; it stays true for Cards only because Cards keeps the Cover. `GanttPage.jsx:166` draws the one flat title line in Classic Edit (`<div class="gp-flat" data-gp-flat>` with the title field); `:110` `saveTitle` saves `gantt_title`; `:52` the shown title is `settings.gantt_title || project.name`. `src/clark/page/src/edit/GanttTitle.jsx` is the field (used by `edit/index.js:79`, `tests/fixtures/gantt_page_demo.jsx:7`). `rules.css:818-819` and `edit.css:1166-1168` style it. `git grep gantt_title` on origin/main finds it in `GanttPage.jsx`, `ganttFileHost.js`, `ganttHost.js`, `ganttPage.js`, `changes.py`, `history.py`, `publish.py`, `store.py` and `schema.sql:27` (120-character check). Not checked: whether Settings can rename a project today (no file read for it); which field "the project title" means (question 1).
Existing test read: `tests/test_gantt_toolbar_1197.py:87` `test_view_has_no_cover_and_edit_has_the_title_box_on_one_flat_line` asserts the flat line with the title box in Edit; it must change when (b) is built.
Size basis: the build counts the diff before the PR; over 5 test files or about 400 lines the Head splits it. Settings page files touched: NOT CHECKED.
Mutation sweep: not run (UI); none of the files the row touches is guarded by CODEOWNERS.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The project title is edited in Settings, and a change there shows on the Gantt page title (proposed field: see question 1). | one title field in Settings; after a change to "Plan A" the Gantt page title reads "Plan A" | 1400 and 900 | light and dark | `GanttPage.jsx:52`; original text | NEW (to write): tests/test_gantt_title_settings_1471.py::test_the_title_is_edited_in_settings_and_shows_on_the_gantt_page |
| AP2 | The Gantt page in Edit has no title edit: the flat title line and its field are gone. | 0 elements matching `[data-gp-flat], [data-g-title]` in Edit and in View | 1400 and 900 | light and dark | `GanttPage.jsx:166`; `GanttTitle.jsx:9`; `tests/test_gantt_toolbar_1197.py:87-98` | BUILT, to change: tests/test_gantt_toolbar_1197.py::test_view_has_no_cover_and_edit_has_the_title_box_on_one_flat_line (asserts the title box in Edit today) |
| AP3 | The Cover is hidden in Edit as well as in View on the Classic Gantt page. | 0 elements matching `.cover, #cover` in Edit and in View | 1400 and 900 | light and dark | `GanttPage.jsx:163`; `tests/test_gantt_toolbar_1197.py:92` | BUILT for View (the same test, :92 asserts 0 in View); NEW (to write) for Edit: tests/test_gantt_title_settings_1471.py::test_no_cover_in_edit_either |
| AP4 | Cards is unchanged. | the Cards Gantt page still draws 1 Cover band with the title, in Edit and in View | 1400 and 900 | light and dark | `GanttPage.jsx:163`, `:47` | NEW (to write): tests/test_gantt_title_settings_1471.py::test_cards_keeps_its_cover_band |

## Words

The label of the Settings field and any help line are new visible words and are not in the original text. Proposed: none written here. A Settings label for the title: NEEDS the Head (the string is not chosen; the Settings words for the Gantt page, "Gantt title" and "Title changed.", are in NEW-WORDS lines 92 and 114 and may be reused if the ruling in question 3 says so). The Product Manager and the Head approve the words before the build.

## Source of truth

- The live original text below and the review comment 7084212794 (22-11 19:13 UTC).
- Code on origin/main 8e5b753d2: the files and lines named in Scope; `tests/test_gantt_toolbar_1197.py:87-98`.
- Tests read, not run. Not checked: the Settings page code for the Projects table, by eye at 1400 and 900.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main 8e5b753d2 (read in full on the earlier pass) does not list `GanttPage.jsx`, `GanttTitle.jsx`, the Settings files or the tests named above. Reads owed: one (not guarded).

## Open questions

1. Which title does "the project title" mean: the project's name (`project.name`) or the Gantt page's own title (`gantt_title`, which falls back to the name at `GanttPage.jsx:52`)? owner: Product Manager; ruling: answered (the original text says "the project title" and the repo has both); recommended: the Gantt page's own title field `gantt_title`, moved to Settings next to the Gantt tab name, with the empty value falling back to the project's name as today. Product Manager 27-11 16:27: gantt_title, moved to Settings next to the Gantt tab name; an empty value falls back to the project name as today.
2. Does the stored `gantt_title` stay as the field behind the Settings edit? owner: Product Manager; ruling: answered (the original text is silent); recommended: yes, keep the field and its 120-character limit (`schema.sql:27`); only the place of the edit moves. ruling: Product Manager 27-11 16:25: YES, keep gantt_title and its 120-character limit (schema.sql:27); only the place of the edit moves.
3. What are the words of the Settings label and its help? owner: Head; ruling: answered; recommended: reuse "Gantt title" (NEW-WORDS line 92) as the label. Head 27-11 16:22: YES, reuse 'Gantt title' as the Settings label (help text: the builder's wording, the Head approves at the PR).

## Definition of done

DoD-1 | AP1: the title is edited in Settings and shows on the Gantt page at 1400 and 900 | tests/test_gantt_title_settings_1471.py::test_the_title_is_edited_in_settings_and_shows_on_the_gantt_page (NEW)
DoD-2 | AP2: no title edit on the Gantt page in Edit | tests/test_gantt_toolbar_1197.py::test_view_has_no_cover_and_edit_has_the_title_box_on_one_flat_line (changed)
DoD-3 | AP3: no Cover in Edit or View | tests/test_gantt_title_settings_1471.py::test_no_cover_in_edit_either (NEW)
DoD-4 | AP4: Cards keeps its Cover | tests/test_gantt_title_settings_1471.py::test_cards_keeps_its_cover_band (NEW)
DoD-5 | the five-item test cases 1 to 11 pass | the test names listed under Five items

Each test fails when its change is reverted. Tests passed and Scan are green on the merged head; the merging PR's done-check carries acceptance lines with file:line and test names at 1400 and 900, and the Product Manager's APPROVE closes the ticket.

Signed: the AI lead (Wanda)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim except: the owner's name and a release target were removed in stage 0 review 27-11, see the review note):

> Owner: [name removed; role: build engineer]. Split from row 1197 (Product ruling 20-11 14:17, relayed by the Head 14:18): Classic Edit keeps ONE flat title line until this is built.
>
> Definition of done: the project title is edited in Settings; the Gantt title edit is removed; the Cover is hidden in Edit as well as in View; acceptance lines with file:line and test names, at 1400 and 900, in the merging PR done-check; Product Manager APPROVE to close.
