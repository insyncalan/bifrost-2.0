**Test, row 1445 (title: Row 1197: Gantt plan width, finish Classic-only with Cards style unchanged). Follow-up of row 1197. Classic only (Cards frozen), widths 1400 and 900. The ledger shows no owner; the Product Manager and the FDE are named by role only. Code read on origin/main 1e167e32a (read only, nothing run).**

## Scope in and out

In: re-check each remaining line of the original row against current main, as the row's own last line asks ("Re-check each line against current main before building; some may have landed after 20-11"), and finish only what is still missing. The row's own list is: the plan width rule Classic-only with the Cards style md5 7195b310 unchanged; no Cover band on the Gantt page; one View/Edit control (the two-icon pill); the gap from header to toolbar; icon sizes, zoom percentage and divider; the Show menu values; the by-eye check at 1400 and 900.
Finding at 1e167e32a: seven of the eight lines are already on main with a named test that reads a computed value (APs 1 to 7 below, each marked BUILT with the test name and the assertion read). The one line with no test is the by-eye check (AP8). So the work left is to confirm APs 1 to 7 by a test run and do the by-eye check; no new code is proposed by this draft.
Out: Cards (frozen: its page, its text View/Edit button and its Cover band stay); the items the row lists as "Not checked" (dark mode beyond the tests, Mac and Docker, a published page without Edit, the AI parity fixture that names the Table button) unless the Product Manager rules them in (Open question 2).
Facts on main: `src/clark/themes/prototype-2.0/rules.css:790-791` (plan width, Classic, comfortable, min-width 901px), `:806-814` (toolbar and zoom values, plan margin-top), `:815-821` (flat title line, Show menu); `src/clark/page/src/gantt/components/GanttPage.jsx:47` (`classic = classicTheme()`), `:125` (text View/Edit button drawn only when not Classic), `:163` (Cover drawn only when not Classic), `:166` (flat title line in Classic Edit). The row's cited `shell.css:2884` (`.gp-plan { margin: var(--space-4) 0; }`) is unchanged and still at line 2884; the Classic override is `rules.css:814`. The row's cited `GanttPage.jsx:161` and `:123-128` have moved to `:163` and `:125-128`.
Mutation sweep: not run (UI). None of the files touched is in CODEOWNERS.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The Gantt plan runs the page-band width, in Classic and comfortable spacing above 900 only; Cards keeps the plan inside the frame. | the plan edges equal the band edges from 901 up in comfortable; side margin `calc(-1 * (var(--space-5) + var(--space-1)))`; Cards margins 0px and 0px | 1400 and 900 | light and dark | `rules.css:790-791`; row text | BUILT: tests/test_gantt_plan_width_1197.py::PlanWidth::test_the_plan_runs_the_width_of_the_page_band, ::test_the_plan_is_flush_only_above_900_and_in_comfortable, ::test_cards_keeps_the_plan_inside_the_frame (assertions read) |
| AP2 | The Cards page style stays byte for byte as on main. | md5 7195b3107c3b5022f3b40ad1dfbbe484 | no layout | no layout | `tests/test_rich_font_colour_1364.py:523-525` (assertion read); `tests/test_ms_cards_1315.py:18` and `tests/test_work_items_mockup_1195.py:126` (the constant read; the assertion not read) | BUILT: tests/test_rich_font_colour_1364.py::test_cards_unchanged (assertion read; the class name not read) |
| AP3 | No Cover band on the Classic Gantt page in View or in Edit; Edit keeps the title box on one flat line in the plan. | 0 elements match `.cover, #cover`; View has 0 `[data-gp-flat]`; Edit has 1 title box with the label "Title" and a transparent fill (`rgba(0, 0, 0, 0)`) | 1400 and 900 | light | `GanttPage.jsx:163`, `:166`; `rules.css:816-819` | BUILT: tests/test_gantt_toolbar_1197.py::Toolbar::test_view_has_no_cover_and_edit_has_the_title_box_on_one_flat_line and ::test_the_one_view_edit_control_is_the_pill_and_the_cover_band_is_not_drawn (assertions read) |
| AP4 | One View/Edit control in Classic, the two-icon pill; the second text button is gone; Cards keeps its text button and the pill. | 0 `[data-gp-mode]` in Classic; 2 pill buttons; Cards 1 text button | 1400 and 900 | light | `GanttPage.jsx:125` | BUILT: tests/test_gantt_toolbar_1197.py::Toolbar::test_the_one_view_edit_control_is_the_pill_and_the_cover_band_is_not_drawn and ::CardsPlain::test_cards_keep_the_text_view_edit_button_and_the_pill (assertions read) |
| AP5 | The gap from header to toolbar and the toolbar spacing are the approved ones. | plan margin-top 0px; toolbar column gap 6px; margin 4px 0 10px | 1400 and 900 | light and dark | `rules.css:807`, `:814`; row text (the mock-up gap 6, margin 4px 0 10px) | BUILT: tests/test_gantt_toolbar_1197.py::Toolbar::test_the_bar_spacing_buttons_and_divider_are_the_approved_ones (gap, margins) and ::test_the_one_view_edit_control_is_the_pill_and_the_cover_band_is_not_drawn (plan margin-top 0px) (assertions read) |
| AP6 | Icon buttons, zoom percentage and divider are the approved sizes. | icon buttons 34x34 (the two-button group 36 wide, 34 high); zoom percentage min-width 56px, 14px font; divider 1x22 with 6px each side, between zoom in and Show | 1400 and 900 | light and dark | `rules.css:808-813` | BUILT: tests/test_gantt_toolbar_1197.py::Toolbar::test_the_bar_spacing_buttons_and_divider_are_the_approved_ones and ::test_the_zoom_percentage_and_the_show_menu_are_the_measured_ones (assertions read) |
| AP7 | The Show menu has the measured values. | min-width 240 (width 240), radius 12px, padding 6px, rows padding 8px 10px, row gap 10px, 14px font, tick slot 14px | 1400 and 900 | light and dark | `rules.css:820-821` | BUILT: tests/test_gantt_toolbar_1197.py::Toolbar::test_the_zoom_percentage_and_the_show_menu_are_the_measured_ones (assertions read) |
| AP8 | The Classic Gantt page, looked at by eye, matches the approved mock-up. | 4 views: 1400 light, 1400 dark, 900 light, 900 dark, each against `approved/gantt-approved.html` | 1400 and 900 | light and dark | row text: evidence "not posted as of the spec check"; the mock-up file is not in the repo (`git ls-tree` found no gantt-approved file) and not on this box | BY EYE + the approved mock-up `approved/gantt-approved.html` (location to be given by the Product Manager) |

