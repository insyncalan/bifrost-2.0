**Sub-ticket (b) of Epic row 1330. Title: Move the test readers of rules.css to built_rules. Tech Debt P0, theme layer; the parent was approved by the Human 18-11-2026 (typed: "yes in 1.5 P0"; clock time not checked). Classic only (Cards frozen), widths 1400 and 900. This sub holds parent AP7 only: the readers of the rules text in tests move onto `built_rules()`, in many small PRs. It starts only after sub (a) (parent AP1 to AP6, the one `theme.py` change that adds `tests/_built_css.py`) has merged. The ledger shows no owner.**

Code read on origin/main ee525fb5b (`git grep -l` on that commit, per the parent draft; nothing run here, no new read).

## Scope in and out

In: slice 4 of the builder's plan, comment 7020541812 (19-11 23:55 Dubai, plan only): "the readers of the rules file in tests move to the helper, a few files per PR, only as each file is otherwise touched", and slice 5 (new rows start using one file each, a rule for later rows). Counts on ee525fb5b: 84 test files name `rules.css`; 97 name `rules.css` or `rules-2.css` (the plan's 26 was at 19-11). Parent AP7 is mapped below.
Out: everything in sub (a) (`built_rules()` itself, the per-row folder in `theme.py`, the Row 1314 "last block" tests, the byte-identical check); the merge-queue ruleset change (the Human only); any visible word (none); Cards.
PR plan: Rule 4 allows 5 test files or about 400 lines per PR. 97 files at 5 per PR is at least 20 PRs (97 / 5 = 19.4, rounded up); the number can be higher where a group of 5 is over about 400 lines, so the FDE counts each diff before its PR and the delegate splits any that is over. Each PR changes only the way a test gets the rules text (the call `built_rules()` instead of reading the file) and no assertion. Open PRs per lead are capped at 6 (R21), so the PRs go in waves of 6. The 84 files that read `rules.css` go first, then the files that read only `rules-2.css`. Start gate: sub (a) merged and `tests/_built_css.py` on main; not before.
Mutation sweep: not run (no new logic; each PR swaps how a test reads the text). Each moved file must still fail when the rule it pins is reverted; the PR author shows that for one rule per file.

## Numbered points

| # | What must be true | Exact value | From parent AP | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|---|
| AP1 | Work on this sub starts only after sub (a) has merged and `tests/_built_css.py` with `built_rules()` is on main. | 1 file `tests/_built_css.py` on main before PR 1 of this sub | AP7 (start gate) | no layout | no layout | comment 7020541812 slices 1 and 4 (slice 4 uses the helper slice 1 makes) | NEW (to write): tests/test_built_css_1330b.py::test_the_helper_exists_before_any_reader_moves |
| AP2 | Every moved test file gets the rules text from `built_rules()`; none opens `rules.css` or `rules-2.css` itself. | 0 of the 97 files name `rules.css` or `rules-2.css` after the last PR, except the files on the keep-list of Question 1 | AP7 | no layout | no layout | comment 7020541812 slice 4; 84 and 97 counts on ee525fb5b | NEW (to write): tests/test_built_css_1330b.py::test_no_test_file_reads_the_rules_files_directly |
| AP3 | Each PR holds at most 5 test files or about 400 lines. | at most 5 test files and at most 400 lines changed per PR; at least 20 PRs for 97 files | AP7 | no layout | no layout | Rule 4; plan "a few files per PR" | NOT CHECKABLE HERE (a diff fact of each PR; the FDE counts before the PR, the non-author stamper counts after) |
| AP4 | A moved test keeps its assertions: the same text goes in and the same pass or fail comes out. | 0 assertion lines edited in each moved file; the built text of `built_rules()` equals the old file text for the rules those tests read | AP7 | 1400 and 900 | light and dark | Parent acceptance, third line ("Built CSS is byte-identical to today's"); sub (a) proves it | the moved test files themselves, each run unchanged after its PR (BUILT once the PR exists; names not yet known) |
| AP5 | New rows add one per-row CSS file each and their tests read through `built_rules()`. | 0 new test files outside the keep-list name `rules.css` or `rules-2.css` | AP7 (slice 5) | no layout | no layout | comment 7020541812 slice 5 | the same test as AP2 (it scans the whole tests tree, so a new file is caught) |

