**Backlog, a deferred item (low backlog per the Product Manager; "Idea", not scheduled). Owner not set (the Head sets it). Release is on the board/ledger, not in this body. Nothing is built or tested by this row. Code read on clark origin/main ece39f7b9 (git show, nothing run).**

## Scope in and out

In: keep one place for the phone work that is put off, until the owner schedules it. The row's own words: "We should not focus on the phone version at this time... we can optimise for mobile later but for now only laptop" (the owner, 29-10-2026, clock time not checked) and "Until this item is scheduled, every phone check in any Done-when is not required; laptop widths (1400 px and 900 px) are the target." The row's State is Idea; "Phone work already built stays as it is." Built phone work that stays: the 390 px test `tests/test_work_items.py:247` (`test_work_items_on_a_phone_at_390_px`, read on main, not run).
Out: every phone layout, test and check (the Work items table and board, the peek, the Use Cases page, the dashboard and its sections, the milestones calendar, Settings, Help, the Publish dialog and the published page, the filter line, the section handle and templates; the Excel Cover is not affected). None is started by this row. The row says its Done-when is written when the owner schedules it, so no build AP exists yet.
Facts on main ece39f7b9 (read, not run): phone-width rules already exist: `src/clark/page/src/edit/edit.css:504` `@media (max-width: 480px)` (row 1033 comment) and `src/clark/page/shell.css:2635` `@media (max-width: 560px)`; they stay. Tests set device widths 1400 and 900 (`tests/test_ai_connect_page.py:64`, `tests/_publish.py:33` takes a width argument); `tests/test_ai_card.py:8` and `tests/test_feedback_tag_browser_1298.py:3` say "no phone width(s)". The `git grep -n "max-width: *[45][0-9][0-9]px" -- src/clark/page` count is 10 lines (not itemised).
Not checked: the full list of phone rules and phone tests; whether any listed screen was fixed since 29-10.
Mutation sweep: not applicable (nothing built; later work is UI: "not run (UI)").

## Five items

Size: S
Split: one piece
Risk: none
Test cases:
1. The row has no schedule set; State Idea is the row's own text, the board/ledger State is NOT CHECKED | test: check-165-board-state-idea
2. No NEW phone-width test is required by any Done-when; the existing 390 px test `tests/test_work_items.py:247` stays (built, not removed) | test: check-165-no-phone-width-required-in-tests
3. The laptop test widths are 1400 and 900 (`tests/test_ai_connect_page.py:64`) | test: check-165-laptop-widths-1400-900
4. The existing phone rule at `edit.css:504` (max-width 480px) is still on main | test: check-165-edit-css-480-rule
5. The existing phone rule at `shell.css:2635` (max-width 560px) is still on main | test: check-165-shell-css-560-rule
6. The row changes no file (the diff of the row is empty) | test: check-165-no-code-diff
7. The deferred-screen list in the row is unchanged (12 named screens, Excel Cover excluded) | test: check-165-screen-list-note
8. The row text carries the owner's 29-10-2026 quote verbatim | test: check-165-quote-kept
9. The row stays in the backlog until the owner schedules it (1 ruling recorded on the row) | test: check-165-ruling-note
10. No phone check appears in the Done-when of any other open row (0 hits in their Done-whens) | test: check-165-other-dods-no-phone

Cases 1-10 are manual or command checks on the ledger and `git grep` of origin/main; names NEW (no repo test; evidence is the command output noted on the row). Nothing is run.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | Until scheduled, no Done-when needs a phone check; laptop widths are the target; the row stays Idea in the backlog with the owner's quote kept | 2 target widths, 1400 and 900; 0 phone checks required; 1 quote kept; 1 ruling recorded | 1400 and 900 | no layout | row text (the owner, 29-10-2026) | cases 1, 2, 3, 8, 9, 10 |
| AP2 | When the owner schedules the row, an inventory of every listed screen at 400 px exists, 1 screenshot each | 1 screenshot per screen at 400 px | no layout (400 px phone) | light and dark | row "Done when" | case 7 (the 12 named screens are the inventory list); NOT CHECKABLE HERE (not scheduled; Done-when is written at scheduling) |
| AP3 | A ranked list of fixes by user impact is made and the owner chooses which are built | 1 ranked list; the choice recorded on the row | no layout | no layout | row "Done when" | NOT CHECKABLE HERE (a ruling; the owner chooses) |
| AP4 | The chosen fixes meet the row's targets at 400 px | text 13 px or more; touch targets 24 px or more; 0 sideways scrolls | no layout (400 px) | light and dark | row "Targets at that time" | NOT CHECKABLE HERE (tests written when the fixes are chosen) |

