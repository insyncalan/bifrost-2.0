TITLE: Epic - 2 Features Tech Debt: ask clark ticked reading list and streaming (split from 1292)

**Epic - 2 Features Tech Debt: ask clark ticked reading list and streaming (split from 1292). Ledger: row 1496, release 1.4 (label v1.4 on the stored row, state open, 3 comments read from the ledger store 28-11). While a question is out the ask panel shows one step only ("Asking Claude · Working 8s"). The row is over the size limit (provider change in guarded `ask_claude.py`, a channel to the page and the panel list) and is split into 2 parts under the Epic rule. Classic only (Cards frozen), widths 1400 and 900.**

Epic parent of this row (ruling: Jarvis 28-11 02:41, split under the Epic rule: first the provider reading steps, then the panel list). The Epic builds nothing; it closes when both parts are closed, each with its own done-check; epics merge whole, only complete epics go to QA. The points below are the parts: one point per part, and each part carries its own points in its own ticket.
Parts, filed as rows 1744 and 1745, in this order:
- (a) Row 1744, part A: the provider reading steps (carries old AP3 and AP5 as 1744 AP1 and AP2; guarded `ask_claude.py`; a Mac spike first, step names fixed after the spike).
- (b) Row 1745, part B: the panel list (carries old AP1, AP2, AP4 and AP6 as 1745 AP1, AP2, AP3 and AP4; depends on the step names of part A).

Code read: nothing read on this row; the code facts are in the 2 part bodies, rows 1744 and 1745 (origin/main d63dc2430).

## Scope in and out

In: the 2 parts, A the provider reading steps, B the panel list with ticks and the one line saying the answer is not streamed (rulings: Jarvis 28-11 02:41; Product Manager 28-11 02:36: Mac spike first).
Out: streaming the answer text (ruled out, Jarvis 28-11 02:41); Cards; any new words beyond the ones in the parts.
Facts on main: see the 2 part bodies; this parent has no facts of its own to check.
Size: 2 parts, each under the 5 files and 400 lines limit by its own estimate (not measured); the parent adds no lines.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | Part A is closed: the provider reports the steps it is really on while the command runs. | 1 part closed (row 1744, which carries old AP3 and AP5 as its AP1 and AP2), with its own done-check approved on its merged head; 2 named reads and 1 mutation read of `ask_claude.py` done in its pull request | no layout | no layout | ruling Jarvis 28-11 02:41; ledger comment 7053151464 | NOT CHECKABLE HERE (row 1744's own done-check; the part carries its named tests) |
| AP2 | Part B is closed: the panel lists the real steps, ticks each as it passes, and says in 1 line that the answer is not streamed. | 1 part closed (row 1745, which carries old AP1, AP2, AP4 and AP6 as its AP1 to AP4), with its own done-check approved on its merged head; the list shows at 1400 and 900 | no layout | no layout | ruling Jarvis 28-11 02:41; ledger comment 7053151464 | NOT CHECKABLE HERE (row 1745's own done-check; the part carries its named tests) |

## Words

No string is written on this parent. The strings are in the 2 parts, each marked where Jarvis must approve it.

## Source of truth

- The ticket's own "Done when" and ledger comment 7053151464 (21-11 03:27 Dubai stamp, Known partial on row 1292).
- Rulings: Jarvis 28-11 02:41 (split under the Epic rule; the answer is not streamed; `ask_claude.py` guarded); Product Manager 28-11 02:36 (Mac spike first, step names fixed after).
- Code on origin/main d63dc2430: `ask_claude.py:171` (one JSON result read after the end), `ask_claude.py:192-210` (the connector stream form); the full list is in the part bodies.
- Not checked: any run.

## Guarded / ask

Guarded: yes. Part A edits `ask_claude.py` (the ticket says guarded files get two named reads and a mutation read; ruling Jarvis 28-11 02:41); reads owed: two named reads and the mutation read, both on part A; part B is not guarded.

## Open questions

1. Which steps can the provider report while it runs? owner: Product Manager; ruling: Romanoff PM 28-11 02:36: Mac spike first, step names fixed after (part A); part B waits for the step names.
2. Is the answer streamed? owner: Owner (via Jarvis); ruling: Jarvis 28-11 02:41: the answer is not streamed; the ticket says so in one line and ships the ticked list only.
3. Is the row split? owner: Jarvis; ruling: Jarvis 28-11 02:41: yes, split under the Epic rule, first the provider reading steps, then the panel list.

## Definition of done

DoD-1 | AP1: part A closed (each part closed) | NOT CHECKABLE HERE (a ticket-state fact: part A closed with its done-check)
DoD-2 | AP2: part B closed (each part closed) | NOT CHECKABLE HERE (a ticket-state fact: part B closed with its done-check)

Done when: each part closed. Tests passed and Scan are green on each part's merged head; the Product Manager writes the done-check for each part naming its merged head.

Release: 1.4
Signed: Stark (lead)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> Split from row 1292 (ask clark), item 5 of its body (honest progress) and the open point on real streaming. Moved to 1.4 by Romanoff 21-11 03:2x under Jarvis's delegation; Jarvis to confirm.
>
> Why: needs the provider to report steps (ask_claude.py streams one JSON result today; guarded ask path). What is built: "Asking Claude · Working 8s" with the seconds counted and no quips (PR 2039).
>
> Done when:
> - While it works the panel lists what is being read ("Reading 17 work items", "Comparing dates with today"), each ticked off as it passes, from real steps and not from a timer.
> - The answer is written as it arrives (streaming), or the ticket says in one line that it is not.
> - Guarded files (ask*.py) get two named reads and a mutation read.
> - Each line has a named test at 1400 and 900 (Classic only).
> - The ticket 1292 done-check names this ticket as Known partial.
>
