**Tech Debt (no priority label on the ticket), test speed, PROPOSAL ONLY: nothing is built by this row unless a person rules it. No layout (CI and test runner, not UI). Release and owner live on the board/ledger, not in this body. The ticket text says "Tech Debt, not in release notes".**

Code read on origin/main ece39f7b9 (28-11; `git show`/`git grep`, nothing run).

## Scope in and out

In: a written proposal that (a) lists which quick test files really differ by Python version and (b) names a `--quick-39` subset so the Python 3.9 job runs only those. The row's own words: "PROPOSAL ONLY (nothing built now)". The proposal is already drafted in two ledger comments: the AI lead's measurement (comment 6683014864, 06-11, the row's source) and the engineer's read-only proposal (comment 6860782415, 13-11).
Out: changing the workflow or the runner (a guarded step: `.github/` is in CODEOWNERS; the row says two critical readers); the five slowest-file proposals of the sister row 912 (a different row); any browser (Chrome) test; Cards.
Facts on main today (ece39f7b9):
- `.github/workflows/tests.yml:411-453` job `tests-py39` runs `python3 dev/run_tests.py -j "$JOBS" --quick --shard "$SHARD/$SHARDS" --max-fail 8` (:453) on 3 shards (`:200` `SHARDS39='[1,2,3]'`), only when the plan sets full=1 and py39=1 (`:413`).
- `dev/run_tests.py:734` defines `--quick`; `dev/tools/run_support.py:405` defines `is_chrome`.
- NEW since the last body: job `py39-compile` (`tests.yml:358-375`, `python3 dev/tools/pre_ci.py --compile39`) compiles every tracked .py file on Python 3.9 on every pull request (added by the Bifrost 2.0 P12 change, #2497, 27-11). It covers the "compile" part of the coverage guard in AP3; it runs no tests and no import check.
- A grep for `quick-39`, `is_v39` and `runs-on-39` in dev, tests and .github finds nothing: the subset is not built, so the row is NOT shipped or superseded.
- The count in the title (292) and the engineer's count (549 quick of 909 files, 13-11) differ; main now has 1754 `tests/test_*.py` files by a path listing (a different measure; not reconciled, NOT CHECKED).
Counts (549, 34, 100, 515, 449) are from 13-11 and are not re-counted today: they are re-counted on the build sha when a build is ruled.
Held back: not parked. Comment 6683014864 says the AI lead can produce the file list from the repo "when the row is Ready".
Mutation sweep: not run (proposal only, nothing built). If a build is ruled later, the guarded-file rule applies to the workflow change.

## Five items

Size: S
Split: one piece (a written proposal; the build, if ruled, is a new row)
Risk: none
Test cases:
1. A written list names the quick test files that depend on the Python version, with the count | test: proposal-913-version-file-list
2. The quick-file count used is named with the main sha it was counted on | test: proposal-913-quick-count
3. The narrow rule (version_info, 3.9, py39, OLDEST, typing_extensions, ed25519, zoneinfo, removeprefix, removesuffix, is_relative_to, pypdf, PdfReader) is stated with its file count (34 stay in the 13-11 count) | test: proposal-913-rule-34
4. The wider rule (narrow rule plus direct importers of openpyxl and docx) is stated with its file count (100 stay in the 13-11 count) and named the safer default | test: proposal-913-rule-100
5. The guard against silently losing 3.9 coverage is named: the existing `py39-compile` job plus an `ast.parse(feature_version=(3,9))` step plus an import of every `clark.*` module | test: proposal-913-coverage-guard
6. One measured full 3.9 run is named as the comparison against the subset before any merge | test: proposal-913-measured-full-run
7. The build scope is named without building: `is_v39()` in `dev/tools/run_support.py`, `--quick-39` in `dev/run_tests.py`, `tests-py39` on 1 shard, tests in `tests/test_run_tests.py` | test: proposal-913-build-scope
8. The guarded note is written: `.github/workflows/tests.yml` needs two critical readers and a mutation line in the PR | test: proposal-913-guarded-note
9. the Head rules, in a ledger comment, whether the guarded change is built now | test: proposal-913-head-ruling
10. The row changes no file (the diff of the row is empty) | test: proposal-913-no-code-diff

Cases 1-10 are manual checks of the written proposal and the ruling; the names are NEW (no repo test; evidence is the proposal text and the comment ids).

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | A written list names the quick test files that depend on the Python version | narrow rule: 34 files stay of 549 quick files, 515 dropped (13-11 count) | no layout | no layout | comment 6860782415; `tests.yml:453` | BY EYE: the written list (case 1-3) |
| AP2 | A `--quick-39` subset is proposed, with the safer default named | wider rule: 100 files stay, 449 dropped (82%); the engineer calls it the safer default | no layout | no layout | comment 6860782415 | BY EYE: the proposal text (case 4) |
| AP3 | The proposal names the guard against silently losing 3.9 coverage | `py39-compile` (exists on main) + `ast.parse(feature_version=(3,9))` + import of every `clark.*` module; 1 measured full 3.9 run compared with the subset before any merge | no layout | no layout | comment 6860782415; `tests.yml:358-375` | BY EYE: the proposal text (cases 5-6) |
| AP4 | The proposal says what a build would touch and how big it is | `is_v39()` in `dev/tools/run_support.py`, `--quick-39` in `dev/run_tests.py`, `tests-py39` on 1 shard (now 3), tests in `tests/test_run_tests.py`; 0 files built by this row | no layout | no layout | comment 6860782415; `run_support.py:405`; `run_tests.py:734` | BY EYE: the proposal text (cases 7-8) |
| AP5 | A person rules whether the guarded change is built now | 1 ruling by the Head, as a ledger comment | no layout | no layout | comment 6860782415 | BY EYE: the comment id (case 9) |
| AP6 | The row changes no file | 0 files changed | no layout | no layout | row text; case 10 | NOT CHECKABLE HERE: no test file exists for a proposal row; `git diff origin/main --stat` for the row's work is empty (case 10) |

## Words

No visible string: this row changes no page and no message. None is new.

## Source of truth

- The row body (quoted below) and comments 6683014864 (06-11), 6860782415 (13-11); comments 6687755694 and 6688185025 only reassign the row, no scope; comment 7118955679 (24-11, reader APPROVE of an earlier body, limited mechanical scope) adds no scope.
- Code on origin/main ece39f7b9: `.github/workflows/tests.yml:200, 358-375, 411-453`, `dev/run_tests.py:734`, `dev/tools/run_support.py:405`, `.github/CODEOWNERS` line 4 (`/.github/`).
- Not checked: any Python 3.9 run; the 34 and 100 counts on today's main; the 292 versus 549 difference; whether `dev/tools/pre_ci.py --compile39` also runs on a push to main (the job runs on pull requests only); contents of `tests/test_run_tests.py`; the Ready lint (not run).

## Guarded / ask

Guarded: yes if built. `.github/` is listed in CODEOWNERS on origin/main ece39f7b9, so `.github/workflows/tests.yml` needs two critical readers plus a mutation line in the PR. `dev/run_tests.py`, `dev/tools/run_support.py` and `tests/test_run_tests.py` are not listed there (CODEOWNERS head read, first 8 lines; full list NOT CHECKED). This row builds nothing, so 0 reads are owed on the proposal itself.

## Open questions

1. Build the guarded change now, bundled with unguarded work under the PR cap, or keep this row a proposal? owner: the Head; ruling: Head 06:27 28-11: keep a proposal until the Head names the PR slot.
2. Which subset: the 34-file rule or the 100-file rule? owner: Product Manager; ruling: Product Manager 28-11 06:27: the 100-file rule.
3. Is the new `py39-compile` job (27-11) enough of a guard that the full measured 3.9 run can be dropped? owner: the Head; ruling: Head 06:27 28-11: keep the measured 3.9 run.

## Definition of done

DoD-1 | Case 1-3: the list of version-dependent quick files is written, with the count and the main sha it was counted on | NOT CHECKABLE HERE: proposal text row, no mock-up or screenshot exists; a human checks the written list in the ledger comment
DoD-2 | Case 4: the `--quick-39` subset and the safer default are written | NOT CHECKABLE HERE: proposal text row, no mock-up or screenshot exists; a human checks the proposal text names the 100-file rule
DoD-3 | Case 5-6: the coverage guard and the measured full run are written | NOT CHECKABLE HERE: proposal text row, no mock-up or screenshot exists; a human checks the proposal text names `py39-compile`, `ast.parse(feature_version=(3,9))`, the `clark.*` import and the full-run comparison
DoD-4 | Case 7-8: the touched files, size and guarded note are written | NOT CHECKABLE HERE: proposal text row, no mock-up or screenshot exists; a human checks the proposal text names the 4 files and "two critical readers"
DoD-5 | Case 9: the Head rules build now or later | NOT CHECKABLE HERE: proposal text row, no mock-up or screenshot exists; a human checks 1 ledger comment with the ruling
DoD-6 | Case 10: the row changes no file | NOT CHECKABLE HERE: no test file exists for a proposal row; the output of `git diff origin/main --stat` for the row's work is empty

Signed: Cap (AI lead) (revised at stage 0, 28-11; draft, not posted)

## Original ticket text

The live body as stored on 24-11 (verbatim apart from role words replacing names and the release word removed), every line prefixed with "> ":

> Test speed: is the Python 3.9 job needed for every quick file (292 files run in BOTH the 3.x and the 3.9 job)?
>
> From the AI lead's measured CI times (#907): every quick file runs in both jobs. PROPOSAL ONLY (nothing built now): list which files actually differ by Python version (syntax, stdlib, typing, zip(strict=), write_text(newline=) and similar traps) and propose a --quick-39 subset, so the 3.9 job runs only those. Changing the workflow is a guarded step (two critical readers). Tech Debt, not in release notes.
>