## Words

No visible string is added or changed by this row. The one word an AP names, the title-box label "Title", already exists in the code (read in `tests/test_gantt_toolbar_1197.py` as the label) and is not new; it is not looked up in NEW-WORDS here (not checked).

## Source of truth

- The row's own text (quoted under Original ticket text), including the comments it names on issue 1197 (the spec check and the audit of 20-11 and the Product Manager's measured values, items 3 to 10); those comments are not on this box (not read).
- Code and tests on origin/main 1e167e32a: `rules.css:790-791`, `rules.css:806-821`, `GanttPage.jsx:125`, `GanttPage.jsx:163`, `shell.css:2884`, and the tests named in the table.
- Not checked: any test run; dark mode by eye; Mac and Docker; a published page without Edit; the AI parity fixture that names the Table button; whether PR 1825 or the main-fix PR named in the row text has any further content (not a known object here).

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main 1e167e32a (read in full) lists the scan, the publishing tool, the update and signing files and some tests; `src/clark/themes/prototype-2.0/rules.css`, `src/clark/page/src/gantt/components/GanttPage.jsx` and the three 1197 test files are not on it. No reads owed beyond the usual one non-author stamp; no mutation line owed (UI).

## Open questions

1. Is the row already complete, so it can close once AP1 to AP7 are confirmed by a run and AP8 is done by eye? owner: Product Manager; ruling: yes; AP1 to AP7 code lines and tests are on main, so the row closes after one test run on the merged head plus the by-eye check (AP8) at 1400 and 900, light and dark; nothing is rebuilt (source: Romanoff PM comment 7128572718, 24-11).
2. Are the row's own "Not checked" items (dark mode by eye, Mac and Docker, a published page without Edit, the AI parity fixture) part of this row? owner: Product Manager; ruling: no; the "Not checked" items are not part of this row, each becomes its own row if wanted (source: Romanoff PM comment 7128572718, 24-11).
3. Where is the approved mock-up `approved/gantt-approved.html` that AP8 compares against, and where does the by-eye evidence go? owner: Product Manager; ruling: the approved mock-up is ~/dev.env/clark-plan/mockups/1197-gantt-header/approved/gantt-approved.html (screenshots in the same folder); AP8 compares against it, and the by-eye evidence goes as a comment on this row (source: Romanoff PM comment 7128572718, 24-11).

