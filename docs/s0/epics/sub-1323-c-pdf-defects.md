**Print: PDF defects check and a repeatable PDF and Word side-by-side check. Sub-ticket (c) of the Epic split of row 1323 (review the print outputs from clark, PDF and Word, against the dashboard; REVIEW REQUIRED, v1.5 queue). Holds parent AP6 and AP7. Checks and one command; no change to how a page prints.**

Code read on origin/main ee525fb5b53965897562c751f9bf3875b7ca92ae (`git show origin/main:path | grep`, nothing run).

## Scope in and out

In: the two defects the 1.3.1 audit named in the PDF on the test data (a blank milestone timeline; a doubled page number), and one repeatable command that builds the PDF and the Word file from the test data and lists the Gantt, Work items and Report headline sections for each.
Ruling (the Product Manager, Product Manager, via the delegate 28-11-2026 00:41 Dubai): 1323 SPLIT YES into an Epic and 3 subs: (a) AP2 15 mm margin; (b) AP1, AP3, AP4, AP5 review document, fonts, Word differences, doc only; (c) AP6 and AP7 PDF defects and the side-by-side command. This is sub (c).
Parent facts kept: the ticket's aim, "the Owner 18-11" (time not checked): a near identical print from the dashboard to both PDF and Word. The 1.3.1 audit named "a blank milestone timeline and doubled page number in the PDF on the test data". Tests on main that look at them: `tests/test_pdf_print.py:389` test_the_printed_milestones_timeline_shows_its_marks_and_labels, `:483` test_hunt2_the_pdf_clark_makes_has_one_foot_and_no_controls (names only; whether they close the defects was not checked). `src/clark/pdf.py:307-313` footer: left text and a page-number-of-total span; `src/clark/docx_build.py:928` `footer_xml`, one footer. Both outputs are portrait today (`ORIENTATIONS` at pdf.py:38 allows landscape).
Out: the 15 mm margin (sub a); the review document, fonts and Word differences (sub b); Word tile and table styling (intentional, Q1, comment 7093583204, created 06:41Z = 10:41 Dubai 23-11); embedded fonts (Q2); real Microsoft Word rendering, brand colours, landscape PDF and Windows (not checked in the 1.3.1 audit; no machine for Word here). Related row 1322 (Word milestone plan font): closed, label v1.3.13 (dume body 1322, 28-11).
The audit file print-pdf-word-1.3.1.md is not on this box (`find / -name 'print-pdf-word-1.3.1*'` found nothing; the ruling says the delegate or lead-C attach it): not checked.
Cites read on origin/main ee525fb5 (28-11): checked: `pdf.py:306-313` `footer_template` (left text and "Page X of Y" spans, padding `0 12mm` at :311; the footer padding belongs to the margin work of sub a, this sub does not set it), `docx_build.py:927` `footer_xml`, `tests/test_pdf_print.py:389` and `:483` (the two test names exist; their opening comments name row 767, a printed timeline box left empty, and hunt 2, the page's own foot beside the template foot; the bodies were not read to the end, so whether they close the two defects on the test data is not checked).
Mutation sweep: not run; the command in AP2 is a reporting script, not validation logic.

## Numbered points

| # | From parent | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|---|
| AP1 | AP6 | PDF defects: the milestone timeline is not blank and the page number is not doubled, on the test data. | 1 foot per page; timeline marks and labels drawn | no layout | no layout | audit (not on this box); `tests/test_pdf_print.py:389`, `:483` | tests/test_pdf_print.py::test_the_printed_milestones_timeline_shows_its_marks_and_labels (existing, not run) and tests/test_pdf_print.py::test_hunt2_the_pdf_clark_makes_has_one_foot_and_no_controls (existing, not run) |
| AP2 | AP7 | A repeatable side-by-side check of PDF and Word, including the Gantt, Work items and Report headline sections. | 1 command that builds both from the test data and lists the 3 sections for each (6 rows) | no layout | no layout | ticket body ("a repeatable side-by-side check including Gantt, Work items and Report headline sections") | NEW: the command and its exact output are set in the build; NEW: tests/test_print_side_by_side_1323.py::test_the_side_by_side_command_lists_the_three_sections_for_both_outputs (3 sections x 2 outputs = 6 rows) |

## Words

No new words: the two footers are existing code text on main (pdf.py:307-313, docx_build.py:928); the command's output is a developer listing, not user-facing. No footer string is in NEW-WORDS (tower copy grepped): NEEDS DELEGATE to confirm they need no entry.

## Source of truth

- The live row body of 1323 (18-11) and comments 7051477755 (21-11 01:51 Dubai), 7084223608 (22-11 23:14 Dubai, REVIEW CHANGES L1-L10), 7093583204 (23-11 10:41 Dubai); the PM split ruling, the delegate 28-11 00:41 Dubai.
- Code on origin/main ee525fb5: `src/clark/pdf.py:307`, `src/clark/docx_build.py:928`, `tests/test_pdf_print.py:389` and `:483`.
- Not checked: the 1.3.1 audit; real Word; whether the two existing tests close the two defects; any test run; the ledger release of this row.

## Guarded / ask

Guarded: not checked for pdf.py, docx_build.py and the tests (`.github/CODEOWNERS` was grepped for "pdf|docx|tokens|tests/": only tests/test_ci_scan.py, test_workflow.py, test_no_real_names.py, test_publish_public*.py and test_update_signature.py matched; pdf.py and docx_build.py do not appear). So no guarded file is touched. Reads owed: one.

## Open questions

1. Where does the side-by-side command live (a script under tools/ or a test helper), and who signs its output? owner: the delegate; ruling: a script under dev/tools/ with its own test (the delegate, 28-11-2026 00:44 Dubai). Proposed name: dev/tools/print_side_by_side.py with tests/test_print_side_by_side_1323.py (dev/tools/ exists on origin/main ee525fb5: `git ls-tree -r origin/main --name-only | grep '^dev/tools/'` lists argos_shots.py, ask_claude_smoke.py, build_app.sh). Who signs its output: not ruled, it is a developer listing.
2. Where is the audit file print-pdf-word-1.3.1.md? owner: builder-lead; ruling: not on main. Ran `git ls-tree -r origin/main --name-only | grep -i print-pdf-word` on origin/main ee525fb5 (after fetch): no match, exit 1. No path or line to cite; the audit text stays not checked.
3. If the two existing tests do not close the two defects on the test data, does a fix belong in this sub? owner: builder-lead; ruling: fact found on origin/main ee525fb5. tests/test_pdf_print.py:389 reads the printed page (Chrome print media, widths 1400 and 900 and 703) and asserts marks > 0 and every mark and label inside the box: it covers the blank timeline on screen print media, not the PDF file itself. tests/test_pdf_print.py:483 builds the PDF with publish_pdf.make and asserts "Publication 3 . 28-10-2026" is in the text and "Publication 1 " is not: it covers the doubled foot in the PDF text. Neither test was run. No test reads the timeline inside the made PDF file; per the delegate, if the tests do not close the PDF defects, a test is added in this sub (owner builder-lead): AP1 gets one new test on the PDF made from the test data. A code fix is only needed if that new test fails.

## Definition of done

DoD-1 | AP1: the 2 PDF defects are closed | tests/test_pdf_print.py::test_the_printed_milestones_timeline_shows_its_marks_and_labels and tests/test_pdf_print.py::test_hunt2_the_pdf_clark_makes_has_one_foot_and_no_controls (existing, 2 tests pass)
DoD-2 | AP2: the side-by-side command lists the 3 sections for both outputs | tests/test_print_side_by_side_1323.py::test_the_side_by_side_command_lists_the_three_sections_for_both_outputs (NEW, 6 rows asserted)

Tests passed and Scan are green on the merged head; the Product Manager writes APPROVE-DONECHECK naming the merged head.

Release: not checked
Signed: builder-lead (AI lead)

## Original ticket text

Sub of the Epic split of row 1323. The parent's lines for these points (verbatim, prefixed with "> "):

> Review scope (proposal): agree the content list; page set-up and footers; one font pair; Word tables and tiles; Word pictures from the page's drawing code; PDF defects; a repeatable side-by-side check including Gantt, Work items and Report headline sections. Related: #1322 (Word milestone plan font, v1.3 p3).
>
> Not checked in the audit: real Microsoft Word rendering, Gantt and Work items sections, brand colours, landscape PDF, Windows.
