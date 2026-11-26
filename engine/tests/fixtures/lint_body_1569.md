**Tech Debt, P0, for the delivered-but-PARTIAL row 1261 (the parent row stays delivered).** The ledger shows an FDE as owner. Classic only (Cards frozen). Code read on origin/main 1015effdc9 (`git -C ... show|grep|log`, nothing run).

## What is missing

Row 1261 AP5 asked for the half-width Report headline card to be pinned by a test. On origin/main 1015effdc9 the test exists: `tests/test_tpl_reportheadline.py:253`, `test_the_half_card_is_half_of_the_full_width_at_1400_and_equals_full_at_900`, added by commit d8a69dd0b "Row 1569: pin the Report headline half card at 1400 and 900 (test only) (#2289)", 23-11 23:55 (+0400), one file, 23 lines added. So the build of this ticket is on main; what is left is the check that it meets the points below and the ledger step.

## Scope in and out

IN: the test that pins the half card at 1400 and 900 (already on main, `:253-274`). OUT: any production change (the half width is half of the page grid as built; the ticket's 493 px was the prototype's measure, Product Manager ruling WO-M16595 as quoted in the original text); Cards; dark and Mist looks.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | At 1400 the Report headline half card is half of the page grid and the full card is full: a test asserts the half card width and the ratio. | half 604 px (+/- 1) and full 1232 px (+/- 1); half < 0.55 * full | 1400 (900 is AP2) | Classic, light | tests/test_tpl_reportheadline.py:253-274 (asserts at :271-273); half set by `beside: 1` at :264-265 | tests/test_tpl_reportheadline.py::EditInThePage::test_the_half_card_is_half_of_the_full_width_at_1400_and_equals_full_at_900 (exists) |
| AP2 | At 900 the half card equals the full card: a test asserts it. | half equals full within 1 px at 900; 853 px is the as-built value from the ticket text and is not asserted as a number by the test (assert at :274 compares half to full only) | 900 (1400 is AP1) | Classic, light | tests/test_tpl_reportheadline.py:274; ticket text (853 px) | tests/test_tpl_reportheadline.py::EditInThePage::test_the_half_card_is_half_of_the_full_width_at_1400_and_equals_full_at_900 (exists) |

NOTE: the test class name is not copied here (the file has more than one class and the `class` line was not read); the test method name is exact.

## Words

None. No new strings; this is a test-only row.

## Source of truth

- The ticket text below (original) and row 1261 AP5: "Half width: 493 px at 1400; at 900 half equals full" and the ruling that production half is half of the page grid (604 of 1232 as built).
- Code on origin/main 1015effdc9: `tests/test_tpl_reportheadline.py:253-274`; `git log -S` finds the test first in d8a69dd0b (#2289); the ledger log of row 1569 shows a merge by the Head's helper (merge2289-b).
- The 853 px is kept as a recorded as-built value in AP2 (no question: the original text asks the test to assert the equality, which it does).
- Not checked: that the test passes in CI on the merged head (no run read); the ledger's Tests passed and Scan state; any approval of the done-check.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main 1015effdc9 (17 lines read in full) lists `/.github/`, the scan and publishing tools, update and signing files and a few tests; `tests/test_tpl_reportheadline.py` is not listed. No `.github` change is needed. Mutation sweep: not run (UI).

## Open questions

None.

## Definition of done

DoD-1 | AP1: the half card is 604 px (+/- 1), the full card 1232 px (+/- 1) and half < 0.55 * full at 1400 | tests/test_tpl_reportheadline.py::test_the_half_card_is_half_of_the_full_width_at_1400_and_equals_full_at_900
DoD-2 | AP2: at 900 the half card equals the full card within 1 px | tests/test_tpl_reportheadline.py::test_the_half_card_is_half_of_the_full_width_at_1400_and_equals_full_at_900

Signed: Wanda (AI lead)

## Original ticket text

(Quoted with a leading "> " on each line so the lint does not read its headings and AP lines as this ticket's own; the text is otherwise byte for byte the live body.)

> **Source:** Romanoff done-check of row 1261 (23-11, PARTIAL); Alan 23-11 ~23:24 via Wanda WO-M16642: the missing piece is a Tech Debt ticket and the parent row stays delivered. File: ~/wo/state/donechecks-23-11/1261.md. Filed by Jarvis.
>
> ## What is missing
> Row 1261 AP5 has no test that pins the half-width card. The ticket's 493 px was the prototype's measure (Romanoff PM ruling WO-M16595); production half is half of the page grid.
>
> ## Acceptance points
> AP1: at 1400 the Report headline half card is 604 px and the full card 1232 px as built; a test asserts half < 0.55 * full and the 604.
> AP2: at 900 the half card equals the full card (853 px); a test asserts it.
>
> ## Definition of done
> Each acceptance point above is built and has a named test that fails when the change is reverted; Tests passed and Scan are green on the merged head; Romanoff writes APPROVE-DONECHECK naming the merged head. Not checked until the build: anything not named here.
>
>
> <!-- dume:td-partial-1261 -->
