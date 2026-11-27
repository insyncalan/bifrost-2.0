**Settings: bulk actions bar on the Projects overview, bar and banner sizes, dark tokens. Sub-ticket (b) of the Epic row 1706 ("Settings: Defaults page, bulk actions bar, several projects in one workbook"); row to be filed. Parent points: AP1, AP12, AP13.**

Release: this sub is release none; parent row 1706 is release 1.4 (the Head ruling 28-11-2026 01:01 Dubai: row 1706 becomes an Epic parent with 3 subs: A Defaults page (AP2 to AP8), B bulk bar, sizes and dark tokens (AP1, AP12, AP13), C several projects in one workbook (AP9 to AP11)). Epics merge whole, only complete epics go to QA. Classic only (Cards is frozen); 1400 first, then 900.

Code read on origin/main ee525fb5b53965897562c751f9bf3875b7ca92ae (`git fetch origin main`, `git show origin/main:path | sed -n`, nothing run).

## Scope in and out

In: the bulk actions bar on the Projects overview (change several projects at once, Copy, one Undo), the pixel sizes of the bar and the banner at both widths, and the dark tokens for window ring, ground, tabs and amber tags.
Scope ruling (Owner, comment 7190982700 on #1299, 26-11-2026 15:38 Dubai, verbatim): "Scope ruling by the owner, 26-11-2026 (answer 1299-A, option 1): AP16 to AP26, AP31 and AP32 (the Defaults page, the bulk actions bar, several projects in one workbook and import by Project code, the bulk bar and banner sizes, the dark tokens for tabs and amber tags) move to the new row #1706, release 1.4."
Out: sub A (Defaults page, defaults rule, brand store) and sub C (several projects in one workbook); the other points of #1299.
Facts on main:
- The overview is read only: `src/clark/page/src/edit/ProjectsOverview.jsx:1-4` ("Bulk change, copy and Undo are a later slice (S5)"), columns Project, Asking, Brand, Read folders, Review days, Client folder, Last backup at `:8`; mounted at `src/clark/page/src/edit/Projects.jsx:77` (`classicTheme() ? <ProjectsOverview />`). The page list is `src/clark/page/src/components/Views.jsx` (308 lines).
- The work-item bulk bar is the pattern: `src/clark/page/src/edit/Bulk.jsx` exists (row 196: one step, one Undo for several work items), with `bulkLogic.js`; tests `tests/test_bulk_bar.py` and `tests/test_changes_bulk.py` exist. Whether its code is reused for projects is the builder's call (NOT CHECKED: no body read).
- Dark tokens ARE on main (the parent text said 0 hits; that was a case-sensitive search and the hex is upper case in the file): `--set-ring: #2B3850; --set-win: #151F2C` in the dark blocks of `src/clark/themes/prototype-2.0/tokens.css:31` (`:root[data-theme=dark]`) and `:48` (the `prefers-color-scheme: dark` auto copy); `--grey-200: #2B3850` at `:22` and `:39`; the dark amber tag ground `--tone-amber-tint: #352A10` at `:26` and `:43`, pinned by `tests/test_theme_prototype_pinned.py:80`. Whether the tab and amber-tag rules read these tokens is NOT CHECKED; AP3 asserts it.
- The amber text token is `--status-amber-text` (used at `src/clark/page/shell.css:116`, `:174`, `:291`).
- Existing window tests: `tests/test_settings_window_1299.py` and `tests/test_settings_window_1299b.py` mention the ring and ground (names grepped, bodies not read).
- The mock-up `FINAL-settings-A7` lives in the clark-plan repo, not in this tree: its line cite (`:3`) is NOT CHECKED here; it is quoted from the parent row.
Size: 3 points, 3 new test files, 1 deliverable: within Rule 4.
Mutation sweep: no guarded or non-UI logic beyond the bulk apply and copy (AP1); the mutation sweep for that logic is listed before the first push.

## Numbered points

| # | From parent | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|---|
| AP1 | AP1 | Bulk bar on the Projects overview. | Words: "<n> selected", "Asking on", "Asking off", Review days 7, 14, 30, 60 with "Apply", "Use defaults", "Copy settings from <code>" with "Copy", "Clear", one "Undo" for the whole change, "Changed N project(s)."; Copy moves 4 values (asking, brand, review days, read folders); "Tick rows to change several at once." returns with this slice; files components/Views.jsx, Projects.jsx, ProjectsOverview.jsx, edit/Bulk.jsx pattern | 1400, 900 | Classic light, Classic dark | comment 6956392773 (17-11 21:57 Dubai, slice S3 row); comment 7025027663 (20-11 03:22 Dubai), answer 3 | NEW (to write): tests/test_settings_bulk_1299.py::test_bulk_bar_apply_copy_and_one_undo |
| AP2 | AP12 | Overview bulk bar and banner sizes. | At both widths the bar and banner stay inside the 760px content width and never need sideways scroll of the page; the 900 pixel sizes are not in the mock-up (Open question 1); files shell.css, Projects.jsx | 1400, 900 | Classic light, Classic dark | row text (copied from #1299 Open question 3) | NEW (to write): tests/test_settings_overview_1299.py::test_bar_and_banner_fit_760px_at_both_widths |
| AP3 | AP13 | Dark tokens for window ring, ground, tabs and amber tags. | line #2B3850 (`--set-ring`, `tokens.css:31`, `:48`), ground #151F2C (`--set-win`), amber tag ground #352A10 (`--tone-amber-tint`, `tokens.css:26`, `:43`); the tabs and the amber tags read these tokens, not a second hex; both dark token copies (the dark block and the auto block) stay equal (the rule of row 1330); file shell.css and tokens.css | 1400, 900 | Classic dark | mock-up FINAL-settings-A7.html:3 (NOT CHECKED here); `tokens.css:31` | NEW (to write): tests/test_settings_dark_1299.py::test_dark_tokens_on_ring_ground_tabs_and_amber |

## Words

APPROVED in NEW-WORDS (tower copy /home/creaite/wo/gates/NEW-WORDS.md, grepped 28-11): "Asking on", "Asking off", "Use defaults", "Copy settings from", "Copy", "Clear", "Changed N project(s).", "Tick rows to change several at once." (stays OUT until this slice, now returns).
No other new words in this sub.

## Source of truth

- Cites: `src/clark/page/src/edit/ProjectsOverview.jsx:1`, `src/clark/page/src/edit/Projects.jsx:77`, `src/clark/themes/prototype-2.0/tokens.css:31`, `src/clark/page/shell.css:116`; comments 7190982700, 7025027663, 6956392773.
- The parent row 1706 body, ledger copy fetched 28-11 00:52 Dubai (`dume_cli.py body 1706`), and the #1299 comments from the ledger store (times Dubai = created_at + 4h).
- Code on origin/main ee525fb5b as named in Scope.
- Not checked: any run; the mock-up lines; the bodies of the existing window tests; the ledger stage and board fields of the sub (row to be filed).

## Guarded / ask

Guarded: no, as far as read (shell.css, tokens.css, Projects.jsx and ProjectsOverview.jsx; the parent read looked at the first 20 lines of `.github/CODEOWNERS` only: none of these appeared; the rest NOT CHECKED). Reads owed: one.

## Open questions

1. The 900 pixel sizes of the overview bulk bar and banner (AP2) are not in the mock-up (copied from #1299 Open question 3). owner: Product Manager; ruling: open (no ruling found in the 48 comments of #1299 by a search for "AP31", not re-read in full).
2. Do the existing tab and amber-tag rules already read the dark tokens (AP3)? owner: the builder; ruling: open until the build reads shell.css.

## Definition of done

DoD-1 | AP1: bulk bar, apply, copy 4 values, one Undo | tests/test_settings_bulk_1299.py::test_bulk_bar_apply_copy_and_one_undo (NEW; 1 test); mutation sweep listed before the first push
DoD-2 | AP2: bar and banner inside 760px at 1400 and 900 | tests/test_settings_overview_1299.py::test_bar_and_banner_fit_760px_at_both_widths (NEW; 1 test, 2 widths)
DoD-3 | AP3: 3 dark tokens, both copies equal | tests/test_settings_dark_1299.py::test_dark_tokens_on_ring_ground_tabs_and_amber (NEW; 1 test, 3 tokens)

Every new test file also runs tests/test_platform_source.py and every test that walks tests/ (rule of 26-11). Tests passed and Scan are green on the merged head; the Product Manager writes APPROVE-DONECHECK naming the merged head. The sub closes with its own done-check; the Epic row 1706 closes when all 3 subs are closed.

## Original ticket text

Parent row 1706 (Epic parent), the owner's ruling quoted in Scope; the parent's points AP1, AP12, AP13 are renumbered AP1 to AP3 here with the "From parent" column. The parent text for these points is the #1299 AP16, AP31 and AP32 text, carried over as written in the parent body (`dume_cli.py body 1706`).

Signed: the lead (AI lead), draft 28-11-2026, for Product Manager review.
