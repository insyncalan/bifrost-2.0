Found in the scheduled nightly Tests run 45751704385 (head 912f520c, 26-11, macOS 3.x, Python 3.x). Under the 26-11 rule every macOS failure is filed: board Release 'Tech Debt - Priority', ledger release none. macOS shards are advisory and do not block a release.

Shard 8/9, from the log: `Cards.test_cards_keeps_its_scroll_bar_setting_in_view_and_edit_at_1400_and_900`: BrokenPipeError: [Errno 32] Broken pipe (5.7 s). This is a test-harness failure on a Cards test. Cards is frozen (no Cards product change); the fix belongs in the test or the harness.

Done when: the cause is named from a log, the fix is merged, and one Mac job repeating the file 10 times is 10 of 10 green (Alan 26-11, answer 15).

## Source of truth
Nightly Tests run 45751704385, shard 8/9 log (26-11); Alan 26-11, answer 15 (the Done-when rule). The failing test: `tests/test_wil_edit_scrollbar_1308.py:61` (`test_cards_keeps_its_scroll_bar_setting_in_view_and_edit_at_1400_and_900`, class `Cards`, `classic = False` at line 59; the Chrome session is opened with `T.chrome()` at line 64, read on origin/main). Where the pipe breaks inside the harness (`test_tpl_workitems.py` `chrome()` or Mac-only code): NOT KNOWN: needs the owner (no file:line is in the log text on the ticket). Mock-up: none, this is a test-harness fix with no visible change.

## Scope
- Scope IN: `test_wil_edit_scrollbar_1308.py` (the test named in the title) and the test harness it runs in, on macOS, at widths 1400 and 900.
- Scope OUT: any Cards product change (Cards is frozen); any other macOS failure (each has its own ticket); Linux shards.

## Numbered points
| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The cause of the BrokenPipeError is named from the shard 8/9 log | one sentence naming the cause, quoted from the log of run 45751704385 | 1400 and 900 | NOT KNOWN: needs the owner | run 45751704385 shard 8/9 log | NOT KNOWN: needs the owner |
| AP2 | `test_cards_keeps_its_scroll_bar_setting_in_view_and_edit_at_1400_and_900` passes on the Mac after the fix, with no Cards product change | 1 test passes at 1400 and 900, 0 BrokenPipeError | 1400 and 900 | Cards (test class `Cards`, `classic = False`, `tests/test_wil_edit_scrollbar_1308.py:58-59`) | Alan 26-11, answer 15 | `tests/test_wil_edit_scrollbar_1308.py::Cards` |

## Definition of done
DoD-1 | The cause is named from a log: a comment on this ticket quotes the BrokenPipeError lines of run 45751704385 shard 8/9 and states the cause in one sentence | NOT CHECKABLE HERE (read the ticket comment against the shard 8/9 log)
DoD-2 | The fix is merged to main and its diff touches only the test or the harness, no Cards product file (PR file list); one Mac job repeating `test_wil_edit_scrollbar_1308.py` 10 times is 10 of 10 green, job link posted on this ticket | tests/test_wil_edit_scrollbar_1308.py::Cards

## Standing note
To add or change anything in build, post an amendment on this ticket and get it approved by the dev lead; the builder never changes scope silently.

## Words
none

## Guarded
Guarded: no (tests/test_wil_edit_scrollbar_1308.py is not in .github/CODEOWNERS on origin/main; the harness file test_tpl_workitems.py is not listed either; if the fix needs a listed or src file this flag must be re-set)

## Open questions
- Q1 | owner: Stark (dev lead, asked by Jarvis 27-11 16:32) | What is the exact repeat command for the Mac job (how the 10 repeats of `test_wil_edit_scrollbar_1308.py` are run)? | ruling: open
