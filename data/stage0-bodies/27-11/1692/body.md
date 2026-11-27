STAMP 26-11-2026 09:24 Dubai. Filed by Jarvis from the failure-loop notes (tower ~/wo/state/failure-loop/mac-rerun-alone-26-11.md). macOS flake, test-only. Held under the stage hold until Alan answers question 28 (with #1691).

**What fails:** tests/test_peek_switch_1467.py Switch.test_a_real_click_on_a_milestone_row_keeps_the_open_peek_and_switches_it_row_1467 (width=900): "AssertionError: False is not true : the peek shows the other milestone".

**Sightings (all macOS, all OK alone, so FLAKE):** nightly 45751704385 (912f520cf, shard 6/9, job 139685147471), 45713439238 (1c9e64f01), 45711047993 (1c9e64f01).

**Cause lead (not proven):** mouse()/press() (:186-190, :38-43) read the row's point while the 900 peek is still sliding in, so the press lands on the peek. The same file's rowpress() (:306-318) already guards this. Not the restore family (#1682/#1687/#1673). Line numbers are the owner's; Stark did not check them against the code.

**Fix (test-only):** the guard from rowpress() for these presses, shaped by the PM ruling in comment 7183954285 (option a). No sleep, no assert loosened. No product change.

## Scope
Scope IN: tests/test_peek_switch_1467.py only (Switch.press(), Switch.mouse(), the rowpress() guard, the 900 branch of the row-switch test).
Scope OUT: any product code or CSS (the 900 peek covering the list at rest is a pinned design fact, not changed here); other test files; the restore family (#1682/#1687/#1673); Cards theme.

## Numbered points
| # | What must be true | Exact value | Widths | Source |
|---|---|---|---|---|
| AP1 | The real CDP click on a milestone row keeps the open peek and switches it; fails if the row is covered at rest (real_only) | 1 real CDP click, real_only on | 1400 (900 is AP2) | comment 7183954285 |
| AP2 | The row-switch test first ASSERTS the row is covered at rest (elementFromPoint inside #peek), then switches through the row's own events, with the docstring line "at 900 the peek covers the list by design; this checks the switch logic, not a real click" | 1 added assert, 1 docstring line | 900 (1400 stays AP1) | comment 7183954285 |
| AP3 | Switch.press() and Switch.mouse() wait until the #peek rect stops moving (the existing 0.15 s poll), then check elementFromPoint, as rowpress() does; no new sleep, no assert, message or timeout changed | 0 new sleeps, 0 changed asserts | 1400 and 900 | comment 7183713557 |

## Definition of done
| DoD | Fact | Check |
|---|---|---|
| DoD-1 | At 1400 the real click switches the peek; the test fails if the row is covered at rest | tests/test_peek_switch_1467.py::test_a_real_click_on_a_milestone_row_keeps_the_open_peek_and_switches_it_row_1467 |
| DoD-2 | At 900 the covered-at-rest assert is present and the switch goes through the row's own events | tests/test_peek_switch_1467.py::test_a_real_click_on_a_milestone_row_keeps_the_open_peek_and_switches_it_row_1467 |
| DoD-3 | The guarded press is in press() and mouse(); macOS whole-suite runs 2/2 OK on the first try, Linux and ci_scan green | tests/test_peek_switch_1467.py::Switch |

WORDS
none (test-only, no user-facing text).

Source of truth: tests/test_peek_switch_1467.py:38-43, :186-190, :306-318 (owner's lines); PM ruling comment 7183954285; DoD comment 7183713557.

GUARDED: no (test code only, Alan 26-11 09:36 Q29 yes per comment 7183713557)

Widths: 1400 and 900 only. Mock-ups: none (test-only, no visual change).

To add or change anything in build, post an amendment on this ticket and get it approved by the dev lead; the builder never changes scope silently.

OPEN QUESTIONS
none

