**Tech Debt (safety-relevant, per the ticket's own impact comment 7028945989; no label on the ticket; the ledger shows no owner). Keep the last Used line of an ask per question and not on the shared provider object, so two asks at once cannot read each other's line. Server behaviour only: nothing is drawn, so no 1400 or 900 check (Classic only, Cards frozen, nothing changes on either).**

Code read on origin/main d7648cf07 (`git show|grep`, nothing run). The ticket was written at an older main; lines re-read below.

## Five items

Size: M
Split: none, one piece (one change: where the Used line is kept; three source files and one new test file)
Risk: security
Test cases:
1. Two asks at once on two threads: question 1 gets its own Used line and question 2 gets its own, 0 lines crossed | test: tests/test_ask_connector_per_call_1458.py::test_two_asks_at_once_each_get_their_own_used_line
2. A run with no connector gets no line (None) while another run at the same moment has one | test: tests/test_ask_connector_per_call_1458.py::test_a_run_with_no_connector_gets_no_line_while_another_has_one
3. A ChatGPT run gets no line, even after a Claude run had one | test: tests/test_ask_connector_chosen_1306.py::test_a_chatgpt_run_has_no_line_even_after_a_claude_run
4. A failed or unconnected ask has no line | test: tests/test_ask_connector_chosen_1306.py::test_a_failed_or_unconnected_ask_has_no_line
5. The line of the last question is not kept for the next | test: tests/test_ask_connector_chosen_1306.py::test_the_line_of_the_last_question_is_not_kept_for_the_next
6. The Used line still reaches the answer notes (the assertion moves with the field, said in the PR) | test: tests/test_ask_connector_chosen_1306.py::test_the_used_line_reaches_the_notes_through_chosen
7. Before any question there is no line | test: tests/test_ask_connector_chosen_1306.py::test_before_any_question_there_is_no_line
8. A change after a connector was read still needs the confirm | test: tests/test_ask_connector_change_gate.py::test_a_change_after_a_connector_was_read_needs_confirm
9. A connector On with no line still needs the confirm | test: tests/test_ask_connector_change_gate.py::test_a_connector_on_but_no_used_line_still_needs_confirm
10. No connector in the run needs no confirm | test: tests/test_ask_connector_change_gate.py::test_no_connector_in_the_run_needs_no_confirm
11. The answer notes are the same bytes as before, 0 new words | test: tests/test_ask_connector_per_call_1458.py::test_the_answer_notes_are_the_same_bytes_as_before

Cases 1, 2 and 11 name tests that do not exist yet on main (NEW, to write in the PR); the other 8 are on main.
Checked by: the Ready lint and the Ready assessment (results recorded as ticket comments, not in this section).

## Scope in and out

In: `Chosen.last_line` in `src/clark/ai_providers.py` (the field `:108`, the reset `:133`, the set after `provider.ask` `:138`); the command's own `last_line` in `src/clark/ask_claude.py` (field `:489`, reset `:591`, set `:599` on d7648cf07; the old text cited `:458`, `:553`, `:561`); the reader in `src/clark/ask_service.py`. The ticket's own scope: "Return the last line with the answer (or keep it per call) instead of on the shared object, so two questions running at once cannot read each other's line; test with two asks at once."
Line check on d7648cf07: the reader is `ask_service.py:377` (`conn = connector_used(getattr(self.provider, "last_line", None))`); the ticket cited `:343`, the reviewer's comment 7084261652 gave `:371` at an older main. `ai_providers.py:108, :133, :138` hold; the `ask_claude.py` lines moved to `:489, :591, :599`.
Out: any new word or line in the answer notes; the confirm gate's rule; Cards and Classic alike (nothing drawn).
Facts on main: `ask_service.py:306` `with self.lock:` opens a block that ends before the provider call `:356` `ask.ask_provider(self.provider, ...)` (by indentation), so that lock does not cover the provider call. `ask_claude.py:631` `if not self.lock.acquire(blocking=False): return ask.Failure(BUSY)` makes a second ask at once on the same command return BUSY; `Chosen.ask` resets `self.last_line = None` (`:133`) before it calls `provider.ask`, so a busy second ask still wipes the first ask's line (the impact comment says the same; existing test `tests/test_ask_connector_change_gate.py::test_the_second_question_wipes_the_line_the_first_one_set` pins today's behaviour and changes with the fix, said in the PR). `hold(..., bool(conn) or bool(on_connectors))` is at `ask_service.py:389` (the guard added in PR 2033).
Mutation sweep: the ticket's own Guarded section names the ask-path rule (two named non-author reads and the author's mutation line); under the Human's rule of 23-11 21:15 mutation is for CODEOWNERS-guarded files and non-UI new logic such as data integrity, so it is Open question 2; at most one hostile test per AP (AP1's two-thread test is one).

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | The Used line of a question comes back with that question's answer (or is kept per call): `Chosen.ask` no longer writes `self.last_line`, and `ask_service.py` reads the line of its own question. With 2 asks at once on 2 threads, question 1 gets its own line and question 2 gets its own, never each other's. | 2 asks at once give 2 different lines, each to its own question; 0 lines crossed | no layout | no layout | `ai_providers.py:108`, `:133`, `:138`; `ask_claude.py:591`, `:599`; `ask_service.py:377`; comment 7028945989 | NEW (to write): tests/test_ask_connector_per_call_1458.py::test_two_asks_at_once_each_get_their_own_used_line |
| AP2 | A question with no connector in its run still gets no line (None), and a ChatGPT run still gets none, even when another question at the same moment had a line. | 0 lines for a run with no connector and 0 lines for a ChatGPT run | no layout | no layout | `ai_providers.py:133`, `:138`; `ask_service.py:377` | tests/test_ask_connector_chosen_1306.py::test_a_chatgpt_run_has_no_line_even_after_a_claude_run (on main: asserts `chosen.last_line` is None after a second provider answers) and NEW (to write): tests/test_ask_connector_per_call_1458.py::test_a_run_with_no_connector_gets_no_line_while_another_has_one |
| AP3 | The Used notes and the connector gate keep working one question at a time: a failed or unconnected ask has no line, and the line of the last question is not kept for the next. | 0 stale lines after a failed ask and 0 after the next question | no layout | no layout | `ai_providers.py:133`; `ask_service.py:377` | tests/test_ask_connector_chosen_1306.py::test_a_failed_or_unconnected_ask_has_no_line, ::test_the_line_of_the_last_question_is_not_kept_for_the_next and ::test_the_used_line_reaches_the_notes_through_chosen (on main; the last asserts `chosen.last_line.text` equals the line, so the PR changes that assertion with the field, said in the PR) |
| AP4 | The confirm gate for a change after a connector was read is unchanged: a connector On with no line still needs the confirm. | `needs_confirm` is true in 2 cases: a line from a connector read, and a connector On with no line | no layout | no layout | `ask_service.py:377`, `:389`; comment 7028945989 | tests/test_ask_connector_change_gate.py::test_a_connector_on_but_no_used_line_still_needs_confirm and ::test_a_change_after_a_connector_was_read_needs_confirm (on main) |
| AP5 | Nothing the person sees changes: no new word, no new line in the answer notes. | the answer notes are the same bytes as before; 0 new words | no layout | no layout | `ask_service.py:377-381` (NOT CHECKED: end line of the notes code) | NEW (to write): tests/test_ask_connector_per_call_1458.py::test_the_answer_notes_are_the_same_bytes_as_before |

