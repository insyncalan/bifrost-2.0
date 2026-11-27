**Defect, priority P3 (label: priority:p3). Cards look only: clicking an entry in the right-hand Minimap can mark the next section as active. Classic is not affected (its Contents rail was fixed in row 1326). The ledger shows no owner; the original text says the owner is a lead the Head assigns. Stage 0 form written by the AI lead from the live body and the repo at origin/main 8e5b753d2; re-read at origin/main d7648cf07 in the stage-0 review 27-11 (code cites unchanged except Dashboard.jsx, now :121 and :134).**

## Scope in and out

In: the Cards Minimap (`src/clark/page/src/components/Minimap.jsx`) marks the clicked entry active, as the Classic Contents rail does. The body: "behaviour only, no look change"; the original text says Cards is frozen (quoted below).
Out: Classic; any look; the 30 percent rule when the reader scrolls by hand.
Facts on origin/main 8e5b753d2: `src/clark/page/src/logic/minimap.js:38-46` `activeEntry` uses the line `scrollTop + sticky + (viewportHeight - sticky) * 0.3` (:43); `:53` `clickLock` is the fix already used by Classic (`src/clark/page/src/components/Contents.jsx:6`, `:22`); `Minimap.jsx:9` imports only `entries, activeEntry, onKey` and `:30` calls `activeEntry` on every scroll, so the Minimap has no click lock. The body's pinned test: `tests/test_rail_click_1326.py:117-118` `CardsMinimap::test_cards_minimap_does_not_lock_the_clicked_entry` asserts that after a click and a scroll to the top the rule alone marks the first entry (no lock); it is the test that pins the defect and must flip. Its module line 2 says the Cards minimap shares the rule `clickLock`, which the code does not do at this sha. `tests/test_picker_minimap.py:351-378` pins `activeEntry` itself (the 30 percent line, a sticky bar, the bottom, a page shorter than the window) and stays. No test carries the words "known defect, kept: Cards frozen" (`git grep -i "known defect"` on tests: no hit).
Parked or superseded? `src/clark/page/src/components/Dashboard.jsx:121` and `:134` (at d7648cf07; :114 and :127 at 8e5b753d2) draw the Minimap only when Classic is off (`classic ? null : <Minimap .../>`), and `src/clark/theme.py` (row 1363) applies only Classic, so nothing in the app draws the Cards page today (the theme.py comment: "nothing in the app asks for it"). Not checked: whether any path still draws Cards.
Mutation sweep: not run (UI); `Minimap.jsx`, `minimap.js` and the tests are not guarded by CODEOWNERS.

## Five items

Size: S
Split: one piece
Risk: visible UI
Test cases:
1. Clicking the first Minimap entry marks the first entry at 1400 | test: tests/test_rail_click_1489.py::test_each_click_marks_its_own_minimap_entry_at_1400
2. Clicking each of entries 1 to n marks that entry (n of n) at 900 | test: tests/test_rail_click_1489.py::test_each_click_marks_its_own_minimap_entry_at_900
3. Clicking the last short section marks it at 1400 | test: tests/test_rail_click_1489.py::test_a_click_on_the_last_short_section_marks_it_at_1400
4. Clicking the last short section marks it at 900 | test: tests/test_rail_click_1489.py::test_a_click_on_the_last_short_section_marks_it_at_900
5. The smooth scroll started by the click does not let the mark go | test: tests/test_rail_click_1489.py::test_the_smooth_scroll_of_the_click_keeps_the_minimap_mark
6. A wheel scroll by the reader lets the 30 percent rule back in | test: tests/test_rail_click_1489.py::test_a_wheel_scroll_lets_the_minimap_rule_back_in
7. A touch move lets the 30 percent rule back in | test: tests/test_rail_click_1489.py::test_a_touch_move_lets_the_minimap_rule_back_in
8. A scrolling key or a press on the scrollbar lets the rule back in | test: tests/test_rail_click_1489.py::test_a_scrolling_key_or_scrollbar_press_lets_the_minimap_rule_back_in
9. The pinned Cards test is changed to assert that a click holds the clicked entry | test: tests/test_rail_click_1326.py::CardsMinimap::test_cards_minimap_does_not_lock_the_clicked_entry
10. activeEntry itself (30 percent line, sticky bar, bottom, short page) is unchanged | test: tests/test_picker_minimap.py::test_the_current_section_while_scrolling_and_with_a_sticky_bar
11. At the very bottom the last section is current | test: tests/test_picker_minimap.py::test_the_last_section_is_current_at_the_very_bottom_even_if_its_top_never_gets_that_high
12. Classic: a click marks its own entry at 1400 (unchanged) | test: tests/test_rail_click_1326.py::test_each_click_marks_its_own_entry_at_1400
13. Classic: a click marks its own entry at 900 (unchanged) | test: tests/test_rail_click_1326.py::test_each_click_marks_its_own_entry_at_900
14. Classic: a wheel scroll lets the rule back in (unchanged) | test: tests/test_rail_click_1326.py::test_a_wheel_scroll_by_the_reader_lets_the_rule_back_in

