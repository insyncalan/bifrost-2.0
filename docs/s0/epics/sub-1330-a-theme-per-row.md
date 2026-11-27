# Per-row CSS files and a pinned-test manifest (theme.py change)

Base: clark origin/main ee525fb5b53965897562c751f9bf3875b7ca92ae

**Per-row CSS files and a pinned-test manifest (theme.py change). Sub (a) of the split of row 1330 (Product Manager ruling via the delegate 28-11 00:41 Dubai: "1330 SPLIT YES: AP1-AP6 stay ONE ticket (one theme.py change = the existing 1330 body); AP7 ... becomes its own sub"). Parent APs: AP1-AP6 of the 1330 draft. Tech Debt P0, theme layer: so two Classic PRs stop conflicting on the same CSS file. Approved by the Human 18-11-2026 (clock time not checked; the typed approval is quoted in the ticket text below). Classic only (Cards frozen), widths 1400 and 900. The ledger shows no owner. The plan is the builder's comment 7020541812 (19-11 23:55 Dubai, plan only); the Product Manager's done-check comment 7051472143 (stamp 21-11 01:50 Dubai) says nothing was built.**

Code read on origin/main ee525fb5b (`git -C ... show|grep|ls-tree|log`, nothing run).

## Scope in and out

In: slices 1 to 3 of comment 7020541812, each one PR: (1) a helper `tests/_built_css.py` `built_rules()` that returns the CSS as `theme.py` builds it; (2) `theme.py` also reads a per-row folder of CSS files, sorted by file name; (3) the Row 1314 "last block" rule and its three tests; slice 2 also covers the first use by new rows (one file each). Out: slice 4 (the readers of the rules file in tests move to the helper, a few files per PR; it is the AP7 sub-ticket of the Epic, not this one); the merge-queue ruleset change (the Human only; the ticket says it is a separate approval) and `merge_train.py` (the ticket says it is built); Cards; any visible word (none).
Facts on main (the plan's facts have moved since 19-11): `src/clark/theme.py:14` now reads `FILES = ("tokens.css", "rules.css", "rules-2.css")` (the plan said two files and a 64 KB limit; `LIMIT` at `:15` is 128 KB per file). Commit `5d7c5f1e0` ("rules-2.css holds the Row 1314 block, so each theme file keeps its own 128 KB limit") added `rules-2.css`: it is now 75324 bytes with 77 Row blocks; `rules.css` is 130625 bytes with 116 Row blocks. So the rules are now two append points, not one; no per-row folder exists (`git ls-tree -r` finds no `rules.d`) and `tests/_built_css.py` is not in the tree. `tests/test_theme_prototype_pinned.py:267-270` compares a Counter of the lines above the Row 1318 marker, so it is already order-free for those rows; later blocks are pinned in their own test files. Three tests still assert that Row 1314 is the last block: `tests/test_theme_classic_1316_filter_pinned.py:40` (names[-1] is "1314"), `tests/test_theme_glance_edit_1336.py:70` (rows[-1] starts with the Row 1314 marker), and the plan's third, `tests/test_palette_look_1350p2.py:108` (heads[-1] is "Row 1314", test at :106). Packaging of a new folder (wheel or PyInstaller) is not checked.
Size: the three slices here are the plan's own split, one PR each; the FDE counts each diff before its PR and the delegate splits any that is over 5 test files or about 400 lines.
Mutation sweep: applies to the `theme.py` change only (non-UI new logic: reading files, order, size limit); one hostile test per AP at most and one killer round; `theme.py` and the tests are not guarded by CODEOWNERS. The CSS itself: not run (UI).

## Numbered points

| # | From parent AP | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|---|
| AP1 | AP1 | `built_rules()` returns the CSS as `theme.py` builds it; with no per-row file present the built text equals today's rules text. | 0 bytes of difference from the built text of `rules.css` then `rules-2.css` | no layout | no layout | comment 7020541812 slice 1; `theme.py:14` | NEW (to write): tests/test_built_css_1330.py::test_built_rules_equals_the_theme_css_with_no_row_files |
| AP2 | AP2 | `theme.py` appends the per-row files after `rules-2.css`, sorted by file name; a symlink, an unreadable or a non-UTF-8 file, or one over `LIMIT`, makes the whole Theme `None` as the other files do. | order by name; 1 file over 131072 bytes gives `None`; 1 symlink gives `None` | no layout | no layout | comment 7020541812 slice 2; `theme.py:15`, `css()` (`:25-39`) | NEW (to write): tests/test_theme_row_files_1330.py::test_row_files_are_appended_in_name_order and ::test_a_hostile_row_file_makes_the_theme_none |
| AP3 | AP3 | The Row 1314 block still builds last, and the three "last block" tests say what is true after the change. | the built text ends with the Row 1314 block; 3 tests changed or none, per Question 1 | no layout | no layout | comment 7020541812 slice 3; `test_theme_classic_1316_filter_pinned.py:40`; `test_theme_glance_edit_1336.py:70` | NEW (to write): tests/test_theme_row_files_1330.py::test_row_1314_block_is_last_in_the_built_text |
| AP4 | AP4 | Two rows add rules in two separate per-row files and neither PR edits a file the other edits. | 2 per-row files; 0 shared files edited by the 2 PRs | no layout | no layout | ticket Acceptance, first line | NEW (to write): tests/test_theme_row_files_1330.py::test_two_row_files_both_reach_the_built_css |
| AP5 | AP5 | The pinned test needs no per-PR edit and does not depend on order. | 0 lines edited in `tests/test_theme_prototype_pinned.py` when a row adds a per-row file | no layout | no layout | ticket Acceptance, second line; `test_theme_prototype_pinned.py:267-270` | NOT CHECKABLE HERE (a diff fact of a later row's PR; the non-author stamper counts 0 lines) |
| AP6 | AP6 | The built CSS is byte-identical to today's before any new per-row file exists, and the Classic look is the same as today at 1400 and 900, light and dark, with both dark token copies equal. | 0 bytes of difference; the 7 tests named in the plan pass with 0 edits: test_theme_prototype, test_theme_prototype_pinned, test_theme_classic_1316_filter_pinned, test_use_cases_redesign_1325, test_work_items_mockup_1195, test_menus_one_look_1286, and the scan | 1400 and 900 | light and dark | comment 7020541812 acceptance line; the 6 test files exist on main ee525fb5b (names read; assertions not all read) | the 6 existing test files named in Exact value (BUILT, names read), plus ci_scan on the merged head |

## Words

No visible string. None needs the delegate.

## Source of truth

- The ticket's Proposal and Acceptance (Original ticket text below), the Human's approval of 18-11, and comment 7020541812 (the plan, 19-11) and 7051472143 (the done-check, 21-11).
- Code on origin/main ee525fb5b: `src/clark/theme.py:14-44`, `tests/test_theme_prototype_pinned.py:267-270`, the files named in Scope.
- Not checked: packaging of the per-row folder (wheel, PyInstaller); by eye at 1400 and 900, light and dark; every test is a proposal, nothing was run.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main ee525fb5b lists `/.github/`, `dev/tools/ci_scan.py`, `publish_public.py`, the update and signing files and some tests; `src/clark/theme.py`, `tests/_built_css.py`, the theme CSS files and the theme tests named above are not on it.

## Open questions

1. May the Row 1314 block move into a per-row file that sorts last (plan option 1), or do the three "last block" tests change (option 2)? owner: Product Manager; ruling: open (the plan asked "the delegate/the Owner" on 19-11 23:55 Dubai and no answer is in the comments; main has since moved the block into `rules-2.css`, `5d7c5f1e0`, which changes the question; recommended: keep it in `rules-2.css` and reword the tests to "last among the Row blocks of the built text").
2. Does the size limit apply per file or to the total of the per-row files? owner: Product Manager; ruling: open (`theme.py:15` today is per file; recommended: per file, as the other three files).
3. Does the Row 1330 plan still stand now that `rules-2.css` exists as a second append point? owner: the delegate; ruling: open (the repo cannot say whether `rules-2.css` already settles the conflicts for the Human; recommended: yes, still build slices 1 and 2, because `rules-2.css` is one shared append point as `rules.css` was).

## Definition of done

DoD-1 | AP1: built text equals today's with no per-row file | tests/test_built_css_1330.py::test_built_rules_equals_the_theme_css_with_no_row_files (NEW)
DoD-2 | AP2: per-row files append in name order; a hostile file gives None | tests/test_theme_row_files_1330.py::test_row_files_are_appended_in_name_order and ::test_a_hostile_row_file_makes_the_theme_none (NEW)
DoD-3 | AP3: the Row 1314 block builds last | tests/test_theme_row_files_1330.py::test_row_1314_block_is_last_in_the_built_text (NEW)
DoD-4 | AP4: two per-row files both reach the built CSS | tests/test_theme_row_files_1330.py::test_two_row_files_both_reach_the_built_css (NEW)
DoD-5 | AP5: the pinned test needs no per-PR edit | NOT CHECKABLE HERE (a later PR's diff count: 0 lines edited)
DoD-6 | AP6: byte-identical and the same look | tests/test_theme_prototype_pinned.py::test_every_rule_line_is_exact (existing: name and assertion read at :267-270) and the other 5 existing test files named in AP6 (file names only, run with 0 edits)

Not in this ticket: the AP7 readers move (parent AP7, its own sub-ticket of the Epic).

Each new test fails when its change is reverted. Tests passed and Scan are green on the merged head; the Product Manager writes APPROVE-DONECHECK naming the merged head. The ticket's own line stays: no unchecked item when the ticket closes.

Release: not checked (the parent draft names no release label; the ticket text says v1.5, priority P0)

Signed: builder-lead (AI lead)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> ## Problem (measured 18-11-2026, from the delegate, lead-C and builder-lead)
> Every Classic PR appends to the same places: `rules.css` and the pinned test `test_theme_prototype_pinned`. Each merge into them makes the next open Classic PR DIRTY, so it needs a merge-only push, a new read on the exact head and a new ~40 min CI run.
> - 1907 merged 19:25, then 1913, 1914, 1911 and 1915 each had to be re-pushed (1914 twice; head 37d3272b was red). lead-C counted 1914 heads 6396e8a6, 8b13fa0c, 37d3272b, 5317c10a.
> - P0 PRs 1894 and 1908 sat DIRTY or BLOCKED 40+ min (18:08-18:51).
> - builder-lead: `rules.css` has ONE append point hit by 1910, 1911, 1312, 1313, 1315; the same four reads were ordered four times in 70 min.
>
> ## Proposal (the delegate option 3, the coordinator backs it)
> Per-row CSS files concatenated at build, plus a pinned-test manifest, so PRs never touch the same file or list. A theme-layer code change. APPROVED by the Owner 18-11-2026 (typed: "yes in 1.5 P0"): release v1.5, priority P0.
>
> ## Already decided (18-11, the Owner via the delegate)
> - Option 1 GO and built: `merge_train.py` prints a delta line on every STALE row so a delta read is short.
> - Option 4, a GitHub merge queue (ruleset change, the Owner only): approved for later tonight; nothing changed in the ruleset yet.
> - Meanwhile: one fixed merge-order list set by the delegate; only the PR at the top pushes; no test-line edits in merge-only pushes; `test_theme_prototype_pinned` made order-free.
>
> ## Acceptance
> - [ ] Two Classic PRs adding rules in parallel do not conflict in any file.
> - [ ] The pinned test needs no per-PR edit and does not depend on order.
> - [ ] Built CSS is byte-identical to today's before any new rule is added.
> - [ ] Checked at 1400 and 900, light and dark; both dark token copies stay equal.
> - [ ] No unchecked item when the ticket closes.
>
> Related: #1260, #1269.
>
