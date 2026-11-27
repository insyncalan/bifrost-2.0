**Test / Backlog (watch row), no priority label on the ticket, row 1442, follow-up of row 967 (a watch row that stays open). Conditional: build the animation wait in the view_pick test helper only if a repro shows a red. Not a UI row: widths and themes do not apply. The ledger shows no owner and no labels: the owner is not set. Stage 0.**

Code read on origin/main d63dc24307 (`git -C ... show|grep`, nothing run).

## Scope in and out

In (the ticket's own three lines, quoted below): (1) the wait in view_pick, "only if a repro shows a red" (the plan S3 on row 967, comment 6949301022 of 17-11 13:23 UTC = 17:23 Dubai (time read from the stored ticket text): "S3 (small): the getAnimations wait in view_pick, only if S2 reproduces the red."); (2) "Keep looping the five ledger tests."; (3) "Close the ledger rows when a cause is proven." The ticket's own words for now: "Until then the test keeps its current waits." This is a conditional watch item: nothing is built until a red is reproduced. Per Jarvis 28-11 02:34 (Q2 below) the row is parked as a Backlog watch row; AP1 is the only active act; AP2 applies only if a loop shows a red.
Source: the ticket body; row 967 comments 6949301022 (S3), 7026115956 (Jarvis's ruling 04:17 Dubai, 20-11: row 967 stays OPEN as a watch row; S3 is this row) and 7021521960 (item 5: not built, only if the loops reproduce a red).
Out: any assertion change (row 967 rule: any weaker assertion needs a WEAKENS line to Jarvis first); product code; Cards.
Facts on main: the helper is `view_pick` at `tests/test_work_board_page.py:123` (not in a file named view_pick). Count measured read-only on origin/main d63dc24307 with `git grep -n view_pick` (lines containing the word, the `def` line included): in tests/*.py 37 hits in 14 files (13 in test_work_board_page.py, 24 more in 13 other test files); counting every file type, 47 hits in 16 files (the two extra files are dev/tools/shard_times.txt 9 and tests/row_1622_wait_marks.md 1). Product Manager 28-11 02:33 said 25 more hits in 14 files (total 38): my numbers differ by 1 hit and 1 file (24 more in 13 files, total 37, for the .py files). It waits with `self.until` for the item to exist and for the menu to close (`:127-142`) but has no `getAnimations` call (`git grep getAnimations` in that file: none). Other tests already use `getAnimations().length === 0` waits (for example `tests/test_ask_draft.py:53`, `tests/test_alias_suggest.py:140`). The ledger `dev/FLAKY-TESTS.md` on main has entries for `test_filter_line_page`, `test_peek_fields`, `test_ai_card`, `test_help_peek` and `test_work_board_page` (the five, last rows of the table): `filter_line_page`, `peek_fields` and `ai_card` Watching (8 of 8 alone on main 72167540), `help_peek` Fixed (PR #926), `work_board_page` Watching (fixes merged, not re-looped).
Mutation sweep: not applicable (tests only); none of the files is guarded.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The five ledger tests are looped again and each result is recorded. This is the only active act while the row is parked as a Backlog watch row (Jarvis 28-11 02:34). | 5 tests (filter_line_page, peek_fields, ai_card, help_peek, work_board_page), 8 runs each alone; the earlier bar in the ledger is 8 of 8 | no layout | no layout | ticket body "Keep looping the five ledger tests"; `dev/FLAKY-TESTS.md` ledger rows | NOT CHECKABLE HERE (a run by the FDE on a test slot; the result goes in the ledger and on this row, no test) |
| AP2 | If a loop shows a red in the View menu steps, view_pick waits until the page has no running animation before it clicks. | `document.getAnimations().length === 0` is awaited in `view_pick` before the click; built only after a red is reproduced (a loop of 8 runs with at least 1 failure); until then the row is parked as a Backlog watch row (Jarvis 28-11 02:34) | no layout | no layout | ticket body; comment 6949301022 (S3); `test_work_board_page.py:123-142` | NEW (to write, only if AP1 shows a red): tests/test_work_board_page.py::test_view_pick_waits_for_animations_to_finish |
| AP3 | No assertion is made weaker by the wait. | 0 assertions removed or loosened; waits only | no layout | no layout | row 967 comment 6949301022 (WEAKENS rule) | NOT CHECKABLE HERE (a diff read by the non-author stamper, no test) |
| AP4 | A ledger row is closed only when its cause is proven, with the proof written on the row. | Status Fixed on a row only with its cause and run counts; 0 rows closed without a proven cause | no layout | no layout | ticket body "Close the ledger rows when a cause is proven"; `dev/FLAKY-TESTS.md` | NOT CHECKABLE HERE (a ledger edit judged by the Product Manager, no test) |

## Words

No visible string. The ledger text is not shown to a person of the product. No word needs approval.

## Source of truth

- The ticket body (below); row 967 comments 6949301022, 7021521960, 7026115956.
- Code on origin/main d63dc24307: `tests/test_work_board_page.py:123-142`; `dev/FLAKY-TESTS.md`.
- Not checked: any run, the current red rate on CI, whether the five ledger rows' counts have changed since the ledger was written, the content of the 24 other uses of `view_pick`.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main d63dc24307 (read in full) does not list `tests/test_work_board_page.py` or `dev/FLAKY-TESTS.md`.

## Rulings

Product Manager 28-11 02:33:
Q1 Has a red been reproduced in view_pick (the condition of AP2)? ruling: Product Manager 28-11 02:33: no red reproduced in view_pick on main d63dc24307; AP2 stays conditional. AP2 applies only if a red appears; nothing is built for it until then.
Jarvis 28-11 02:34:
Q2 Should this row stay in the build queue while the condition is unmet? ruling: Jarvis 28-11 02:34: no, it does not stay in the build queue while the condition is unmet; parked as a Backlog watch row, AP1 the only active act, AP2 built only if a loop shows a red.

## Open questions
none

## Definition of done

DoD-1 | AP1: five tests looped, results recorded (the only active act while parked) | NOT CHECKABLE HERE (a run by the FDE on a test slot; no test)
DoD-2 | AP2: view_pick waits for animations, built only if a loop shows a red; otherwise not built | tests/test_work_board_page.py::test_view_pick_waits_for_animations_to_finish (NEW, conditional)
DoD-3 | AP3: no assertion weakened | NOT CHECKABLE HERE (a diff read by the non-author stamper, no test)
DoD-4 | AP4: ledger rows closed only with a proven cause | NOT CHECKABLE HERE (a ledger edit judged by the Product Manager, no test)

Tests passed and Scan are green on the merged head if a build happens; the Product Manager writes the done-check naming the merged head.

Signed: Wanda (AI lead)

## Review
(no stamp yet)

## Standing note

To add or change anything in build, post an amendment on this ticket and get it approved by the dev lead; the builder never changes scope silently.

## Original ticket text

The live body, every line below prefixed with "> " (verbatim, except that the release numbers were removed 27-11 under the rule that a ticket body never carries a release):

> Shipped earlier: the flaky-test ledger (dev/FLAKY-TESTS.md) and the waits already merged for help_peek, work_board and ai_card. No cause is proven; the loops for filter_line_page, peek_fields and ai_card passed 8 of 8 (Row 967 ruling by Jarvis 04:17 Dubai, 20-11: #967 stays OPEN as a watch row).
>
> To do:
> - Build the getAnimations wait in view_pick only if a repro shows a red. Alan's plan S3 on #967: "S3 (small): the getAnimations wait in view_pick, only if S2 reproduces the red." (see #967)
> - Keep looping the five ledger tests.
> - Close the ledger rows when a cause is proven.
>
> Until then the test keeps its current waits.
>
