**Tech Debt, Severity: Low (the labels on the ticket); no owner on the ledger; release is set on the board/ledger, not in this body. Guarded files: yes (the scan and its workflow). No UI: widths are "no layout". Code read on origin/main ece39f7b9 (read only, nothing run).**

## Five items

Size: M
Split: one piece
Risk: security
Test cases:
1. The scan has an option that reads the 2 built pages `src/clark/page/page.html` and `src/clark/page/page-view.html` from the working tree, outside git | test: test_the_scan_reads_both_built_pages
2. With both pages present and clean, the scan exits 0 | test: test_clean_built_pages_pass
3. A secret planted in `page.html` makes the scan exit 1 | test: test_a_secret_in_page_html_is_refused
4. A secret planted in `page-view.html` makes the scan exit 1 | test: test_a_secret_in_page_view_html_is_refused
5. The report for case 3 and 4 does not contain the planted secret text | test: test_a_secret_in_a_built_page_is_not_printed
6. A listed word planted in a built page makes the scan exit 1 and the report does not contain the word | test: test_a_listed_word_in_a_built_page_is_refused_and_not_printed
7. A missing built page (option on, file absent) never exits 0 | test: test_a_missing_built_page_is_not_a_pass
8. An unreadable built page (option on) never exits 0 | test: test_an_unreadable_built_page_is_not_a_pass
9. Without the option, the scan behaves as before: the source-file tests stay green | test: tests/test_ci_scan.py::test_a_secret_is_refused_and_not_printed
10. The scan workflow (option A) runs `python3 dev/tools/build_page.py` from the PR checkout before the scan on the built pages | test: test_the_scan_workflow_builds_before_scanning_built_pages
11. The scan program still runs from the base branch files in the workflow (`trusted/` path kept) | test: test_the_scan_workflow_still_runs_the_scan_from_the_base_branch

## Scope in and out

In: after the build step in CI, run the same scan over the built pages, so text the build adds to a page is checked like source text. The ticket's own words: "Scan the built pages in CI after the build step."
Out: any change to what the scan looks for in source files; Cards and every screen; publishing the public copy.
Facts on main (ece39f7b9, read): the generated pages are not committed (`.gitignore:21-22`: `src/clark/page/page.html`, `src/clark/page/page-view.html`; built by `dev/tools/build_page.py`). The scan reads only files git reports as changed (`dev/tools/ci_scan.py:262`, `git diff --raw`), so a built, uncommitted page is never read. The scan job (`.github/workflows/scan.yml:41-81`) has two checkouts (`pr`, `trusted`) and no build step; the scan runs from `trusted/dev/tools/ci_scan.py` (`:79`). `tests.yml` runs the build at `:270`, `:335`, `:445`, `:491`, `:546`. Exit codes: 0 passed, 1 refused, 2 could not run (`ci_scan.py:432`, `:435`). The commit the ticket cites (9b49e50e9, "Pages: cross-process build lock and a content stamp over every build input (#495)") is an ancestor of origin/main. Because the scan program comes from the base branch, a change to it takes effect for later pull requests only.
Mutation: guarded files and non-UI validation logic, so one mutation round is owed (see Guarded).
Size: the FDE counts the diff before the PR; over 5 test files or about 400 lines, the Head splits it.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | After the build step the scan also reads the built pages. | 2 built files read: `src/clark/page/page.html`, `src/clark/page/page-view.html`; 0 left unread | no layout | no layout | `ci_scan.py:262`; `.gitignore:21-22`; `scan.yml:41-81` | NEW: tests/test_ci_scan_built_pages_565.py::test_the_scan_reads_both_built_pages |
| AP2 | A secret or listed word in a built page is refused and never printed, for each of the 2 pages. | exit 1; report holds neither the planted secret nor the word; 2 pages (`page.html`, `page-view.html`) each planted | no layout | no layout | `ci_scan.py:432-435`; `tests/test_ci_scan.py:152`, `:164` (source-file versions of this check) | NEW: ...::test_a_secret_in_page_html_is_refused, ...::test_a_secret_in_page_view_html_is_refused, ...::test_a_secret_in_a_built_page_is_not_printed, ...::test_a_listed_word_in_a_built_page_is_refused_and_not_printed |
| AP3 | Clean pages pass; a missing or unreadable page is not a pass. | clean: exit 0; missing or unreadable: exit 2 or 1, never 0; 3 cases (clean, missing, unreadable) | no layout | no layout | `ci_scan.py:432-435` | NEW: ...::test_clean_built_pages_pass, ...::test_a_missing_built_page_is_not_a_pass, ...::test_an_unreadable_built_page_is_not_a_pass |
| AP4 | Without the option the scan behaves as before; the source-file tests stay green. | source-file tests green; must stay green: `tests/test_ci_scan.py:990-1000` (test_safety_rules) and `:1050-1056` (test_the_header_says_what_the_scan_does_not_stop); edits to `tests/test_ci_scan.py`: NOT CHECKED | no layout | no layout | `tests/test_ci_scan.py:152`, `:164`, `:990-1000`, `:1050-1056`; `.github/CODEOWNERS:8` | tests/test_ci_scan.py::test_a_secret_is_refused_and_not_printed |
| AP5 | The scan workflow builds the pages before the built-page scan and still runs the scan from the base branch. | option A: the scan job runs `python3 dev/tools/build_page.py` from the PR checkout (`pr`) before the scan step; `trusted/` path kept | no layout | no layout | `scan.yml:41-81`, `:79`; `tests.yml:270` | NEW: tests/test_ci_scan_built_pages_565.py::test_the_scan_workflow_builds_before_scanning_built_pages, ...::test_the_scan_workflow_still_runs_the_scan_from_the_base_branch |

