TITLE: Epic - 5 Features Tech Debt - row 1299: rewire the Settings cards to the clicked project (settingsProjectNow())

**Epic - 5 Features Tech Debt - row 1299: rewire the Settings cards to the clicked project (settingsProjectNow()). Ledger: row 1536, release 1.4 (label v1.4 on the stored row, state open, parent row 1299 stays open until this is done, Rule 32 per the ticket). Seven Settings cards still edit the open project, not the project the person clicked in Settings; then the switch `switchTabs` is turned on. Jarvis 28-11 03:19 ruled: row 1536 is split by card under the Epic rule and is split into 5 parts under the Epic rule. Classic only (Cards frozen), widths 1400 and 900.**

Epic parent of this row (ruling: Jarvis 28-11 03:19, split by card, Epic rule). The Epic builds nothing; it closes when all 5 parts are closed, each with its own done-check; epics merge whole, only complete epics go to QA. The points below are the parts: one point per part, and each part carries its own points in its own ticket.
Parts (filed by Jarvis 28-11 03:27: 1746 to 1750), in this order:
- (a) part A of Epic 1536: ReviewDays, GanttSetting and BrandPick edit the clicked project (row 1746; 3 cards that read one field of `data.value.project` and save through `change()`).
- (b) part B of Epic 1536: ClientFolder and Data edit the clicked project (row 1747; 2 cards that send the code to a route through `publishApi.js`).
- (c) part C of Epic 1536: People lists the clicked project's owners (row 1748; the card reads the open project's work rows, a decision is open).
- (d) part D of Epic 1536: AskSettings edits the clicked project (row 1749; the largest card file).
- (e) part E of Epic 1536: the switch is turned on and the 2 pinned test files are re-pinned (row 1750; DEPENDS ON parts A, B, C and D: it merges last).

Code read: the cites below were re-read with git show/grep on origin/main d63dc2430 (fetched 28-11); the card files named in the old 23-11 review (ClientFolder.jsx, ReviewDays.jsx, BrandPick.jsx, AskSettings.jsx, Data.jsx, GanttSetting.jsx, People.jsx line numbers) are not read here: not read; the card facts are in the 5 part bodies.
Correction to the ticket text: the ticket says `SWITCH_TABS=false` in Views.jsx:217; on origin/main d63dc2430 the switch is the signal `switchTabs` exported at `src/clark/page/src/stores/report.js:225` (value false), read at `Views.jsx:237` and `src/clark/page/src/edit/ProjectsOverview.jsx:39`, and turned on only by the test hook `testhook.js:25` (`clarkPage.switchTabs`). The clicked project's data is read by `settingsProjectData()` (`report.js:234`) and `readSettingsData` (`report.js`, after :234); the 23-11 gap ("where do the clicked project's values come from") is answered on main for the cards that read `data.value.project`.

## Scope in and out

In: the 5 parts: A (3 cards), B (2 cards), C (People), D (AskSettings), then E (the switch and the re-pinned tests), 7 cards in all (ClientFolder, ReviewDays, BrandPick, People, AskSettings, Data, GanttSetting). Order from the ticket: "Nothing may switch projects until every card does", so part E is last.
Out: Cards; the "Affects:" label, the tab mark and the Brand title (they already read the clicked project); any new words (none).
Facts on main: see the 5 part bodies; this parent has no facts of its own to check.
Size: 5 parts, each under the 5 files and 400 lines limit by its own estimate (not measured); the parent adds no lines.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source (file:line) | Test (named test that pins it) |
|---|---|---|---|---|---|---|
| AP1 | Part A is closed: ReviewDays, GanttSetting and BrandPick edit the clicked project. | 1 part closed, with its own done-check approved on its merged head; 3 named tests; each card's AP in the part has a switch-back step (after saving B, switch to tab A: A's value is the old one) | no layout | no layout | ruling Jarvis 28-11 03:19 | NOT CHECKABLE HERE (part A's own done-check; the part carries its named tests) |
| AP2 | Part B is closed: ClientFolder and Data edit the clicked project. | 1 part closed, with its own done-check approved on its merged head; 2 named tests; each card's AP has the switch-back step (after saving B, switch to tab A: A's value is the old one) | no layout | no layout | ruling Jarvis 28-11 03:19 | NOT CHECKABLE HERE (part B's own done-check; the part carries its named tests) |
| AP3 | Part C is closed: People lists the clicked project's owners. | 1 part closed, with its own done-check approved on its merged head; 1 named test; the AP has the switch-back step (after saving B, switch to tab A: A's value is the old one); People shows the clicked project's data only, and no new rows reader is added in this part (ruling: Romanoff 28-11 03:21, see question 6) | no layout | no layout | ruling Jarvis 28-11 03:19 | NOT CHECKABLE HERE (part C's own done-check; the part carries its named test) |
| AP4 | Part D is closed: AskSettings edits the clicked project. | 1 part closed, with its own done-check approved on its merged head; 1 named test; the AP has the switch-back step (after saving B, switch to tab A: A's value is the old one) | no layout | no layout | ruling Jarvis 28-11 03:19 | NOT CHECKABLE HERE (part D's own done-check; the part carries its named test) |
| AP5 | Part E is closed: the switch is on and the 2 pinned test files are re-pinned; it was merged after parts A to D. | 1 part closed, with its own done-check approved on its merged head; the flag test is named test_T_a_click_on_another_tab_changes_the_settings_project_and_nothing_else (tests/test_settings_tabs_1299b.py:88); MUST-CHANGE tests: tests/test_settings_tabs_1299b.py:88 and :102, tests/test_projects_overview_ui_1299.py:97, tests/test_settings_tabs_1299.py:41, tests/test_settings_affects_1299.py:18 (`switch = True`, which reaches the call at tests/test_settings_tabs_1299.py:41); the test hook (`clarkPage.switchTabs`, `testhook.js:25`) and the `switchTabs` signal (`report.js:225`) are removed in this part; a reset test at `stores/report.js:148` (`settingsProject.value = ""` when the open project changes): after a project change the tab is back on the open project | 1400 and 900 by eye only | no colour change, so the dark theme has nothing to re-check | ruling Jarvis 28-11 03:19; the ticket's "Nothing may switch projects until every card does" | NOT CHECKABLE HERE (part E's own done-check; the part carries its named tests) |

