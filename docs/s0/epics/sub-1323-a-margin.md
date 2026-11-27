**Print: one 15 mm margin in the PDF and the Word output. Sub-ticket (a) of the Epic split from row 1323 ("review the print outputs from clark (PDF and Word) against the dashboard"); one small build, in `src/clark/pdf.py` and `src/clark/docx_build.py`. Parent point: AP2.**

Release: not checked (the parent's ledger release was not checked; parent is a backlog row in the v1.5 queue, Product Manager done-check 21-11 01:51 Dubai: "Keep open in the v1.5 queue").

Code read on origin/main ee525fb5b53965897562c751f9bf3875b7ca92ae (`git show origin/main:path | grep`, nothing run).

## Scope in and out

In: the Q1 margin ruling only: A4 portrait for PDF and Word, ONE margin of 15 mm on all four sides in both outputs.
Ruling (Product Manager, posted by the delegate, comment 7093583204, created 06:41Z = 10:41 Dubai 23-11, verbatim): "Q1: A4 portrait for PDF and Word; ONE margin 15 mm for both (now pdf.py:125 12mm 12mm 16mm; docx_build.py:42 2 cm). Tile and table styling differences stay intentional (Word cannot match them)." PM split ruling (the Product Manager via the delegate, 28-11 00:41 Dubai): row 1323 SPLIT YES into an Epic and 3 subs; this sub (a) holds AP2 of the parent.
Further ruling (Product Manager, relayed by the delegate 28-11 00:43 Dubai), margin: ONE margin of 15 mm on all four sides, not 16 mm (the bottom is 15 mm too). This closes the old open question on the bottom margin; it is recorded here and not asked again.
Out: the review document, fonts and Word differences (sub b); the PDF defects and the side-by-side command (sub c); Word tile and table styling (intentional, Q1); real Microsoft Word rendering, brand colours, landscape PDF and Windows (not checked in the 1.3.1 audit; no machine for Word here).
Facts on main ee525fb5: `src/clark/pdf.py:125` returns `@page{size:A4 %s;margin:12mm 12mm 16mm}`; `pdf.py:316-322` `print_params` is what the headless PDF uses (`"preferCSSPageSize": False`, so its margins win over the `@page` rule): paper 8.27 x 11.69 in, margins 0.47 in (left, right, top) and 0.63 in (bottom); `src/clark/page/shell.css:2429` is a third margin source, the browser-print rule `@page { size: A4; margin: 14mm 12mm 18mm; @bottom-right {...} }`, listed here and not changed by AP1; the footer template (`pdf.py:311`) has padding `0 12mm`, which AP1 lists and does not set (the fit at 15 mm margins is worked by arithmetic in Open questions, nothing run); `src/clark/docx_build.py:42` `PAGE_W, PAGE_H, MARGIN = 11906, 16838, 1134` (A4, 2 cm); `docx_build.py:990-992` writes `pgSz` and `pgMar` from MARGIN on all four sides, one footer (`footer_xml`, line 928); `pdf.py:307-313` footer: left text and a page-number-of-total span. Both outputs are portrait today (`ORIENTATIONS` at pdf.py:38 allows landscape). `tests/test_docx_build.py:814` asserts only TEXT_W <= PAGE_W - 2 * MARGIN (no 2 cm or 15 mm value); `tests/test_pdf_print.py:153` test_the_page_is_a4_with_a_page_number_in_the_foot (body not read).
Mutation sweep: for the margin change in pdf.py and docx_build.py (non-UI logic) the rule applies.

## Numbered points

| # | From parent | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|---|
| AP1 | AP2 | One page set-up: A4 portrait, ONE margin of 15 mm on all four sides in both outputs. | PDF `@page` margin 15mm; print_params margins 15 mm = 0.59 in; Word MARGIN 850 twips (15 mm = 850.4, rounded to 850) | no layout (print) | no layout | Q1 ruling comment 7093583204; `pdf.py:125`, `pdf.py:316-322`; `docx_build.py:42`; `shell.css:2429` is listed, not changed | NEW: tests/test_print_review_1323.py::test_pdf_and_word_use_one_15_mm_margin (asserts the 3 values above: `@page` margin, print_params, docx MARGIN) |

## Words

No new words: the two footers are existing code text on main (pdf.py:307-313, docx_build.py:928) and this sub changes no footer text. No footer string is in NEW-WORDS (tower copy grepped by the parent draft): NEEDS DELEGATE to confirm they need no entry.

## Source of truth

- The live row body (18-11) and comments 7051477755 (21-11 01:51 Dubai), 7084223608 (22-11 23:14 Dubai, REVIEW CHANGES L1-L10), 7093583204 (23-11 10:41 Dubai); the PM split ruling, the Product Manager via the delegate 28-11 00:41 Dubai.
- Code on origin/main ee525fb5: `src/clark/pdf.py:125`, `src/clark/pdf.py:316`, `src/clark/docx_build.py:42`, `src/clark/docx_build.py:990`.
- Not checked: the 1.3.1 audit (the file print-pdf-word-1.3.1.md is not on this box; `find / -name 'print-pdf-word-1.3.1*'` found nothing); real Word; the PDF foot rendered at the 15 mm bottom margin (arithmetic only, see Open questions); any test run; the ledger release of this row.

## Guarded / ask

Guarded: not checked for pdf.py, docx_build.py and the tests (`.github/CODEOWNERS` was grepped for "pdf|docx|tokens|tests/": only tests/test_ci_scan.py, test_workflow.py, test_no_real_names.py, test_publish_public*.py and test_update_signature.py matched; pdf.py and docx_build.py do not appear). So no guarded file is touched. Reads owed: one.

## Open questions

No open question for this sub: the old one (may the bottom be 16 mm) was ruled 28-11 00:43 Dubai, 15 mm on all four sides; owner: none; ruling: closed.

Q: does the footer fit at 15 mm margins on all four sides? owner: Product Manager; ruling: 15 mm on all four sides (Product Manager, relayed by the delegate 28-11 00:43 Dubai); the footer fits by arithmetic, read on origin/main ee525fb5 (nothing run): A4 height 297 mm; body height 297 - 15 - 15 = 267 mm; the footer is one line in `pdf.py:311` `font:8px Arial` = 8 x 25.4 / 96 = 2.1 mm tall (about 2.6 mm at normal line height), which sits inside the 15 mm bottom margin with about 12 mm to spare; width: A4 210 mm, footer padding `0 12mm` (`pdf.py:311`) leaves 210 - 24 = 186 mm for the left text and the page number, inside the page; the body text width is 210 - 15 - 15 = 180 mm, so the footer is 3 mm wider each side than the body (12 mm padding against 15 mm margin); the page set-up in AP1 does not set the footer padding, so the footer edge and body edge differ by 3 mm: a fit, not an alignment (rendering not checked).

## Definition of done

DoD-1 | AP1: PDF and Word use one 15 mm margin | tests/test_print_review_1323.py::test_pdf_and_word_use_one_15_mm_margin (NEW, 3 values asserted: pdf.py `@page` margin 15mm, print_params 0.59 in, docx_build.py::MARGIN == 850)

Tests passed and Scan are green on the merged head; the Product Manager writes APPROVE-DONECHECK naming the merged head.

Signed: builder-lead (AI lead)

## Original ticket text

Parent row 1323 (Epic parent, see the Epic body), live body, every line below prefixed with "> " (verbatim):

> **REVIEW REQUIRED**
>
> Raised by the Owner 18-11-2026: 'create a ticket in 1.5 to review the print outputs from clark - mark it as REVIEW REQUIRED'. Aim stated by the Owner the same day: a near identical print from the dashboard to both PDF and Word.
>
> Start from the print audit of v1.3.1 (the coordinator, 18-11; comms/audits/print-pdf-word-1.3.1.md on the Owner's Mac): PDF is headless Chrome printing the published page (A4, 12 mm margins, Montserrat/Inter); Word is built from the data model (A4 portrait, 20 mm margins, Arial) with the milestone plan, Gantt and health bar as pixel-font pictures. Differences found: content list, structure, fonts, tile styling, table columns, margins and orientation, footer wording, a blank milestone timeline and doubled page number in the PDF on the test data.
>
> Review scope (proposal): agree the content list; page set-up and footers; one font pair; Word tables and tiles; Word pictures from the page's drawing code; PDF defects; a repeatable side-by-side check including Gantt, Work items and Report headline sections. Related: #1322 (Word milestone plan font, v1.3 p3).