## Definition of done

DoD-1 | AP1: the plan runs the band width above 900 in comfortable, Cards 0px and 0px, at 1400 and 900 | tests/test_gantt_plan_width_1197.py::PlanWidth::test_the_plan_runs_the_width_of_the_page_band
DoD-2 | AP2: the Cards style md5 is 7195b3107c3b5022f3b40ad1dfbbe484 | tests/test_rich_font_colour_1364.py::test_cards_unchanged
DoD-3 | AP3: no Cover band, one flat title line in Edit, at 1400 and 900 | tests/test_gantt_toolbar_1197.py::Toolbar::test_view_has_no_cover_and_edit_has_the_title_box_on_one_flat_line
DoD-4 | AP4: one View/Edit control in Classic; Cards keeps its button | tests/test_gantt_toolbar_1197.py::CardsPlain::test_cards_keep_the_text_view_edit_button_and_the_pill
DoD-5 | AP5: the toolbar gap 6px, margin 4px 0 10px, plan margin-top 0px | tests/test_gantt_toolbar_1197.py::Toolbar::test_the_bar_spacing_buttons_and_divider_are_the_approved_ones
DoD-6 | AP6: icons 34x34, zoom 56px at 14px, divider 1x22 | tests/test_gantt_toolbar_1197.py::Toolbar::test_the_zoom_percentage_and_the_show_menu_are_the_measured_ones
DoD-7 | AP7: the Show menu 240, 12px, 6px, 8px 10px, 10px, 14px | tests/test_gantt_toolbar_1197.py::Toolbar::test_the_zoom_percentage_and_the_show_menu_are_the_measured_ones
DoD-8 | AP8: the by-eye check at 1400 and 900, light and dark, against the approved mock-up | BY EYE + approved/gantt-approved.html

Each test is run once on the merged head and passes; Tests passed and Scan are green; the Product Manager writes the done-check naming the merged head. Mutation sweep: not run (UI).

Signed: Wanda (AI lead)

## Standing note

To add or change anything in build, post an amendment on this ticket and get it approved by the dev lead; the builder never changes scope silently.

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> Shipped: PR 1825 merged as 430296b99 (Gantt plan runs the page-band width in Comfortable spacing). The plan width rule moved out of shell.css, because it changed the Cards style md5 7195b310 -> 8dec24a3 and broke test_ms_cards_1315 and test_work_items_mockup_1195 on main. It now sits in themes/prototype-2.0/rules.css, Classic only (main-fix PR, number follows). The GanttChart.jsx line is unchanged.
>
> To do:
> - Rebuild the Row 1197 width rule fully Classic-only with the Cards style md5 unchanged (7195b310).
> - Remaining lines of #1197 not delivered (source: Cap spec check 20-11 and Wanda audit 20-11, comments on https://github.com/insyncalan/clark-plan/issues/1197, by code read, not run; PR 1825 was open at that time):
>   - The "Weekly report" Cover band is still drawn on the Gantt page (GanttPage.jsx:161); the approved mock-up has none (Romanoff measured values, item 9).
>   - A second text View/Edit button remains in the toolbar (GanttPage.jsx:123-128); the mock-up has only the two-icon pill (Cap spec check; Romanoff item 8).
>   - Gap header to toolbar: .gp-plan margin var(--space-4) 0 (shell.css:2884); mock-up toolbar gap 6, margin 4px 0 10px (Cap spec check, Romanoff item 3).
>   - Icons 34x34 (main 32), zoom % 56x34 at 14px (main 48x32), separator 1px x 22 between zoom in and Show (none today) (Romanoff items 4, 5, 6; settled: mock-up approved).
>   - Show menu values: min-width 240, radius 12, padding 6, rows 8 10, gap 10, 14px (main 220 and token values) (Romanoff item 10; Cap spec check).
>   - By-eye check at 1400 and 900 against approved/gantt-approved.html and the evidence on the ticket (not posted as of the spec check).
>   - Not checked: dark mode, Mac/Docker, published page without Edit, AI parity fixture naming the Table button.
> - Re-check each line against current main before building; some may have landed after 20-11.
>
> Until then: Cards and the Classic Gantt plan width stay as on main after the main fix.
>