## Words

None. No string is written by this row.

## Source of truth

- The row's live body (kept below): the owner's quote and the Done-when text. Comments: a 24-11 reader approve and a 24-11 Product Manager body edit; neither adds scope.
- Repo on origin/main ece39f7b9: `src/clark/page/src/edit/edit.css:504`, `src/clark/page/shell.css:2635`, `tests/test_ai_card.py:8`, `tests/test_ai_connect_page.py:64`, `tests/_publish.py:33`.

## Guarded / ask

Guarded: no. Nothing is touched by this row; later work is page CSS and JSX. `.github/CODEOWNERS` on origin/main ece39f7b9 lists the CI, publish, scan, update and signing files (first 20 lines read), none of them page CSS (rest of the file NOT CHECKED).

## Open questions

1. When is the phone work scheduled, if ever? owner: owner; ruling: open. Proposed (Product Manager to confirm): not scheduled; the row stays Idea, low in the backlog.
2. Do phone checks stay out of every Done-when meanwhile? owner: owner; ruling: the owner, 29-10-2026, "every phone check in any Done-when is not required" (answered by the row text).
3. Epic/child links: none named in the row; not an epic, no children (NOT CHECKED on the board). owner: the Head; ruling: Head 06:27 28-11: single row, no children, board NOT CHECKED.

## Definition of done

DoD-1 | AP1 (cases 1, 2, 3, 8, 9, 10): laptop widths 1400 and 900 are the target; State Idea per the row text (board State NOT CHECKED); quote kept; 1 ruling on the row; `git grep -n "1400, 900" origin/main -- tests` shows the laptop widths and cases 2 and 10 return 0 phone requirements | NOT CHECKABLE HERE (no repo test file; command check, names NEW: check-165-laptop-widths-1400-900, check-165-no-phone-width-required-in-tests, check-165-other-dods-no-phone)
DoD-2 | The two existing phone rules stay: a grep for max-width 480px in edit.css and for max-width 560px in shell.css on origin/main each return 1 or more lines | NOT CHECKABLE HERE (no repo test file; command check, names NEW: check-165-edit-css-480-rule, check-165-shell-css-560-rule)
DoD-3 | The row changes no file: `git diff origin/main --stat` for the row's work is empty | NOT CHECKABLE HERE (no repo test file; command check, name NEW: check-165-no-code-diff)
DoD-4 | AP2 to AP4 (AP2 includes case 7, the screen list): built only when the owner schedules the row | NOT CHECKABLE HERE (not scheduled)

This row stays in the backlog. It is done only when the owner schedules it and the points are built, or when the owner closes it.

## Original ticket text

(Names replaced by roles and the release line neutralised; verbatim text is in 165-orig.md.)

> the owner, 29-10-2026: "We should not focus on the phone version at this time... we can optimise for mobile later but for now only laptop." Until this item is scheduled, **every phone check in any Done-when is not required**; laptop widths (1400 px and 900 px) are the target. Filed by the Product Manager as the home for the deferred phone work, so nothing is lost.
>
> **What is deferred (collected from the Done-whens):** phone layouts and tests at about 400 px for: the Work items table and board, the peek, the Use Cases page (one card per use case: the mockup's phone screen), the dashboard and its sections, the milestones calendar, Settings, Help, the Publish dialog and the published page, the filter line (hide the "Press /" hint), the section handle and templates, the Excel Cover is not affected. Targets at that time: text at least 13 px, targets at least 24 px, no sideways scroll, light and dark.
>
> **Done when (to be written when the owner schedules it):** an inventory of every screen at 400 px with a screenshot; a ranked list of fixes by user impact; the owner chooses; then the build, with the self-test at 400 px. **State: Idea.** Phone work already built stays as it is.

Signed: Cap (AI lead)
