**Print: review document for the PDF and Word outputs (content, fonts, Word differences). Sub-ticket (b) of the Epic split of row 1323 (parent AP1, AP3, AP4, AP5). A DOCUMENT only: nothing under src/ is edited, the margin is not touched (that is sub (a)), no PDF defects or side-by-side command (that is sub (c)). Backlog, v1.5 queue (Product Manager done-check, 21-11 01:51 Dubai: "Keep open in the v1.5 queue"). Release: not checked (the parent draft says the ledger release was not checked; no label on the ticket).**

Code read on origin/main ee525fb5b53965897562c751f9bf3875b7ca92ae (`git show origin/main:path | grep`, nothing run). Split ruled by the Product Manager (the Product Manager), relayed by the delegate 28-11-2026 00:41 Dubai: "1323 SPLIT YES: Epic + 3 subs: (a) AP2 15 mm margin; (b) AP1/3/4/5 review doc + fonts + Word diffs, doc only; (c) AP6/7 PDF defects + side-by-side command."

## Scope in and out

In: the review document that holds (1) the agreed content list of the PDF and the Word file, (2) the fonts check against the Q2 ruling, (3) the list of Word tile and table differences left as they are, (4) the Word pictures recorded as NOT CHECKABLE HERE.
Rulings (Product Manager, posted by the delegate, comment 7093583204, created 06:41Z = 10:41 Dubai 23-11, verbatim): "Q1: A4 portrait for PDF and Word; ONE margin 15 mm for both (now pdf.py:125 12mm 12mm 16mm; docx_build.py:42 2 cm). Tile and table styling differences stay intentional (Word cannot match them)." and "Q2: PDF Inter body + Montserrat headings (tokens.css); Word Arial (--font-office, tokens.css:10), no change unless the Owner wants embedded fonts." (the quoted "the Owner" has no clock time: time not checked).
Further rulings (Product Manager, relayed by the delegate 28-11 00:43 Dubai): Q1 (review document): the review document is `docs/handoff/review-1323-print-pdf-word.md`, signed by the Product Manager at close. Q2 (margin, sub (a)): ONE margin of 15 mm on all four sides, not 16 mm; recorded here, not built here.
The ticket's own aim, "the Owner 18-11" (time not checked): a near identical print from the dashboard to both PDF and Word.
Out: any change under src/ (the review is a document); the 15 mm margin (sub (a)); the PDF defects and the side-by-side command (sub (c)); Word tile and table styling changes (intentional, Q1); embedded fonts (Q2); real Microsoft Word rendering, brand colours, landscape PDF and Windows (not checked in the 1.3.1 audit; no machine for Word here).
Facts on main ee525fb5: `src/clark/docx_build.py:42` `PAGE_W, PAGE_H, MARGIN = 11906, 16838, 1134` (A4, 2 cm); `docx_build.py:46` `FONT = look.office_font()` (read 28-11; the look's `--font-office`, which is `Arial` at `tokens.css:10`); `src/clark/brand/tokens.css:8` `--font-head: Montserrat, Inter...`, `:10` `--font-office: Arial`. Cites read on main (28-11): `docx_build.py:46`, `tokens.css:8`, `tokens.css:10`. Both outputs are portrait today (`ORIENTATIONS` at pdf.py:38 allows landscape). Differences named in the 1.3.1 audit (from the ticket body): content list, structure, fonts, tile styling, table columns, margins and orientation, footer wording, a blank milestone timeline and doubled page number in the PDF on the test data (the last two are sub (c)). Related row 1322 (Word milestone plan font): closed, label v1.3.13 (dume body 1322, 28-11). Row 1391 is only the Epic pattern. The audit file print-pdf-word-1.3.1.md is not on this box (`find / -name 'print-pdf-word-1.3.1*'` found nothing; the ruling says the delegate or lead-C attach it): not checked.
Mutation sweep: not applicable (no logic change; the tests only read the document and tokens.css).

## Numbered points

| # | From parent | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|---|
| AP1 | AP1 | The agreed content list of the PDF and the Word file is written down, section by section, from the dashboard. | 1 review document, 1 row per dashboard section | no layout (print) | no layout | ticket body "agree the content list"; audit (not on this box) | NEW (to write): the review document `docs/handoff/review-1323-print-pdf-word.md` (Product Manager ruling 28-11 00:43 Dubai); tests/test_print_review_1323.py::test_the_review_lists_every_section_in_both_outputs |
| AP2 | AP3 | One font pair per output as ruled is checked and written down: PDF Inter body and Montserrat headings, Word Arial. | PDF: --font-head Montserrat, --font-label Inter; Word: `FONT = look.office_font()` = `--font-office: Arial`; 2 lines in the document | no layout | no layout | Q2 ruling; `tokens.css:8,10`; `docx_build.py:46` | NEW: tests/test_print_review_1323.py::test_the_fonts_are_the_ruled_ones |
| AP3 | AP4 | Word tables and tiles: the differences from the PDF are listed in the review document and left as they are. | 0 code changes; 1 list | no layout | no layout | Q1 ruling ("stay intentional") | NEW: tests/test_print_review_1323.py::test_the_review_lists_the_differences_and_the_not_checked_items |
| AP4 | AP5 | Word pictures (milestone plan, Gantt, health bar) come from the page's drawing code. | review only; the font part is row 1322 (closed, v1.3.13) | no layout | no layout | ticket body; row 1322 | NOT CHECKABLE HERE (real Microsoft Word); recorded in the review document |

## Words

No new words: the review document is not user-facing and no user text changes. No footer string is touched here (the footers are sub (c)'s concern and existing code text on main: pdf.py:307-313, docx_build.py:928).

## Source of truth

- The live row body (18-11) and comments 7051477755 (21-11 01:51 Dubai), 7084223608 (22-11 23:14 Dubai, REVIEW CHANGES L1-L10), 7093583204 (23-11 10:41 Dubai).
- Code on origin/main ee525fb5: `src/clark/docx_build.py:42`, `src/clark/docx_build.py:46`, `src/clark/brand/tokens.css:8` and `:10`.
- Not checked: the 1.3.1 audit; real Word; any run; the ledger release of this row.

## Guarded / ask

Guarded: `docs/handoff` is not guarded (`git show origin/main:.github/CODEOWNERS` read 28-11: no line names docs/ or docs/handoff; the review document does not exist on main yet). Guarded: no src file is touched (the sub is a document). `.github/CODEOWNERS` was grepped for "pdf|docx|tokens|tests/" (parent draft) and pdf.py, docx_build.py and tokens.css do not appear. Reads owed: none for this sub.

## Open questions

2. Where is the audit file print-pdf-word-1.3.1.md? owner: builder-lead; ruling: fact check 28-11 on origin/main ee525fb5b53965897562c751f9bf3875b7ca92ae: `git ls-tree -r origin/main --name-only | grep -i print-pdf-word` returned nothing (exit 1), so print-pdf-word-1.3.1.md is not on main. Also not on this box (`find / -name 'print-pdf-word-1.3.1*'` found nothing, earlier). The content list and the differences cannot be checked against the audit until it is attached; not checked.

## Definition of done

DoD-1 | AP1: the review document lists every dashboard section for both outputs | tests/test_print_review_1323.py::test_the_review_lists_every_section_in_both_outputs (NEW, asserts 1 row per dashboard section, N = the section count the author quotes in the document)
DoD-2 | AP2: the fonts are the ruled ones | tests/test_print_review_1323.py::test_the_fonts_are_the_ruled_ones (NEW, 2 asserts: tokens.css has --font-head Montserrat and --font-office Arial)
DoD-3 | AP3: the Word differences and the not-checked items are listed | tests/test_print_review_1323.py::test_the_review_lists_the_differences_and_the_not_checked_items (NEW, 2 headings asserted)
DoD-4 | AP4: the Word pictures in real Microsoft Word | NOT CHECKABLE HERE (real Word); recorded in the review document under "Not checked"

The one test file is the only code in this sub: no file under src/ changes.

Tests passed and Scan are green on the merged head; the Product Manager writes APPROVE-DONECHECK naming the merged head.

Release: not checked (same as the parent: no label, ledger release not checked)
Signed: builder-lead (AI lead)


## Original ticket text

The parent row 1323 live body, every line below prefixed with "> " (verbatim):

> **REVIEW REQUIRED**
>
> Raised by the Owner 18-11-2026: 'create a ticket in 1.5 to review the print outputs from clark - mark it as REVIEW REQUIRED'. Aim stated by the Owner the same day: a near identical print from the dashboard to both PDF and Word.
>
> Start from the print audit of v1.3.1 (the coordinator, 18-11; comms/audits/print-pdf-word-1.3.1.md on the Owner's Mac): PDF is headless Chrome printing the published page (A4, 12 mm margins, Montserrat/Inter); Word is built from the data model (A4 portrait, 20 mm margins, Arial) with the milestone plan, Gantt and health bar as pixel-font pictures. Differences found: content list, structure, fonts, tile styling, table columns, margins and orientation, footer wording, a blank milestone timeline and doubled page number in the PDF on the test data.
>
> Review scope (proposal): agree the content list; page set-up and footers; one font pair; Word tables and tiles; Word pictures from the page's drawing code; PDF defects; a repeatable side-by-side check including Gantt, Work items and Report headline sections. Related: #1322 (Word milestone plan font, v1.3 p3).
>
> Not checked in the audit: real Microsoft Word rendering, Gantt and Work items sections, brand colours, landscape PDF, Windows. No label 'review required' exists, so it is marked in the title and here.
