TITLE: Epic - 3 Features Tech Debt: ask clark takes files other than text (split from 1292)

**Epic - 3 Features Tech Debt: ask clark takes files other than text (split from 1292). Ledger: row 1495, release 1.4 (label v1.4 on the stored row, state open, 4 comments read from the ledger store 28-11). The ask panel refuses PDF, Word, Excel and picture files today; the row is over the size limit as one ticket and is split by kind into 3 parts, one pull request each. Classic only (Cards frozen), widths 1400 and 900.**

Epic parent of this row (ruling: Jarvis 28-11 02:41, split by kind under the Epic rule; Jarvis sets the Epic parent). The Epic builds nothing; it closes when all 3 parts are closed, each with its own done-check; epics merge whole, only complete epics go to QA. The points below are the parts: one point per part, and each part carries its own points in its own ticket.
Parts (to be filed; ticket numbers not known yet), recommended order A, B, C:
- (a) Part A: ask clark takes PDF and Word files (parent points AP1 to AP5 for the PDF and Word kinds).
- (b) Part B: ask clark takes Excel files (builds on part A merged).
- (c) Part C: ask clark takes pictures, read to text with the Mac reader, screened, sent as text; no picture is sent (builds on parts A and B merged; carries the 1292 done-check line).

Code read: nothing read on this row; the code facts are in the 3 part bodies (origin/main d63dc243).

## Scope in and out

In: the 3 parts by kind, A PDF and Word, B Excel, C pictures, each read to text first, screened, and sent as text (rulings: Jarvis 28-11 02:41; Product Manager 28-11 02:38: only text reaches the command).
Out: the index side (row 1366); Cards; PowerPoint; any new words beyond the ones in the parts.
Facts on main: see the 3 part bodies; this parent has no facts of its own to check.
Size: 3 parts, each under the 400 changed-line band by its own estimate (not measured); the parent adds no lines.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | Part A is closed: PDF and Word files are taken by the ask panel. | 1 part closed, with its own done-check approved on its merged head | no layout | no layout | ruling Jarvis 28-11 02:41; ledger comment 7053151213 | NOT CHECKABLE HERE (part A's own done-check; the part carries its named tests) |
| AP2 | Part B is closed: Excel files are taken by the ask panel. | 1 part closed, with its own done-check approved on its merged head | no layout | no layout | ruling Jarvis 28-11 02:41; ledger comment 7053151213 | NOT CHECKABLE HERE (part B's own done-check; the part carries its named tests) |
| AP3 | Part C is closed: pictures are read to text and the text is taken by the ask panel. | 1 part closed, with its own done-check approved on its merged head; no picture is sent | no layout | no layout | ruling Jarvis 28-11 02:41; ledger comment 7053151213 | NOT CHECKABLE HERE (part C's own done-check; the part carries its named tests) |

## Words

No string is written on this parent. The strings are in the 3 parts, each marked where Jarvis must approve it.

## Source of truth

- The ticket's own "Done when" and ledger comment 7053151213 (21-11 03:27 Dubai stamp, Known partial on row 1292).
- Rulings: Jarvis 28-11 02:41 (split by kind, order A, B, C; no picture is sent); Product Manager 28-11 02:38 (text only after reading).
- Code on origin/main d63dc243: `ask_files.py:19` (NOT_YET), `askFiles.js:3-4`, `AskPanel.jsx:575`; the full list is in the part bodies.
- Not checked: any run.

## Guarded / ask

Guarded: no. The 3 parts do not edit `ask_claude.py` (ruling Product Manager 28-11 02:38); the CODEOWNERS read for the part files is in the part bodies.

## Open questions

1. Is the row split by kind? owner: Jarvis; ruling: Jarvis 28-11 02:41: yes, split by kind under the Epic rule (A PDF and Word, B Excel, C pictures; one PR each).
2. May a picture be sent at all? owner: Owner (via Jarvis); ruling: Jarvis 28-11 02:41: no picture is sent, it is read to text with the Mac reader, screened, and sent as text.

## Definition of done

DoD-1 | AP1: part A closed (each part closed) | NOT CHECKABLE HERE (a ticket-state fact: part A closed with its done-check)
DoD-2 | AP2: part B closed (each part closed) | NOT CHECKABLE HERE (a ticket-state fact: part B closed with its done-check)
DoD-3 | AP3: part C closed (each part closed) | NOT CHECKABLE HERE (a ticket-state fact: part C closed with its done-check)

Done when: each part closed. Tests passed and Scan are green on each part's merged head; the Product Manager writes the done-check for each part naming its merged head.

Release: 1.4
Signed: Stark (lead)

## Original ticket text

The live body, every line below prefixed with "> " (verbatim):

> Split from row 1292 (ask clark), item 14 of its body. p0 content moved to 1.4 by Jarvis 21-11 03:2x, Alan told in the morning list.
>
> Why: large; the panel refuses PDF, Word, Excel and pictures today (ask_files.py:19 NOT_YET on main e72d3162). The index ticket 1366 owns reading files by type; this is the attach side.
>
> Done when:
> - A paperclip, drop and paste in the ask panel take files: up to 5 files of 10 MB each.
> - Each file is screened (the secret screen) before anything is sent; a refused file says why in plain words.
> - Text, PDF, Word, Excel and pictures are accepted; a file clark cannot read is said, not dropped silently.
> - Each line has a named test at 1400 and 900 (Classic only).
> - The ticket 1292 done-check names this ticket as Known partial.
>