## Words

No string is written on this parent, and no part adds a visible string.

## Source of truth

- The ticket's own "Done when" (below) and the stored row 1536 (state open, 2 comments read from the ledger store 28-11): a comment of 24-11 14:11 held the row until the symbols were on main; they are on main now (origin/main d63dc2430: `settingsProjectNow` at `src/clark/page/src/stores/report.js:227`).
- Rulings: Jarvis 28-11 03:19: split by card, Epic rule.
- Code on origin/main d63dc2430 (read 28-11): `report.js:225` (`switchTabs`), `report.js:227` (`settingsProjectNow`), `report.js:234` (`settingsProjectData`), `report.js:148` (`settingsProject.value = ""` on a project change), `Views.jsx:237`, `src/clark/page/src/edit/ProjectsOverview.jsx:39`, `testhook.js:25`, `tests/test_settings_tabs_1299b.py:88,102`, `tests/test_projects_overview_ui_1299.py:97`, `tests/test_settings_tabs_1299.py:41`, `tests/test_settings_affects_1299.py:18`; the full list is in the part bodies.
- Not checked: any run.

## Guarded / ask

Guarded: no for every part: none of the card files, `report.js`, `Views.jsx`, `src/clark/page/src/edit/ProjectsOverview.jsx`, `testhook.js` or the test files is on `.github/CODEOWNERS` (origin/main d63dc2430). Ask: no token, hook or CLAUDE.md change.

## Open questions

1. Is row 1536 one build or split? owner: Jarvis; ruling: Jarvis 28-11 03:19: split by card, Epic rule (the 7 cards are grouped into the parts below by the code they share).
2. Which part do the shared helpers go in (`settingsProjectRows()` for People, an argument for `savedFolder()`)? owner: Stark (lead) with Jarvis; ruling: Stark 28-11 03:27: each in the part that needs it, the argument of `savedFolder()` in part B (1747); the rows reader is not built here (Q6).
3. Who owns the questions the parts ask (A: 2, B: 2, C: 2, D: 1, E: 2)? owner: Stark (lead); ruling: Stark 28-11 03:27: each is owned by the part that asks it, with the owner named there; none blocks filing.
4. Is replacing the off-state pins (the tests that assert the switch is off) a loosening? owner: Romanoff; ruling: Romanoff 28-11 03:21: No, not a loosening.
5. Where does the test hook go? owner: Romanoff; ruling: Romanoff 28-11 03:21: the test hook (clarkPage.switchTabs signal and testhook line) is removed in the flip PR (part E), and the calls at tests/test_settings_tabs_1299.py:41 and tests/test_settings_affects_1299.py (line 18, `switch = True`) are MUST-CHANGE tests.
6. Which project's data does People show, and does it need a rows store? owner: Romanoff; ruling: Romanoff 28-11 03:21: People shows the clicked project's data only; a rows store for it is its own row (part C: no new rows reader in this part).

## Definition of done

DoD-1 | AP1: part A closed (each part closed) | NOT CHECKABLE HERE (a ticket-state fact: part A closed with its done-check)
DoD-2 | AP2: part B closed (each part closed) | NOT CHECKABLE HERE (a ticket-state fact: part B closed with its done-check)
DoD-3 | AP3: part C closed (each part closed) | NOT CHECKABLE HERE (a ticket-state fact: part C closed with its done-check)
DoD-4 | AP4: part D closed (each part closed) | NOT CHECKABLE HERE (a ticket-state fact: part D closed with its done-check)
DoD-5 | AP5: part E closed, merged after A to D (each part closed) | NOT CHECKABLE HERE (a ticket-state fact: part E closed with its done-check)

Done when: each part closed. Tests passed and Scan are green on each part's merged head; the Product Manager writes the done-check for each part naming its merged head. Row 1299 stays open until then.

Release: 1.4
Signed: Stark (lead)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim; time not checked):

> Row 1299 (AP10/AP11), from Romanoff's read of PRs 2204, 2205, 2232 (23-11). Release 1.4, Classic only.
>
> **What is not done.** The Settings cards ClientFolder, ReviewDays, BrandPick, People, AskSettings, Data and GanttSetting still read the OPEN project (project.value / data.value.project), not settingsProjectNow(). Only the "Affects:" label, the tab mark (Views.jsx) and the Brand heading (Brands.jsx:90) read settingsProject. Nothing may switch projects until every card does.
>
> **Where.** src/clark/page/src/components/Views.jsx (SWITCH_TABS=false, the tabs are drawn disabled). The flag is to be exported from stores/report.js and used by ProjectsOverview.jsx open(), which still calls chooseSettingsProject.
>
> **Done when.** SWITCH_TABS is true; each card above edits the clicked project, with one named test per card at 1400 and 900 in Classic; tests/test_settings_tabs_1299b.py and tests/test_projects_overview_ui_1299.py are re-pinned. Row 1299 stays open until then (Rule 32).
>
>
> <!-- dume:td1299-cards-rewire -->
