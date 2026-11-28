**Tech Debt. A review plan (a process row), LINT ONLY: this row is on the owner question tab; the body is a proposal, no build work is proposed. Plan "A + C": a core pass (A) and a performance measurement (C); part B (the whole product) is not in this plan. Release is on the board/ledger, not in this body; no owner set. No UI, no layout. Code read on clark origin/main ece39f7b9 (read only, nothing run).**

## Scope in and out

The row's own words: "Nothing is built or run until [the owner] says go". the owner has not said go on the row. **Open question 1 blocks stamping: this row stays at stage 0 until the owner answers it.**
In (plan A + C, the row's own recommendation "go on A and C"):
- A: a core pass of 13 files by 8 to 10 reader agents: `src/clark/store.py`, `changes.py`, `server.py`, `publish.py`, `excel.py`, `excel_import.py`, `secret_screen.py`, `platform.py` and the 5 `ai_*` files (`ai_codex.py`, `ai_connect.py`, `ai_menu.py`, `ai_providers.py`, `ai_service.py`).
- C: a performance measurement by 1 or 2 agents: start-up time, slow routes and queries on the demo data, page size.
- Split rule (the 2,500-line unit limit against `store.py` 4,859 and `changes.py` 3,611 lines, counted by `git show origin/main:<path> | wc -l`): a file over 2,500 lines is cut at a function boundary into parts of at most 2,500 lines, each part one unit; so `store.py` is at least 2 parts and `changes.py` at least 2 parts, and the other 11 files (each at most 2,060 lines) stay whole. 19,667 lines at 2,500 per unit is at least 8 units, matching 8 to 10 readers.
- Output: one ranked list on this issue.
Out: part B (about 25 units, needs its own go from the owner); fixing anything in the same pass (each fix is a small PR, one builder, a fresh reader); tests; any performance guess without a measurement; any build or run before the go.
Facts on main (ece39f7b9, `git show` + `wc -l`): the 13 A files exist, 19,667 lines in total (store 4,859; changes 3,611; server 2,060; excel_import 2,027; excel 1,783; publish 1,728; platform 1,292; ai_menu 944; ai_connect 428; secret_screen 360; ai_codex 256; ai_service 171; ai_providers 148); the row says "about 14k lines" (measured 04-11), now 1.4 times that. `docs/REUSE-FROM-CREAITE.md`, `dev/demo_data.py`, `src/clark/demo_seed.py` exist. A part C tool already exists on main: `dev/tools/perf_baseline.py` with `tests/test_tools_perf_baseline.py` (commit 07f1a6710, 11-11, "perf baseline tool ... (part C)"; contents NOT read). Not superseded: no ranked review list exists on the row.
Budget estimate (author's, scaled from the row's rates, not a measurement): A 1.4 to 2.1M tokens, C about 0.3M, together 1.7 to 2.4M, cap one lead-day. What one lead-day holds is not known; the owner sets the figure.
Mutation sweep: not applicable (no code change).

## Five items

Size: M
Split: one piece
Risk: none
Test cases:
1. The ranked list on the issue names all 13 core files, each with a finding or the words "read, no finding" | test: review-654-13-files-named
2. Part A used 8 to 10 reader agents, each unit at most 2,500 lines, with the split rule applied (store.py in at least 2 parts, changes.py in at least 2 parts) | test: review-654-reader-units
3. Start-up time is on the issue with number, unit and the command that gave it | test: review-654-startup-measured
4. Slow routes and queries on the demo data are on the issue with number, unit and command | test: review-654-routes-measured
5. Page size in bytes of the editing page is on the issue with the command, against the row's 1.7 MB | test: review-654-page-size-measured
6. Each list entry has file:line, severity HIGH, MEDIUM or LOW, and a one-line fix | test: review-654-entry-format
7. A speed finding carries its measurement; 0 speed findings without one | test: review-654-speed-has-measurement
8. Each HIGH finding was re-read by 1 fresh reader before it is on the list; MEDIUM and LOW are marked "not re-read" | test: review-654-high-reread
9. 0 repo files changed and 0 secrets or client names in any finding | test: review-654-no-code-diff
10. the owner's go and token figure are written on the row before any agent starts | test: review-654-go-before-start

All 10 cases are manual review checks with NEW names (no repo test; evidence is the list and the run record on the issue). Case 9 is `git diff origin/main --stat` for the row's work being empty.

## Numbered points

| # | What must be true | Exact value | Widths | Themes | Source | Test |
|---|---|---|---|---|---|---|
| AP1 | Part A reads the whole core set and the list shows it | 13 files, 19,667 lines at ece39f7b9; 8 to 10 readers; units at most 2,500 lines; split rule: store.py and changes.py each in at least 2 parts | no layout | no layout | row text, Plan A | BY EYE (count the 13 file names in the list) |
| AP2 | Part C measures and does not guess | 3 measurements, each with number, unit, command; page size against 1.7 MB | no layout | no layout | row text, Plan C; `dev/tools/perf_baseline.py` | BY EYE + the commands on the issue |
| AP3 | Output is one ranked list on this issue | 1 list; per entry 1 file:line, severity "HIGH", "MEDIUM" or "LOW", 1 one-line fix | no layout | no layout | row text, Output | BY EYE |
| AP4 | Unproved findings are dropped | each HIGH re-read by 1 fresh reader (the Head ruling, Open question 3) | no layout | no layout | row text, Output | BY EYE |
| AP5 | The review follows the row's rules | read-only; no tests under a load hold; 0 secrets or client names | no layout | no layout | row text, Rules | `git diff origin/main --stat` empty |
| AP6 | Spend stays inside the agreed figure; nothing starts before the answer | estimate 1.7 to 2.4M tokens, cap one lead-day; 0 agents before Open question 1 | no layout | no layout | row text, Rules | BY EYE (the ruling on the row) |

## Words

No visible string is added or changed. Severity labels HIGH, MEDIUM, LOW are words of a findings list, not product text.

## Source of truth

- The row text (quoted in the original block) and the owner's order "put this review into the next release" (04-11-2026, clock time not checked).
- Code on clark origin/main ece39f7b9: the 13 files (line counts above); `docs/REUSE-FROM-CREAITE.md`, `dev/demo_data.py`, `src/clark/demo_seed.py`, `dev/tools/perf_baseline.py` (exist; contents not read).
- Comment 7118954665 (24-11, a mechanical APPROVE by a reader on an earlier body; does not cover this body).
- NOT CHECKED: the row's other figures (JS, CSS, 33.6k Python lines, 367 test files); the 1.7 MB and 2.4 MB sizes; whether the planned release is still current; whether a later review covered any of this; tokens per lead-day; what `perf_baseline.py` measures; any run of the Ready lint on the owner's copy (run only on a scratch copy of bifrost origin/main, see review).

## Guarded / ask

Guarded: no. The plan changes no file. CODEOWNERS on ece39f7b9 lists none of the 13 files (grep for the 8 module names and `ai_` found only `publish_public.py` and its tests, which are not `publish.py`). Ask: the owner, Open question 1.

## Open questions

1. Go on parts A and C, or go on part B, and what token budget? owner: owner; ruling: open. Blocks stamping. Recommended: go on A and C at 1.7 to 2.4M tokens, capped at one lead-day, with the figure the owner sets.
2. The row calls Plan A modules "guarded code" but CODEOWNERS lists none of them: which list is meant? owner: the Head; ruling: the Head 28-11 01:35 (re-read in the folder file 654-orig.md, Open question 2, text matches; the ledger comment itself NOT CHECKED): "guarded code" means "the core modules"; keep the order.
3. Who proves or drops part A findings, since the row has the second pass only in part B? owner: the Head; ruling: the Head 28-11 01:38 (re-read in the folder file 654-orig.md, Open question 3, text matches; the ledger comment itself NOT CHECKED): one fresh reader re-reads each HIGH finding; MEDIUM and LOW go as found, marked "not re-read".
4. Where does part C run the app, given the shared laptop and its load hold? owner: the Head; ruling: the Head 28-11 01:38 (re-read in the folder file 654-orig.md, Open question 4, text matches; the ledger comment itself NOT CHECKED): on the test server queue, one run at a time.
5. New: `dev/tools/perf_baseline.py` already exists on main (part C tool). Does part C reuse it as the measuring command? owner: the Head; ruling: Head 06:27 28-11: yes, reuse dev/tools/perf_baseline.py and quote its output.

## Definition of done

DoD-1 | AP1: all 13 core files are named in the ranked list | NOT CHECKABLE HERE: review row, no mock-up or screenshot exists; a human counts the 13 file names in the list (cases 1, 2; the split rule above is checked by counting parts)
DoD-2 | AP2: 3 measurements on the issue with number, unit, command | NOT CHECKABLE HERE: review row, no mock-up or screenshot exists; a human re-runs each command on the issue (cases 3 to 5)
DoD-3 | AP3: one ranked list, each entry with file:line, severity, one-line fix | NOT CHECKABLE HERE: review row, no mock-up or screenshot exists; a human reads the list (cases 6, 7)
DoD-4 | AP4: each HIGH entry has a "re-read by a fresh reader" line; others say "not re-read" | NOT CHECKABLE HERE: review row, no mock-up or screenshot exists; a human reads the list (case 8)
DoD-5 | AP5: 0 repo files changed | NOT CHECKABLE HERE: no test file exists for a review row; the output of `git diff origin/main --stat` for the row's work is empty (case 9)
DoD-6 | AP6: the owner's go and figure are on the row before any agent started | NOT CHECKABLE HERE: review row, no mock-up or screenshot exists; a human compares the ruling comment time with the first agent (case 10)

Not checked: nothing was built or run for this plan.

Signed: Cap (AI lead), DRAFT for the Head

## Original ticket text

The live body (fetched 28-11 via dume body 654), every line prefixed "> ", verbatim except that person names and release words are neutralised ("the owner", "the next release", "the three earlier releases"):

> **Whole-codebase review for well-formed and optimised code (the owner, 04-11-2026: "put this review into the next release").** Owner: AI lead (directs; fresh agents read; nobody reviews their own build). Target release: neutralised, see board. Nothing is built or run until the owner says go; nothing merges before the earlier releases are out.
>
> **What there is to review** (tracked files, tests excluded; measured 04-11-2026): Python 33.6k lines in 96 files (largest: store.py 3,131, changes.py 2,582, server.py 1,273, publish.py 1,250, excel.py 1,135, excel_import.py 1,124, ai_menu.py 939); page JS and JSX 22.7k lines in 251 files (largest: logic/sanitiseTables.js 2,136) and 2.2k lines of CSS; dev tools 5.6k lines. About 58k lines of product code; tests (120k lines, 367 files) are the checking, not the target.
>
> **Plan, three parts**
> - **A. Core pass (guarded code first):** store, changes, server, publish, excel, excel_import, ai_*, secret_screen, platform (about 14k lines). 8 to 10 reader agents, about 15 to 20 minutes, about 1 to 1.5M tokens.
> - **B. Whole product, after A:** about 25 units of 2k to 2.5k lines, five agents at a time, then a second pass that tries to disprove each finding; 35 to 50 minutes, about 3 to 4M tokens. Order: the code reused from creaite first (docs/REUSE-FROM-CREAITE.md), since it had fewer reads than the new work.
> - **C. Performance measurement (measured, not guessed):** start-up time, slow routes and queries on the demo data, page size (the editing page is 1.7 MB and goes to about 2.4 MB with the inlined Help pictures); 1 or 2 agents, about 15 to 20 minutes, about 0.3M tokens.
>
> **Looks for:** real bugs, unhandled errors, dead code, duplicated logic, shared code with surprising side effects; for "optimised", only findings backed by a measurement.
>
> **Output:** one ranked list on this issue: file:line, severity (HIGH, MEDIUM or LOW), a one-line fix; findings the second pass cannot prove are dropped. No fixing in the same pass: each fix is a small PR, built by one agent and read by a fresh reader, like all other work.
>
> **Rules:** read-only; no tests run on the shared laptop while a load hold is on; no secrets or client names in any finding; spend beyond an agreed amount goes to the owner first. **the owner decides:** go on A and C (the AI lead's recommendation), or go on B; and the token budget.