Checked by the Ready lint and the Sonnet assessment (results recorded outside this section).

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | Clicking Minimap entry k marks entry k active, including the first entry and the last short section; scrolling by hand again marks the section under the 30 percent line. | after a click on each of the entries 1 to n the marked entry is that entry (n of n), and after a wheel, touch, scrolling key or scrollbar press the marked entry is the one under the 30 percent line | 1400 and 900 | light and dark | `Minimap.jsx:9`, `:30`; `minimap.js:38-46`, `:53`; body AP1 | BUILT, to change: tests/test_rail_click_1326.py::CardsMinimap::test_cards_minimap_does_not_lock_the_clicked_entry (read: asserts no lock today); NEW (to write): tests/test_rail_click_1489.py::test_each_click_marks_its_own_minimap_entry_at_1400 and ::test_each_click_marks_its_own_minimap_entry_at_900 |
| AP2 | Classic is unchanged. | 0 changes to `Contents.jsx` and to the Classic Contents tests (`tests/test_rail_click_1326.py` lines 51-99) | 1400 and 900 | light and dark | `Contents.jsx:6`, `:22`; `tests/test_rail_click_1326.py:51-99` | BUILT: tests/test_rail_click_1326.py::test_each_click_marks_its_own_entry_at_1400 and ::test_each_click_marks_its_own_entry_at_900 (names read at :51 and :54; not run) |

## Words

No visible string is added or changed. Words: none.

## Source of truth

- The live body below (the defect found in the row 1326 done-check, 21-11, clock time not checked).
- Code on origin/main 8e5b753d2: `src/clark/page/src/components/Minimap.jsx:30`, `src/clark/page/src/logic/minimap.js:38-46`, `:53`, `tests/test_rail_click_1326.py:117-118` and the other lines named in Scope.
- Tests read, not run. Not checked: by eye at 1400 and 900; whether Cards can still be drawn by any path.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main 8e5b753d2 (read in full) does not list `Minimap.jsx`, `minimap.js` or the test files above. Reads owed: one (not guarded).

## Open questions

1. Is this row still wanted, since the app draws only Classic and Cards is frozen? owner: Human; ruling: open (the repo shows no path that draws the Cards Minimap; whether Cards is kept for later is a product decision); recommended: park the row until Cards returns, and say so in the ledger.
2. Does the Cards fix reuse `clickLock` (`minimap.js:53`) as Classic does? owner: Product Manager; ruling: answered (a design and test scope choice); recommended: yes, the same lock, so the rule is written once. Product Manager 27-11 16:27: YES, reuse clickLock (minimap.js:53), the same lock, the rule written once.

## Definition of done

DoD-1 | AP1: a click marks its own entry at 1400 and 900 | tests/test_rail_click_1489.py::test_each_click_marks_its_own_minimap_entry_at_1400 and tests/test_rail_click_1489.py::test_each_click_marks_its_own_minimap_entry_at_900 (NEW); tests/test_rail_click_1326.py::CardsMinimap::test_cards_minimap_does_not_lock_the_clicked_entry (changed)
DoD-3 | The lock is released only by the reader's own input | the NEW tests for cases 3 to 8 in the Five items section, all in tests/test_rail_click_1489.py (NEW, to write)
DoD-2 | AP2: Classic is unchanged | tests/test_rail_click_1326.py::test_each_click_marks_its_own_entry_at_1400 (unchanged)

Each new test fails when its change is reverted. Tests passed and Scan are green on the merged head; the Product Manager writes the done-check APPROVE naming the merged head.

Signed: the AI lead

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> What is wrong: in the Cards look, clicking an entry in the right-hand Minimap (tick rail) can mark the next section as active instead of the clicked one, because activeEntry uses a 30 percent line from the top of the page (found in the 1326 done-check, 21-11; row 1326 itself closes as Classic only).
> Where: components/Minimap.jsx (rendered by components/Dashboard.jsx), the activeEntry rule; the Classic Contents rail was fixed in row 1326. By code, not seen, not run: the pinned 30% test in the Minimap tests keeps the rule and must be marked "known defect, kept: Cards frozen" until this row.
> Acceptance (AP1): clicking Minimap entry k marks entry k active at 1400 and 900, including the first entry and the last short section; scrolling by hand keeps marking the section under the 30% line. Named test for both widths; Classic unchanged.
> Priority P3, [release removed in stage-0 review: releases are set on the board] (Cards is frozen; any change here is behaviour only, no look change). Owner: a lead (the Head assigns).
>
