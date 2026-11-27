**Decision row, RULED "no count" (Product Manager 28-11 02:33; no label on the ticket, the ledger shows no owner). Whether a per-connector count (for example "Read your mail (3 messages)") is wanted in the Used line of an answer: no, names only. The ticket itself says: "Until then: 'Used: <connector>, <connector>' only." Nothing to build. Classic only (Cards frozen), widths 1400 and 900 for any line that is drawn.**

Code read on origin/main d63dc24307 (`git -C ... show|grep`, nothing run).

## Scope in and out

In: the decision whether a per-connector count is wanted; if it is wanted, the count is taken from the call and not from stored results, and new words are approved first (the ticket's own "To do" line). The ledger label and owner are not set: Jarvis sets them.
Out: any change to the Used line while the decision is "no count"; parsing or storing what a connector returned (the ticket: "the log and clark never keep what it returned"); Cards. Size: no code, no test file is changed.
Facts on main: `src/clark/ask_connector_screen.py:162-185` `used_line` builds "Used: " plus the connector names only (docstring: "Names only; no connector content, counts or tool arguments"). Word log (NEW-WORDS.md in ~/wo/gates, read 28-11; the same text is in comms/NEW-WORDS.md of this repo box): `NEW-WORDS.md:1351` says "WITHDRAWN 01:00 21-11 (Jarvis ...): everything under "1306 Used line" and "EXACT strings" is replaced by 1454: names only."; `NEW-WORDS.md:1352` (the old pattern, now withdrawn) is 'used sources "Read your mail (3 messages)" (verb, object, count)'; `NEW-WORDS.md:1945` says "WITHDRAWN: the \"Read your mail (3 messages)\" family ... (1454: the Used line is names only, \"Used: <connector>, <connector>\", in order used ...)"; `NEW-WORDS.md:1909` records "ROW 1306 ... names only: RULED by Romanoff 20-11 06:0x (#1306) and APPROVED by Alan 22:4x (\"1306 yes approved\")". The file is not in the repo on origin/main (no gates/ directory). Ruling: names only, no count (see Rulings). This body records it; it does not close the row (the Product Manager or Jarvis does).
Mutation sweep: not applicable (no code is written while the answer is "no count"); `ask_connector_screen.py` is not guarded by CODEOWNERS.

## Acceptance points

| AP | what must be true | value | widths | themes | source | test |
|---|---|---|---|---|---|---|
| AP1 | with two connectors used, the Used line names both in the order used | the line reads "Used: Mail, Calendar" | no layout (answer data, not drawn) | no layout | `src/clark/ask_connector_screen.py:162-185` | tests/test_ask_connector_used.py::test_two_parts_are_both_named (exists, BUILT) |
| AP2 | a run whose answer is not a list gives the name with no number | the line reads "Used: Mail" (0 digits) | no layout | no layout | `src/clark/ask_connector_screen.py:162-185` | tests/test_ask_connector_used.py::test_a_countless_answer_shows_no_count (exists, BUILT) |
| AP3 | no connector content reaches the answer data, so a count could not be taken from stored results | the text "SECRET-SUBJECT" returned by the connector is found 0 times in the answer data | no layout | no layout | `tests/test_ask_connector_used.py:80-84` | tests/test_ask_connector_used.py::test_no_connector_content_is_in_the_answer_data (exists, BUILT) |
| AP4 | the ruling "names only, no count" is written on the row; a count would be a new ticket with its own words and points | none, because this is a ruling and not a build | no layout | no layout | the ticket text; `NEW-WORDS.md:1945`; `src/clark/ask_connector_screen.py:169`, `:182` | NOT CHECKABLE HERE (a ruling, no test; the Product Manager rules) |

## Words

No new words. The count strings are withdrawn per the word log (`NEW-WORDS.md:1945`); the only line is the one already built, "Used: <connector>, <connector>".

## Source of truth

- The ticket text (below) and the Product Manager's ruling of 20-11 quoted in it (comment 7028065162 on row 1306, clock time not checked).
- `NEW-WORDS.md:1351`, `:1352`, `:1909`, `:1945` (read 28-11 in ~/wo/gates: names only approved, count family withdrawn).
- Code on origin/main d63dc24307: `src/clark/ask_connector_screen.py:162-185` (`:169` stores the name only, `:182` builds "Used: " + names); `tests/test_ask_connector_used.py:80`, `:86`, `:97` (test names read).
- Not checked: comment 7028065162 itself (not on this box); whether the ledger rows 1306 or 1454 carry a later word; by eye at 1400 and 900 (no layout is drawn).

## Guarded / ask

Guarded: no. `.github/CODEOWNERS` on origin/main d63dc24307 does not list `src/clark/ask_connector_screen.py` or `tests/test_ask_connector_used.py`. Reads owed: none (no change).

## Rulings

Product Manager ruling 28-11 02:33 on the open question (1454-questions.md):
Q1 Per-connector count in the Used line: ruling: Product Manager 28-11 02:33: NO count, names only (NEW-WORDS.md:1945, ask_connector_screen.py:169/:182). The row closes as decided "no count"; nothing is built.

## Open questions

none

## Definition of done

DoD-1 | AP1: the Used line names Mail and Calendar in order | tests/test_ask_connector_used.py::test_two_parts_are_both_named
DoD-2 | AP2: the Used line for Mail alone has no count | tests/test_ask_connector_used.py::test_a_countless_answer_shows_no_count
DoD-3 | AP3: no connector content in the answer data | tests/test_ask_connector_used.py::test_no_connector_content_is_in_the_answer_data
DoD-4 | AP4: the ruling "names only, no count" (Product Manager 28-11 02:33) is on the row | NOT CHECKABLE HERE (a ruling, no test)

Signed: Cap (the builder lead, AI)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim except that release numbers are removed):

> The row was built with the connector name only in the Used line (Product Manager ruling 20-11, #1306 comment 7028065162). A count such as 'Read your mail (3 messages)' means parsing what the connector returned, and the log and clark never keep what it returned.
>
> To do:
> - Decide whether a per-connector count is wanted; if so, take it from the call, not from stored results, and get new words approved.
>
> Until then: 'Used: <connector>, <connector>' only.