## Words

No visible string is added to the product. The new scan option's refusal lines and the `scan.yml` header paragraph are dev/CI text: NEW-WORDS.md:626 (the Head 09-11 ~01:30, item 3) approves them if plain, and the builder pastes them on the ticket: the pasted `--built` lines are not in this folder, so [marker: NEEDS-HEAD-LINT-TOKEN] until pasted. The scan's other report lines stay as they are.

## Source of truth

- The ticket text (below) and the commit it cites, 9b49e50e9. Words ruling: NEW-WORDS.md:626 (tower copy `~/wo/gates/NEW-WORDS.md`; the file is not on clark origin/main, NOT CHECKED there).
- `dev/tools/ci_scan.py:262`, `:419-435`; `.github/workflows/scan.yml:41-81`; `.github/workflows/tests.yml:270`; `.gitignore:21-22`; `.github/CODEOWNERS:4,6,8` (origin/main ece39f7b9).
- NOT CHECKED: what the build adds to the pages ("anything the build adds"; only `page.html` and `page-view.html` appear in `.gitignore`); whether the scan job can build in its 10-minute limit (`scan.yml:43`); the contents of the cited commit beyond its file list (3 files); any test run. Every test above is a proposal.

## Guarded / ask

Guarded: yes. CODEOWNERS on origin/main ece39f7b9 lists `/.github/` (`:4`), `/dev/tools/ci_scan.py` (`:6`) and `/tests/test_ci_scan.py` (`:8`). The row changes `ci_scan.py` and `scan.yml`: both guarded. The new test file `tests/test_ci_scan_built_pages_565.py` is not listed; guarded `tests/test_ci_scan.py` is left alone unless the owner wants the cases there (the case-9 pin only reads it). Two named reads owed: the owner reads the guarded diff (Code Owner review); a second person who is not the author reads the tests against AP1 to AP3 before the merge. Mutation: AP2 is the hostile round; the FDE runs one sweep on the changed lines of `ci_scan.py` in a scratch worktree and states the result in the PR.

## Open questions

1. How do the built pages reach the scan: a build step added to `scan.yml` plus a new option of `ci_scan.py` reading the 2 built files outside git, or the scan moved into `tests.yml` after its build? owner: owner; ruling: open, goes to the owner (the Head 28-11 05:51: the owner question tab, through the AI lead). Recommended: the scan runs in `scan.yml` after a build step, with a new option of `ci_scan.py` that reads the 2 built files outside git (the scan stays the one place; guarded file, two critical reads).
2. Is the built-page scan a required check that blocks a pull request, like the scan today? owner: owner; ruling: open, goes to the owner (the Head 28-11 05:51: the owner question tab, through the AI lead). Recommended: yes, required and blocking, like the scan today, once it has run clean for a week; advisory until then.
3. Epic/child: none named on the ticket; not an epic, no children (NOT CHECKED on the board). owner: the Head; ruling: Head 06:27 28-11: single row, no children, board NOT CHECKED.

## Definition of done

DoD-1 | AP1: the scan reads both built pages | `python3 dev/run_tests.py tests/test_ci_scan_built_pages_565.py::test_the_scan_reads_both_built_pages` passes (NEW)
DoD-2 | AP2: secret or listed word in a built page refused and not printed | tests/test_ci_scan_built_pages_565.py::test_a_secret_in_page_html_is_refused, tests/test_ci_scan_built_pages_565.py::test_a_secret_in_page_view_html_is_refused, tests/test_ci_scan_built_pages_565.py::test_a_secret_in_a_built_page_is_not_printed and tests/test_ci_scan_built_pages_565.py::test_a_listed_word_in_a_built_page_is_refused_and_not_printed (NEW)
DoD-3 | AP3: clean pages pass, missing or unreadable is not a pass | tests/test_ci_scan_built_pages_565.py::test_clean_built_pages_pass and tests/test_ci_scan_built_pages_565.py::test_a_missing_built_page_is_not_a_pass and tests/test_ci_scan_built_pages_565.py::test_an_unreadable_built_page_is_not_a_pass (NEW)
DoD-4 | AP4: existing scan tests stay green, including `tests/test_ci_scan.py:990-1000` and `:1050-1056` (whether the file is edited: NOT CHECKED; the PR states the `git diff origin/main -- tests/test_ci_scan.py` result) | tests/test_ci_scan.py::test_a_secret_is_refused_and_not_printed, tests/test_ci_scan.py::Workflow::test_safety_rules and tests/test_ci_scan.py::Workflow::test_the_header_says_what_the_scan_does_not_stop
DoD-5 | AP5: the workflow builds before the built-page scan (`grep -n build_page .github/workflows/scan.yml` shows the build line before the scan line, or the move into `tests.yml`, per the ruling) | tests/test_ci_scan_built_pages_565.py::test_the_scan_workflow_builds_before_scanning_built_pages (NEW)

Each new test fails when its change is reverted. Tests and Scan are green on the merged head; the Product Manager writes the done-check naming the merged head.

Signed: Cap (AI lead)

## Original ticket text

The live body as stored (names and release words neutralised), every line prefixed with "> ":

> PR 363 read (9b49e50e): the sources are still scanned, but anything the build adds to the pages is not. Scan the built pages in CI after the build step.
>
> (Stored body before this rewrite was an earlier stage-0 body, signed by the AI lead, with a Five-items-free layout; kept in 565-orig.md. Two stage-0 reader comments of 24-11 approved it by cites only.)
