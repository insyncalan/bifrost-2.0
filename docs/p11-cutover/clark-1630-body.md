**Design row 1630 (P3, Classic only, Cards frozen): highlighted ask clark row in the quick bar search. Widths 1400 and 900.**

Code read on origin/main d63dc24307 (`git -C ... show|grep`, nothing run).

## Original ticket text (owner-given, kept)

DESIGN FIRST (P3). Alan 25-11 ~18:2x: "in Search bar... when I search for something I want the ask clark finding to show up in different style, highlighted give it's special status. Let's put into 1.3 P3 and I need to design it with mockup before it's implemented - it can wait until we're building it."

Screen: search for "customer" lists Project, Action, Risk, Dependency, Use case, Milestone, then "ASK CLARK  Ask customer in ask clark  Cmd+Enter" as an ordinary row. Wanted: the ask clark finding in a different, highlighted style with a special status.

NO BUILD until Alan's mockup is attached to this ticket (mockups go in clark-plan design/mockups-wip/<ticket#>-<name>/ until accepted).

Related: #1292 (ask clark redesign). HOLD until Alan lifts the stop of 25-11 14:34.

## Acceptance points

| AP | what | value | widths | themes | source | test |
|---|---|---|---|---|---|---|
| AP1 | Alan's mockup of the search row is attached to this ticket and accepted by Alan before any build | mockup folder mockups/1630-search-ask-row, accepted | 1400 and 900 | light and dark | Alan 25-11 ~18:2x quote above | BY EYE mockups/1630-search-ask-row |
| AP2 | the ask clark row in the quick bar results is drawn in its own highlighted style, different from the ordinary result rows, the same style whether the row is first or last (Product Manager ruling 28-11 00:07, Q4) (colours, border and label style exactly as in Alan's accepted mockup: values to be copied from the mockup into this row when it is attached) | the accepted mockup's values, none invented here | 1400 and 900 | light and dark | src/clark/page/src/edit/Palette.jsx:94, src/clark/page/src/edit/edit.css:421 (Cards), src/clark/themes/prototype-2.0/rules-2.css:546 (Row 1314 block: the new Classic highlight goes before it), src/clark/themes/prototype-2.0/rules.css:453 (Classic .pal-row) | NEW tests/test_palette_ask_row_style_1630.py::test_ask_row_has_its_own_style_at_1400_and_900 |
| AP3 | the ask row keeps its text Ask “customer” in ask clark (curly quotes), its place in the list (first for a question, else last) and its Enter and Cmd+Enter / Ctrl+Enter behaviour | text Ask “customer” in ask clark unchanged, order unchanged, 60 character cut unchanged | 1400 and 900 | light and dark | src/clark/page/src/edit/palette.js:96 (label `Ask “${shown}” in ${PANEL_TITLE}`), src/clark/page/src/edit/palette.js:117 | NEW tests/test_palette_ask_row_style_1630.py::test_ask_row_text_order_and_keys_unchanged |
| AP4 | Cards theme is unchanged: the ask row there keeps the ordinary row style, the highlight is Classic only (Product Manager ruling 28-11 00:07, Q3) | Cards: the ordinary "pal-row" style, no change, pinned by a test | 1400 and 900 | Cards | src/clark/page/src/edit/edit.css:421, src/clark/themes/prototype-2.0/rules.css:453 | NEW tests/test_palette_ask_row_style_1630.py::test_ask_row_cards_theme_unchanged |
| AP5 | the dark theme is derived from the accepted mockup (Product Manager ruling 28-11 00:07, Q5) and the ask row text meets contrast 4.5:1 against its background | contrast ratio at least 4.5:1, light and dark | 1400 and 900 | light and dark | src/clark/themes/prototype-2.0/rules-2.css:546 (new rule before Row 1314), src/clark/themes/prototype-2.0/rules.css:453 | NEW tests/test_palette_ask_row_style_1630.py::test_ask_row_contrast_at_least_4_5 (computes the ratio from the CSS text and background colours of the ask row); a test cannot see the two widths, so the widths are BY EYE mockups/1630-search-ask-row |

## Words

No new words. The row text stays as it is today: the ask row text built at palette.js:96, unchanged.

## Scope

src/clark/page/src/edit/Palette.jsx, src/clark/themes/prototype-2.0/rules-2.css (the new Classic highlight: new CSS before Row 1314, line 546; Classic never in shell.css; rules.css is 130625 of 131072 bytes on origin/main, 447 bytes free, and the Classic .pal-row rule is at rules.css:453, so the highlight does not go there), src/clark/page/src/edit/edit.css only if the Cards pin needs it (no change planned), tests/test_palette_ask_row_style_1630.py. The build does not start until Alan's mockup is attached and accepted.

## Source of truth

Alan 25-11 ~18:2x (quote above); code on main: src/clark/page/src/edit/palette.js:92 (askRow), src/clark/page/src/edit/palette.js:117 (its place in search), src/clark/page/src/edit/Palette.jsx:94 (the row element, class pal-row, data-kind), src/clark/page/src/edit/edit.css:421 (.pal-row, the one style every result shares). Mockup: none attached yet; the one path is mockups/1630-search-ask-row (not created yet: no 1630 folder exists under clark-plan/mockups). Classic .pal-row: src/clark/themes/prototype-2.0/rules.css:453 (130625 of 131072 bytes on origin/main d63dc24307); rules-2.css:546 is the Row 1314 comment line.

## Guarded

Guarded: no (Palette.jsx, edit.css, rules-2.css and the new test are not in .github/CODEOWNERS on main d63dc24307; checked by grep for palette, edit.css, rules-2 and rules.css: 0 lines).

## Rulings

Product Manager ruling 28-11 00:07 on the five questions (1630-questions.md; the five questions are quoted here, all five ruled):
Q1 asked: Mockup: Alan's mockup is not attached; which of options A (wash + left edge + icon), B (separate footer block), C (filled pill label) goes into the mockup, or does Alan draw his own?
Q2 asked: Is the ticket still HOLD (Alan's stop of 25-11 14:34), and may the body be stamped and moved 0 to 1 while the hold stands?
Q3 asked: Cards: should the highlight apply in Cards too, or Classic only (ticket 1363)?
Q4 asked: Is the highlight also wanted when the ask row is first and last, or the same style in both places?
Q5 asked: Dark theme: accept a derived dark version of the mockup, or a separate dark mockup?
Rulings:
Q1 Mockup: Alan picks or draws the mockup; the FDE may sketch options A, B, C in mockups-wip; the Product Manager chooses none.
Q2 Stamp and move 0 to 1 (planning): yes. The HOLD line stays: no build until Alan lifts the 25-11 stop.
Q3 Cards: Classic only, Cards unchanged, add a pin test (Cards has no change); see AP4 and DoD4.
Q4 Same style when the ask row is first or last; see AP2.
Q5 A derived dark theme is OK; contrast 4.5:1 at 1400 and 900; see AP5 and DoD5.

## Open questions

none

## Definition of done

DoD1 | Alan's mockup is attached to the ticket and accepted | BY EYE mockups/1630-search-ask-row (accepted copy)
DoD2 | the ask row has its own style at 1400 and 900, light and dark, matching the mockup | tests/test_palette_ask_row_style_1630.py::test_ask_row_has_its_own_style_at_1400_and_900 NEW to write
DoD3 | the ask row text, order and keys are unchanged | tests/test_palette_ask_row_style_1630.py::test_ask_row_text_order_and_keys_unchanged NEW to write
DoD4 | Cards theme ask row is unchanged (pin test) | tests/test_palette_ask_row_style_1630.py::test_ask_row_cards_theme_unchanged NEW to write
DoD5 | the ask row text has contrast of at least 4.5:1 at 1400 and 900, light and dark | tests/test_palette_ask_row_style_1630.py::test_ask_row_contrast_at_least_4_5 NEW to write (computes the ratio from CSS colours; the two widths are checked BY EYE mockups/1630-search-ask-row)

## Review
(no stamp yet: Product Manager signs now that the questions are answered)

Signed: Cap (Cap)

## Design note (for Alan, not part of the lint sections)

WHAT: in the quick bar (Ctrl/Cmd+K), the "Ask ... in ask clark" row is built by askRow() and rendered like every other result. Wanted: it looks special.
WHERE: row object palette.js:92-96 (id "ask-row", kind "ask clark", first/last placement at :117-118); markup Palette.jsx:94-96 (li.pal-row with data-kind, span.pal-kind); style edit.css:421-428 (.pal-row, .pal-kind, .pal-label, one style for all).
OPTIONS (all CSS-only, hook is the existing li id pal-ask-row or data-kind="ask clark"): (A) tinted wash plus brand-coloured left edge and a spark icon, reusing the ask panel's "wash" look (edit.css:261); (B) a separated footer block under a divider, so it is not mixed with results; (C) a filled pill label in place of the grey caps kind label.
RECOMMEND: A, because it reuses the ask panel look already in the product (look #214) so the row reads as the doorway to that panel, and needs no markup change beyond a class. Needs Alan's mockup before build; the prototype (system/prototype/palette.js) has no such style.