## Words

No visible string. None needs the delegate.

## Source of truth

- The ticket's Proposal and Acceptance (Original ticket text below), the Human's approval of 18-11, comment 7020541812 (the plan, 19-11 23:55 Dubai) and 7051472143 (the done-check, stamp 21-11 01:50 Dubai: nothing was built).
- The Product Manager's ruling relayed by the delegate, 28-11-2026 00:41 Dubai: row 1330 SPLIT YES; AP1 to AP6 stay one ticket (one `theme.py` change); AP7 (readers move to `built_rules`, many PRs) becomes its own sub, with an Epic parent for both.
- Code on origin/main ee525fb5b: `src/clark/theme.py:14` (`FILES = ("tokens.css", "rules.css", "rules-2.css")`); `tests/_built_css.py` is not in the tree yet.
- Not checked: the list of the 97 files and their line counts (only the counts are known, from `git grep -l` on ee525fb5b); which of them read the file for a reason a helper cannot serve (see Question 1); whether any is under CODEOWNERS (the parent found the theme tests named in its scope are not on it); by eye at 1400 and 900, light and dark; every test is a proposal, nothing was run.

## Guarded / ask

Guarded: no for the theme files the parent named; the other test files among the 97 are not checked. The parent read `.github/CODEOWNERS` on ee525fb5b: it lists `/.github/`, `dev/tools/ci_scan.py`, `publish_public.py`, the update and signing files and some tests; the theme files and the theme tests named in the parent are not on it. The FDE checks each PR's 5 files against CODEOWNERS before opening it; a guarded file adds the owner's read.

## Open questions

1. Do some of the 97 files need the raw file (for example a test of `theme.py` itself or of the 128 KB limit at `theme.py:15`)? owner: Product Manager; ruling: open (not checked; recommended: yes, a short keep-list written into the AP2 test, each entry with a reason, so the count in AP2 is exact).
2. Do the PRs go in an order, and does a merge conflict with a row that touches the same test file hold a PR? owner: the delegate; ruling: open (recommended: files that no open PR touches first, 6 PRs open at a time per R21; a file another PR touches waits for that PR).
3. Does the parent's rule "only as each file is otherwise touched" still stand, or do these PRs move files on their own? owner: Product Manager; ruling: open (the Product Manager's split ruling of 28-11 00:41 makes the move its own sub with many PRs, which reads as "move on their own"; recommended: yes, move on their own, in the order of Question 2).

## Definition of done

DoD-1 | AP1: the helper is on main before PR 1 | tests/test_built_css_1330b.py::test_the_helper_exists_before_any_reader_moves (NEW)
DoD-2 | AP2: no test file outside the keep-list reads the rules files itself | tests/test_built_css_1330b.py::test_no_test_file_reads_the_rules_files_directly (NEW; the keep-list size N is fixed by Question 1; command: git grep -l -e "rules.css" -e "rules-2.css" -- tests | wc -l prints N)
DoD-3 | AP3: no PR is over 5 test files or about 400 lines | NOT CHECKABLE HERE (a diff count per PR: at most 5 files; the stamper counts)
DoD-4 | AP4: moved tests keep their assertions | each moved test file run unchanged, plus tests/test_theme_prototype_pinned.py::test_every_rule_line_is_exact (existing: name and assertion read at :267-270 by the parent) on the head of each PR
DoD-5 | AP5: a new test that reads the rules files itself fails the scan | tests/test_built_css_1330b.py::test_no_test_file_reads_the_rules_files_directly (the same NEW test, whole tests tree)

Each new test fails when its change is reverted. Tests passed and Scan are green on the merged head of the last PR; the Product Manager writes the done-check naming that head. The ticket's own line stays: no unchecked item when the ticket closes.

Release: v1.5 (the label in the Human's approval text of 18-11 on the parent; the board field not checked)
Signed: builder-lead (AI lead)

## Original ticket text

The parent's live body is in the Epic; this sub takes its AP7 only. Parent title line: "Tech Debt P0, theme layer: per-row CSS files and a pinned-test manifest, so two Classic PRs stop conflicting on the same CSS file." Parent Proposal, quoted: "Per-row CSS files concatenated at build, plus a pinned-test manifest, so PRs never touch the same file or list."