## Words

No new words. No quoted string is added.

## Source of truth

- The ticket text (below) and its impact comment 7028945989 (note of 20-11: the shared `last_line` race is a safety gap, guarded by the `hold(...)` guard in PR 2033; what stays is per-question storage).
- Code on origin/main d7648cf07: the files and lines in Scope.
- The reviewer's comment 7084261652 (22-11): `tests/test_ask_connector_per_call_1458.py` absent (re-checked on d7648cf07: `git cat-file -e origin/main:tests/test_ask_connector_per_call_1458.py` fails), `Chosen.ask` still sets `self.last_line` (`ai_providers.py:138`, read).
- NOT CHECKED: nothing was run; whether two projects can really ask at once (the ticket's own "Not checked"); the contents of `ask_claude.py` beyond the lines named; the end line of the answer-notes code in `ask_service.py`.

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main d7648cf07 has 0 lines naming `ask_` or `ai_providers`; `src/clark/ai_providers.py`, `src/clark/ask_claude.py`, `src/clark/ask_service.py` and the ask_connector tests are not on it. The ticket's note stands: the ask path has its own rule (two named non-author reads and the author's mutation line), which is not CODEOWNERS (Open question 2).

## Open questions

1. Does the lock already make two asks at once impossible in the running app? owner: FDE; ruling: Product Manager 22-11 03:10 (in the ticket's own Open questions): AP1 holds either way; the builder reads the lock and states in the PR whether it stops two asks at once. Code fact on d7648cf07: the command lock (`ask_claude.py:631`) refuses a second run with BUSY, but `Chosen.ask` has already reset the shared line (`ai_providers.py:133`). RULED, not blocking.
2. Does the ask-path rule (two named non-author reads plus the author's mutation line) still apply to this row after the Human's rule of 23-11 21:15? owner: Head; ruling: open (the repo cannot answer a review rule). Recommended: two non-author reads, because the gate decides whether a Confirm is asked; mutation: at most one hostile test per AP, as AP1's two-thread test.

## Definition of done

DoD-1 | AP1: two asks at once each get their own Used line | tests/test_ask_connector_per_call_1458.py::test_two_asks_at_once_each_get_their_own_used_line (NEW)
DoD-2 | AP2: a run with no connector, or a ChatGPT run, gets no line | tests/test_ask_connector_chosen_1306.py::test_a_chatgpt_run_has_no_line_even_after_a_claude_run
DoD-3 | AP3: a failed ask has no line and the last line is not kept for the next | tests/test_ask_connector_chosen_1306.py::test_the_line_of_the_last_question_is_not_kept_for_the_next
DoD-4 | AP4: a connector On with no line still needs the confirm | tests/test_ask_connector_change_gate.py::test_a_connector_on_but_no_used_line_still_needs_confirm
DoD-5 | AP5: the answer notes are the same bytes as before | tests/test_ask_connector_per_call_1458.py::test_the_answer_notes_are_the_same_bytes_as_before (NEW)

Signed: lead (AI)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim, with person names turned into roles and release words removed by the stage-0 review):

> ## Acceptance points
>
> Scope: row 1306 shipped with the Used line kept on the shared Chosen object. Line numbers are on origin/main: src/clark/ai_providers.py:108 (the field), :133 (reset at the start of ask) and :138 (set after provider.ask); src/clark/ask_claude.py:553 and :561 (the command's own last_line); src/clark/ask_service.py:343 (the reader). Code read on origin/main, tests not run. Stated line numbers in the old text (126, 130) are stale.
>
> AP1: The Used line of a question is returned with that question's answer (or kept per call), so Chosen.ask no longer writes self.last_line and ask_service.py reads the line of its own question; with two questions asked at once on two threads, question 1 gets "line A" and question 2 gets "line B", never each other's (no layout); test: NEW tests/test_ask_connector_per_call_1458.py::test_two_asks_at_once_each_get_their_own_used_line to write.
> AP2: A question with no connector in its run still gets no line (None) and a ChatGPT run still gets none, even when another question at the same moment had a line; test: tests/test_ask_connector_chosen_1306.py::test_a_chatgpt_run_has_no_line_even_after_a_claude_run (existing) and NEW tests/test_ask_connector_per_call_1458.py::test_a_run_with_no_connector_gets_no_line_while_another_has_one to write.
> AP3: The Used notes and the connector gate keep working one question at a time: a failed or unconnected ask has no line, and the line of the last question is not kept for the next; test: the three tests of tests/test_ask_connector_chosen_1306.py named in the table above (existing).
> AP4: The confirm gate for a change after a connector was read is unchanged: a connector on and no line still needs the confirm; test: the two tests of tests/test_ask_connector_change_gate.py named in the table above (existing).
> AP5: Nothing the person sees changes: no new word, no new line in the answer notes, Cards and Classic alike; test: NEW tests/test_ask_connector_per_call_1458.py::test_the_answer_notes_are_the_same_bytes_as_before to write.
>
> ## Words
>
> No new words.
>
> ## Open questions
>
> Q1 owner: PM. ruling: PM word 22-11 03:10: AP1 holds either way; the builder reads the lock in ask_service.py and states in the PR whether the lock already stops two asks at once (the ticket says "not checked", so AP1 is written to hold either way).
>
> ## Original ticket text (of the first body)
>
> Row 1306 shipped with Chosen.last_line (src/clark/ai_providers.py, lines 126 and 130) set on the shared Chosen object after each ask, with no lock. A reviewer's code read of PR 2033 asked for it to be per question.
>
> To do:
> - Return the last line with the answer (or keep it per call) instead of on the shared object, so two questions running at once cannot read each other's line; test with two asks at once.
>
> Until then: the last line is read at once after the ask (the code comment says so) and one question runs at a time per project in practice; two asks at the same moment could show each other's line. Not checked: whether two projects can really ask at once.
